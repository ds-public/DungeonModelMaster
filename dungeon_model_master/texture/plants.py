"""草地の絵と、カメラを向く板に貼る木、低木、枝葉、キノコの切り抜き。"""

import numpy as np

from .canvas import Canvas
from .noise import mix, smoothstep, stream, to_rgb


def _palette(style):
	colors = np.array([to_rgb(c["color"]) for c in style["palette"]])
	weight = np.array([c["weight"] for c in style["palette"]], float)
	return colors, weight / weight.sum()


def turf(p, style, size, noise, seed):
	"""草と土の地面。(色, 高さ) を返す。奥から手前へ、短い葉を重ねる。"""
	(w, h), rng = size, stream(seed, "turf")
	palette, weight = _palette(style)
	shape = noise.shape
	soil = to_rgb(p["soil"])
	patch = 0.8 * noise("bare", p["clump"]) + 0.45 * noise("bare-middle", p["clump"] / 3) + 0.2 * noise("bare-fine", p["clump"] / 9)
	v = (np.arange(shape[0]) + 0.5) / shape[0]
	patch = patch + p["slope"] * 2.2 * (v[:, None] - 0.5)
	level = np.quantile(patch, 1 - p["bare"]) if 0 < p["bare"] < 1 else (np.inf if p["bare"] == 0 else -np.inf)
	green = smoothstep(level + 0.35, level - 0.35, patch) if np.isfinite(level) else np.full(shape, float(p["bare"] == 0))
	daub, tint = noise("daub", 0.3, 0.12, 0.7), noise("tint", 1.5)
	grain = noise("grain", 0.05) * 0.6 + noise("grain-large", 0.16) * 0.6
	ground = soil * np.clip(1 + 0.13 * daub + 0.12 * grain, 0.4, 1.6)[..., None]
	base = palette[0] * np.clip(0.55 + 0.08 * daub + 0.05 * grain, 0.2, 1.2)[..., None]
	color = mix(ground, base, green[..., None])
	height = 0.012 * grain * (1 - green) + 0.02 * green
	canvas = Canvas(color, size, p["slope"] == 0)
	for _ in range(p["stones"]):
		x, y, r = rng.uniform(0, w), rng.uniform(0, h), rng.uniform(0.03, 0.09)
		found = canvas.window(x - r * 1.5, x + r * 1.5, y - r * 1.5, y + r * 1.5)
		if not found:
			continue
		at, px, py = found
		a = rng.uniform(0, np.pi)
		q, s = (px - x) * np.cos(a) + (py - y) * np.sin(a), (py - y) * np.cos(a) - (px - x) * np.sin(a)
		far = np.hypot(q / r, s / (r * rng.uniform(0.55, 0.9))) + 0.12 * grain[at]
		light = np.clip(0.85 + 0.35 * (py - y) / r - 0.2 * (px - x) / r, 0.4, 1.3)
		canvas.lay(at, to_rgb(p["stone"]) * rng.uniform(0.8, 1.15) * np.round(light * 5)[..., None] / 5, smoothstep(1.05, 0.88, far))
		height[at] = np.maximum(height[at], 0.03 * np.clip(1 - far, 0, 1) ** 0.5)
	# 奥（絵の上）の葉から描き、手前の葉を重ねる
	spots = np.stack([rng.uniform(0, w, p["count"]), np.sort(rng.uniform(0, h, p["count"]))[::-1]], -1)
	for x, y in spots:
		row, col = int((h - y) / h * shape[0]) % shape[0], int(x / w * shape[1]) % shape[1]
		pick, long = rng.random(), rng.uniform(0.55, 1.15)
		angle, curve, value, tone = rng.normal(0, 0.35) + p["lean"] * rng.uniform(-np.pi, np.pi) * 0.5, rng.normal(0, 0.2), rng.uniform(0.78, 1.18), rng.choice(len(palette), p=weight)
		if pick > green[row, col] ** 1.5 + 0.015:
			continue
		laid = canvas.leaf(x, y, p["blade"] * long, p["width"] * rng.uniform(0.7, 1.3), angle, palette[tone] * value * (1 + 0.1 * tint[row, col]), curve)
		if laid:
			at, mask = laid
			height[at] = np.maximum(height[at], mask * (0.03 + 0.02 * pick))
	return np.clip(color, 0, 1), height


