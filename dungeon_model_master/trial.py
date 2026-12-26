"""試し置き。1 つの置物を、置き方に従って、画面に収まる場所に置く。描画はせず、場所と行列だけを計算する。"""

import itertools
import math
from dataclasses import dataclass, field

import numpy as np
from dungeon_kit import animation as motion
from dungeon_kit import boards
from dungeon_kit.dungeon import SIDES, STEP, YAW, edge_key, viewpoint
from dungeon_kit.mesh import placement
from dungeon_kit.render import Camera

from .assets import placing
from .assets.store import Target
from .errors import ToolError
from .shape import effects, parts

SLACK = 0.02		# これを超えて、埋まるか浮いていれば知らせる（m）
FLAT = 0.01		# デカールを、ちらつかないように離す距離（m）
INSET = 0.25		# 壁のパーツがないときの、境界から壁の表面までの距離（m）
EDGE = 0.97		# 画面の端を 1 としたとき、収まっているとみなす範囲
FACING = 0.4		# 壁に付けたものを斜めに見る限度。壁の正面からの角度の余弦
INSIDE = 0.4		# 見通しを調べる点を、マスの端から離す距離（m）
NOWHERE = "このタイプには、置ける場所がありません"
NOT_WHOLE = "全体が収まりません。ホイールでカメラを下げると、広く見えます"
ON = {"floor": "床", "wall": "壁", "ceiling": "天井", "prop": "ほかの置物"}


def split(text):
	"""「種類/名前」を分ける。"""
	kind, _, name = text.partition("/")
	if kind not in ("parts", "particles") or not name or "/" in name:
		raise ToolError("arguments", "試しに置くものは、parts/<名前> か particles/<名前> で指定してください", text)
	return kind, name


def outline(value, mesh):
	"""パーツの頂点。カメラを向く板と揺れる部品は、動く範囲を含める。mesh(名前) は形状を返す。"""
	if "shape" in value:
		return mesh(value["id"]).position
	return np.concatenate([boards.reach(mesh(i["part"]).position, motion.node_matrix(i), i) for i in value["assembly"]])


def around(low, high):
	return np.array(list(itertools.product(*zip(low, high))), float)


@dataclass
class Thing:
	"""置くもの。base は、付ける置物とその取り付け位置。points は原点から見た頂点。"""

	kind: str
	name: str
	rule: dict
	points: np.ndarray
	flat: bool = False
	base: tuple = ()
	box: np.ndarray = None

	def __post_init__(self):
		self.box = around(self.points.min(axis=0), self.points.max(axis=0))

	@property
	def root(self):
		"""床か壁か天井に付いているもの。"""
		return self.base[0].root if self.base else self

	def lay(self):
		"""デカールを、床か天井の面に沿わせる向き。"""
		turn = {"floor": -90, "ceiling": 90}.get(self.rule["on"], 0) if self.flat else 0
		return placement(angles=(turn, 0, 0))


def thing(scene, text, on=None):
	"""置くものを読む。on は、パーツの置き方の代わりに使う、付ける相手。"""
	kind, name = split(text)
	if not scene.store.exists(Target(scene.set_name, kind, name)):
		raise ToolError("not_found", f"{name} がありません", f"{scene.set_name}/{text}")
	value = scene.part(name) if kind == "parts" else scene.particle(name)
	if value.get("kind", "object") not in placing.KINDS:
		raise ToolError("arguments", "試しに置けるのは、置物、デカール、パーティクルだけです", f"{scene.set_name}/{text}")
	if on == "prop" and "parent" not in value.get("placement", {}):
		raise ToolError("arguments", "付ける置物が決まっていません。置き方の parent を指定してください", f"{scene.set_name}/{text}")
	rule, base = placing.rule(value, on), ()
	if rule["on"] == "prop":
		parent = thing(scene, f"parts/{rule['parent']['part']}")
		mounts = {m["id"]: m["position"] for m in scene.part(parent.name)["mounts"]}
		base = parent, mounts.get(rule["parent"]["mount"], (0, 0, 0))
	return Thing(kind, name, rule, scene.outline(kind, name), value.get("kind") == "decal", base)


