"""絵の切り抜き。苔、草、炎、光る紋様などの、形と透過を作る。"""

import numpy as np

from . import ornament, plants
from .canvas import Canvas
from .noise import mix, smoothstep, stream, to_rgb


def _grid(size, shape):
	"""各画素の、左下からの位置（m）。"""
	return np.meshgrid((np.arange(shape[1]) + 0.5) / shape[1] * size[0], size[1] - (np.arange(shape[0]) + 0.5) / shape[0] * size[1])


def _patch(p, color, texture, style, noise, seed):
	"""縁の乱れた広がり。絵の端には必ず届かない。"""
	size = texture["size"]
	x, y = _grid(size, noise.shape)
	far = np.hypot(x / size[0] * 2 - 1, y / size[1] * 2 - 1)
	clump = p["clump"]
	grow = 0.8 * noise("patch", clump) + 0.4 * noise("patch-middle", clump / 3) + 0.22 * noise("patch-fine", clump / 9)
	value = (1 - far ** 2) * 2.4 + grow * 0.55 - 2.4 * (1 - p["amount"])
	alpha = smoothstep(-p["softness"], p["softness"], value) * smoothstep(0.98, 0.86, far)
	# 縁を少し暗くし、面の上に乗って見せる
	return color * mix(0.62, 1.0, smoothstep(0, 0.9, value))[..., None], alpha


def _ornament(p, color, texture, style, noise, seed):
	"""紋様の線だけを残す。"""
	x, y = _grid(texture["size"], noise.shape)
	far = np.min([ornament.distance(i, x, y) for i in texture["pattern"]["items"]], axis=0)
	alpha = smoothstep(noise.px, -noise.px, far)
	if p["halo"] > 0:
		alpha = np.maximum(alpha, np.exp(-np.maximum(far, 0) / p["halo"]) * 0.45 * smoothstep(p["halo"] * 5, p["halo"] * 2, far))
	return color, alpha * np.clip(0.9 + 0.12 * noise("worn", 0.25), 0.4, 1)


def _blades(p, color, texture, style, noise, seed):
	"""根元から伸びる細い葉。奥から手前へ重ねる。"""
	(w, h), rng = texture["size"], stream(seed, "blades")
	x, y = _grid(texture["size"], noise.shape)
	palette = np.array([to_rgb(c["color"]) for c in style["palette"]])
	weight = np.array([c["weight"] for c in style["palette"]], float)
	out, alpha = np.broadcast_to(palette[0], color.shape).copy(), np.zeros(noise.shape)
	for _ in range(p["count"]):
		tall = h * rng.uniform(0.45, 0.97)
		bend = rng.normal(0, 0.16) * w
		root = w / 2 + rng.uniform(-0.3, 0.3) * w
		bend = float(np.clip(bend, 0.03 * w - root, 0.97 * w - root))
		tone = palette[rng.choice(len(palette), p=weight / weight.sum())] * rng.uniform(0.85, 1.15)
		t = np.clip(y / tall, 0, 1)
		across = (x - root - bend * t ** 1.8) / np.maximum(p["width"] / 2 * (1 - t) ** 0.7, 1e-6)
		mask = smoothstep(1.15, 0.85, np.abs(across)) * (y < tall)
		# 根元は暗く、葉の片側をわずかに明るくする
		leaf = tone * (mix(0.35, 1.12, t) * (1 + 0.14 * np.sign(across)))[..., None]
		out, alpha = mix(out, leaf, mask[..., None]), np.maximum(alpha, mask)
	return out, alpha


def _flame(p, color, texture, style, noise, seed):
	"""下がふくらみ、先が揺れる炎。芯ほど明るい。"""
	(w, h), rng = texture["size"], stream(seed, "flame")
	x, y = _grid(texture["size"], noise.shape)
	t = np.clip(y / (h * p["height"]), 0, 1)
	phase, lean = rng.uniform(0, 2 * np.pi), rng.uniform(-0.6, 0.6)
	center = w / 2 + w * p["sway"] * (0.5 * np.sin(t * 6.5 + phase) + lean) * t ** 1.2
	half = w * 0.36 * np.sin(np.pi * np.clip(t, 0, 1) ** 0.55) ** 0.85 + 1e-6
	inner = 1 - np.abs(x - center) / half + 0.12 * noise("flame", 0.09, 0.05, np.pi / 2) * t
	inner = np.where(t >= 1, -1, inner)
	heat = np.clip(inner * 1.25 + (0.38 - t) * 0.75, 0, 1)
	core, edge = to_rgb(p["core"]), to_rgb(p["edge"])
	out = mix(edge, core, smoothstep(0.1, 0.85, heat)[..., None])
	# 絵の具の塗り重ねに見えるよう、明るさを段階にする
	steps = mix(heat, np.round(heat * 4) / 4, 0.6)
	return out * mix(0.72, 1.08, steps)[..., None], smoothstep(0.0, 0.5, inner)


