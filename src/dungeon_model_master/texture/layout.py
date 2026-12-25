"""石や板の並びと、その形。座標は画像と同じく左上を原点とし、y は下向き。"""

from dataclasses import dataclass

import numpy as np

from .noise import smoothstep, stream

CANDIDATES = 12


@dataclass(frozen=True)
class Block:
	x0: float
	x1: float
	y0: float
	y1: float


def split(rng, total, mean, jitter):
	count = max(1, round(total / mean))
	parts = 1.0 + rng.uniform(-jitter, jitter, count)
	return np.concatenate([[0.0], np.cumsum(parts / parts.sum() * total)])


def settings(pattern, size):
	"""板と一様な面も、段積みの特別な場合として扱う。"""
	kind = pattern["kind"]
	if kind == "courses":
		return pattern
	if kind == "planks":
		return {**pattern, "rowHeight": size[1], "rowJitter": 0, "blockWidth": pattern["plankWidth"], "splitChance": 0, "tilt": 0}
	return {"rowHeight": size[1], "rowJitter": 0, "blockWidth": size[0], "widthJitter": 0, "splitChance": 0, "tilt": 0, "warp": 0, "gap": 0, "corner": [0, 0]}


def _pick(candidates, others, width):
	"""上下の段と縦の目地が揃いにくい候補を選ぶ。"""
	if not len(others):
		return candidates[0]
	def clearance(xs):
		d = np.abs(np.asarray(xs)[:, None] - others[None, :]) % width
		return np.minimum(d, width - d).min()
	return max(candidates, key=clearance)


def near_edge(x0, x1, width, margin):
	"""左右の端（width の倍数）から margin 以内に掛かるか。"""
	return np.floor((x1 + margin) / width) > np.floor((x0 - margin) / width) or (x0 - margin) % width == 0


def build(p, size, seed, variant_seed=None, margin=0.0):
	"""石の一覧と、元の並びでの番号（端に掛からず新しく作った石は -1）を返す。

	variant_seed を渡すと、左右の端に掛かる石だけを残して、残りを並べ直す。
	"""
	width, height = size
	rng = stream(seed, "layout")
	other = None if variant_seed is None else stream(variant_seed, "layout")
	ys = split(rng, height, p["rowHeight"], p["rowJitter"])
	blocks, origin, count = [], [], 0
	first = previous = previous_new = first_new = np.zeros(0)
	for row, (y0, y1) in enumerate(zip(ys[:-1], ys[1:])):
		last = row == len(ys) - 2 and row > 0
		options = []
		for _ in range(CANDIDATES):
			xs = split(rng, width, p["blockWidth"], p["widthJitter"])
			options.append(xs if len(xs) == 2 else xs + rng.uniform(0, p["blockWidth"]))
		xs = _pick(options, np.concatenate([previous, first]) if last else previous, width)
		previous = xs[:-1]
		first = xs[:-1] if row == 0 else first
		# 低い段をさらに分けると薄い板ばかりになるため、高さのある段だけを分ける
		chance = p["splitChance"] if y1 - y0 >= p["rowHeight"] * 0.9 else 0
		halves = [rng.uniform(0.4, 0.6) if rng.random() < chance else None for _ in xs[:-1]]
		items = []
		for x0, x1, half in zip(xs[:-1], xs[1:], halves):
			items.append((x0, x1, half, count))
			count += 1 if half is None else 2
		if other is not None:
			keep = [near_edge(x0, x1, width, margin) for x0, x1, _, _ in items]
			if not all(keep):
				# 残す石は並びの両端に集まるため、その間は 1 つながりになる
				inner = [i for i, k in enumerate(keep) if not k]
				start, end = items[inner[0]][0], items[inner[-1]][1]
				kept = [it for it, k in zip(items, keep) if k]
				fixed = np.array([it[0] for it in kept])
				options = [start + split(other, end - start, p["blockWidth"], p["widthJitter"]) for _ in range(CANDIDATES)]
				target = np.concatenate([previous_new, first_new]) if last else previous_new
				inside = [o[1:-1] if len(o) > 2 else o[:1] for o in options]
				best = _pick(inside, target, width)
				new = options[next(i for i, v in enumerate(inside) if v is best)]
				items = kept + [(a, b, other.uniform(0.4, 0.6) if other.random() < chance else None, None) for a, b in zip(new[:-1], new[1:])]
				previous_new = np.concatenate([fixed, new])
			else:
				previous_new = previous
			first_new = previous_new if row == 0 else first_new
		for x0, x1, half, number in items:
			cuts = [y0, y1] if half is None else [y0, y0 + (y1 - y0) * half, y1]
			for i, (a, b) in enumerate(zip(cuts[:-1], cuts[1:])):
				blocks.append(Block(float(x0), float(x1), float(a), float(b)))
				origin.append(-1 if number is None else number + i)
	return blocks, np.array(origin)


