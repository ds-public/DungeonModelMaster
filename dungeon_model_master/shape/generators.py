"""壁、扉、柱などの専用の形状。壁はマスの境界を z = 0、マスの内側を +Z とする。"""

import numpy as np
from dungeon_kit.mesh import placement

from .builder import Builder, smooth_normals
from .waves import Waves

# 縁石の絵で、石 1 段の高さ（m）。縁の幅に合わせて絵を当てる
ROW = 0.4


def edge_shade(height):
	"""床と天井の近くを暗くする。"""
	return lambda y: 0.5 + 0.5 * min(1.0, max(0.0, min(y, height - y)) / 1.1) ** 0.7


def face_rows(low, high, height):
	"""壁面を上下に分ける高さ。陰影が変わる床と天井の近くを細かくする。"""
	inner = [y for y in (0.45, 1.1, height - 1.1, height - 0.45) if low + 0.15 < y < high - 0.15]
	return sorted({low, high, *inner})


def panel(b, x0, x1, rows, z, width, shade):
	"""+Z を向く縦長の面。"""
	u0, u1 = x0 + width / 2, x1 + width / 2
	for a, c in zip(rows[:-1], rows[1:]):
		b.quad("wall", [(x0, a, z), (x1, a, z), (x1, c, z), (x0, c, z)], [(u0, a), (u1, a), (u1, c), (u0, c)], shade=(shade(a), shade(a), shade(c), shade(c)))


def base(b, p, x0, x1, caps=()):
	"""腰石。上端を斜めに落とす。caps は端をふさぐ位置と向き。"""
	h, o, z = p["base"]["height"], p["base"]["depth"], p["inset"]
	if h <= 0 or o <= 0 or x1 - x0 < 1e-6:
		return
	u0, u1 = x0 + p["width"] / 2, x1 + p["width"] / 2
	slope = o * np.sqrt(2)
	b.quad("trim", [(x0, 0, z + o), (x1, 0, z + o), (x1, h, z + o), (x0, h, z + o)], [(u0, 0), (u1, 0), (u1, h), (u0, h)], shade=(0.55, 0.55, 0.95, 0.95))
	b.quad("trim", [(x0, h, z + o), (x1, h, z + o), (x1, h + o, z), (x0, h + o, z)], [(u0, h), (u1, h), (u1, h + slope), (u0, h + slope)], shade=(1, 1, 0.7, 0.7))
	for x, sign in caps:
		q = [(x, 0, z), (x, 0, z + o), (x, h, z + o), (x, h + o, z)]
		q = q[::-1] if sign > 0 else q
		b.quad("trim", q, [(v[2], v[1]) for v in q], shade=[0.55 if v[1] == 0 else 0.9 for v in q])


def cornice(b, p):
	"""天井際の縁石。下側を斜めに落とす。"""
	h, o, z, top = p["cornice"]["height"], p["cornice"]["depth"], p["inset"], p["height"]
	if h <= 0 or o <= 0:
		return
	x0, x1 = -p["width"] / 2, p["width"] / 2
	u0, u1, slope, y = 0, p["width"], o * np.sqrt(2), top - h
	b.quad("trim", [(x0, y - o, z), (x1, y - o, z), (x1, y, z + o), (x0, y, z + o)], [(u0, ROW - slope), (u1, ROW - slope), (u1, ROW), (u0, ROW)], shade=(0.5, 0.5, 0.6, 0.6))
	b.quad("trim", [(x0, y, z + o), (x1, y, z + o), (x1, top, z + o), (x0, top, z + o)], [(u0, ROW), (u1, ROW), (u1, ROW + h), (u0, ROW + h)], shade=(0.85, 0.85, 0.5, 0.5))


def arch_path(half, spring, rise, bottom, segments):
	"""開口部の輪郭。点と外向きの方向を、左下から右下まで並べる。角では縁の幅が揃う長さにする。"""
	if rise <= 0:
		return [((-half, bottom), (-1.0, 0.0)), ((-half, spring), (-1.0, 1.0)), ((half, spring), (1.0, 1.0)), ((half, bottom), (1.0, 0.0))]
	points = [((-half, bottom), (-1.0, 0.0))] if bottom < spring - 1e-6 else []
	for a in np.linspace(np.pi, 0, segments + 1):
		o = np.array([np.cos(a) * rise, np.sin(a) * half])
		points.append(((half * np.cos(a), spring + rise * np.sin(a)), tuple(o / np.linalg.norm(o))))
	if bottom < spring - 1e-6:
		points.append(((half, bottom), (1.0, 0.0)))
	return points


