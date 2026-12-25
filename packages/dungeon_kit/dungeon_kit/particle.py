"""パーティクル。粒子の状態を、時刻と置いた場所から直接求める。

粒子は一定の間隔で生まれ続け、どの時刻でも出そろっている。乱数は、挙動の seed、エミッターの名前、置いた場所、粒子の番号、用途から
32 ビットの整数で計算し、どの環境でも同じ値になる。同じ種類のものをまとめて計算すると、多く並べても軽い。
"""

import functools
import math

import numpy as np

from . import animation
from .animation import rgb

MASK = 0xFFFFFFFF
# 乱数の用途の番号
LIFE, PLACE, TURN, SPREAD, SPEED, ANGLE, SPIN, SIZE, FRAME, SWAY = 0, 1, 4, 5, 6, 7, 8, 9, 10, 11
FACINGS = ("camera", "upright", "velocity")
# sprites の 1 行の内容: 位置 3、上の向き 3、幅と高さ 2、角度 1、絵の番号 1、色と不透明度 4、足し合わせる度合い 1、光る明るさ 1、向きの種類 1、環境光 3、点光源 1
COLUMNS = 21


def _mix(h, w):
	"""h と w を混ぜる。どちらも uint32 の配列。"""
	h = (h ^ w) + np.uint32(0x9E3779B9)
	h = (h ^ h >> np.uint32(16)) * np.uint32(0x85EBCA6B)
	h = (h ^ h >> np.uint32(13)) * np.uint32(0xC2B2AE35)
	return h ^ h >> np.uint32(16)


def _word(value):
	return np.atleast_1d(np.asarray(value, np.int64) & MASK).astype(np.uint32)


@functools.lru_cache(maxsize=None)
def _name(text):
	"""名前の FNV-1a。"""
	h = 0x811C9DC5
	for b in text.encode("utf-8"):
		h = (h ^ b) * 0x01000193 & MASK
	return h


def mixed(*words):
	"""先頭を種として、続く整数を順に混ぜた値。"""
	h = _word(words[0])
	for w in words[1:]:
		h = _mix(h, _word(w))
	return h


def flicker(light, time, place=0):
	"""点光源の揺らぎ。強さに掛ける値。"""
	found = light.get("flicker")
	if not found:
		return 1.0
	at = time * found["speed"]
	step = math.floor(at)
	a, b = mixed(_name(light["name"]), place, np.array([step, step + 1])) / 2.0 ** 32
	t = at - step
	return float(1 + found["amount"] * (2 * (a + (b - a) * t * t * (3 - 2 * t)) - 1))


def lamp(light, time, place=0, change=None):
	"""揺らぎを含む、点光源の (強さを掛けた色, 届く距離)。change はアニメーションの pose。"""
	color, distance = animation.lamp(light, change)
	return np.asarray(color) * flicker(light, time, place), distance


def behavior(value, name=None):
	"""名前の挙動。省くと先頭。空の文字列と、ない名前では None。"""
	return next((b for b in value["behaviors"] if name in (None, b["name"])), None)


def count(emitter):
	"""同時に存在し得る粒子の数。"""
	return math.ceil(emitter["rate"] * emitter["lifetime"][1])


def _curve(keys, t):
	"""寿命に沿った値。keys は [時刻, 値] の一覧で、空なら 1。"""
	return np.interp(t, [k[0] for k in keys], [k[1] for k in keys]) if keys else np.ones_like(t)


def _axes(direction):
	"""向きと、それに直交する 2 つの軸。"""
	d = np.asarray(direction, float) / np.linalg.norm(direction)
	side = np.cross((0, 1, 0) if abs(d[1]) < .999 else (1, 0, 0), d)
	side /= np.linalg.norm(side)
	return d, side, np.cross(d, side)


def simulate(emitter, seed, time, places=(0,)):
	"""ある時刻の粒子。{owner（places の何番目か）、position、velocity、size、angle、age、life、frame} を返す。座標は置く前のもの。"""
	rate = emitter["rate"]
	last = math.floor(time * rate)
	k = np.arange(last - count(emitter), last + 1)
	head = _mix(_mix(_word(seed), _word(_name(emitter["name"]))), _word(places))
	base = _mix(np.repeat(head, len(k)), np.tile(_word(k), len(head)))
	owner, age = np.repeat(np.arange(len(head)), len(k)), np.tile(time - k / rate, len(head))

	def chance(use):
		return _mix(base, _word(use)) / 2.0 ** 32

	def between(key, use):
		low, high = emitter[key]
		return low + (high - low) * chance(use) if high != low else np.full(len(base), float(low))
	life = between("lifetime", LIFE)
	alive = (age >= 0) & (age < life)
	base, owner, age, life = base[alive], owner[alive], age[alive], life[alive]
	start = np.tile(np.asarray(emitter["position"], float), (len(base), 1))
	shape = emitter["shape"]
	if shape["kind"] == "box":
		start += (np.stack([chance(PLACE + i) for i in range(3)], 1) - .5) * shape["size"]
	elif shape["kind"] == "sphere":
		z, a = chance(PLACE + 1) * 2 - 1, chance(PLACE + 2) * 2 * np.pi
		flat = np.sqrt(1 - z * z)
		start += np.stack([flat * np.cos(a), z, flat * np.sin(a)], 1) * (np.cbrt(chance(PLACE)) * shape["radius"])[:, None]
	d, side, other = _axes(emitter["direction"])
	cos = 1 - chance(SPREAD) * (1 - math.cos(math.radians(emitter["spread"])))
	sin, a = np.sqrt(np.maximum(0, 1 - cos * cos)), chance(TURN) * 2 * np.pi
	speed = between("speed", SPEED)
	first = (d * cos[:, None] + side * (sin * np.cos(a))[:, None] + other * (sin * np.sin(a))[:, None]) * speed[:, None]
	pull, drag, t = np.asarray(emitter["gravity"], float), emitter["drag"], age[:, None]
	if drag > 0:
		fade, end = np.exp(-drag * t), pull / drag
		position, velocity = start + end * t + (first - end) * (1 - fade) / drag, end + (first - end) * fade
	else:
		position, velocity = start + first * t + pull * t * t / 2, first + pull * t
	part = age / life
	sway = emitter.get("sway")
	if sway:
		turn = age / sway["cycle"]
		position = position + np.stack([np.sin((turn + chance(SWAY)) * 2 * np.pi), np.zeros(len(base)), np.sin((turn + chance(SWAY + 1)) * 2 * np.pi)], 1) * (part * sway["amount"])[:, None]
	number = len(emitter["textures"])
	frame = np.minimum((part if emitter["frames"] == "life" else chance(FRAME)) * number, number - 1).astype(int)
	return {"owner": owner, "position": position, "velocity": velocity, "size": between("size", SIZE) * _curve(emitter["sizeOverLife"], part),
		"angle": between("rotation", ANGLE) + between("spin", SPIN) * age, "age": age, "life": life, "frame": frame}


