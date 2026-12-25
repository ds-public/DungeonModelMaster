"""カメラを向く板（ビルボード）と、風に揺れる部品。組み立ての部品の facing と sway を、描画に渡す行にする。

facing は upright（縦の軸を保ってカメラを向く）か camera（上下にも向く）で、なければ置いた向きのまま。
sway は {amount: 先端が動く幅（m）, cycle: 1 往復の秒数}。原点から離れた所ほど大きく傾ける。
"""

import itertools

import numpy as np

FACING = {None: 0.0, "upright": 1.0, "camera": 2.0}
# 1 行の数。行列の 3 行、向き、揺れ、周期
WIDTH = 15


def special(item):
	"""まとめて描く部品か。item は組み立ての部品で、単体のパーツなら None。"""
	return bool(item) and ("facing" in item or "sway" in item)


def tall(points):
	"""原点から最も離れた高さ。揺れの大きさを決める。"""
	return max(float(np.abs(points[:, 1]).max()), 1e-3)


def row(matrix, item=None, top=1.0):
	"""1 つ分の行。top は tall の値。"""
	item = item or {}
	sway = item.get("sway")
	out = np.empty(WIDTH, "f4")
	out[:12] = np.asarray(matrix)[:3].ravel()
	out[12:] = FACING[item.get("facing")], sway["amount"] / top ** 2 if sway else 0.0, sway["cycle"] if sway else 1.0
	return out


def reach(points, matrix, item=None):
	"""どこから見ても、揺れても、はみ出さない範囲の点。"""
	item = item or {}
	size = float(np.linalg.norm(matrix[:3, 1]))
	facing = item.get("facing")
	if facing:
		side = np.hypot(points[:, 0], points[:, 2]).max() if facing == "upright" else np.linalg.norm(points, axis=1).max()
		low, high = (points[:, 1].min(), points[:, 1].max()) if facing == "upright" else (-side, side)
		out = np.array(list(itertools.product((-side, side), (low, high), (-side, side)))) * size + matrix[:3, 3]
	else:
		out = points @ matrix[:3, :3].T + matrix[:3, 3]
	if "sway" in item:
		shift = np.array([1.0, 0, 1.0]) * item["sway"]["amount"] * size
		out = np.concatenate([out - shift, out + shift])
	return out
