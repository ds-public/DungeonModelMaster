"""迷宮のマップと、パーツの配置。

マス (c, r) の c は東へ、r は南へ増える。マスの中央は x = c * 大きさ、z = r * 大きさ。
"""

import math
import zlib
from dataclasses import dataclass, field

import numpy as np

from .mesh import placement

SIDES = ("N", "E", "S", "W")
STEP = {"N": (0, -1), "E": (1, 0), "S": (0, 1), "W": (-1, 0)}
BACK = {"N": "S", "S": "N", "E": "W", "W": "E"}
# 壁の表面は +Z を向くので、マスの内側を向くように回す
YAW = {"N": 0, "E": -90, "S": 180, "W": 90}
EDGES = ("open", "wall", "door", "arch")
# 穴と、天井のない所に積む段数。DEEP は、穴の中で闇に溶け始める深さと、溶けきる深さ（m）
LEVELS = 3
DEEP = (0.5, 12.0)


def edge_key(c, r, side):
	"""同じ境界を、どちらのマスから見ても同じ名前にする。"""
	if side in "SE":
		dc, dr = STEP[side]
		return c + dc, r + dr, BACK[side]
	return c, r, side


class Grid:
	"""通れるマスと、境界の種類。"""

	def __init__(self, cells, edges=None, blocked=()):
		"""blocked は、見えるが入れないマス（穴や階段）。"""
		self.cells, self.blocked = set(cells), set(blocked)
		self.edges = {}
		for (c, r, side), kind in (edges or {}).items():
			if kind not in EDGES:
				raise ValueError(f"境界の種類が正しくない: {kind}")
			self.edges[edge_key(c, r, side)] = kind

	@classmethod
	def parse(cls, rows, edges=None, blocked=()):
		"""'.' を通れるマスとして、文字の並びから作る。"""
		return cls({(c, r) for r, row in enumerate(rows) for c, v in enumerate(row) if v == "."}, edges, blocked)

	def edge(self, c, r, side):
		"""境界の種類。両側とも通れないマスなら None。"""
		dc, dr = STEP[side]
		here, there = (c, r) in self.cells, (c + dc, r + dr) in self.cells
		if not here and not there:
			return None
		kind = self.edges.get(edge_key(c, r, side), "open")
		# 通れないマスとの境界は、扉の指定がない限り壁になる
		return kind if here and there or kind == "door" else "wall"

	def corner(self, c, r):
		"""マス (c, r) の北西の角に柱が必要か。required、optional、none のどれかを返す。

		壁の端や外向きの角では、厚みのない壁の断面が見えるため必ず置く。
		"""
		# 角を囲む 4 マスを順に並べ、次のマスとの境界を調べる
		around = [(c - 1, r - 1, "E"), (c, r - 1, "S"), (c, r, "W"), (c - 1, r, "N")]
		opened = [(x, y) in self.cells for x, y, _ in around]
		kinds = [self.edge(*a) for a in around]
		if "arch" in kinds:
			return "required"
		blocked = [k in ("wall", "door") for k in kinds]
		if not any(blocked):
			return "none"
		# 境界で区切られずに続く通れるマスの数。3 以上なら、壁の端か外向きの角が見える
		start = blocked.index(True) + 1
		best = run = 0
		for i in range(start, start + 4):
			run = run + 1 if opened[i % 4] else 0
			best = max(best, run)
			if blocked[i % 4]:
				run = 0
		return "required" if best >= 3 else "optional"

	def corners(self):
		"""壁に接するすべての角と、その状態。"""
		places = {(c + i, r + j) for c, r in self.cells for i in (0, 1) for j in (0, 1)}
		return {p: s for p in sorted(places) if (s := self.corner(*p)) != "none"}

	def lit(self, c, r, distance, size=5.0, closed=()):
		"""マス (c, r) に置いた灯りの光が届くマス。壁と閉じた扉を越えず、道のりが distance に収まるまで広がる。

		遠回りしないと届かないマスは除く。含めると、壁のすぐ裏が、壁を突き抜けた光で照らされる。
		"""
		found, edge = {(c, r)}, [(c, r)]
		for step in range(1, math.ceil(distance / size) + 1):
			nexts = []
			for x, y in edge:
				for side, (dc, dr) in STEP.items():
					to = x + dc, y + dr
					if to in self.cells and to not in found and abs(to[0] - c) + abs(to[1] - r) == step and self.edge(x, y, side) != "wall" and edge_key(x, y, side) not in closed:
						found.add(to)
						nexts.append(to)
			edge = nexts
		return found

	def passable(self, c, r, side, closed=()):
		"""隣へ進めるか。closed は閉じている扉の edge_key。"""
		dc, dr = STEP[side]
		return (c + dc, r + dr) in self.cells - self.blocked and self.edge(c, r, side) != "wall" and edge_key(c, r, side) not in closed


@dataclass
class Assignment:
	"""どの場所にどのパーツを使うか。None の場所には何も置かない。"""

	walls: list = field(default_factory=list)
	door_wall: str | None = None
	door: str | None = None
	pillar: str | None = None
	opening_arch: str | None = None
	floor: str | None = None
	ceiling: str | None = None
	objects: list = field(default_factory=list)
	# 穴の側面と、天井のない所の上の段の壁
	floor_side: str | None = None
	upper_wall: str | None = None
	bridge: str | None = None
	grate: str | None = None
	stairs_up: str | None = None
	stairs_down: str | None = None