def sprites(action, time, matrices, places, layers, ambient=None, lamps=None):
	"""同じ挙動を持つものをまとめて、描画に渡す行の配列にする。

	matrices は置いた行列、places は場所の番号、layers は テクスチャの名前 → 絵の番号、ambient は環境光の色、lamps は当たる点光源のビット。
	いずれも、置いたものの数だけ並べる。
	"""
	matrices = np.asarray(matrices, float).reshape(-1, 4, 4)
	n = len(matrices)
	ambient = np.zeros((n, 3)) if ambient is None else np.asarray(ambient, float).reshape(n, 3)
	lamps = np.full(n, 0) if lamps is None else np.asarray(lamps)
	scale = np.linalg.norm(matrices[:, :3, 1], axis=1)
	out = []
	for emitter in action["emitters"] if n else ():
		p = simulate(emitter, action["seed"], time, places)
		owner, part = p["owner"], p["age"] / p["life"]
		if not len(owner):
			continue
		rows = np.empty((len(owner), COLUMNS), "f4")
		turn = matrices[owner, :3, :3]
		rows[:, :3] = np.einsum("nij,nj->ni", turn, p["position"]) + matrices[owner, :3, 3]
		rows[:, 3:6] = np.einsum("nij,nj->ni", turn, p["velocity"]) if emitter["facing"] == "velocity" else (0, 1, 0)
		rows[:, 7] = p["size"] * scale[owner]
		rows[:, 6] = rows[:, 7] * emitter["aspect"]
		rows[:, 8] = np.radians(p["angle"])
		rows[:, 9] = np.array([layers[t] for t in emitter["textures"]])[p["frame"]]
		tint = rgb(emitter["color"])
		keys = emitter["colorOverLife"]
		colors = np.array([rgb(k["color"]) for k in keys])
		for i in range(3):
			rows[:, 10 + i] = tint[i] * (np.interp(part, [k["time"] for k in keys], colors[:, i]) if keys else 1)
		rows[:, 13] = _curve(emitter["opacityOverLife"], part)
		rows[:, 14], rows[:, 15], rows[:, 16] = emitter["blend"] == "add", emitter["glow"], FACINGS.index(emitter["facing"])
		rows[:, 17:20], rows[:, 20] = ambient[owner], lamps[owner]
		out.append(rows)
	return np.concatenate(out) if out else np.empty((0, COLUMNS), "f4")


def bounds(action):
	"""粒子が通る範囲を囲む、(小さいほうの角, 大きいほうの角)。粒子がなければ None。

	乱数の端の値がすべて重なった場合まで含むため、実際に見える範囲より少し広い。
	"""
	low, high = [], []
	for emitter in action["emitters"]:
		shape, start = emitter["shape"], np.asarray(emitter["position"], float)
		around = {"box": np.asarray(shape.get("size", (0, 0, 0)), float) / 2, "sphere": np.full(3, float(shape.get("radius", 0)))}.get(shape["kind"], np.zeros(3))
		# 広がりの中で、各軸の向きに取り得る値
		turn, spread = np.arccos(np.clip(_axes(emitter["direction"])[0], -1, 1)), math.radians(emitter["spread"])
		ways = np.cos(np.minimum(np.pi, turn + spread)), np.cos(np.maximum(0, turn - spread))
		speeds = np.array([way * v for way in ways for v in emitter["speed"]])
		t, drag = np.linspace(0, emitter["lifetime"][1], 65)[:, None], emitter["drag"]
		run = (1 - np.exp(-drag * t)) / drag if drag > 0 else t
		fall = (t - run) / drag if drag > 0 else t * t / 2
		pulled = np.asarray(emitter["gravity"], float) * fall
		reach = around + emitter["size"][1] * max([1.0] if not emitter["sizeOverLife"] else [k[1] for k in emitter["sizeOverLife"]]) * math.hypot(1, emitter["aspect"]) / 2
		sway = emitter["sway"]["amount"] * np.array([1.0, 0, 1]) if emitter.get("sway") else 0
		low.append(start + (speeds.min(0) * run + pulled).min(0) - reach - sway)
		high.append(start + (speeds.max(0) * run + pulled).max(0) + reach + sway)
	return (np.min(low, axis=0), np.max(high, axis=0)) if low else None