def _puff(p, color, texture, style, noise, seed):
	"""煙や霧の、輪郭のはっきりしない塊。上側をわずかに明るくする。"""
	x, y = _grid(texture["size"], noise.shape)
	w, h = texture["size"]
	far = np.hypot(x / w * 2 - 1, y / h * 2 - 1)
	clump = p["clump"]
	grow = 0.6 * noise("puff", clump) + 0.3 * noise("puff-middle", clump / 2.5) + 0.15 * noise("puff-fine", clump / 7)
	value = 0.85 - far + grow * p["ragged"] * 0.6
	alpha = smoothstep(0, p["softness"], value) * smoothstep(0.98, 0.6, far)
	shade = mix(0.72, 1.1, np.clip(y / h + grow * 0.35, 0, 1))
	return color * mix(shade, np.round(shade * 8) / 8, 0.5)[..., None], alpha


def _spark(p, color, texture, style, noise, seed):
	"""中心の明るい点と、周りににじむ光。"""
	x, y = _grid(texture["size"], noise.shape)
	w, h = texture["size"]
	far = np.hypot(x / w * 2 - 1, y / h * 2 - 1)
	core = smoothstep(p["size"], p["size"] * 0.4, far)
	halo = np.clip(1 - far, 0, 1) ** 2.5 * 0.55
	return mix(to_rgb(p["edge"]), to_rgb(p["core"]), core[..., None]) * np.ones_like(color), np.maximum(core, halo)


def _stream(p, color, texture, style, noise, seed):
	"""縦に走る光の筋。先が明るく、下へ尾を引く光が並ぶ。上下と左右の端はつながる。"""
	(w, h), rng = texture["size"], stream(seed, "stream")
	x, y = _grid(texture["size"], noise.shape)
	line = np.minimum((x / w * p["lines"]).astype(int), p["lines"] - 1)
	across = np.abs(x / w * p["lines"] - line - 0.5) * 2
	power = np.zeros(noise.shape)
	for i in range(p["lines"]):
		start = rng.uniform(0, 1)
		for k in range(p["pulses"]):
			at, tail = start + (k + rng.uniform(-0.28, 0.28)) / p["pulses"], p["length"] * rng.uniform(0.7, 1.2)
			behind = (at - (y + across ** 2 * w / p["lines"] * 0.45) / h) % 1.0
			# 先端は丸く立ち上げ、後ろはなだらかに消す
			glow = np.exp(-np.maximum(behind / tail - 0.12, 0) * 3.0) * smoothstep(0.0, 0.2 * tail, behind) * smoothstep(1.0, 0.8, behind)
			power = np.maximum(power, np.where(line == i, glow * rng.uniform(0.8, 1.0), 0))
	power = np.clip(mix(p["base"], 1.0, power) + 0.05 * noise("stream", 0.4, 0.03, np.pi / 2), 0, 1)
	# 明るい所ほど太い
	inner = 1 - across / (p["width"] * mix(0.55, 1.0, power))
	halo = np.clip(1 - across, 0, 1) ** 2.2 * 0.5 * power
	body = smoothstep(0.0, 0.45, inner)
	heat = np.clip(smoothstep(0.1, 0.9, inner) * mix(0.0, 1.2, power), 0, 1)
	return mix(to_rgb(p["edge"]), to_rgb(p["core"]), heat[..., None]), np.maximum(body * mix(0.35, 1.0, power), halo)