def ring(b, path, width, back, front, top, jamb=0.6, start=0.0, curved=True):
	"""開口部の縁。正面、外側の段差、内側の面を作る。start は絵の開始位置。"""
	u1 = start
	for (p, o), (q, r) in zip(path[:-1], path[1:]):
		p, o, q, r = (np.array(v) for v in (p, o, q, r))
		po, qo = p + o * width, q + r * width
		u0, u1 = u1, u1 + np.linalg.norm((q + qo - p - po) / 2)
		if width > 0:
			b.quad("trim", [(*p, top), (*q, top), (*qo, top), (*po, top)], [(u0, 0), (u1, 0), (u1, ROW), (u0, ROW)])
			if top > front:
				b.quad("trim", [(*po, top), (*qo, top), (*qo, front), (*po, front)], [(u0, ROW), (u1, ROW), (u1, ROW + top - front), (u0, ROW + top - front)], shade=(0.9, 0.9, 0.5, 0.5))
		n = None
		if curved:
			n0, n1 = (-o[0], -o[1], 0), (-r[0], -r[1], 0)
			n = [n0, n1, n1, n0]
		depth = (top if width > 0 else front) - back
		b.quad("trim", [(*p, back), (*q, back), (*q, back + depth), (*p, back + depth)], [(u0, -depth), (u1, -depth), (u1, 0), (u0, 0)], normals=n, shade=(jamb, jamb, 1, 1))


def above(b, curve, rows, z, width, shade):
	"""アーチより上の壁面。rows は横の壁面と同じ高さで分け、隙間が見えるのを防ぐ。"""
	for (x0, y0), (x1, y1) in zip(curve[:-1], curve[1:]):
		if x1 - x0 < 1e-6:
			continue
		u0, u1, y = x0 + width / 2, x1 + width / 2, rows[0]
		b.quad("wall", [(x0, y0, z), (x1, y1, z), (x1, y, z), (x0, y, z)], [(u0, y0), (u1, y1), (u1, y), (u0, y)], shade=(shade(y0), shade(y1), shade(y), shade(y)))
		panel(b, x0, x1, rows, z, width, shade)


def wall(p):
	b = Builder()
	width, height, z, shade = p["width"], p["height"], p["inset"], edge_shade(p["height"])
	low = p["base"]["height"] if p["base"]["depth"] > 0 else 0
	high = height - (p["cornice"]["height"] if p["cornice"]["depth"] > 0 else 0)
	hole = p.get("niche") or p.get("opening")
	if not hole:
		panel(b, -width / 2, width / 2, face_rows(low, high, height), z, width, shade)
		base(b, p, -width / 2, width / 2)
		cornice(b, p)
		return b
	half, spring, rise = hole["halfWidth"], hole["spring"], hole["rise"]
	niche = "niche" in p
	bottom = low + (p["base"]["depth"] if low > 0 else 0) if niche else 0.0
	path = arch_path(half, spring, rise, bottom, hole["segments"])
	curve = [q for q, _ in path if q[1] >= spring - 1e-6]
	crown = spring + rise
	rows = [y for y in face_rows(low, high, height) if y > crown + 0.1] or [high]
	sides = [y for y in face_rows(low, high, height) if y < spring - 0.1] + [spring] + rows
	panel(b, -width / 2, -half, sides, z, width, shade)
	panel(b, half, width / 2, sides, z, width, shade)
	above(b, curve, rows, z, width, shade)
	back = z - hole["depth"] if niche else 0.0
	ring(b, path, hole["ringWidth"], back, z, z + hole["ringDepth"], curved=rise > 0)
	if niche:
		# 奥の面は、手前と同じ石が並んで見えないよう絵をずらす
		shift = width / 2 + 1.7
		for (x0, y0), (x1, y1) in zip(curve[:-1], curve[1:]):
			b.quad("wall", [(x0, bottom, back), (x1, bottom, back), (x1, y1, back), (x0, y0, back)], [(x0 + shift, bottom), (x1 + shift, bottom), (x1 + shift, y1), (x0 + shift, y0)], shade=(0.62, 0.62, 0.45, 0.45))
		if bottom > 0:
			d = hole["depth"]
			b.quad("trim", [(-half, bottom, z), (half, bottom, z), (half, bottom, back), (-half, bottom, back)], [(-half, 0), (half, 0), (half, d), (-half, d)], shade=(0.9, 0.9, 0.5, 0.5))
			panel(b, -half, half, [low, bottom], z, width, shade)
		base(b, p, -width / 2, width / 2)
	else:
		edge = half + hole["ringWidth"]
		base(b, p, -width / 2, -edge, [(-edge, 1)])
		base(b, p, edge, width / 2, [(edge, -1)])
	cornice(b, p)
	return b