@dataclass
class Room:
	"""計算に使う、マップの壁と柱。"""

	grid: object
	size: float
	height: float
	ceiling: bool
	closed: frozenset
	walls: dict = field(default_factory=dict)		# (マス, 方角) → 境界から壁の表面までの距離
	pillars: set = field(default_factory=set)		# 柱の立つ角。マス (列, 行) の北東の角を (列, 行) で表す

	def add(self, item, part):
		"""並べたパーツから、壁と柱を控える。"""
		x, _, z = item.matrix[:3, 3]
		if part["kind"] in ("wall", "doorWall") and abs(item.matrix[1, 3]) < 1e-6:
			side = next(s for s in SIDES if np.allclose(item.matrix[:3, 2], (-STEP[s][0], 0, -STEP[s][1])))
			self.walls[item.cells[0], side] = part.get("surface", part.get("shape", {}).get("inset", INSET))
		elif part["kind"] == "pillar":
			self.pillars.add((round(x / self.size - 0.5), round(z / self.size + 0.5)))

	@property
	def corners(self):
		"""柱を囲むものを置く角。壁に埋もれず、周りから見える柱を優先する。"""
		stand_out = {(c, r) for c, r in self.pillars if self.grid.corner(c + 1, r) == "required"}
		return stand_out or self.pillars

	def free(self, cell):
		return cell in self.grid.cells and cell not in self.grid.blocked

	def solid(self, cell, side):
		return self.grid.edge(*cell, side) == "wall"

	def fits(self, rule, cell, side):
		"""その場所に、置き方のとおりに置けるか。"""
		align = rule.get("align")
		if align == "pillar":
			return cell in self.corners and any(self.free(c) for c in self.touching(rule, cell))
		if not self.free(cell):
			return False
		if rule["on"] == "wall" or align == "wall":
			return self.solid(cell, side)
		return align != "corner" or self.solid(cell, side) and self.solid(cell, clockwise(side))

	def touching(self, rule, cell):
		"""置いたものが接するマス。"""
		if rule.get("align") != "pillar":
			return (cell,)
		c, r = cell
		return tuple(p for p in ((c, r), (c + 1, r), (c, r - 1), (c + 1, r - 1)) if p in self.grid.cells)

	def clear(self, a, b):
		"""2 つの点の間に、壁か閉じた扉がないか。高さは見ない。"""
		(x, z), (u, v) = ((p[0] / self.size + 0.5, p[2] / self.size + 0.5) for p in (a, b))
		cell = math.floor(x), math.floor(z)
		steps = []
		for start, end, plus, minus in ((x, u, "E", "W"), (z, v, "S", "N")):
			low, high = sorted((start, end))
			steps += [((k - start) / (end - start), plus if end > start else minus) for k in range(math.floor(low) + 1, math.ceil(high))]
		for _, side in sorted(steps):
			if self.grid.edge(*cell, side) in ("wall", None) or edge_key(*cell, side) in self.closed:
				return False
			cell = cell[0] + STEP[side][0], cell[1] + STEP[side][1]
		return True

	def frame(self, cell, side, y=0.0):
		"""マスの中央を原点とし、side の壁を背にした座標。"""
		return placement((cell[0] * self.size, y, cell[1] * self.size), (0, YAW[side], 0))

	def matrix(self, one, cell, side, offset=(0, 0, 0), turn=0.0):
		"""置いたものの行列。"""
		if one.base:
			parent, mount = one.base
			return self.matrix(parent, cell, side, offset, turn) @ placement(mount)
		rule, half, (x, y, z) = one.rule, self.size / 2, offset
		depth, gap = self.walls.get((cell, side), INSET), rule.get("gap", 0.0)
		if rule["on"] == "wall":
			return self.frame(cell, side) @ placement((x, rule["height"] + y, z - half + depth + gap + (FLAT if one.flat else 0)), (0, 0, turn))
		lay, align = one.lay(), rule["align"]
		points = one.box @ lay[:3, :3].T
		if align in placing.SIDED:
			z += depth + gap - half - points[:, 2].min()
		if align == "corner":
			x += half - self.walls.get((cell, clockwise(side)), INSET) - gap - points[:, 0].max()
		if align == "pillar":
			# 向きによらず、マスの北東の角に置く
			corner = self.frame(cell, side)[:3, :3].T @ (half, 0, -half)
			x, z = x + corner[0], z + corner[2]
		y += (self.height if rule["on"] == "ceiling" else 0) + (FLAT if one.flat else 0) * (-1 if rule["on"] == "ceiling" else 1)
		return self.frame(cell, side) @ placement((x, y, z), (0, turn, 0)) @ lay


