"""紋様。図形までの距離から、盛り上げと彫り込みの形を求める。

図形の座標は絵の左下を原点とし、x は右、y は上へ測る（m）。
"""

import numpy as np

from .layout import segment_distance
from .noise import smoothstep


def corners(item):
	"""多角形と星形の頂点。rotation が 0 のとき、最初の頂点が真上に来る。"""
	if item["shape"] == "polygon":
		count, radii = item["sides"], [item["radius"]]
	else:
		count, radii = item["points"] * 2, [item["radius"], item["radius"] * item["inner"]]
	angle = np.pi / 2 + np.radians(item["rotation"]) + np.arange(count) * 2 * np.pi / count
	radius = np.array([radii[i % len(radii)] for i in range(count)])
	return np.stack([item["center"][0] + np.cos(angle) * radius, item["center"][1] + np.sin(angle) * radius], -1)


def distance(item, x, y):
	"""図形の輪郭からの距離。内側を負とする。"""
	kind = item["shape"]
	if kind == "line":
		points = np.asarray(item["points"], float)
		return np.min([segment_distance(x, y, a, b)[0] for a, b in zip(points[:-1], points[1:])], axis=0) - item["width"] / 2
	if kind == "circle":
		d = np.hypot(x - item["center"][0], y - item["center"][1]) - item["radius"]
	else:
		points = corners(item)
		d, inside = np.full(x.shape, np.inf), np.zeros(x.shape, bool)
		for a, b in zip(points, np.roll(points, -1, 0)):
			d = np.minimum(d, segment_distance(x, y, a, b)[0])
			if a[1] != b[1]:
				inside ^= ((a[1] > y) != (b[1] > y)) & (x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0])
		d = np.where(inside, -d, d)
	return d if item["fill"] else np.abs(d) - item["width"] / 2


def bounds(item):
	if item["shape"] == "line":
		points, reach = np.asarray(item["points"], float), item["width"]
	else:
		points, reach = np.array([item["center"]], float), item["radius"] + item["width"]
	return points.min(0) - reach, points.max(0) + reach


def draw(items, size, shape, px, bevel, wobble=None):
	"""(盛り上げ, 彫り込み, 輪郭の濃さ) を返す。前の 2 つは高さ（m）。

	wobble は輪郭の乱れ（m）。手で彫ったように見せる。
	"""
	up, down, line = np.zeros(shape), np.zeros(shape), np.zeros(shape)
	rows, cols = shape
	width, height = size
	pad = bevel + 4 * px
	for item in items:
		low, high = bounds(item)
		low, high = low - pad, high + pad
		# 絵の端からはみ出した部分は、反対側へ続ける
		for tx in range(int(np.floor(low[0] / width)), int(np.floor(high[0] / width)) + 1):
			for ty in range(int(np.floor(low[1] / height)), int(np.floor(high[1] / height)) + 1):
				c0, c1 = max(0, int((low[0] - tx * width) / px)), min(cols, int((high[0] - tx * width) / px) + 1)
				r0, r1 = max(0, int((height - (high[1] - ty * height)) / px)), min(rows, int((height - (low[1] - ty * height)) / px) + 1)
				if c0 >= c1 or r0 >= r1:
					continue
				x, y = np.meshgrid((np.arange(c0, c1) + 0.5) * px + tx * width, height - (np.arange(r0, r1) + 0.5) * px + ty * height)
				d = distance(item, x, y)
				at = (slice(r0, r1), slice(c0, c1))
				d = d if wobble is None else d + wobble[at]
				profile = smoothstep(px, -min(bevel, px * 3), d)
				if item["depth"] >= 0:
					up[at] = np.maximum(up[at], profile * item["depth"])
				else:
					down[at] = np.maximum(down[at], profile * -item["depth"])
				line[at] = np.maximum(line[at], np.exp(-(d / (px * 1.6)) ** 2))
	return up, down, line