def _clumps(canvas, spots, leaf, palette, weight, noise, rng):
	"""葉のかたまりを重ねる。spots は (x, y, 半径, 明るさ) の一覧で、奥から順に並べる。"""
	ragged, daub = 0.7 * noise("leaf", leaf * 2.2) + 0.4 * noise("leaf-fine", leaf), noise("daub", leaf * 3, leaf, 0.6)
	for x, y, r, light in spots:
		found = canvas.window(x - r * 1.5, x + r * 1.5, y - r * 1.4, y + r * 1.4)
		if not found:
			continue
		at, px, py = found
		tone = palette[rng.choice(len(palette), p=weight)] * rng.uniform(0.9, 1.1) * light
		u, v = (px - x) / r, (py - y) / (r * 0.85)
		shade = np.clip(0.44 + 0.34 * v - 0.1 * u + 0.12 * daub[at], 0.1, 1.1)
		canvas.lay(at, tone * mix(shade, np.round(shade * 5) / 5, 0.6)[..., None], smoothstep(0.0, 0.12, 0.92 - np.hypot(u, v) + 0.2 * ragged[at]))
		# 縁と表面に、葉を 1 枚ずつ重ねる
		for _ in range(int(np.clip(3.2 * (r / leaf) ** 2, 6, 160))):
			a, far = rng.uniform(0, 2 * np.pi), np.sqrt(rng.uniform(0, 1.12))
			lx, ly = x + r * far * np.cos(a), y + r * 0.85 * far * np.sin(a)
			up = np.clip(0.62 + 0.42 * far * np.sin(a) - 0.12 * far * np.cos(a) + rng.normal(0, 0.11), 0.22, 1.35)
			long = leaf * rng.uniform(0.7, 1.25)
			# 絵の端で葉を切らない
			lx, ly = np.clip(lx, long, canvas.size[0] - long), np.clip(ly, long * 0.5, canvas.size[1] - long * 1.1)
			canvas.leaf(lx, ly, long, long * 0.55, np.pi / 2 - a + rng.normal(0, 0.6), tone * up, rng.normal(0, 0.12))


def _limb(canvas, a, b, wide, narrow, tone, bark):
	"""先へ向かって細くなる枝や幹。"""
	(x0, y0), (x1, y1) = a, b
	pad = max(wide, narrow)
	found = canvas.window(min(x0, x1) - pad, max(x0, x1) + pad, min(y0, y1) - pad * 0.5, max(y0, y1) + pad * 0.5)
	if not found:
		return
	at, px, py = found
	d = np.array([x1 - x0, y1 - y0])
	length = np.linalg.norm(d)
	d /= length
	t = np.clip(((px - x0) * d[0] + (py - y0) * d[1]) / length, 0, 1)
	across = ((px - x0 - d[0] * t * length) * d[1] - (py - y0 - d[1] * t * length) * d[0]) / (mix(wide, narrow, t) / 2)
	far = np.hypot(px - x0 - d[0] * t * length, py - y0 - d[1] * t * length) / (mix(wide, narrow, t) / 2)
	shade = np.clip(0.82 - 0.32 * across + 0.2 * bark[at], 0.25, 1.35)
	canvas.lay(at, tone * mix(shade, np.round(shade * 5) / 5, 0.5)[..., None], smoothstep(1.08, 0.92, far))


def _start(color, texture, style):
	palette, weight = _palette(style)
	# 縁の画素に背景の色がにじまないよう、下地を葉の色にする
	return Canvas(np.broadcast_to(palette[0] * 0.55, color.shape).copy(), texture["size"]), palette, weight


