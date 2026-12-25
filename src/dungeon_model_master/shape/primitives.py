"""基本形状の組み合わせ。"""

import itertools

import numpy as np
from dungeon_kit.mesh import placement

from ..errors import ToolError
from .builder import Builder, area, smooth_normals, triangulate
from .generators import fit, lathe


def _planar(axis, sign):
	"""軸に垂直な面へ、絵を正面から当てるときの UV。"""
	return {0: lambda p: (-sign * p[2], p[1]), 1: lambda p: (p[0], -sign * p[2]), 2: lambda p: (sign * p[0], p[1])}[axis]


def box(item, sizes):
	"""中心を原点とする直方体。bevel で角を面取りする。"""
	b, slot = Builder(), item["material"]
	half = np.array(item["size"], float) / 2
	bevel = min(item["bevel"], half.min() * 0.95)

	def corner(signs, axis):
		"""axis の面にある、角の頂点。"""
		p = np.array(signs) * (half - bevel)
		p[axis] = signs[axis] * half[axis]
		return p

	def normal(signs, axis):
		n = np.zeros(3)
		n[axis] = signs[axis]
		return n

	def face(points, normals, uv):
		# 外側から見て反時計回りに揃える
		if np.cross(points[1] - points[0], points[2] - points[0]) @ sum(normals) < 0:
			points, normals = points[::-1], normals[::-1]
		add = b.quad if len(points) == 4 else b.triangle
		add(slot, points, [uv(p) for p in points], normals=normals)

	for axis, sign in itertools.product(range(3), (1, -1)):
		i, j = (axis + 1) % 3, (axis + 2) % 3
		loop = []
		for si, sj in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
			signs = [0, 0, 0]
			signs[axis], signs[i], signs[j] = sign, si, sj
			loop.append(signs)
		face([corner(s, axis) for s in loop], [normal(s, axis) for s in loop], _planar(axis, sign))
	if bevel > 0:
		for a, c in ((0, 1), (1, 2), (0, 2)):
			e = 3 - a - c
			for sa, sc in itertools.product((1, -1), repeat=2):
				low, high = [0, 0, 0], [0, 0, 0]
				low[a], low[c], low[e] = sa, sc, -1
				high[a], high[c], high[e] = sa, sc, 1
				face([corner(low, a), corner(high, a), corner(high, c), corner(low, c)], [normal(low, a), normal(high, a), normal(high, c), normal(low, c)], _planar(a, sa))
		for signs in itertools.product((1, -1), repeat=3):
			face([corner(signs, k) for k in range(3)], [normal(signs, k) for k in range(3)], _planar(0, signs[0]))
	return b


def turned(item, sizes):
	b = Builder()
	profile = np.asarray(item["profile"], float)
	if (profile[:, 0] < 0).any():
		raise ToolError("shape_invalid", "lathe の半径に負の値は使えません")
	lathe(b, item["material"], profile, item["segments"], fit(2 * np.pi * profile[:, 0].max(), sizes[item["material"]][0]))
	return b


def _section(points, what):
	points = np.asarray(points, float)
	if area(points) < 0:
		points = points[::-1]
	triangles = triangulate(points)
	if triangles is None:
		raise ToolError("shape_invalid", f"{what} の断面が交差しているか、つぶれています")
	return points, triangles


def prism(item, sizes):
	"""XY 平面の多角形を、Z 方向へ中央から両側に押し出す。"""
	b, slot, half = Builder(), item["material"], item["depth"] / 2
	points, triangles = _section(item["points"], "prism")
	for t in triangles:
		b.triangle(slot, [(*points[i], half) for i in t], [points[i] for i in t])
		b.triangle(slot, [(*points[i], -half) for i in reversed(t)], [(-points[i][0], points[i][1]) for i in reversed(t)])
	start, end = smooth_normals(points, True)
	u1 = 0.0
	for i, p in enumerate(points):
		q = points[(i + 1) % len(points)]
		u0, u1 = u1, u1 + np.linalg.norm(q - p)
		n0, n1 = (*start[i], 0), (*end[i], 0)
		b.quad(slot, [(*p, half), (*p, -half), (*q, -half), (*q, half)], [(0, u0), (2 * half, u0), (2 * half, u1), (0, u1)], normals=[n0, n0, n1, n1])
	return b