def plate(b, slot, x0, x1, y0, y1, z0, z1):
	"""板の表面に付ける金具。背面は見えないため作らない。"""
	d = z1 - z0
	b.quad(slot, [(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)], [(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
	b.quad(slot, [(x0, y1, z1), (x1, y1, z1), (x1, y1, z0), (x0, y1, z0)], [(x0, 0), (x1, 0), (x1, d), (x0, d)])
	b.quad(slot, [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)], [(x0, 0), (x1, 0), (x1, d), (x0, d)], shade=(0.6,) * 4)
	b.quad(slot, [(x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0)], [(0, y0), (d, y0), (d, y1), (0, y1)], shade=(0.8,) * 4)
	b.quad(slot, [(x1, y0, z1), (x1, y0, z0), (x1, y1, z0), (x1, y1, z1)], [(0, y0), (d, y0), (d, y1), (0, y1)], shade=(0.8,) * 4)


def door_leaf(p):
	"""両開きの片側。原点は回転軸の床で、板は +X へ伸びる。"""
	b = Builder()
	width, half, spring, rise, low = p["width"], p["thickness"] / 2, p["spring"], p["rise"], 0.02

	def top(x):
		return spring + rise * np.sqrt(max(0.0, 1 - ((width - x) / width) ** 2))

	# 曲がりの強い軸側を細かく分ける
	xs = width * (1 - np.cos(np.linspace(0, np.pi / 2, 9))) if rise > 0 else np.array([0, width])
	for yaw in (0, 180):
		side, flip = Builder(), 1 if yaw == 0 else -1
		for x0, x1 in zip(xs[:-1], xs[1:]):
			i, j = (x0, x1) if yaw == 0 else (x1, x0)
			side.quad("wood", [(i * flip, low, half), (j * flip, low, half), (j * flip, top(j), half), (i * flip, top(i), half)], [(i, low), (j, low), (j, top(j)), (i, top(i))], shade=(0.6, 0.6, 0.9, 0.9))
		for y in p["bands"]:
			# アーチからはみ出さない位置から始める
			start = next((x for x in np.linspace(0, width, 60) if top(x) >= y + 0.15), None)
			if start is not None and width - start > 0.1:
				x0, x1 = sorted((start * flip, width * flip))
				plate(side, "iron", x0, x1, y, y + 0.14, half, half + 0.03)
		x0, x1 = sorted(((width - 0.2) * flip, (width - 0.12) * flip))
		plate(side, "iron", x0, x1, 1.0, 1.3, half, half + 0.09)
		b.add(side, placement(angles=(0, yaw, 0)))
	t = 2 * half
	b.quad("wood", [(width, low, half), (width, low, -half), (width, top(width), -half), (width, top(width), half)], [(0, low), (t, low), (t, top(width)), (0, top(width))], shade=(0.6,) * 4)
	b.quad("wood", [(0, low, -half), (0, low, half), (0, top(0), half), (0, top(0), -half)], [(0, low), (t, low), (t, top(0)), (0, top(0))], shade=(0.5,) * 4)
	u = 0.0
	for x0, x1 in zip(xs[:-1], xs[1:]):
		v = u + np.hypot(x1 - x0, top(x1) - top(x0))
		b.quad("wood", [(x0, top(x0), half), (x1, top(x1), half), (x1, top(x1), -half), (x0, top(x0), -half)], [(0, u), (0, v), (t, v), (t, u)], shade=(0.7,) * 4)
		u = v
	return b


def portcullis(p):
	"""格子戸。原点は開口部の中央の床。"""
	b = Builder()
	half, height, r = p["halfWidth"], p["height"], p["bar"] / 2
	count = max(1, round(2 * half / p["spacing"]))
	xs = (np.arange(count) + 0.5) / count * 2 * half - half
	tip = min(0.12, height / 4)

	def bar(length, depth, v0=0.0):
		"""軸が +Y の角棒。"""
		side = Builder()
		for k, yaw in enumerate((0, 90, 180, 270)):
			face, u = Builder(), k * 2 * r
			face.quad("iron", [(-r, 0, depth), (r, 0, depth), (r, length, depth), (-r, length, depth)], [(u, v0), (u + 2 * r, v0), (u + 2 * r, v0 + length), (u, v0 + length)])
			side.add(face, placement(angles=(0, yaw, 0)))
		return side

	for i, x in enumerate(xs):
		b.add(bar(height - tip, r, i * 0.17), placement((x, tip, 0)))
		for k, yaw in enumerate((0, 90, 180, 270)):
			# 下端のとがった先
			spike, u = Builder(), k * 2 * r
			spike.triangle("iron", [(0, 0, 0), (r, tip, r), (-r, tip, r)], [(u + r, 0), (u + 2 * r, tip), (u, tip)], shade=(0.6, 0.8, 0.8))
			b.add(spike, placement((x, 0, 0), (0, yaw, 0)))
	rows = max(2, round(height / (p["spacing"] * 2)))
	for y in np.linspace(tip + r * 2, height - r, rows):
		# 縦棒と同じ面で重ならないよう、少し細くする
		b.add(bar(2 * half, r * 0.8), placement((half, y, 0), (0, 0, 90)))
	return b


def lathe(b, slot, profile, segments, around, placed=None):
	"""(半径, 高さ) の輪郭を下から順につなぎ、回転させる。around は 1 周あたりの絵の長さ。

	水平な面には、絵を真上から当てる。
	"""
	out = Builder()
	angles = np.linspace(0, 2 * np.pi, segments + 1)
	profile = np.asarray(profile, float)
	start, end = smooth_normals(profile, False)
	v1 = 0.0
	for i, ((r0, y0), (r1, y1)) in enumerate(zip(profile[:-1], profile[1:])):
		v0, v1 = v1, v1 + np.hypot(r1 - r0, y1 - y0)
		flat = abs(y1 - y0) < 1e-6
		for a, c in zip(angles[:-1], angles[1:]):
			p = [(r * np.sin(t), y, r * np.cos(t)) for r, y, t in ((r0, y0, a), (r0, y0, c), (r1, y1, c), (r1, y1, a))]
			n = [(m[0] * np.sin(t), m[1], m[0] * np.cos(t)) for m, t in ((start[i], a), (start[i], c), (end[i], c), (end[i], a))]
			if flat:
				s = 1 if r1 < r0 else -1
				out.quad(slot, p, [(q[0], -q[2] * s) for q in p], normals=[(0, s, 0)] * 4)
			else:
				ua, uc = a / (2 * np.pi) * around, c / (2 * np.pi) * around
				out.quad(slot, p, [(ua, v0), (uc, v0), (uc, v1), (ua, v1)], normals=n)
	b.add(out, placed)


def fit(length, size):
	"""絵が途中で切れないよう、1 周の長さを絵の幅の整数倍に揃える。"""
	return max(1, round(length / size)) * size


def square(b, levels):
	"""(幅の半分, 高さ, 陰影) を下から積む角柱。4 面で続いた絵を当てる。"""
	v1 = levels[0][1]
	for (r0, y0, a0), (r1, y1, a1) in zip(levels[:-1], levels[1:]):
		v0, v1 = v1, v1 + np.hypot(y1 - y0, r1 - r0)
		for k, yaw in enumerate((0, 90, 180, 270)):
			side, u = Builder(), k * 2 * max(q[0] for q in levels)
			side.quad("trim", [(-r0, y0, r0), (r0, y0, r0), (r1, y1, r1), (-r1, y1, r1)], [(u - r0, v0), (u + r0, v0), (u + r1, v1), (u - r1, v1)], shade=(a0, a0, a1, a1))
			b.add(side, placement(angles=(0, yaw, 0)))


def pillar(p, sizes):
	"""台座、円柱、受け石を重ねる。"""
	b = Builder()
	r, w, imp, top = p["radius"], p["base"], p["impost"], p["height"]
	inner, around = r * 0.7, fit(2 * np.pi * r, sizes["trim"][0])
	square(b, [(w, 0, 0.55), (w, 0.4, 1), (w - 0.1, 0.5, 0.85), (inner, 0.5, 0.55)])
	# 円柱の根元に丸い縁を付け、四角い台座から自然につなぐ
	shaft = Builder()
	bulge = min(r + 0.07, w - 0.1)
	lathe(shaft, "trim", [(bulge - 0.03, 0.5), (bulge, 0.54), (bulge, 0.6), (bulge - 0.03, 0.64), (r + 0.01, 0.65), (r, 1.0), (r, imp - 0.25), (bulge - 0.02, imp - 0.1), (bulge, imp)], p["segments"], around)
	low, high = 0.5, imp
	shaft.shade(lambda v: 1 - 0.4 * np.exp(-(v[:, 1] - low) / 0.12) - 0.35 * np.exp(-(high - v[:, 1]) / 0.2))
	b.add(shaft)
	levels = [(inner, imp, 0.5), (w - 0.1, imp, 0.6), (w, imp + 0.1, 0.9), (w, imp + 0.4, 1), (w - 0.1, imp + 0.45, 0.8)]
	if top - imp > 1.1:
		levels += [(w - 0.1, top - 0.45, 0.8), (w, top - 0.35, 0.7), (w, top, 0.5)]
	else:
		levels += [(w - 0.1, top, 0.6)]
	square(b, levels)
	return b


def opening_arch(p):
	"""柱と柱の間に架けるアーチ。マスの境界が開いている場所に置く。"""
	b = Builder()
	width, height, z, shade = p["width"], p["height"], p["inset"], edge_shade(p["height"])
	path = arch_path(p["halfWidth"], p["spring"], p["rise"], p["spring"], p["segments"])
	curve = [q for q, _ in path]
	if p["rise"] <= 0:
		path, curve = path[1:3], curve[1:3]
		path = [(q, (0.0, 1.0)) for q, _ in path]
	length = sum(np.hypot(q[0] - o[0], q[1] - o[1]) for o, q in zip(curve[:-1], curve[1:]))
	rows = [y for y in face_rows(0, height, height) if y > p["spring"] + p["rise"] + 0.1] or [height]
	for yaw in (0, 180):
		side = Builder()
		# 表と裏の絵が中央で重なると法線マップの向きが定まらないため、開始位置をずらす
		ring(side, path, p["ringWidth"], 0.0, z, z + p["ringDepth"], jamb=0.75, start=yaw / 180 * (length + 0.37), curved=p["rise"] > 0)
		above(side, curve, rows, z, width, shade)
		b.add(side, placement(angles=(0, yaw, 0)))
	return b


def slab(p):
	b, h, s, y = Builder(), p["size"] / 2, p["size"], p["height"]
	uv = [(0, 0), (s, 0), (s, s), (0, s)]
	if p["facing"] == "up":
		b.quad("surface", [(-h, y, h), (h, y, h), (h, y, -h), (-h, y, -h)], uv)
	else:
		b.quad("surface", [(-h, y, -h), (h, y, -h), (h, y, h), (-h, y, h)], uv, shade=(0.8,) * 4)
	return b


def vault(p):
	"""かまぼこ形の天井。axis は奥行きの向き。"""
	b, h, out = Builder(), p["size"] / 2, Builder()
	angles = np.linspace(np.pi, 0, p["segments"] + 1)
	points = np.stack([h * np.cos(angles), p["spring"] + p["rise"] * np.sin(angles)], -1)
	lengths = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(points, axis=0), axis=1))])
	# 隣のマスと絵がつながるよう、弧の長さをマスの大きさに合わせる
	lengths *= p["size"] / lengths[-1]
	normals = -np.stack([np.cos(angles) * p["rise"], np.sin(angles) * h], -1)
	normals /= np.linalg.norm(normals, axis=1, keepdims=True)
	for i in range(p["segments"]):
		(x0, y0), (x1, y1) = points[i], points[i + 1]
		n0, n1 = (*normals[i], 0), (*normals[i + 1], 0)
		u0, u1 = lengths[i], lengths[i + 1]
		a0, a1 = (0.55 + 0.35 * np.sin(t) for t in angles[i:i + 2])
		out.quad("surface", [(x0, y0, -h), (x1, y1, -h), (x1, y1, h), (x0, y0, h)], [(u0, 0), (u1, 0), (u1, 2 * h), (u0, 2 * h)], normals=[n0, n1, n1, n0], shade=(a0, a1, a1, a0))
	return b.add(out, placement(angles=(0, 90 if p["axis"] == "x" else 0, 0)))