def tree(p, color, texture, style, noise, seed):
	"""1 本の木。"""
	(w, h), rng = texture["size"], stream(seed, "tree")
	canvas, palette, weight = _start(color, texture, style)
	bark, trunk, x = noise("bark", 0.5, 0.05, np.pi / 2), to_rgb(p["trunk"]), w / 2
	tall, wide = h * p["height"], p["trunkWidth"]
	low, crown, r = tall * p["bare"], min(p["crown"], w / 2 - p["clump"] * 0.6), p["clump"]
	lean = rng.normal(0, 0.02) * tall
	_limb(canvas, (x, 0.0), (x + lean, tall * 0.8), wide, wide * 0.35, trunk, bark)
	for side in (-1, 1):
		# 根元の広がり
		_limb(canvas, (x + side * wide * 0.75, 0.0), (x + side * wide * 0.1, wide * 1.6), wide * 0.55, wide * 0.4, trunk * (0.82 if side > 0 else 1.0), bark)
	spots = []
	if p["form"] == "cone":
		for i in range(p["clumps"]):
			a = i / max(p["clumps"] - 1, 1)
			reach = crown * (1 - a) ** 0.9
			spots.append((x + lean * a + rng.uniform(-1, 1) * reach, low + (tall - low) * a, r * (1.1 - 0.55 * a), 0.72 + 0.4 * a))
	else:
		for i in range(p["clumps"]):
			angle, far = rng.uniform(0, 2 * np.pi), np.sqrt(rng.uniform(0, 1))
			cy, half = (low + tall) / 2, (tall - low) / 2
			y = cy + half * far * np.sin(angle) * 0.88
			spots.append((x + lean + crown * far * np.cos(angle) * 0.86, y, r * rng.uniform(0.8, 1.15), mix(0.66, 1.12, (y - low) / (tall - low))))
		for _ in range(5):
			s = spots[rng.integers(len(spots))]
			_limb(canvas, (x + lean * 0.5, low * rng.uniform(0.75, 1.0)), (s[0], s[1]), wide * 0.35, wide * 0.12, trunk * 0.85, bark)
	# 暗い奥のかたまりから、明るい手前のかたまりへ
	spots = [(sx, np.clip(sy, sr * 0.9, h - sr * 1.15), sr, light * rng.uniform(0.9, 1.08)) for sx, sy, sr, light in sorted(spots, key=lambda s: s[3] + rng.normal(0, 0.09))]
	_clumps(canvas, spots, p["leaf"], palette, weight, noise, rng)
	return canvas.out, canvas.alpha