def shape(blocks, p, size, noise, rough, tilt, corner):
	"""各画素の石番号と、石の輪郭からの深さ（m）を求める。目地では負になる。"""
	(rows, cols), px = noise.shape, noise.px
	width, height = size
	bend = 1.0 * noise("warp-x", 0.5) + 0.35 * noise("warp-x-fine", 0.14)
	bend_y = 1.0 * noise("warp-y", 0.5) + 0.35 * noise("warp-y-fine", 0.14)
	wx, wy = bend * p["warp"], bend_y * p["warp"]
	edge = noise("edge", 0.07) * rough
	depth = np.full(noise.shape, -1.0)
	index = np.zeros(noise.shape, int)
	margin = 0.1 + p["gap"] + p["warp"] * 4

	def window(a, b, count, total):
		"""範囲に掛かる画素番号と、中心からの距離。反対側へ回り込む分も含む。"""
		lo, hi = int(np.floor((a - margin) / px)), int(np.ceil((b + margin) / px))
		at = np.arange(count) if hi - lo + 1 >= count else np.arange(lo, hi + 1) % count
		d = (at + 0.5) * px - (a + b) / 2
		return at, (d + total / 2) % total - total / 2

	for i, b in enumerate(blocks):
		ix, dx = window(b.x0, b.x1, cols, width)
		iy, dy = window(b.y0, b.y1, rows, height)
		at = np.ix_(iy, ix)
		dx, dy = dx[None, :] + wx[at], dy[:, None] + wy[at]
		# 端から端まで続く石は、その向きの輪郭も傾きも持たせない
		long_x, long_y = b.x1 - b.x0 > width - 1e-6, b.y1 - b.y0 > height - 1e-6
		a = 0.0 if long_x or long_y else tilt[i]
		dx, dy = dx + dy * a, dy - dx * a
		hx = 1e3 if long_x else (b.x1 - b.x0 - p["gap"]) / 2
		hy = 1e3 if long_y else (b.y1 - b.y0 - p["gap"]) / 2
		radius = max(min(hx, hy, 1.0), 0.0) * corner[i]
		qx, qy = np.abs(dx) - hx + radius, np.abs(dy) - hy + radius
		d = radius - np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) - np.minimum(np.maximum(qx, qy), 0) + edge[at]
		hit = d > depth[at]
		depth[at] = np.where(hit, d, depth[at])
		index[at] = np.where(hit, i, index[at])
	return depth, index


def segment_distance(x, y, a, b):
	"""点と線分の距離と、線分の上での位置（0～1）。"""
	ab = b - a
	t = np.clip(((x - a[0]) * ab[0] + (y - a[1]) * ab[1]) / max(ab @ ab, 1e-12), 0, 1)
	return np.hypot(x - a[0] - ab[0] * t, y - a[1] - ab[1] * t), t


def crack_lines(block, seed):
	"""石の縁から中へ向かう折れ線。枝分かれすることもある。"""
	rng = stream(seed, "crack")
	w, h = block.x1 - block.x0, block.y1 - block.y0
	center = np.array([(block.x0 + block.x1) / 2, (block.y0 + block.y1) / 2])
	side = rng.uniform(-0.35, 0.35)
	start = center + np.array([[side * w, h / 2], [side * w, -h / 2], [w / 2, side * h], [-w / 2, side * h]][rng.integers(4)])
	toward = center + rng.uniform(-0.2, 0.2, 2) * [w, h] - start
	heading = np.arctan2(toward[1], toward[0])

	def walk(at, base, length):
		step, points = 0.03, [at]
		turn = 0.0
		for _ in range(max(2, int(length / step))):
			# 元の向きへ引き戻し、渦を巻いたり輪になったりするのを防ぐ
			turn = turn * 0.6 + rng.normal(0, 0.45)
			points.append(points[-1] + step * rng.uniform(0.6, 1.4) * np.array([np.cos(base + turn), np.sin(base + turn)]))
		return np.array(points)

	main = walk(start, heading, min(w, h) * rng.uniform(0.6, 1.3))
	lines = [main]
	if rng.random() < 0.5:
		at = len(main) // 2
		lines.append(walk(main[at], heading + rng.choice([-1, 1]) * rng.uniform(0.5, 0.9), min(w, h) * rng.uniform(0.25, 0.5)))
	return lines


def cracks(blocks, seeds, active, size, shape_, px, index):
	"""ひびの濃さ（0～1）。先へ行くほど細く薄くする。"""
	out = np.zeros(shape_)
	rows, cols = shape_
	for i in np.flatnonzero(active):
		b = blocks[i]
		for line in crack_lines(b, int(seeds[i])):
			(x0, y0), (x1, y1) = line.min(0) - 0.03, line.max(0) + 0.03
			ix, iy = np.arange(int(x0 / px) - 1, int(x1 / px) + 2), np.arange(int(y0 / px) - 1, int(y1 / px) + 2)
			ix, iy = ix[:cols], iy[:rows]
			gx, gy = np.meshgrid((ix + 0.5) * px, (iy + 0.5) * px)
			value = np.zeros(gx.shape)
			for k in range(len(line) - 1):
				d, t = segment_distance(gx, gy, line[k], line[k + 1])
				fade = 1 - (k + t) / (len(line) - 1)
				half = max(px, 0.003) * (0.35 + 0.65 * fade)
				value = np.maximum(value, (1 - smoothstep(half * 0.5, half * 1.6, d)) * (0.35 + 0.65 * fade))
			at = np.ix_(iy % rows, ix % cols)
			out[at] = np.maximum(out[at], np.where(index[at] == i, value, 0))
	return out
