"""面を積み上げる道具。座標はメートル、Y が上。UV も絵の上での長さ（m）で指定する。"""

import numpy as np
from dungeon_kit.mesh import Mesh


class Builder:
	def __init__(self):
		# 材質の枠 → 頂点（位置 3、法線 3、UV 2、陰影 1）の一覧
		self.data = {}

	def triangle(self, slot, p, uv, normals=None, shade=(1, 1, 1)):
		"""反時計回りが表。つぶれた三角形は加えない。"""
		p = np.asarray(p, float)
		face = np.cross(p[1] - p[0], p[2] - p[0])
		size = np.linalg.norm(face)
		if size < 1e-9:
			return
		n = np.tile(face / size, (3, 1)) if normals is None else np.asarray(normals, float)
		rows = self.data.setdefault(slot, [])
		for i in range(3):
			rows.append([*p[i], *n[i], *uv[i], shade[i]])

	def quad(self, slot, p, uv, normals=None, shade=(1, 1, 1, 1)):
		if normals is None:
			# ねじれのない面では、2 つの三角形の法線を必ず揃える
			p = np.asarray(p, float)
			face = np.cross(p[2] - p[0], p[3] - p[1])
			size = np.linalg.norm(face)
			if size < 1e-9:
				return
			normals = np.tile(face / size, (4, 1))
		for t in ((0, 1, 2), (0, 2, 3)):
			self.triangle(slot, [p[i] for i in t], [uv[i] for i in t], [normals[i] for i in t], [shade[i] for i in t])

	def add(self, other, matrix=None, mirror=None):
		"""別の Builder の面を、配置して加える。mirror は反転する軸の番号。"""
		matrix = np.eye(4) if matrix is None else matrix
		for slot, rows in other.data.items():
			v = np.array(rows, float)
			v[:, :3] = v[:, :3] @ matrix[:3, :3].T + matrix[:3, 3]
			v[:, 3:6] = v[:, 3:6] @ matrix[:3, :3].T
			if mirror is not None:
				v[:, [mirror, mirror + 3]] *= -1
				# 反転すると裏返るため、頂点の順を入れ替える
				v = v.reshape(-1, 3, 9)[:, [0, 2, 1]].reshape(-1, 9)
			self.data.setdefault(slot, []).extend(v.tolist())
		return self

	def shade(self, function):
		"""高さなどに応じて陰影を掛ける。function は頂点の配列から倍率を返す。"""
		for slot, rows in self.data.items():
			v = np.array(rows)
			v[:, 8] *= function(v)
			self.data[slot] = v.tolist()
		return self

	def mesh(self, name, materials, sizes):
		"""materials は枠 → テクスチャ名、sizes はテクスチャ名 → 絵の幅と高さ（m）。"""
		names = list(dict.fromkeys(materials[s] for s in self.data))
		rows, slots = [], []
		for i, material in enumerate(names):
			for slot in self.data:
				if materials[slot] == material:
					v = np.array(self.data[slot], float)
					v[:, 6:8] /= sizes[material]
					rows.append(v)
					slots += [i] * (len(v) // 3)
		v = np.concatenate(rows) if rows else np.zeros((0, 9))
		return Mesh(name, names, v[:, :3], v[:, 3:6], v[:, 6:8], np.clip(v[:, 8], 0, 1), np.array(slots, int))


def smooth_normals(points, closed, limit=40.0):
	"""折れ線の各辺の両端の法線（進行方向の右側）。なだらかな角では隣の辺と平均する。"""
	points = np.asarray(points, float)
	nexts = np.roll(points, -1, 0) if closed else points[1:]
	d = nexts - (points if closed else points[:-1])
	length = np.linalg.norm(d, axis=1, keepdims=True)
	n = np.stack([d[:, 1], -d[:, 0]], -1) / np.maximum(length, 1e-12)
	count = len(n)
	start, end = n.copy(), n.copy()
	for i in range(count if closed else count - 1):
		j = (i + 1) % count
		if n[i] @ n[j] > np.cos(np.radians(limit)):
			mean = n[i] + n[j]
			end[i] = start[j] = mean / np.linalg.norm(mean)
	return start, end


def triangulate(points):
	"""自分と交差しない反時計回りの多角形を、三角形の番号に分ける。できなければ None。"""
	points = np.asarray(points, float)

	def cross(a, b, c):
		return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

	rest, out = list(range(len(points))), []
	while len(rest) > 3:
		for k in range(len(rest)):
			i, j, l = rest[k - 1], rest[k], rest[(k + 1) % len(rest)]
			a, b, c = points[i], points[j], points[l]
			if cross(a, b, c) <= 1e-12:
				continue
			others = (points[m] for m in rest if m not in (i, j, l))
			if any(cross(a, b, q) >= 0 and cross(b, c, q) >= 0 and cross(c, a, q) >= 0 for q in others):
				continue
			out.append((i, j, l))
			rest.pop(k)
			break
		else:
			return None
	if cross(*points[rest]) <= 1e-12:
		return None
	return [*out, tuple(rest)]


def area(points):
	points = np.asarray(points, float)
	x, y = points.T
	return float((x * np.roll(y, -1) - np.roll(x, -1) * y).sum() / 2)
