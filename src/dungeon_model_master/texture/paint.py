"""色、高さ、法線を描く。入力は、既定値を補った様式とテクスチャ。"""

import numpy as np

from . import cutout, edits, layout, ornament, plants, source
from .noise import Noise, mix, smoothstep, stream, to_rgb

# 絵柄が変わる修正をしたら増やす。生成済みの画像には、作ったときの番号を残す
GENERATOR = 1


def box_mean(a, y0, y1, x0, x1, pad):
	"""周期境界での、各画素を基準にした矩形平均。"""
	rows, cols = a.shape
	c = np.pad(a, ((pad + 1, pad), (pad + 1, pad)), mode="wrap").cumsum(0).cumsum(1)
	def at(dy, dx):
		return c[pad + dy:pad + dy + rows, pad + dx:pad + dx + cols]
	return (at(y1 + 1, x1 + 1) - at(y0, x1 + 1) - at(y1 + 1, x0) + at(y0, x0)) / ((y1 - y0 + 1) * (x1 - x0 + 1))


def kuwahara(rgb, radius):
	"""周囲の 4 区画のうち最もむらの少ない平均色を採り、絵の具の塗り面に似せる。"""
	lum = rgb @ np.array([0.3, 0.59, 0.11])
	best, out = np.full(lum.shape, np.inf), np.zeros_like(rgb)
	for y0, y1 in ((-radius, 0), (0, radius)):
		for x0, x1 in ((-radius, 0), (0, radius)):
			area = (y0, y1, x0, x1, radius + 1)
			m = box_mean(lum, *area)
			var = box_mean(lum * lum, *area) - m * m
			color = np.stack([box_mean(rgb[..., k], *area) for k in range(3)], -1)
			hit = var < best
			best[hit], out[hit] = var[hit], color[hit]
	return out


def to_normal(height, px, strength):
	"""+X 右、+Y 上（Unity と Godot の向き）。画像の y は下向きなので符号を反転する。"""
	gx = (np.roll(height, -1, 1) - np.roll(height, 1, 1)) / (2 * px)
	gy = -(np.roll(height, -1, 0) - np.roll(height, 1, 0)) / (2 * px)
	normal = np.stack([-gx * strength, -gy * strength, np.ones_like(gx)], -1)
	return normal / np.linalg.norm(normal, axis=-1, keepdims=True)


def _geometry(seed, count, p):
	rng = stream(seed, "geometry")
	return {
		"tilt": rng.normal(0, 1, count) * p["tilt"],
		"corner": rng.uniform(p["corner"][0], p["corner"][1], count),
		"bump": rng.uniform(0.75, 1.15, count),
		"slope": rng.normal(0, 0.004, (count, 2)),
	}


def _colors(seed, blocks, style, size, noise_shape, px):
	"""石ごとの色。大きなむらで配色を偏らせ、隣り合う石にも差を付ける。"""
	rng, count, paint = stream(seed, "color"), len(blocks), style["paint"]
	palette = np.array([to_rgb(c["color"]) for c in style["palette"]])
	weight = np.array([c["weight"] for c in style["palette"]], float)
	weight /= weight.sum()
	tint = Noise(seed, noise_shape, px)("tint", 1.6)
	cx = (np.array([(b.x0 + b.x1) / 2 for b in blocks]) / px).astype(int) % noise_shape[1]
	cy = (np.array([(b.y0 + b.y1) / 2 for b in blocks]) / px).astype(int) % noise_shape[0]
	order = tint[cy, cx] * 0.6 + rng.standard_normal(count) * 0.8
	rank = (np.argsort(np.argsort(order)) + 0.5) / count
	base = palette[np.minimum(np.searchsorted(np.cumsum(weight), rank), len(palette) - 1)]
	return {
		"base": base * (1 + rng.normal(0, 1, (count, 1)) * paint["valueJitter"]) + rng.normal(0, 1, (count, 3)) * paint["hueJitter"],
		"second": palette[rng.choice(len(palette), count, p=weight)],
		"stroke": rng.integers(0, 6, count),
		"cracked": rng.random(count) < style["wear"]["crackChance"],
		"crack_seed": rng.integers(0, 2 ** 31, count),
	}