def clockwise(side):
	return SIDES[(SIDES.index(side) + 1) % 4]


def transform(matrix, points):
	return points @ matrix[:3, :3].T + matrix[:3, 3]


@dataclass
class Eye:
	"""視点。aspect は画像の縦横比。"""

	at: np.ndarray
	camera: Camera
	aspect: float

	@classmethod
	def of(cls, room, camera, cell, yaw, pitch, aspect, back=0.0):
		at, look, *_ = viewpoint(*cell, yaw, pitch, room.size, camera["height"], camera["back"])
		return cls(at, Camera(at - look * back, look, camera["fov"]), aspect)

	def project(self, points):
		"""画面の中央を 0、端を 1 とした位置と、視点からの奥行き。"""
		out = np.column_stack([points, np.ones(len(points))]) @ self.camera.matrix(self.aspect).T
		return out[:, :2] / np.maximum(np.abs(out[:, 3:]), 1e-6), out[:, 3]

	def ray(self, spot):
		"""画面の位置を通る視線。"""
		right, up, look = self.camera.axes()
		tall = math.tan(math.radians(self.camera.fov) / 2)
		return look + right * spot[0] * tall * self.aspect + up * spot[1] * tall


def seen(room, eye, one, cell, side):
	"""見える割合。1 なら、全体が画面に収まり、壁にも隠れていない。"""
	points = np.concatenate([transform(room.matrix(t, cell, side), t.box) for t in chain(one)])
	low, high = points.min(axis=0), points.max(axis=0)
	grid = np.array(list(itertools.product(*(np.linspace(a, b, 5) for a, b in zip(low, high)))))
	spots, depth = eye.project(grid)
	shown = np.mean((np.abs(spots) <= EDGE).all(axis=1) & (depth > 0.2))
	if not shown:
		return 0.0
	return float(shown * unhidden(room, eye, low, high, room.touching(one.root.rule, cell)))


def unhidden(room, eye, low, high, cells):
	"""置いたものの範囲のうち、壁や閉じた扉に隠れていない割合。壁に触れる所は、壁の手前の点で調べる。"""
	reach = room.size / 2 - INSIDE
	ways = [0.0]
	for c in cells:
		inner = [np.clip([x, z], np.array(c) * room.size - reach, np.array(c) * room.size + reach) for x, z in ((*((low + high) / 2)[[0, 2]],), (low[0], low[2]), (low[0], high[2]), (high[0], low[2]), (high[0], high[2]))]
		ways.append(np.mean([room.clear(eye.at, (x, 0, z)) for x, z in inner]))
	return max(ways)


def shown(room, eye, one, matrix, cells):
	"""壁に隠れずに見えているか。"""
	points = transform(matrix, one.box)
	return unhidden(room, eye, points.min(axis=0), points.max(axis=0), cells) > 0


def slide(room, one, eye, cell, side, start, offset, shift):
	"""付いている面に沿って動かした offset。one は、面に付いているもの。

	面の上の原点を、画面の上で shift だけずらし、その視線が面と交わる所へ動かす。面と交わらない向きなら、今の offset のままとする。
	"""
	origin = room.matrix(one, cell, side, start)[:3, 3]
	frame = room.frame(cell, side)[:3, :3]
	normal = frame[:, 2] if one.rule["on"] == "wall" else np.array([0.0, 1, 0])
	spots, depth = eye.project(origin[None])
	ray = eye.ray(spots[0] + shift)
	facing = ray @ normal
	if depth[0] <= 0.05 or abs(facing) < 1e-3:
		return offset
	far = (origin - eye.camera.eye) @ normal / facing
	if not 0 < far < 12 * room.size:
		return offset
	moved = frame.T @ (np.asarray(eye.camera.eye) + ray * far - origin)
	# 見失わないよう、マスの大きさまでとする
	return [round(float(np.clip(s + m, -room.size, room.size)), 2) for s, m in zip(start, moved)]