def side(p):
	"""穴の側面。床の縁との間に隙間が出ないよう、境界の真上に平らな面を置き、床の高さから下へ伸ばす。"""
	b = Builder()
	h, low, lip = p["width"] / 2, -p["height"], min(p["lip"], p["height"])
	if lip > 0:
		b.quad("trim", [(-h, -lip, 0), (h, -lip, 0), (h, 0, 0), (-h, 0, 0)], [(0, 0), (2 * h, 0), (2 * h, lip), (0, lip)], shade=(0.8, 0.8, 1, 1))
	if lip < p["height"]:
		b.quad("wall", [(-h, low, 0), (h, low, 0), (h, -lip, 0), (-h, -lip, 0)], [(0, 0), (2 * h, 0), (2 * h, p["height"] - lip), (0, p["height"] - lip)], shade=(1, 1, 0.7, 0.7))
	return b


def _steps(p, sign):
	"""踏み板と蹴上げ。+Z へ進み、sign が 1 なら上り、-1 なら下る。各段の (手前, 奥, 踏み板の高さ) を返す。"""
	b, h, count = Builder(), p["size"] / 2, p["steps"]
	run, rise = (p["size"] - p["landing"]) / (count - 1), p["height"] / count
	out = []
	for i in range(count):
		z0, z1 = -h + i * run, h if i == count - 1 else -h + (i + 1) * run
		y0, y1 = sign * i * rise, sign * (i + 1) * rise
		# 段ごとに石の継ぎ目をずらす。段の境目が目立つよう、どの面にも絵の段をちょうど収める
		u0, u1, rows = i * 0.37, i * 0.37 + p["size"], ROW * max(1, round((z1 - z0) / ROW))
		if sign > 0:
			b.quad("step", [(h, y0, z0), (-h, y0, z0), (-h, y1, z0), (h, y1, z0)], [(u0, 0), (u1, 0), (u1, ROW), (u0, ROW)], shade=(0.5, 0.5, 0.85, 0.85))
		else:
			b.quad("step", [(-h, y1, z0), (h, y1, z0), (h, y0, z0), (-h, y0, z0)], [(u0, 0), (u1, 0), (u1, ROW), (u0, ROW)], shade=(0.5, 0.5, 0.85, 0.85))
		# 踏み板は、次の段か前の段に接する側を暗くする
		near, far = (1, 0.55) if sign > 0 else (0.55, 1)
		b.quad("step", [(-h, y1, z1), (h, y1, z1), (h, y1, z0), (-h, y1, z0)], [(u0, 0), (u1, 0), (u1, rows), (u0, rows)], shade=(far, far, near, near))
		out.append((z0, z1, y1))
	return b, out