def shrink(array, factor):
	"""整数分の 1 に縮める。区画ごとに平均するため、継ぎ目は保たれる。"""
	if factor == 1:
		return array
	rows, cols = array.shape[0] // factor, array.shape[1] // factor
	return array.reshape(rows, factor, cols, factor, *array.shape[2:]).mean((1, 3))


def _finish(color, height, texture, operations, style, noise, seed):
	"""描いた絵を出力の大きさへ縮め、手直しを重ねてから法線を求める。切り抜く絵では、色の 4 つ目を不透明度とする。"""
	factor = texture["paintPixels"][0] // texture["pixels"][0]
	alpha = None
	if "alpha" in texture:
		color, alpha = cutout.apply(color, texture, style, noise, seed)
	return _complete(shrink(color, factor), shrink(height, factor), None if alpha is None else shrink(alpha, factor), texture, operations)


def adjust(color, p):
	"""色の調整。"""
	a = np.radians(p["hue"])
	if a:
		# 明るさを変えずに色相を回す
		axis = np.full(3, 3 ** -0.5)
		x, y, z = axis
		color = color @ (np.cos(a) * np.eye(3) + np.sin(a) * np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]]) + (1 - np.cos(a)) * np.outer(axis, axis)).T
	grey = (color @ np.array([0.3, 0.59, 0.11]))[..., None]
	color = mix(grey, color, p["saturation"]) * to_rgb(p["tint"]) * p["brightness"]
	return np.clip((color - 0.5) * p["contrast"] + 0.5, 0, 1)


def _complete(color, height, alpha, texture, operations):
	"""出力の大きさの絵に、色の調整と手直しを重ね、法線を求める。"""
	if "adjust" in texture:
		color = adjust(color, texture["adjust"])
	color, height = edits.apply(color, height, operations)
	if alpha is not None:
		color = np.concatenate([color, alpha[..., None]], -1)
	return color, height, to_normal(height, texture["size"][0] / texture["pixels"][0], texture["relief"]["normalStrength"])


def edge_margin(size):
	"""絵柄違いが、左右の端から元の絵のまま残す幅（m）。"""
	return min(0.1, size[0] * 0.05)


def render(style, texture, variant=None, operations=(), picture=None):
	"""(色, 高さ, 法線) を返す。variant は {"colorSeed": n} か {"layoutSeed": n}、picture は取り込んだ画像。"""
	size, seed = texture["size"], texture["seed"]
	if texture["pattern"]["kind"] == "image":
		color, alpha = source.paint(picture, texture["pattern"], tuple(texture["pixels"]))
		# 明るい所を高いとみなす
		height = texture["relief"]["height"] * (color @ np.array([0.3, 0.59, 0.11]) - 0.5)
		return _complete(color, height, alpha if "alpha" in texture else None, texture, operations)
	shape = (texture["paintPixels"][1], texture["paintPixels"][0])
	px = size[0] / shape[1]
	if texture["pattern"]["kind"] == "turf":
		seed = next(iter((variant or {}).values()), seed)
		noise = Noise(seed, shape, px)
		return _finish(*plants.turf(texture["pattern"], style, size, noise, seed), texture, operations, style, noise, seed)
	p = layout.settings(texture["pattern"], size)
	blocks, _ = layout.build(p, size, seed)
	geometry = _geometry(seed, len(blocks), p)
	colors = _colors(seed, blocks, style, size, shape, px)
	fixed = Noise(seed, shape, px)
	if not variant:
		form = layout.shape(blocks, p, size, fixed, style["edge"]["roughness"], geometry["tilt"], geometry["corner"])
		color, height, _ = _paint(style, texture, blocks, form, {**geometry, **colors}, fixed, p)
		return _finish(color, height, texture, operations, style, fixed, seed)

	margin = edge_margin(size)
	reach = margin + p["warp"] * 4 + p["gap"]
	new_seed = variant.get("layoutSeed", variant.get("colorSeed"))
	if "layoutSeed" in variant:
		new_blocks, origin = layout.build(p, size, seed, new_seed, reach)
		new_geometry = _geometry(new_seed, len(new_blocks), p)
	else:
		new_blocks, new_geometry = blocks, geometry
		origin = np.array([i if layout.near_edge(b.x0, b.x1, size[0], reach) else -1 for i, b in enumerate(blocks)])
	new_colors = _colors(new_seed, new_blocks, style, size, shape, px)
	# 端に掛かる石は、色も形も元のままにする
	attributes = {**new_geometry, **new_colors}
	for key, old in {**geometry, **colors}.items():
		attributes[key] = attributes[key].copy()
		attributes[key][origin >= 0] = old[origin[origin >= 0]]
	x = (np.arange(shape[1]) + 0.5) * px
	blend = smoothstep(margin, min(0.8, size[0] * 0.35), np.minimum(x, size[0] - x))[None, :]
	form = layout.shape(new_blocks, p, size, fixed, style["edge"]["roughness"], attributes["tilt"], attributes["corner"])
	# 苔の量を決める境目は絵全体から求まるため、元の絵の値を使う
	moss_level = None
	if "moss" in style:
		old_form = layout.shape(blocks, p, size, fixed, style["edge"]["roughness"], geometry["tilt"], geometry["corner"])
		moss_level = _moss_growth(style["moss"], old_form[0], fixed)[1]
	color, height, _ = _paint(style, texture, new_blocks, form, attributes, Noise(seed, shape, px, new_seed, blend), p, moss_level)
	# 切り抜く形は、並びの違う絵柄だけで変える
	return _finish(color, height, texture, operations, style, fixed, variant.get("layoutSeed", seed))