def slanted(room, eye, one, cell, side):
	"""壁に付けたものが、斜めすぎて見えにくいか。"""
	if one.root.rule["on"] != "wall":
		return False
	way = eye.at - room.matrix(one.root, cell, side)[:3, 3]
	return -(way[0] * STEP[side][0] + way[2] * STEP[side][1]) < FACING * math.hypot(way[0], way[2])


def chain(one):
	"""付ける置物から順に並べる。"""
	return [*(chain(one.base[0]) if one.base else ()), one]


def _ahead(cell, facing, forward, right=0):
	f, r = STEP[SIDES[facing % 4]], STEP[SIDES[(facing + 1) % 4]]
	return cell[0] + f[0] * forward + r[0] * right, cell[1] + f[1] * forward + r[1] * right


def _spots(room, rule, cell, facing, places):
	"""向いている方から見た (前, 右) のマスの中の、置ける (マス, 方角)。正面の壁から順に並べる。"""
	for forward, right in places:
		at = _ahead(cell, facing, forward, right)
		if rule.get("align") == "pillar":
			# マスの 4 つの角。奥から順に調べ、いつも視点の側を向ける
			sides, spots = (facing,), sorted({(at[0] - i, at[1] + j) for i in (0, 1) for j in (0, 1)}, key=lambda p: (-(p[0] * STEP[SIDES[facing % 4]][0] + p[1] * STEP[SIDES[facing % 4]][1]), p))
		else:
			spots = (at,)
			sided = rule["on"] == "wall" or rule.get("align") in placing.SIDED
			sides = (facing, facing - 1, facing + 1, facing + 2) if sided else (facing,)
		for spot in spots:
			for side in sides:
				if room.fits(rule, spot, SIDES[side % 4]):
					yield spot, SIDES[side % 4]


NEAR = ((1, 0), (0, 0), (1, -1), (1, 1))		# 正面、今いるマス、正面の左右
DEEP = ((2, 0), (3, 0))		# 大きなものを、離れて見る


def locate(room, one, camera, cell, yaw, pitch, aspect):
	"""置く場所を決める。(マス, 方角, 動かす視点か None, 全体が収まるか) を返す。camera は表示設定の camera。

	今の視点から見える所を先に調べ、収まらなければ、近い順にほかのマスと向きを調べる。壁に付けるものは、斜めにしか見えない壁を後回しにする。
	"""
	rule, best = one.root.rule, None

	def search(stands, places):
		nonlocal best
		for cell, yaw, pitch, moved in stands:
			eye = Eye.of(room, camera, cell, yaw, pitch, aspect)
			for spot, side in _spots(room, rule, cell, round(yaw / 90), places):
				share = seen(room, eye, one, spot, side)
				found = spot, side, (cell, yaw, pitch) if moved else None, share > 0.999
				if slanted(room, eye, one, spot, side):
					share /= 2
				elif found[3]:
					return found
				if best is None or share > best[0] + 1e-6:
					best = share, found
		return None
	facing = round(yaw / 90)
	near = sorted((c for c in room.grid.cells if room.free(c)), key=lambda c: (abs(c[0] - cell[0]) + abs(c[1] - cell[1]), c))
	others = [(c, ((facing + k) * 90 + 180) % 360 - 180, 0.0, True) for c in near for k in (0, -1, 1, 2)]
	for stands, places in (([(cell, yaw, pitch, False)], NEAR), (others, NEAR), (others, DEEP)):
		found = search(stands, places)
		if found:
			return found
	if best is None or not best[0]:
		raise ToolError("no_place", NOWHERE)
	return best[1]