def sweep(item, sizes):
	"""断面を線に沿わせる。断面の x は進む向きの右、y は上。"""
	b, slot, closed = Builder(), item["material"], item["closed"]
	section, triangles = _section(item["section"], "sweep")
	path = np.asarray(item["path"], float)
	ends = np.roll(path, -1, 0) if closed else path[1:]
	steps = ends - path[:len(ends)]
	length = np.linalg.norm(steps, axis=1)
	if (length < 1e-6).any() or (closed and len(path) < 3):
		raise ToolError("shape_invalid", "sweep の path に同じ点が続いているか、点が足りません")
	d = steps / length[:, None]
	if closed and np.linalg.matrix_rank(path - path.mean(0), tol=1e-6) > 2:
		raise ToolError("shape_invalid", "closed の path は、1 つの平面の上に置いてください")
	up = np.array([0, 1.0, 0]) if abs(d[0][1]) < 0.99 else np.array([0, 0, 1.0])
	if closed:
		# 一周して元の向きに戻るよう、path の平面に垂直な向きを上とする
		normal = np.linalg.svd(path - path.mean(0))[2][2]
		up = normal if normal @ up >= 0 else -normal
	right = np.cross(d[0], up)
	right /= np.linalg.norm(right)
	up = np.cross(right, d[0])
	offsets = section[:, :1] * right + section[:, 1:] * up

	def onto(w, along, plane):
		"""進む向きに動かし、plane に垂直な断面の上へ移す。"""
		return w - np.outer(w @ plane / (along @ plane), along)

	count, rings = len(d), []
	for i in range(count):
		before, after = (d[i - 1] if i or closed else None), (d[i + 1] if i + 1 < count else d[0] if closed else None)
		sides = []
		for at, other in ((path[i], before), (ends[i], after)):
			plane = d[i] if other is None else d[i] + other
			if np.linalg.norm(plane) < 0.2:
				raise ToolError("shape_invalid", "sweep の path が急に折り返しています")
			sides.append(at + onto(offsets, d[i], plane))
		rings.append(sides)
		if after is not None:
			turn = onto(offsets, d[i], d[i] + after)
			offsets = turn - np.outer(turn @ after, after)
	start, end = smooth_normals(section, True)
	around = np.concatenate([[0], np.cumsum(np.linalg.norm(np.roll(section, -1, 0) - section, axis=1))])
	v = 0.0
	for i, (near, far) in enumerate(rings):
		for k in range(len(section)):
			m = (k + 1) % len(section)
			edge = np.cross(d[i], near[m] - near[k])
			edge /= np.linalg.norm(edge)
			# 断面のなめらかさを、この区間での向きに直す
			across = np.cross(edge, d[i])
			flat = np.array([section[m][1] - section[k][1], section[k][0] - section[m][0]])
			flat /= np.linalg.norm(flat)
			def turned_normal(n):
				cos, sin = n @ flat, flat[0] * n[1] - flat[1] * n[0]
				out = edge * cos + across * sin
				return out / np.linalg.norm(out)
			n0, n1 = turned_normal(start[k]), turned_normal(end[k])
			b.quad(slot, [near[k], far[k], far[m], near[m]], [(-around[k], v), (-around[k], v + length[i]), (-around[k + 1], v + length[i]), (-around[k + 1], v)], normals=[n0, n0, n1, n1])
		v += length[i]
	if not closed:
		for t in triangles:
			b.triangle(slot, [rings[0][0][i] for i in t], [section[i] for i in t])
			b.triangle(slot, [rings[-1][1][i] for i in reversed(t)], [(-section[i][0], section[i][1]) for i in reversed(t)])
	return b


MAKE = {"box": box, "lathe": turned, "prism": prism, "sweep": sweep}


def build(p, sizes):
	b = Builder()
	for item in p["items"]:
		one = MAKE[item["shape"]](item, sizes)
		if item["uvRotation"]:
			for rows in one.data.values():
				for v in rows:
					v[6], v[7] = -v[7], v[6]
		unit = Builder().add(one, placement(item["position"], item["rotation"]))
		if "mirror" in item:
			unit.add(Builder().add(unit), mirror="xyz".index(item["mirror"]))
		repeat = item.get("repeat")
		if not repeat:
			b.add(unit)
			continue
		for i in range(repeat["count"]):
			if repeat["kind"] == "linear":
				b.add(unit, placement(np.array(repeat["step"], float) * i))
			else:
				angles = [0, 0, 0]
				angles["xyz".index(repeat["axis"])] = 360 / repeat["count"] * i
				b.add(unit, placement(angles=angles))
	return b


def ground_shade(b):
	"""置いた物の根元と、下を向いた面を暗くし、床に接して見えるようにする。"""
	if not b.data:
		return b
	low = min(v[1] for rows in b.data.values() for v in rows)
	return b.shade(lambda v: (1 - 0.5 * np.exp(-(v[:, 1] - low) / 0.18)) * (0.82 + 0.18 * np.clip(v[:, 4] + 1, 0, 1)))