def _exit(b, p, y):
	"""奥の壁。アーチの出入り口の先は、闇にする。"""
	hole, wide = p["opening"], {**p, "width": p["size"]}
	end = wall(wide)
	curve = [q for q, _ in arch_path(hole["halfWidth"], hole["spring"], hole["rise"], 0.0, hole["segments"]) if q[1] >= hole["spring"] - 1e-6]
	for (x0, y0), (x1, y1) in zip(curve[:-1], curve[1:]):
		end.quad("dark", [(x0, 0, 0), (x1, 0, 0), (x1, y1, 0), (x0, y0, 0)], [(x0, 0), (x1, 0), (x1, y1), (x0, y0)])
	b.add(end, placement((0, y, p["size"] / 2), (0, 180, 0)))


def stairs_up(p):
	"""上り階段。天井より上の囲いと、奥の出入り口を含む。左右と奥の、床から天井までの壁は含まない。"""
	b, steps = _steps(p, 1)
	h, height = p["size"] / 2, p["height"]
	for z0, z1, y in steps:
		for sign in (1, -1):
			q = [(sign * h, 0, z1), (sign * h, 0, z0), (sign * h, y, z0), (sign * h, y, z1)][::sign]
			b.quad("wall", q, [(-v[2] * sign, v[1]) for v in q], shade=[0.55 if v[1] == 0 else 0.9 for v in q])
	shade = edge_shade(height)
	rows = face_rows(0, height, height)
	back = Builder()
	panel(back, -h, h, rows, 0, p["size"], shade)
	b.add(back, placement((0, 0, h)))
	for x, z, yaw in ((-h, 0, 90), (h, 0, -90), (0, -h, 0)):
		b.add(back, placement((x, height, z), (0, yaw, 0)))
	b.quad("dark", [(-h, 2 * height, -h), (h, 2 * height, -h), (h, 2 * height, h), (-h, 2 * height, h)], [(0, 0), (2 * h, 0), (2 * h, 2 * h), (0, 2 * h)])
	_exit(b, p, height)
	return b


