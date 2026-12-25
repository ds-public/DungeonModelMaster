"""光、フォグ、空の設定を、描画に渡す形にする。"""

import math

import numpy as np

from .animation import rgb
from .render import Layer, Sky, Tone

# フォグのないときに、背景までの距離とみなす長さ（m）
FAR = 200.0
DARK = ((0.0, 1.0, 0.0), (0.0, 0.0, 0.0))


def color(text, power=1.0):
	return tuple(float(v) * power for v in rgb(text))


def ambient(value):
	"""(上から, 下から) の環境光。"""
	return color(value["color"], value["power"]), color(value["color"], value["power"] * 0.8)


def sun(value):
	"""(光の来る向き, 色)。yaw は光の来る方角で、0 が北、右回り。pitch は高さの角度。"""
	yaw, pitch = math.radians(value["yaw"]), math.radians(value["pitch"])
	return (math.sin(yaw) * math.cos(pitch), math.sin(pitch), -math.cos(yaw) * math.cos(pitch)), color(value["color"], value["power"] if value["on"] else 0)


def tone(value):
	return Tone(float(value["saturation"]), float(value["brightness"]), float(value["contrast"]), color(value["tint"]))


def turns(layer, size, radius):
	"""1 周で絵を繰り返す数。repeat が 0 なら、絵の縦横比を保ち、90 度ごとに同じ絵になる数を選ぶ。"""
	if layer["repeat"]:
		return int(layer["repeat"])
	wide = max(0.1, layer["top"] - layer["bottom"]) * size[0] / size[1]
	return max(4, round((360 if layer["far"] else 2 * math.pi * radius) / wide / 4) * 4)


def sky(value, fog_color, radius, picture):
	"""kind が backdrop の空。picture は、絵の名前 → (テクスチャ, 絵の大きさ)。使えない絵では None を返すもの。"""
	mist, layers, tint = value["mist"], [], np.array(color(value["tint"]))
	for item in value["layers"]:
		found = picture(item["texture"])
		if found:
			layers.append(Layer(found[0], item["bottom"], item["top"], turns(item, found[1], radius), item["turn"], tuple(tint * color(item["color"])), 1 - (1 - item["haze"]) * (1 - (0 if item["far"] else mist)), item["far"]))
	return Sky(color(value["top"]), color(value["horizon"]), tuple(fog_color), tuple(layers), radius, mist)