def _treeline(p, color, texture, style, noise, seed):
	"""木を横に並べた、遠くの森。奥の列ほど霞の色に寄せ、足元は茂みでふさぐ。"""
	(w, h), rng = texture["size"], stream(seed, "treeline")
	palette = np.array([to_rgb(c["color"]) for c in style["palette"]])
	weight = np.array([c["weight"] for c in style["palette"]], float)
	weight /= weight.sum()
	trunk, haze = to_rgb(p["trunk"]), to_rgb(p["haze"])
	leaf = 0.6 * noise("leaf", 0.34) + 0.6 * noise("leaf-fine", 0.13)
	daub = noise("daub", 0.22, 0.1, 0.6)
	bark = noise("bark", 0.7, 0.07, np.pi / 2)
	canvas = Canvas(np.broadcast_to(mix(palette[0] * 0.5, haze, 0.7), color.shape).copy(), (w, h))
	# 幹の間から空や地面の色が覗かないよう、葉の下の端の高さまでを、霞んだ暗がりでふさぐ
	_, y = _grid(texture["size"], noise.shape)
	canvas.alpha[:] = smoothstep(0.08, 0.0, y / h - p["height"] * max(p["bare"], 0.3) - 0.03 * leaf)

	def clump(x, y, r, tone, far, squash=0.8):
		"""葉のかたまり。縁を葉の形に乱し、上を明るくする。"""
		found = canvas.window(x - r * 1.5, x + r * 1.5, y - r * 1.4, y + r * 1.4)
		if not found:
			return
		at, px, py = found
		u, v = (px - x) / r, (py - y) / (r * squash)
		edge = 1 - np.hypot(u, v) + 0.24 * leaf[at]
		light = np.clip(0.5 + 0.42 * v - 0.12 * u + 0.17 * leaf[at] + 0.1 * daub[at], 0, 1.1)
		# 絵の具の塗り重ねに見えるよう、明るさを段階にする
		light = mix(light, np.round(light * 5) / 5, 0.65)
		canvas.lay(at, mix(tone * mix(0.36, 1.25, light)[..., None], haze, far), smoothstep(0.0, 0.1, edge))

	for row in range(p["rows"]):
		near = (row + 1) / p["rows"]
		far = (1 - near) * 0.75
		step = w / p["count"]
		for i in range(p["count"]):
			x = (i + 0.5 * (row % 2) + rng.uniform(-0.32, 0.32)) * step
			tall = h * p["height"] * rng.uniform(0.78, 1.0) * mix(1.0, 0.92, near)
			girth, lean = p["trunkWidth"] * rng.uniform(0.7, 1.3), rng.normal(0, 0.05) * tall
			tone = palette[rng.choice(len(palette), p=weight)] * rng.uniform(0.88, 1.12)
			found = canvas.window(x - girth - abs(lean) - 0.3, x + girth + abs(lean) + 0.3, 0, tall * 0.66)
			if found:
				at, px, py = found
				t = np.clip(py / (tall * 0.66), 0, 1)
				across = (px - x - lean * t) / (girth / 2 * (mix(1.0, 0.55, t) + 0.9 * np.exp(-t * 14)))
				shade = np.clip(0.75 - 0.3 * across + 0.16 * bark[at], 0.25, 1.3) * mix(1.0, 0.6, t)
				canvas.lay(at, mix(trunk * shade[..., None], haze, far), smoothstep(1.06, 0.94, np.abs(across)))
			# 葉は、奥の暗いかたまりから、手前の明るいかたまりへ重ねる
			crown, low = p["crown"] * rng.uniform(0.85, 1.15), tall * p["bare"]
			spots = []
			for _ in range(24):
				a = rng.uniform(0, 1)
				reach = crown * np.sin(np.pi * np.clip(a * 0.86 + 0.1, 0, 1)) ** 0.7
				spots.append((a, x + lean + rng.uniform(-1, 1) * reach * 0.8, low + (tall - low) * (a * 0.9 + 0.03), crown * rng.uniform(0.36, 0.52) * (1.1 - 0.35 * a)))
			for a, cx, cy, r in spots:
				clump(cx, min(cy, h * 0.97 - r), r, tone * mix(0.72, 1.06, a), far)
		if p["bush"] > 0:
			for i in range(int(np.ceil(w / (p["bush"] * 0.55)))):
				r = p["bush"] * rng.uniform(0.6, 1.05)
				clump((i + rng.uniform(-0.4, 0.4)) * p["bush"] * 0.55, r * 0.25 + (1 - near) * p["bush"] * 0.9, r, palette[rng.choice(len(palette), p=weight)] * rng.uniform(0.6, 0.85), far, 0.75)
	return canvas.out, canvas.alpha


def _ridge(p, color, texture, style, noise, seed):
	"""重なる山並み。奥の列ほど高く、霞の色に寄せる。"""
	(w, h) = texture["size"]
	x, y = _grid(texture["size"], noise.shape)
	palette, haze = np.array([to_rgb(c["color"]) for c in style["palette"]]), to_rgb(p["haze"])
	out, alpha = np.broadcast_to(haze, color.shape).copy(), np.zeros(noise.shape)
	slope = noise("slope", w / 26, w / 90, 0.9)
	wave = np.arange(noise.shape[1]) / noise.shape[1] * 2 * np.pi
	for row in range(p["rows"]):
		near, rng = (row + 1) / p["rows"], stream(seed, f"ridge-{row}")
		# 1 周で元に戻る波を重ねる。尾根がとがるよう、折り返した波を使う
		line, scale = np.zeros(noise.shape[1]), 1.0
		for n in (3, 4, 7, 13, 25, 49, 97, 193):
			line += scale * (1 - 2 * np.abs(np.sin(wave * n / 2 + rng.uniform(0, 2 * np.pi))) * (0.5 + 0.5 * p["rugged"]))
			scale *= 0.56
		line = (line - line.min()) / np.ptp(line)
		top = h * p["height"] * mix(1.0, 0.42, near if p["rows"] > 1 else 0) * mix(0.45, 1.0, line)
		depth = top[None, :] - y
		tone = palette[row % len(palette)] * np.clip(0.86 + 0.16 * slope, 0.5, 1.3)[..., None]
		fade = np.clip((1 - near) * 0.62 + 0.35 * smoothstep(0, h * 0.5, depth), 0, 0.95)
		mask = smoothstep(-noise.px, noise.px, depth)
		out, alpha = mix(out, mix(tone, haze, fade[..., None]), mask[..., None]), np.maximum(alpha, mask)
	return out, alpha


MAKE = {"stream": _stream, "treeline": _treeline, "ridge": _ridge, "patch": _patch, "ornament": _ornament, "blades": _blades, "flame": _flame, "puff": _puff, "spark": _spark, **plants.MAKE}


def apply(color, texture, style, noise, seed):
	"""(色, 不透明度) を返す。"""
	p = texture["alpha"]
	color, alpha = MAKE[p["shape"]](p, color, texture, style, noise, seed)
	return np.clip(color, 0, 1), np.clip(alpha, 0, 1)