def _parapet(p, sign):
	"""下り階段の脇の手すり。床の上から見ても、階段があると分かるようにする。sign は左右。"""
	b, h, height = Builder(), p["size"] / 2, p["height"]
	top, end = p["rail"]["height"], h - p["landing"]
	flat = -h + min(0.5, (end + h) / 4)
	outer, inner = sign * h, sign * (h - p["rail"]["width"])
	slope = height / (end - flat)

	def face(x, facing, points):
		"""x に垂直な面。facing は向く側。points は、+X 側から見て反時計回りの (z, y)。"""
		points = points if facing > 0 else points[::-1]
		b.quad("trim", [(x, y, z) for z, y in points], [(-z * facing, y) for z, y in points], shade=[0.7 if y < -0.01 else 1 for _, y in points])

	def across(points, uv, shade=(1, 1, 1, 1)):
		"""左右に渡す面。points は手前か下から順の (z, y) の 2 点。"""
		(z0, y0), (z1, y1) = points
		x0, x1 = min(inner, outer), max(inner, outer)
		b.quad("trim", [(x1, y0, z0), (x0, y0, z0), (x0, y1, z1), (x1, y1, z1)], [(x0, 0), (x1, 0), (x1, uv), (x0, uv)], shade=shade)

	face(inner, -sign, [(flat, -height), (-h, -height), (-h, top), (flat, top)])
	face(inner, -sign, [(end, -height), (flat, -height), (flat, top), (end, top - height)])
	face(outer, sign, [(flat, 0), (-h, 0), (-h, top), (flat, top)])
	zero = flat + top / slope
	points = [(zero, 0), (flat, 0), (flat, top)] if sign > 0 else [(flat, top), (flat, 0), (zero, 0)]
	b.triangle("trim", [(outer, y, z) for z, y in points], [(-z * sign, y) for z, y in points])
	across([(-h, 0), (-h, top)], top, (0.6, 0.6, 1, 1))
	across([(-h, top), (flat, top)], flat + h)
	across([(flat, top), (end, top - height)], np.hypot(end - flat, height))
	across([(end, top - height), (end, -height)], top, (1, 1, 0.6, 0.6))
	return b