@dataclass(frozen=True)
class Openings:
	"""床と天井が開いている場所。どれもマス (c, r) で指定し、向きは進む方角とする。"""

	pits: tuple = ()
	bridges: dict = field(default_factory=dict)
	shafts: tuple = ()
	grates: tuple = ()
	stairs_up: dict = field(default_factory=dict)
	stairs_down: dict = field(default_factory=dict)

	def below(self, place):
		"""下が見えるマスか。階段は、側面を自分で持つため含めない。"""
		return place in self.pits or place in self.bridges

	def above(self, place):
		return place in self.shafts or place in self.grates


@dataclass(frozen=True)
class Item:
	"""置いたパーツ。pick は絵柄違いを選ぶための 0～1 の値、door は扉の境界。"""

	part: str
	matrix: np.ndarray
	pick: float
	door: tuple | None = None
	# 接しているマス。扉、アーチ、柱は 2 つ以上になる
	cells: tuple = ()


def _random(seed, what, *place):
	"""場所ごとに決まる乱数。マップの一部を変えても、ほかの場所の見た目は変わらない。"""
	return np.random.default_rng([seed, zlib.crc32(what.encode()), *(v + 100000 for v in place)])


def arrange(grid, use, size=5.0, height=5.0, seed=1, pillars="mixed", pillar_ratio=0.35, ceiling=True, tiers=1, objects=(), openings=Openings()):
	"""パーツを並べる。

	pillars は required（必要な角だけ）、mixed（ほかの角にも pillar_ratio の割合で混ぜる）、all。
	tiers は天井がないときに壁を積む段数。objects は (c, r, x, z, 向き) で、x と z はマスの中央からの距離。
	openings は、穴、橋、吹き抜け、階段の場所。
	"""
	out = []
	tiers = 1 if ceiling else max(1, tiers)

	def put(part, x, y, z, yaw, pick, door=None):
		if part:
			out.append(Item(part, placement((x, y, z), (0, yaw, 0)), pick, door, touch))

	names = [n for n, _ in use.walls]
	weights = np.array([w for _, w in use.walls], float)
	for c, r in sorted(grid.cells):
		x, z = c * size, r * size
		pick = _random(seed, "cell", c, r).random(2)
		here = (c, r)
		touch = (here,)
		for places, part in ((openings.stairs_up, use.stairs_up), (openings.stairs_down, use.stairs_down)):
			if here in places:
				# 階段のモデルは、進む先が +Z
				put(part, x, 0, z, YAW[BACK[places[here]]], 0.0)
		if here in openings.bridges:
			put(use.bridge, x, 0, z, YAW[openings.bridges[here]], 0.0)
		elif here not in openings.pits and here not in openings.stairs_down:
			put(use.floor, x, 0, z, 0, pick[0])
		if openings.below(here) and use.floor_side:
			# 空の色が底に見えないよう、闇に溶けきった深さを床でふさぐ
			put(use.floor, x, -LEVELS * height, z, 0, pick[0])
		if here in openings.grates:
			put(use.grate, x, 0, z, 0, 0.0)
		elif ceiling and here not in openings.shafts and here not in openings.stairs_up:
			put(use.ceiling, x, 0, z, 0, pick[1])
		for side in SIDES:
			kind, (dc, dr) = grid.edge(c, r, side), STEP[side]
			ex, ez, key = x + dc * size / 2, z + dr * size / 2, edge_key(c, r, side)
			there = (c + dc, r + dr)
			for level in range(LEVELS):
				if openings.below(here) and not openings.below(there):
					put(use.floor_side, ex, -level * height, ez, YAW[side], 0.0)
				if openings.above(here) and not openings.above(there):
					put(use.upper_wall, ex, (level + 1) * height, ez, YAW[side], 0.0)
			rng = _random(seed, "wall", c, r, SIDES.index(side))
			picks = rng.random(tiers + 1)
			if kind in ("wall", "door"):
				part = use.door_wall if kind == "door" else names[rng.choice(len(names), p=weights / weights.sum())] if names else None
				put(part, ex, 0, ez, YAW[side], picks[0])
				# 上の段には、くぼみなどのない最初の壁を使う
				for level in range(1, tiers):
					put(names[0] if names else None, ex, level * height, ez, YAW[side], picks[level])
			# 境界に 1 つだけ置くものは、片方のマスで受け持つ
			owner = side in "NW" or there not in grid.cells
			touch = (here, there)
			if kind == "door" and owner:
				put(use.door, ex, 0, ez, YAW[side], picks[-1], key)
			if kind == "arch" and owner:
				put(use.opening_arch, ex, 0, ez, YAW[side], picks[-1])
			touch = (here,)
	for (c, r), state in grid.corners().items():
		chance, pick = _random(seed, "corner", c, r).random(2)
		touch = tuple((c - i, r - j) for i in (0, 1) for j in (0, 1))
		if state == "required" or pillars == "all" or (pillars == "mixed" and chance < pillar_ratio):
			for level in range(tiers):
				put(use.pillar, (c - 0.5) * size, level * height, (r - 0.5) * size, 0, pick)
	for i, (c, r, x, z, yaw) in enumerate(objects):
		if use.objects and (c, r) in grid.cells:
			touch = ((c, r),)
			put(use.objects[i % len(use.objects)], c * size + x, 0, r * size + z, yaw, 0.0)
	return out


def viewpoint(c, r, yaw, pitch=0.0, size=5.0, height=2.0, back=1.6):
	"""(視点, 向き, 前, 右)。yaw は 0 が北で右回り、pitch は上向きが正（度）。"""
	a, p = np.radians(yaw), np.radians(pitch)
	ahead, right = np.array([np.sin(a), 0, -np.cos(a)]), np.array([np.cos(a), 0, np.sin(a)])
	eye = np.array([c * size, height, r * size]) - ahead * back
	return eye, ahead * np.cos(p) + np.array([0, np.sin(p), 0]), ahead, right