def bush(p, color, texture, style, noise, seed):
	"""地面から茂る低木。"""
	(w, h), rng = texture["size"], stream(seed, "bush")
	canvas, palette, weight = _start(color, texture, style)
	spots = []
	for _ in range(p["clumps"]):
		a, far = rng.uniform(0, np.pi), np.sqrt(rng.uniform(0, 1))
		r = p["clump"] * rng.uniform(0.75, 1.15)
		x, y = w / 2 + (w / 2 - r * 1.25) * far * np.cos(a), r * 0.45 + (h - r * 1.75) * far * np.sin(a)
		spots.append((x, max(y, r * 0.3), r, mix(0.62, 1.12, y / h)))
	spots.sort(key=lambda s: s[3] + rng.normal(0, 0.08))
	_clumps(canvas, spots, p["leaf"], palette, weight, noise, rng)
	for _ in range(p["berries"] if "berry" in p else 0):
		x, y, r, _ = spots[rng.integers(len(spots) // 3, len(spots))]
		size, tone = p["leaf"] * rng.uniform(0.35, 0.6), to_rgb(p["berry"])
		for k in range(5):
			a = k * 2 * np.pi / 5 + rng.uniform(0, 1)
			canvas.leaf(x + rng.uniform(-0.6, 0.6) * r if k == 0 else x, y if k else y, size, size * 0.8, a, tone * rng.uniform(0.85, 1.1))
	return canvas.out, canvas.alpha


def leaves(p, color, texture, style, noise, seed):
	"""上から張り出し、垂れ下がる枝葉。"""
	(w, h), rng = texture["size"], stream(seed, "leaves")
	canvas, palette, weight = _start(color, texture, style)
	bark, branch = noise("bark", 0.4, 0.04), to_rgb(p["branch"])
	spots = []
	for _ in range(p["clumps"]):
		r = p["clump"] * rng.uniform(0.7, 1.15)
		u = rng.uniform(-1, 1)
		# 中ほどほど長く垂れる
		down = (h - 2.3 * r) * p["drop"] * (1 - 0.75 * abs(u) ** 1.6) * rng.uniform(0, 1) ** 1.3
		spots.append((w / 2 + u * (w / 2 - 1.3 * r), h - 1.2 * r - down, r, 0.6 + 0.45 * (1 - down / h) + rng.uniform(-0.08, 0.08)))
	for x, y, r, _ in spots[::4]:
		_limb(canvas, (w / 2 + (x - w / 2) * 0.35, h - p["clump"] * 0.8), (x, y), 0.1, 0.03, branch, bark)
	_clumps(canvas, sorted(spots, key=lambda s: s[3]), p["leaf"], palette, weight, noise, rng)
	return canvas.out, canvas.alpha


def mushroom(p, color, texture, style, noise, seed):
	"""根元の揃ったキノコ。"""
	(w, h), rng = texture["size"], stream(seed, "mushroom")
	stem, cap = to_rgb(p["stem"]), to_rgb(p["cap"])
	canvas = Canvas(np.broadcast_to(stem * 0.7, color.shape).copy(), (w, h))
	line, daub = noise("line", 0.3 * h, 0.03 * h, np.pi / 2), noise("daub", 0.2 * w, 0.08 * w, 0.4)
	scales = sorted(rng.uniform(0.45, 0.8, p["count"] - 1).tolist()) + [1.0]
	# 小さいものを奥の左右に、大きいものを手前の中央に置く
	for i, scale in enumerate(scales):
		wide = w * p["size"] * scale
		x = w / 2 + (0 if scale == 1.0 else (1 if i % 2 else -1) * rng.uniform(0.18, 0.3) * w)
		x = float(np.clip(x, wide * 0.56, w - wide * 0.56))
		tall = min(h * 0.93, h * mix(0.5, 0.95, scale))
		dome = min(wide * 0.55, tall * 0.55)
		_limb(canvas, (x + rng.normal(0, 0.03) * w, 0.0), (x, tall - dome * 0.7), wide * 0.3, wide * 0.2, stem, line)
		found = canvas.window(x - wide * 0.6, x + wide * 0.6, tall - dome * 1.35, tall * 1.02)
		if not found:
			continue
		at, px, py = found
		u, v = (px - x) / (wide / 2), (py - (tall - dome)) / dome
		rim = -0.14 * np.sqrt(np.clip(1 - u * u, 0, 1))
		# かさの裏のひだ
		canvas.lay(at, stem * np.clip(0.5 + 0.12 * np.cos(u * 40), 0.3, 1)[..., None], smoothstep(1.03, 0.97, np.hypot(u, (v - 0.02) / 0.2)) * (v < 0.05))
		mask = smoothstep(1.03, 0.97, np.hypot(u, np.maximum(v, 0))) * smoothstep(rim - 0.03, rim + 0.02, v)
		light = np.clip(0.66 + 0.42 * v - 0.22 * u + 0.07 * daub[at], 0.3, 1.25)
		tone = cap * mix(light, np.round(light * 5) / 5, 0.6)[..., None]
		if "spots" in p:
			for _ in range(9):
				a, far = rng.uniform(0.1, np.pi - 0.1), rng.uniform(0.2, 0.85)
				r = rng.uniform(0.07, 0.15)
				tone = mix(tone, to_rgb(p["spots"]) * light[..., None], smoothstep(1.1, 0.85, np.hypot((u - far * np.cos(a)) / r, (v - far * np.sin(a)) / (r * 0.8)))[..., None])
		canvas.lay(at, tone, mask)
	return canvas.out, canvas.alpha


def leaf(p, color, texture, style, noise, seed):
	"""1 枚の葉か花びら。根元を下、先を上にする。"""
	rows, cols = noise.shape
	u, v = np.meshgrid((np.arange(cols) + 0.5) / cols * 2 - 1, 1 - (np.arange(rows) + 0.5) / rows)
	daub, tone, tip = noise("daub", texture["size"][0] * 0.3), to_rgb(p["tone"]), to_rgb(p["tip"])
	pixel = 2 / cols
	if p["form"] == "petal":
		t = np.clip((v - 0.06) / 0.88, 0, 1)
		half = p["width"] * np.sin(np.pi * t ** 1.5) ** 0.75
		# 先の切れ込み
		inside = np.minimum(half - np.abs(u), (0.94 - 0.16 * np.exp(-(u / 0.13) ** 2) - v) * 1.5)
		shade = 0.96 + 0.07 * daub - 0.12 * np.exp(-(u / 0.05) ** 2) * (1 - t)
		alpha = smoothstep(-pixel, pixel, inside) * (v > 0.05)
	else:
		t = np.clip((v - 0.17) / 0.8, 0, 1)
		bend = 0.1 * (t - 0.4) ** 2
		side = np.abs(u - bend)
		half = p["width"] * np.sin(np.pi * t ** 0.8) ** 0.85 * (1 + 0.05 * np.abs((t * 9) % 1 - 0.5))
		rib = np.exp(-(side / 0.035) ** 2)
		vein = np.exp(-(((t * 7 - side * 3.2) % 1 - 0.5) / 0.09) ** 2) * 0.6
		shade = (0.9 + 0.08 * daub + 0.12 * np.sign(u - bend)) * (1 + 0.28 * np.maximum(rib, vein))
		stem = (side < 0.035) & (v > 0.03) & (v < 0.25)
		alpha = np.maximum(smoothstep(-pixel, pixel, half - side) * (v > 0.17) * (t < 0.99), stem)
	return mix(tone, tip, smoothstep(0.3, 1.0, t)[..., None]) * np.clip(shade, 0.4, 1.5)[..., None], alpha


MAKE = {"leaf": leaf, "tree": tree, "bush": bush, "leaves": leaves, "mushroom": mushroom}