def stairs_down(p):
	"""下り階段。床より下の側面と、奥の出入り口を含む。"""
	b, _ = _steps(p, -1)
	h, height = p["size"] / 2, p["height"]
	flank = side({"width": p["size"], "height": height, "lip": ROW})
	for x, yaw in ((-h, 90), (h, -90)):
		b.add(flank, placement((x, 0, 0), (0, yaw, 0)))
	_exit(b, p, -height)
	# 奥の壁の厚みの上端。床の縁と同じ高さでふさぐ
	depth = p["inset"] + (p["cornice"]["depth"] if p["cornice"]["height"] > 0 else 0)
	b.quad("trim", [(-h, 0, h), (h, 0, h), (h, 0, h - depth), (-h, 0, h - depth)], [(0, 0), (2 * h, 0), (2 * h, depth), (0, depth)])
	if p["rail"]["height"] > 0 and p["rail"]["width"] > 0:
		for sign in (1, -1):
			b.add(_parapet(p, sign))
	return b


def decal(p):
	"""面に貼る絵。中央を原点とし、+Z を向く。"""
	b, w, h = Builder(), p["width"] / 2, p["height"] / 2
	b.quad("surface", [(-w, -h, 0), (w, -h, 0), (w, h, 0), (-w, h, 0)], [(0, 0), (2 * w, 0), (2 * w, 2 * h), (0, 2 * h)])
	return b


def cards(p, sizes):
	"""草や炎のための、切り抜いた絵を貼る板。根元（hang なら上端）の中央を原点とし、向きを変えて重ね、両面から見えるようにする。"""
	b, w, h = Builder(), p["width"] / 2, p["height"]
	c, s = np.cos(np.radians(p["lean"])), np.sin(np.radians(p["lean"]))
	u, v = sizes["surface"] if p["fit"] else (2 * w, h)
	uv = [(0, 0), (u, 0), (u, v), (0, v)]
	for i in range(p["count"]):
		one, up = Builder(), np.array([0, 1.0, 0])
		points = [(-w, 0, 0), (w, 0, 0), (w, h * c, h * s), (-w, h * c, h * s)]
		for sign in (1, -1):
			# 板の向きによる明るさの差が目立たないよう、法線を上へ寄せる
			n = sign * np.array([0, -s, c]) * 0.8 + up
			if n @ (sign * np.array([0, -s, c])) < 0.1:
				n = sign * np.array([0, -s, c])
			n /= np.linalg.norm(n)
			one.quad("surface", points[::sign], uv[::sign], normals=[n] * 4)
		b.add(one, placement((0, -h * c if p["hang"] else 0, 0), (0, 180 / p["count"] * i, 0)))
	return b


def surface(b, slot, points, uv, shade=None, closed=False):
	"""行と列に並べた点をつなぐ、なめらかな面。points は (行, 列, 3)、行は下から上へ、列は表から見て右へ並べる。

	closed は、最後の列が最初の列と同じ場所にある形とする。
	"""
	p, shade = np.asarray(points, float), np.ones(np.shape(points)[:2]) if shade is None else shade
	along, up = np.gradient(p, axis=1), np.gradient(p, axis=0)
	if closed:
		along[:, 0] = along[:, -1] = p[:, 1] - p[:, -2]
	n = np.cross(along, up)
	length = np.linalg.norm(n, axis=-1, keepdims=True)
	n = np.where(length > 1e-9, n / np.maximum(length, 1e-12), (0, 1, 0))
	for i in range(p.shape[0] - 1):
		for j in range(p.shape[1] - 1):
			at = ((i, j), (i, j + 1), (i + 1, j + 1), (i + 1, j))
			b.quad(slot, [p[k] for k in at], [uv[k] for k in at], normals=[n[k] for k in at], shade=[shade[k] for k in at])


