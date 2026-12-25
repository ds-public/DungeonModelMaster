"""三角形の集まり。座標は右手系で Y が上、単位はメートル。反時計回りが表。"""

from dataclasses import dataclass

import numpy as np


def rotation(angles):
	"""度で表した回転。Z、X、Y の順に回す（Unity と同じ順）。"""
	x, y, z = np.radians(np.asarray(angles, float))
	cx, sx, cy, sy, cz, sz = np.cos(x), np.sin(x), np.cos(y), np.sin(y), np.cos(z), np.sin(z)
	rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
	ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
	rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
	return ry @ rx @ rz


def placement(position=(0, 0, 0), angles=(0, 0, 0)):
	out = np.eye(4)
	out[:3, :3], out[:3, 3] = rotation(angles), position
	return out


@dataclass
class Mesh:
	"""頂点は共有せず、三角形ごとに 3 つずつ並べる。uv は絵 1 枚を 1 とする。"""

	name: str
	materials: list
	position: np.ndarray
	normal: np.ndarray
	uv: np.ndarray
	shade: np.ndarray
	slot: np.ndarray

	@property
	def triangles(self):
		return len(self.slot)

	def bounds(self):
		return self.position.min(0), self.position.max(0)

	def face_cross(self):
		"""三角形ごとの外積。長さは面積の 2 倍。"""
		p = self.position.reshape(-1, 3, 3)
		return np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])

	def uv_cross(self):
		"""UV の上での向き付き面積の 2 倍。裏返しの絵では負になる。"""
		t = self.uv.reshape(-1, 3, 2)
		a, b = t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]
		return a[:, 0] * b[:, 1] - b[:, 0] * a[:, 1]

	def tangents(self):
		"""(接線と向きの 4 要素, 打ち消し合う度合い) を返す。

		同じ位置、法線、UV の頂点は、読み込んだ側で 1 つにまとめられて平均になる。
		度合いは 1 なら揃っていて、0 に近いと向きが定まらない。
		"""
		p, t = self.position.reshape(-1, 3, 3), self.uv.reshape(-1, 3, 2)
		e1, e2, d1, d2 = p[:, 1] - p[:, 0], p[:, 2] - p[:, 0], t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]
		area = self.uv_cross()
		sign = np.where(area < 0, -1.0, 1.0)
		raw = np.repeat((e1 * d2[:, 1:] - e2 * d1[:, 1:]) * sign[:, None], 3, 0)
		n = self.normal
		raw = raw - n * (raw * n).sum(1, keepdims=True)
		raw /= np.maximum(np.linalg.norm(raw, axis=1, keepdims=True), 1e-12)
		side = np.repeat(sign, 3)
		key = np.round(np.hstack([self.position, n, self.uv, side[:, None]]), 5)
		_, group = np.unique(key, axis=0, return_inverse=True)
		group = group.reshape(-1)
		total = np.zeros((group.max() + 1, 3))
		np.add.at(total, group, raw)
		length = np.linalg.norm(total, axis=1)
		agree = (length / np.bincount(group))[group]
		out = (total / np.maximum(length, 1e-12)[:, None])[group]
		return np.hstack([out, side[:, None]]), agree


def problems(mesh):
	"""利用先で表示が崩れる原因になる誤りを、説明の一覧で返す。"""
	out = []
	arrays = (mesh.position, mesh.normal, mesh.uv, mesh.shade)
	if not mesh.triangles:
		return ["面がありません"]
	if not all(np.isfinite(a).all() for a in arrays):
		return ["数値でない値が含まれています"]
	cross = mesh.face_cross()
	size = np.linalg.norm(cross, axis=1)
	for bad, text in (
		(size < 1e-9, "面積のない三角形"),
		(np.abs(mesh.uv_cross()) < 1e-10, "絵がつぶれている三角形"),
		(np.abs(np.linalg.norm(mesh.normal, axis=1) - 1) > 1e-4, "長さが 1 でない法線"),
		((np.repeat(cross, 3, 0) * mesh.normal).sum(1) <= 0, "面の向きと逆の法線"),
		(mesh.tangents()[1] < 0.2, "法線マップの向きが定まらない頂点"),
	):
		if bad.any():
			out.append(f"{text}が {int(bad.sum())} 個あります")
	return out