def _moss_growth(moss, depth, noise):
	"""苔の生えやすさと、指定した割合になる境目。"""
	rows = depth.shape[0]
	v = (np.arange(rows) + 0.5) / rows
	# 下へ行くほど生えやすくする。下端の近くで上端の値へ戻し、上下の継ぎ目を保つ
	lower = np.where(v < 0.92, v / 0.92, (1 - v) / 0.08)[:, None] * 2 - 1
	grow = noise("moss-large", 0.75) * 0.75 + noise("moss-middle", 0.2) * 0.4 + noise("moss-clump", 0.055) * 0.22
	grow += moss["mortarBias"] * (1 - smoothstep(0.0, 0.05, depth)) + moss["bottomBias"] * lower
	return grow, np.quantile(grow, 1 - moss["amount"])


def _paint(style, texture, blocks, form, attributes, noise, p, moss_level=None):
	depth, index = form
	shape, px = noise.shape, noise.px
	paint, edge, relief = style["paint"], style["edge"], texture["relief"]
	kind = texture["pattern"]["kind"]
	inside = smoothstep(0.0, 0.012, depth)

	# 筆跡。向きの異なる細長いノイズを石ごとに使い分け、段階化して塗り重ねに見せる
	if "strokeAngle" in paint:
		angles = np.radians(paint["strokeAngle"]) + np.linspace(-0.04, 0.04, 6)
	else:
		angles = np.linspace(0, np.pi, 6, endpoint=False)
	which = attributes["stroke"][index]
	stroke = np.zeros(shape)
	for i, a in enumerate(angles):
		mask = which == i
		if mask.any():
			stroke[mask] = (noise(f"stroke-{i}", 0.34, 0.1, a) + 0.35 * noise(f"stroke-fine-{i}", 0.16, 0.035, a + 0.4))[mask]
	stroke = 0.7 * stroke + 0.6 * noise("stroke-round", 0.11)
	stroke = mix(stroke, np.round(stroke * 1.2) / 1.2, 0.6)
	blotch = noise("blotch", 0.3)

	# 石の中に別の配色をにじませ、単色のタイルに見えるのを防ぐ
	bleed = smoothstep(0.1, 1.1, noise("bleed", 0.22) + 0.35 * noise("bleed-fine", 0.07)) * paint["bleed"]
	color = mix(attributes["base"][index], attributes["second"][index], bleed[..., None])
	color = color * (1 + paint["stroke"] * stroke + 0.08 * blotch)[..., None]
	grain = np.zeros(shape)
	if kind == "planks":
		# 木目。板に沿った細い筋
		grain = 0.7 * noise("grain", 0.9, 0.018, np.pi / 2) + 0.5 * noise("grain-wide", 1.4, 0.05, np.pi / 2)
		color *= (1 + 0.1 * np.clip(grain, -2, 1))[..., None]
	# 石をまたぐ汚れと色かぶり。壁全体を一枚の絵としてなじませる
	grime = smoothstep(-0.2, 1.8, noise("grime", 0.9) + 0.4 * noise("grime-fine", 0.25))[..., None]
	color = mix(color, color * to_rgb(style["wear"]["grime"]) * 1.15, grime * 0.75)
	# 筆跡の明部は暖色、暗部は寒色へわずかに寄せる
	color += (stroke * paint["temperature"])[..., None] * np.array([1.0, 0.45, -0.8])

	# 輪郭の暗さと、その内側の明るい縁。光の向きに依存させない
	line = max(edge["outline"], 1e-4)
	if edge["outline"] > 0:
		color *= (mix(0.4, 1.0, smoothstep(0.0, line, depth)) * mix(0.8, 1.0, smoothstep(0.0, line * 4.5, depth)))[..., None]
	lit = np.array([0.10, 0.085, 0.04])
	rim = np.exp(-((depth - line * 1.35) / (line * 0.55)) ** 2) * np.clip(0.55 + 0.5 * noise("rim", 0.16), 0, 1.3)
	color += rim[..., None] * edge["rim"] * (color * 0.8 + lit)

	crack = layout.cracks(blocks, attributes["crack_seed"], attributes["cracked"], texture["size"], shape, px, index) * smoothstep(0.0, 0.02, depth)
	color *= (1 - 0.55 * crack)[..., None]
	mortar = to_rgb(style["mortar"]) * (1 + 0.28 * noise("mortar", 0.06) + 0.15 * blotch)[..., None]
	color = mix(mortar, color, inside[..., None])

	# 高さ。縁を丸め、石ごとの出っ張りと面の傾きを加える。単位はメートル
	slope = attributes["slope"][index]
	dome = np.sqrt(np.clip(1 - (1 - np.clip(depth / relief["bevel"], 0, 1)) ** 2, 0, 1))
	height = relief["height"] * dome * attributes["bump"][index]
	# 石の面の起伏は、石の出っ張りに見合う大きさにとどめる
	rough = min(1.0, relief["height"] / 0.02)
	height += inside * rough * (0.0016 * blotch + 0.0009 * stroke + slope[..., 0] * noise("slope", 0.45) + slope[..., 1])
	height += inside * min(1.0, relief["height"] / 0.01) * 0.0006 * grain
	height -= crack * min(0.006, relief["height"] * 0.2)
	height += (1 - inside) * rough * 0.0012 * noise("mortar-bump", 0.05)

	if kind == "ornament":
		up, down, drawn = ornament.draw(texture["pattern"]["items"], texture["size"], shape, px, relief["bevel"],
			(noise("wobble", 0.12) + 0.6 * noise("wobble-fine", 0.04)) * edge["roughness"])
		height += up - down
		raised, carved = np.clip(up / 0.01, 0, 1), np.clip(down / 0.01, 0, 1)
		worn = np.clip(0.75 + 0.25 * noise("worn", 0.2), 0.2, 1.1)
		color *= (1 - 0.45 * carved * worn - 0.4 * drawn * worn)[..., None]
		color += (raised * worn * edge["rim"])[..., None] * (color * 0.6 + lit)

	# 苔。目地、壁の下側、大きなむらの順に生えやすくする
	moss = style.get("moss")
	if moss and moss["amount"] > 0:
		grow, level = _moss_growth(moss, depth, noise)
		level = level if moss_level is None else moss_level
		clump = noise("moss-clump", 0.055)
		mask = smoothstep(level - 0.3, level + 0.45, grow)
		# 苔の縁に薄い影を落とし、石の上に乗って見せる
		color *= (1 - 0.3 * smoothstep(level - 0.6, level, grow))[..., None]
		tone = np.clip(0.42 + 0.2 * clump + 0.16 * noise("moss-tone", 0.11) + 0.1 * noise("moss-fine", 0.03), 0, 1)
		tone = mix(tone, np.round(tone * 4) / 4, 0.35)[..., None]
		color = mix(color, mix(to_rgb(moss["dark"]), to_rgb(moss["light"]), tone), (mask * 0.92)[..., None])
		height += mask * (0.007 + 0.0035 * clump)

	color = np.clip(color, 0, 1)
	color = np.clip(mix(color, kuwahara(color, max(2, max(shape) // 340)), paint["smoothing"]), 0, 1)
	return color, height, index