def trunk(p, sizes):
	"""木の幹。根元が根の形に広がり、ねじれながら立ち上がる。上端は、枝葉に隠れるため開けておく。"""
	b, waves = Builder(), Waves(p["seed"])
	angles = np.linspace(0, 2 * np.pi, p["segments"] + 1)
	# 形が変わる根元を細かく分ける
	t = np.linspace(0, 1, p["rings"] + 1) ** 1.7
	y = t * p["height"]
	flare = np.exp(-y / p["flareHeight"] * 2.2)
	turn = np.radians(p["twist"]) * t
	points = np.zeros((len(t), len(angles), 3))
	for i in range(len(t)):
		# 根は、間のくぼみを残して外へ伸ばす
		root = 0.5 + 0.5 * np.cos(p["roots"] * angles + waves.phase(0)) if p["roots"] else 1.0
		r = p["radius"] * (1 + (p["top"] - 1) * t[i]) + p["flare"] * flare[i] * (0.35 + 0.65 * root)
		r = r + p["rough"] * waves.ring(angles, y[i] * 0.55) * (0.4 + 0.6 * flare[i])
		a = angles + turn[i]
		shift = p["bend"] * np.sin(np.pi * 0.5 * t[i]) * np.array([np.cos(waves.phase(3)), np.sin(waves.phase(3))]) * np.sin(np.pi * t[i] + 0.3)
		points[i] = np.stack([r * np.sin(a) + shift[0], np.full(len(a), y[i]), r * np.cos(a) + shift[1]], -1)
	points[0] -= [points[0, :-1, 0].mean(), 0, points[0, :-1, 2].mean()]
	points[:, -1] = points[:, 0]
	around = fit(2 * np.pi * (p["radius"] + p["flare"] * 0.3), sizes["bark"][0])
	uv = np.stack(np.broadcast_arrays((angles / (2 * np.pi) * around)[None, :], y[:, None]), -1)
	surface(b, "bark", points, uv, np.broadcast_to((0.45 + 0.55 * np.clip(y / 0.5, 0, 1) ** 0.7)[:, None], points.shape[:2]), closed=True)
	return b


def mound(p):
	"""中央が盛り上がり、でこぼこのある地面。端の高さは揃え、隣のマスとつなぐ。"""
	b, waves, h = Builder(), Waves(p["seed"]), p["size"] / 2
	x = np.linspace(-h, h, p["segments"] + 1)
	gx, gz = np.meshgrid(x, -x)
	inside = np.cos(gx / h * np.pi / 2) * np.cos(gz / h * np.pi / 2)
	inside[np.abs(inside) < 1e-9] = 0
	y = p["height"] + p["rise"] * inside + p["rough"] * waves.field(gx, gz) * np.sqrt(inside)
	points = np.stack([gx, y, gz], -1)
	surface(b, "surface", points, np.stack([gx + h, h - gz], -1))
	return b


def bank(p, sizes):
	"""土手。壁では境界を z = 0 とし、手前のすそから上へ、丸く盛り上げる。round では、同じ断面を 1 周させる。"""
	b, waves, tall, deep = Builder(), Waves(p["seed"]), p["height"], p["depth"]
	t = np.linspace(0, 1, p["rings"] + 1)
	# すそは緩く、途中は急に、上端は平らにする
	out, up = 1 - t ** 1.15, np.sin(t * np.pi / 2) ** 1.25
	length = np.concatenate([[0], np.cumsum(np.hypot(np.diff(out * deep), np.diff(up * tall)))])
	v = length / length[-1] * sizes["surface"][1] * 0.998 + sizes["surface"][1] * 0.001
	shade = (0.5 + 0.5 * np.clip(up * tall / 0.5, 0, 1) ** 0.7)[:, None]
	if p["form"] == "straight":
		x = np.linspace(-p["width"] / 2, p["width"] / 2, p["segments"] + 1)
		edge = np.cos(x / p["width"] * np.pi)
		edge[[0, -1]] = 0
		bump = p["rough"] * waves.line(x)[None, :] * np.sqrt(np.clip(edge, 0, 1))[None, :] * np.sin(t * np.pi * 0.85 + 0.45)[:, None]
		bump[-1] = 0
		points = np.stack(np.broadcast_arrays(x[None, :], (up * tall)[:, None], (out * deep)[:, None] + bump), -1)
		uv = np.stack(np.broadcast_arrays((x + p["width"] / 2)[None, :], v[:, None]), -1)
		surface(b, "surface", points, uv, np.broadcast_to(shade, points.shape[:2]))
		return b
	angles = np.linspace(0, 2 * np.pi, p["segments"] + 1)
	radius = np.maximum(out * deep, 1e-3)[:, None]
	points = np.stack([radius * np.sin(angles), np.broadcast_to((up * tall)[:, None], (len(t), len(angles))), radius * np.cos(angles)], -1)
	points[:, -1] = points[:, 0]
	around = fit(2 * np.pi * deep, sizes["surface"][0])
	uv = np.stack(np.broadcast_arrays((angles / (2 * np.pi) * around)[None, :], v[:, None]), -1)
	surface(b, "surface", points, uv, np.broadcast_to(shade, points.shape[:2]), closed=True)
	return b
