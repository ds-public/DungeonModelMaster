"""アニメーション JSON の再生。

トラックの property は、部品の position、rotation（組み立て時の姿勢からの差）、visible（表示）、material（材質の枠に使うテクスチャ）と、
点光源の color（色）、power（強さ）。
"""

import numpy as np

from .mesh import placement


def _bounce(t):
	for limit, shift, add in ((1 / 2.75, 0.0, 0.0), (2 / 2.75, 1.5 / 2.75, 0.75), (2.5 / 2.75, 2.25 / 2.75, 0.9375), (2.0, 2.625 / 2.75, 0.984375)):
		if t < limit:
			return 7.5625 * (t - shift) ** 2 + add


EASE = {
	"Linear": lambda t: t,
	"Step": lambda t: 0.0 if t < 1 else 1.0,
	"InQuad": lambda t: t * t,
	"OutQuad": lambda t: 1 - (1 - t) ** 2,
	"InOutQuad": lambda t: 2 * t * t if t < 0.5 else 1 - 2 * (1 - t) ** 2,
	"InOutCubic": lambda t: 4 * t ** 3 if t < 0.5 else 1 - 4 * (1 - t) ** 3,
	"OutBack": lambda t: 1 + 2.70158 * (t - 1) ** 3 + 1.70158 * (t - 1) ** 2,
	"OutBounce": _bounce,
}


def rgb(text):
	"""#RRGGBB を 0～1 の 3 つの値にする。"""
	return np.array([int(text[i:i + 2], 16) for i in (1, 3, 5)]) / 255


def sample(track, time):
	"""1 つのトラックの、ある時刻の値。"""
	keys = track["keys"]
	if track["property"] in ("visible", "material"):
		# 途中の値がないものは、キーの時刻に切り替える
		return next((k["value"] for k in reversed(keys) if k["time"] <= time), keys[0]["value"])
	if track["property"] == "color":
		keys = [{**k, "value": rgb(k["value"])} for k in keys]
	if time <= keys[0]["time"]:
		return np.array(keys[0]["value"], float)
	for a, b in zip(keys[:-1], keys[1:]):
		if time < b["time"]:
			t = EASE[b.get("ease", "Linear")]((time - a["time"]) / (b["time"] - a["time"]))
			return np.array(a["value"], float) + (np.array(b["value"], float) - a["value"]) * t
	return np.array(keys[-1]["value"], float)


def pose(animation, time):
	"""部品か点光源の名前 → {property: 値}。material だけは、値を {材質の枠: テクスチャの名前} とする。"""
	if animation.get("loop"):
		time = time % animation["duration"]
	out = {}
	for track in animation["tracks"]:
		found = out.setdefault(track["node"], {})
		if track["property"] == "material":
			found.setdefault("material", {})[track["slot"]] = sample(track, time)
		else:
			found[track["property"]] = sample(track, time)
	return out


def place(x, y, n):
	"""置いた場所を表す 32 ビットの整数。x と y はマス、n はマスの中の場所の番号。"""
	mask = 0xFFFFFFFF
	return (x * 73856093 & mask) ^ (y * 19349663 & mask) ^ (n * 83492791 & mask)


def stagger(x, y, n):
	"""「場所ごとにずらす」アニメーションを、長さの何割進んだ所から始めるか（0 以上 1 未満）。引数は place と同じ。"""
	return place(x, y, n) % 1000 / 1000


def lamp(light, change=None):
	"""parts.json の lights の 1 つの、(色に強さを掛けた値, 届く距離)。change は pose の値。"""
	change = change or {}
	return change.get("color", rgb(light["color"])) * float(change.get("power", light["power"])), light["range"]


def node_matrix(item, change=None):
	"""組み立ての部品の行列。change は pose の値。"""
	change = change or {}
	position = np.array(item["position"], float) + change.get("position", 0)
	# 差の回転は親の軸で掛ける。裏返して置いた扉も、指定した向きに回る
	return placement(position, change.get("rotation", (0, 0, 0))) @ placement(angles=item["rotation"])