def notes(room, one, cell, side, offset=(0, 0, 0), turn=0.0):
	"""今いる場所で気を付けること。粒子は、通る範囲が見た目より広いため、天井のほかは調べない。"""
	out, rule = [], one.rule
	if one.root.rule["on"] == "ceiling" and not room.ceiling:
		out.append(("no_ceiling", "天井がありません。天井の高さに置いています"))
	if one.root.rule.get("align") == "pillar" and room.grid.corner(cell[0] + 1, cell[1]) != "required":
		out.append(("pillar_buried", "柱が壁に埋もれていて、見えにくい場所です。ほかのタイプで確かめてください"))
	if one.kind == "particles":
		return out
	matrix = room.matrix(one, cell, side, offset, turn)
	points = transform(matrix, one.points)
	low, high = points[:, 1].min(), points[:, 1].max()
	wide = np.ptp(points, axis=0)
	if max(wide[0], wide[2]) > room.size:
		out.append(("oversize", f"幅か奥行きが {max(wide[0], wide[2]):.2f} m あり、1 マス（{room.size:g} m）に収まりません"))
	if one.root.rule.get("align") != "pillar":
		deepest = 0.0
		for s in SIDES:
			if (cell, s) in room.walls:
				inner = transform(np.linalg.inv(room.frame(cell, s)), points)[:, 2].min() + room.size / 2
				deepest = max(deepest, room.walls[cell, s] - inner)
		if deepest > SLACK:
			out.append(("in_wall", f"壁に {deepest:.2f} m 埋まっています"))
	if low < -SLACK:
		out.append(("in_floor", f"床に {-low:.2f} m 埋まっています"))
	if high > room.height + SLACK and (room.ceiling or rule["on"] == "ceiling"):
		out.append(("in_ceiling", f"天井を {high - room.height:.2f} m 突き抜けています"))
	if rule["on"] == "floor" and low > SLACK:
		out.append(("floating", f"床から {low:.2f} m 浮いています"))
	if rule["on"] == "ceiling" and high < room.height - SLACK:
		out.append(("floating", f"天井から {room.height - high:.2f} m 離れています"))
	if rule["on"] == "wall":
		away = transform(np.linalg.inv(room.frame(cell, side)), points)[:, 2].min() + room.size / 2 - room.walls.get((cell, side), INSET) - rule["gap"]
		if away > SLACK:
			out.append(("floating", f"壁から {away:.2f} m 離れています"))
	return out


def hints(store, target, value):
	"""場所によらない、置き方の気になる点。dmm check の警告にする。value は形式の正しいもの。"""
	own = value.get("placement")
	if own is None:
		return []
	out = []
	if own["on"] == "prop":
		mounts = [m["id"] for m in store.load(Target(target.set, "parts", own["parent"]["part"])).get("mounts", [])]
		if own["parent"]["mount"] not in mounts:
			out.append(("mount_missing", "placement.parent.mount", f"{own['parent']['part']} に取り付け位置 {own['parent']['mount']} がありません（{'、'.join(mounts) or 'なし'}）"))
	if target.kind == "parts":
		whole, cell = target.format.fill(value), Target(target.set).format.fill(store.load(Target(target.set)))["cell"]
		points = outline(whole, lambda name: parts.make(store, Target(target.set, "parts", name)))
		one = Thing("parts", target.name, placing.rule(whole), points, whole["kind"] == "decal")
		points = transform(one.lay(), points)
		wide = np.ptp(points, axis=0)
		if max(wide[0], wide[2]) > cell["size"]:
			out.append(("oversize", "placement", f"幅か奥行きが {max(wide[0], wide[2]):.2f} m あり、1 マス（{cell['size']:g} m）に収まりません"))
		away, base = {"floor": (points[:, 1].min(), "床"), "ceiling": (-points[:, 1].max(), "天井"), "wall": (points[:, 2].min(), "壁")}.get(own["on"], (0, ""))
		if away > SLACK:
			out.append(("floating", "placement", f"原点から {away:.2f} m 離れているため、{base}から浮きます"))
	return [{"code": c, "target": str(target), "path": p, "message": m} for c, p, m in out]


def bounds(kind, value, mesh):
	"""置くものの頂点。粒子は、通る範囲の角とする。"""
	return outline(value, mesh) if kind == "parts" else around(*effects.bounds(value))
