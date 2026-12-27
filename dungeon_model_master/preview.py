"""迷宮のプレビュー。確認用のマップ、表示設定、セットのパーツを並べた場面。CLI と GUI で共有する。"""

import copy
import math
from dataclasses import dataclass, field

import numpy as np
from dungeon_kit import air, boards, daytime, overlay, particle
from dungeon_kit import animation as motion
from dungeon_kit.dungeon import DEEP, SIDES, STEP, YAW, Assignment, Grid, Item, Openings, arrange, edge_key, viewpoint
from dungeon_kit.mesh import placement
from dungeon_kit.render import LAMPS, Camera, Lamp, Lighting, Look, flowing

from . import trial
from .assets import environments, formats, jsonio
from .assets.fields import Choice, Flag, Name, Record, Sequence, Text
from .assets.formats import integer, number, part_ref, record
from .assets.places import STATE
from .assets.store import Target
from .errors import ToolError
from .shape import effects, parts
from .texture import images


@dataclass(frozen=True)
class Fitting:
	"""灯りや飾り。slot は割り当ての枠。side を指定すると、その壁の表面に付け、x は右へ、y は床からの高さとする。

	side がなければ床に置き、x と z はマスの中央からの距離とする。action は再生するアニメーションか挙動の名前で、省くと最初のもの。
	on は、付ける相手の枠と取り付け位置の名前。相手と同じ場所を指定すると、取り付け位置の分だけずらして置く。
	"""

	slot: str
	cell: tuple
	side: str = ""
	x: float = 0.0
	y: float = 0.0
	z: float = 0.0
	turn: float = 0.0
	action: str | None = None
	on: tuple = ()


@dataclass(frozen=True)
class Map:
	title: str
	grid: Grid
	start: tuple
	objects: tuple = ()
	ceiling: bool = True
	pitch: float = 0.0
	openings: Openings = Openings()
	fittings: tuple = ()
	# 環境光の異なるマス。マス → (色, 明るさ)
	zones: dict = field(default_factory=dict)


_OPENINGS = Openings(pits=((1, 2), (3, 2)), bridges={(2, 2): "N"}, shafts=((2, 2),), grates=((0, 2),), stairs_up={(1, 0): "N"}, stairs_down={(3, 0): "N"})

def _torch(cell, side, action=None):
	"""壁の松明。台座と炎を、別々に置く。"""
	return Fitting("torch", cell, side, y=2.4), Fitting("fire", cell, side, y=2.4, action=action, on=("torch", "fire"))


# objects の x と z は、マスの中央からの距離（m）
MAPS = {
	"corridor": Map("通路", Grid.parse(["....", ".###", ".###", ".###", ".###", ".###", ".###"], {(0, 2, "S"): "arch"}), (0, 6, 0), ((3, 0, 1.2, 1.2, 20),)),
	"junction": Map("分かれ道", Grid.parse(["##.##", "##.##", ".....", "##.##", "##.##", "##.##"], {(2, 2, "S"): "arch", (2, 2, "E"): "arch"}), (2, 4, 0)),
	"room": Map("小部屋", Grid.parse(["#...#", "#...#", "#...#", "##.##", "##.##"], {(2, 2, "S"): "arch", (1, 0, "S"): "wall"}), (2, 3, 0),
		((3, 0, 1.4, -1.3, 10), (3, 0, 0.4, -1.5, -15), (1, 2, -1.5, -0.4, 90))),
	"doors": Map("扉のある部屋", Grid.parse(["##.##", "#...#", "#...#", "##.##", "##.##"], {(2, 2, "S"): "door", (2, 1, "N"): "door", (3, 1, "E"): "door"}), (2, 4, 0), ((1, 1, -1.4, -1.4, 30), (1, 2, -1.3, 1.3, 90))),
	"hall": Map("天井なしの広間", Grid.parse(["....", "....", "....", "....", "#.##"], {(1, 3, "S"): "arch", (2, 1, "E"): "wall"}), (1, 3, 20), ((3, 0, 1.2, -1.2, 10), (0, 0, -1.3, -1.2, 45)), ceiling=False, pitch=12.0),
	"openings": Map("穴と階段", Grid.parse(["#.#.#", ".....", ".....", ".....", "##.##"], blocked=(*_OPENINGS.pits, *_OPENINGS.stairs_up, *_OPENINGS.stairs_down)), (2, 4, 0), pitch=-8.0, openings=_OPENINGS),
	"decor": Map("灯りと装飾", Grid.parse(["##...", "##...", "....#", "....#", "....#"], {(1, 2, "E"): "wall", (1, 3, "E"): "door", (1, 4, "E"): "wall", (2, 1, "S"): "arch", (3, 1, "S"): "wall"}), (2, 4, 0), fittings=(
		*_torch((3, 3), "E"), *_torch((3, 2), "N"), *_torch((2, 0), "N"), *_torch((3, 4), "E", ""), *_torch((0, 3), "W"),
		Fitting("mist", (2, 1)), Fitting("dust", (2, 3)),
		Fitting("runeFloor", (2, 2)), Fitting("runeFloor", (3, 1)),
		Fitting("grass", (3, 3), x=1.5, z=-1.5), Fitting("grass", (3, 3), x=1.7, z=0.2, turn=70), Fitting("grass", (3, 2), x=-1.6, z=1.4, turn=150), Fitting("grass", (2, 3), x=-1.6, z=-1.7, turn=220), Fitting("grass", (2, 4), x=-1.6, z=0.4, turn=20),
		Fitting("decal", (2, 2), "W", x=0.5, y=1.6), Fitting("decal", (3, 2), "E", x=0.4, y=1.7, turn=140), Fitting("decal", (3, 3), x=0.6, z=0.6, turn=60), Fitting("decal", (2, 4), "W", x=0.8, y=3.2, turn=200),
	), zones={p: ("#5FA8E8", 0.55) for p in ((0, 2), (1, 2), (0, 3), (1, 3), (0, 4), (1, 4))}),
}

ASSIGN = {
	"walls": Sequence(Record({"part": part_ref("wall"), "weight": number(1, 0.01, 100)}), 0, 16, formats.OMIT),
	**{k: part_ref(k) for k in ("doorWall", "door", "pillar", "openingArch", "floor", "ceiling")},
	"objects": Sequence(part_ref("object"), 0, 16, formats.OMIT),
	**formats.OPENINGS,
	**formats.DECOR,
	**formats.PARTICLES,
}
# 表示距離の範囲（m）と、想定する画面の幅と高さの範囲（画素）
NEAR, FAR = 10, 60
SIZES = (16, 16384)
VIEW = Record({
	"type": Choice(["dungeonView"], "dungeonView"),
	"formatVersion": Choice([1], 1),
	"set": Name(formats.OMIT),
	"selected": Text("", "一覧で選択中の対象"),
	"display": Choice(["dungeon", "asset"], "dungeon", "人間が見ている画面"),
	"map": Choice(tuple(MAPS), "corridor"),
	"camera": record({
		"cell": Sequence(integer(low=-1000, high=1000), 2, 2, formats.OMIT, "省略時はマップごとの開始位置"),
		"yaw": number(formats.OMIT, -3600, 3600, "0 が北で、右回り（度）"),
		"pitch": number(formats.OMIT, -89, 89, "上向きが正（度）"),
		"height": number(2.0, 0.2, 10, "視点の高さ（m）"),
		"back": number(1.6, 0, 2.2, "マスの中央から後ろへ下げる距離（m）"),
		"fov": number(60, 20, 110, "縦の視野（度）"),
	}),
	"screen": record({
		"whole": Flag(True, "GUI で、表示範囲いっぱいに描く。false なら、size の縦横比で中央に描く"),
		"size": Sequence(integer(low=SIZES[0], high=SIZES[1]), 2, 2, [1920, 1080], "想定する画面の幅と高さ（画素）。縦横比に使う"),
	}),
	"distance": number(formats.OMIT, NEAR, FAR, "見える距離（m）。フォグは、ここで完全に色が付く。省略時は、フォグの設定に合わせる"),
	"openDoors": Sequence(Text(), 0, 256, [], "開いている扉。開けたマスと、開けたときに向いた方角を、列,行,方角 で表す"),
	"use": record(ASSIGN, "割り当て。省略した枠はセットの初期割り当てを使う"),
	"layout": record({
		"seed": integer(1, 0, 2 ** 31 - 1, "壁の並びと絵柄の番号"),
		"pillars": Choice(["required", "mixed", "all"], "mixed"),
		"pillarRatio": number(0.35, 0, 1),
		"variants": Flag(True, "絵柄違いを混ぜる"),
		"ceiling": Choice(["auto", "on", "off"], "auto", "auto はマップごとの設定"),
		"tiers": integer(2, 1, 4, "天井がないときに壁を積む段数"),
		"doorsOpen": Flag(False),
	}),
	"trial": Record({
		"target": Text(doc="置いているもの。parts/<名前> か particles/<名前>"),
		"on": Choice(tuple(trial.ON), doc="付ける相手。パーツの置き方と違ってもよい"),
		"cell": Sequence(integer(low=-1000, high=1000), 2, 2, doc="置いたマス。柱の位置では、北東の角に柱の立つマス"),
		"side": Choice(SIDES, doc="背にする方角。壁に付けるものでは、その壁"),
		"offset": formats.vector(3, -20, 20, [0, 0, 0], "置き方で決まる場所から、右、上、手前への距離（m）"),
		"turn": number(0, -360, 360, "置き方で決まる向きからの角度（度）"),
	}, formats.OMIT, "試し置き。1 つの置物を、視点の前に置いている状態"),
	"environment": Name(formats.OMIT, doc="パーツセットの環境（光、フォグ、空、色味、画面の演出）の id。省略時は先頭のもの"),
	"time": Choice(daytime.TIMES, daytime.DEFAULT, "ゲームの時刻に従う環境（time が clock）を見る時間帯"),
	# 環境に、保存せずに重ねて試す値。画面では使わない
	**formats.PARTLY,
	"texture": record({"sharp": Flag(False, "画素をくっきり表示する"), "normal": Flag(True, "法線マップを使う")}),
})


def check_view(value, label):
	"""表示設定の形式を調べ、既定値を補う。"""
	issues = []
	VIEW.check(value, (), issues)
	if issues:
		raise ToolError("format_invalid", "表示設定に誤りがあります", label, issues)
	full = VIEW.fill(value)
	for group, low, high in (("fog", "start", "end"), ("sky", "darkStart", "darkEnd")):
		own = full.get(group, {})
		if low in own and high in own and own[low] >= own[high]:
			raise ToolError("format_invalid", f"{group}.{high} は {group}.{low} より大きくしてください", label)
	if any(v["bottom"] >= v["top"] for v in full.get("sky", {}).get("layers", ())):
		raise ToolError("format_invalid", "sky.layers の top は bottom より大きくしてください", label)
	return full


def view_path(store):
	return store.root / STATE / "view.json"


def current_view(store):
	"""人間が GUI で見ている状態。"""
	path = view_path(store)
	if not path.is_file():
		raise ToolError("no_view", "GUI の表示状態がまだ保存されていません")
	value = settled(jsonio.load(path, "view.json"))
	check_view(value, "view.json")
	return value


def settled(value):
	"""以前の版が個人用の表示設定に書いた、光やフォグなどを取り除く。今は、パーツセットの環境で決める。"""
	if not isinstance(value, dict):
		return value
	return {k: v for k, v in value.items() if k not in formats.AIR and (k, v) != ("time", "custom")}


def dressed(view, environment):
	"""表示設定に、環境の、実際に使う値を重ねる。fall は画面の演出で、なければ None。environment は environments.full の値。"""
	trial = {g: view[g] for g in formats.AIR if g in view}
	return {**view, **environments.shown(environment, view["time"], trial), "fall": environment.get("screen")}


def _rgb(text, power=1.0):
	return tuple(int(text[i:i + 2], 16) / 255 * power for i in (1, 3, 5))


@dataclass
class Lens(Camera):
	"""画像の一部だけを、描く大きさいっぱいに写すカメラ。構図を変えずに、細部まで描くために使う。

	far は、これより遠くを描かない距離。fov は写す部分の画角、shift は全体の中央から見た写す部分の中央（視線の長さを 1 としたときの、右と上へのずれ）。
	手順の参考: DungeonFloorMaster dungeon_floor_master/preview/scene.py（コミット c13a12866c569982e6ba43c658326624b6e9e94d）。変更点: far を加えた。
	"""

	shift: tuple = (0.0, 0.0)
	far: float = air.FAR

	@classmethod
	def of(cls, camera, part, aspect, far=air.FAR):
		"""part は写す部分の (左, 上, 幅, 高さ)。画像の全体を 1 とする。aspect は全体の縦横比。"""
		left, top, w, h = part
		tall = math.tan(math.radians(camera.fov) / 2)
		return cls(camera.eye, camera.look, math.degrees(2 * math.atan(tall * h)), ((2 * left + w - 1) * tall * aspect, (1 - 2 * top - h) * tall), far)

	def axes(self):
		"""空は、この視線を画面の中央として描かれる。"""
		right, up, look = super().axes()
		return right, up, look + right * self.shift[0] + up * self.shift[1]

	def matrix(self, aspect, near=0.05, far=None):
		out, tall = Camera(self.eye, self.look, self.fov).matrix(aspect, near, far or self.far), math.tan(math.radians(self.fov) / 2)
		out[0] -= out[3] * self.shift[0] / (tall * aspect)
		out[1] -= out[3] * self.shift[1] / tall
		return out


def camera_state(view):
	"""(マス, 向き, 上下)。省略した値はマップの開始位置から補う。"""
	place, c = MAPS[view["map"]], view["camera"]
	return tuple(c.get("cell", place.start[:2])), c.get("yaw", place.start[2]), c.get("pitch", place.pitch)


def door_key(text):
	"""「列,行,方角」を、境界の名前にする。"""
	try:
		c, r, side = text.split(",")
		return edge_key(int(c), int(r), side)
	except (ValueError, KeyError):
		return None


def door_places(texts):
	"""「列,行,方角」の一覧から、扉の境界 → 開けたマスと方角 を作る。"""
	split = ((door_key(t), t.split(",")) for t in texts)
	return {key: (int(v[0]), int(v[1]), v[2]) for key, v in split if key}


def has_ceiling(view):
	return {"auto": MAPS[view["map"]].ceiling, "on": True, "off": False}[view["layout"]["ceiling"]]


def fog_reach(view):
	"""フォグの設定で決まる、見える距離（m）。フォグがなければ None。view は dressed の値。"""
	fog = view["fog"]
	return fog["end"] if fog["on"] else None


def lighting(view, look, ahead, right, eye):
	"""(光の設定, 背景の色, 空, 色味)。空は、背景の絵を使うなら sky の設定のまま返す。view は dressed の値。"""
	light, ambient, fog, sky = view["light"], view["ambient"], view["fog"], view["sky"]
	offset = light["offset"]
	power = light["power"] if light["on"] else 0
	out = Lighting(eye + right * offset[0] + np.array([0, offset[1], 0]) + ahead * offset[2], _rgb(light["color"], power), light["range"], look,
		light["angle"] if light["kind"] == "spot" else 0.0, _rgb(ambient["color"], ambient["power"]), _rgb(ambient["color"], ambient["power"] * 0.8))
	open_sky = not has_ceiling(view)
	out.deep = DEEP
	if fog["on"]:
		end = view.get("distance") or fog["end"]
		out.fog, out.fog_color = (fog["start"] * end / fog["end"], end), _rgb(fog["color"])
	if open_sky:
		out.sun = air.sun(view["sun"])
	if open_sky and sky["kind"] == "sky":
		# 遠くの壁が空に溶けるよう、フォグの色を地平に合わせる
		out.fog_color = _rgb(sky["horizon"])
	elif open_sky and sky["kind"] == "dark":
		out.dark = (sky["darkStart"], sky["darkEnd"])
	background = out.fog_color
	above = None if not open_sky or sky["kind"] == "dark" else sky if sky["kind"] == "backdrop" else (_rgb(sky["top"]), _rgb(sky["horizon"]))
	return out, background, above, air.tone(view["tone"])


@dataclass
class Scene:
	"""読み込んだパーツと画像を、描画のたびに使い回す。"""

	store: object
	set_name: str
	renderer: object
	warnings: list = field(default_factory=list)

	def __post_init__(self):
		self.parts, self.meshes, self.textures, self.variants, self.actions = {}, {}, {}, {}, {}
		self.models, self.finishes, self.clips, self.plants = {}, {}, {}, {}
		# パーツの名前 → 流れる絵。tiled は、並べて使う画像の名前
		self.flows, self.tiled = {}, set()
		self.particles, self.sheets, self.backdrops, self.outlines = {}, {}, {}, {}
		self.room, self.placed = None, ()		# 試し置きの計算に使う壁と柱、置いている (Thing, Item) の一覧
		self.groups = self.doors = self.key = self.closed = None
		self.planted = []		# 動かないパーツの、板と揺れる部品。(データ, 行の配列, 材質名 → 画像の名前, 当たる光)
		self.fallen, self.fall, self.overlay, self.airs, self.last = {}, None, overlay.Overlay(), None, None

	def forget_airs(self):
		"""環境だけが変わったときに、パーツを読み直さずに、次の描画で読み直す。"""
		self.airs = None

	def dress(self, view):
		"""表示設定に、セットの環境を重ねる。"""
		if self.airs is None:
			self.airs = environments.filled(self.store.load(Target(self.set_name)))
		return dressed(view, environments.pick(self.airs, view.get("environment")))

	def refresh(self):
		"""ファイルが変わったときに、読み直す。"""
		self.__post_init__()
		self.warnings.clear()

	def part(self, name):
		if name not in self.parts:
			target = Target(self.set_name, "parts", name)
			value = self.parts[name] = parts.load(self.store, target)
			if "shape" in value:
				self.meshes[name] = parts.make(self.store, target)
			for texture in parts.switched(self.store, target, value):
				self._textures(texture)
			self.flows[name] = parts.flow(self.store, target, value)
			for texture in self.flows[name]:
				self.tiled.update(self._textures(texture))
		return self.parts[name]

	def particle(self, name):
		if name not in self.particles:
			value = self.particles[name] = effects.load(self.store, Target(self.set_name, "particles", name))
			for texture in effects.textures(value):
				self._textures(texture)
		return self.particles[name]

	def _textures(self, name):
		"""絵柄違いを含む画像の名前。"""
		if name not in self.variants:
			target = Target(self.set_name, "textures", name)
			states = images.state(self.store, target)
			if any(s["state"] == "stale" for s in states):
				self.warnings.append({"code": "stale", "target": str(target), "message": "設定が変わっています。dmm generate で作り直してください"})
			keys = []
			look = parts.finish(target.format.fill(self.store.load(target)))
			for s in states:
				key = f"{name}_{s['variant']}" if s["variant"] else name
				self.textures[key] = [images.picture(self.store, target, s["variant"], layer) for layer in ("color", "normal")]
				self.finishes[key] = look
				keys.append(key)
			# 読めなかったときに空の一覧を残すと、次の描画で落ちる
			self.variants[name] = keys
		return self.variants[name]

	def names(self, mesh, pick, mix):
		"""材質名 → 使う画像の名前。mix なら、pick に応じて絵柄違いを選ぶ。"""
		out = {}
		for m in mesh.materials:
			found = self._textures(m)
			out[m] = found[int(pick * len(found))] if mix else found[0]
		return out

	def _picture(self, name):
		"""背景の絵。(テクスチャ, 絵の大きさ)。"""
		if name not in self.backdrops:
			self.backdrops[name] = None
			target = Target(self.set_name, "textures", name)
			if self.store.exists(target):
				key = self._textures(name)[0]
				self.backdrops[name] = self.renderer.texture(self.textures[key][0], around=True), target.format.fill(self.store.load(target))["size"]
			else:
				self.warnings.append({"code": "backdrop_missing", "target": self.set_name, "message": f"背景の絵 {name} が見つかりません"})
		return self.backdrops[name]

	def assignment(self, view):
		base = Target(self.set_name).format.fill(self.store.load(Target(self.set_name)))
		use = {**base["preview"], **view["use"]}
		needed = ("walls", "doorWall", "door", "pillar", "openingArch", "floor", "ceiling", *(formats.OPENINGS if MAPS[view["map"]].openings != Openings() else ()), *dict.fromkeys(f.slot for f in MAPS[view["map"]].fittings))
		empty = [k for k in needed if not use.get(k)]
		if empty:
			self.warnings.append({"code": "unassigned", "target": self.set_name, "message": f"パーツが割り当てられていない枠があります: {'、'.join(empty)}"})
		return base["cell"], Assignment([(w["part"], w["weight"]) for w in use["walls"]], *(use.get(k) for k in ("doorWall", "door", "pillar", "openingArch", "floor", "ceiling")), use["objects"],
			self.part(use["floor"]).get("side") if use.get("floor") else None, *(use.get(k) for k in formats.OPENINGS))

	def _planted(self, name):
		if name not in self.plants:
			mesh = self.meshes[name]
			self.plants[name] = self.renderer.plant(mesh), boards.tall(mesh.position)
		return self.plants[name]

	def _pieces(self, name, change=None):
		"""(Mesh, 行列) の一覧。change はアニメーションの pose。"""
		part = self.part(name)
		if "shape" in part:
			return [(self.meshes[name], np.eye(4))]
		out = []
		for item in part["assembly"]:
			self.part(item["part"])
			out.append((self.meshes[item["part"]], motion.node_matrix(item, (change or {}).get(item["node"]))))
		return out

	def _flows(self, name):
		"""流れる絵を持つか。"""
		return any(self.flows[n] for n in (name, *(i["part"] for i in self.part(name).get("assembly", ()))))

	def opening(self, name, back=False):
		"""扉を開くアニメーション。open という名前のものを優先し、なければ先頭のものを使う。back なら、裏から開ける open_back を優先する。"""
		if (name, back) not in self.actions:
			animations = self.part(name)["animations"]
			found = [t.format.fill(self.store.load(t)) for t in (Target(self.set_name, "animations", a) for a in animations)]
			wanted = ("open_back", "open") if back else ("open",)
			self.actions[name, back] = next((a for w in wanted for a in found if a.get("action") == w), found[0] if found else None)
		return self.actions[name, back]

	def side(self, item, cell):
		"""マス cell が、扉の正面の側なら 1、裏の側なら -1。"""
		place = np.array([cell[0], 0, cell[1]]) * self.cell["size"]
		return -1 if item.matrix[:3, 2] @ (place - item.matrix[:3, 3]) < 0 else 1

	def clip(self, name, action=None):
		"""再生し続けるアニメーション。action を省くと、パーツの既定（idle）か、最初にループするもの。なければ None。"""
		if (name, action) not in self.clips:
			targets = [Target(self.set_name, "animations", a) for a in self.part(name)["animations"]]
			found = [t.format.fill(self.store.load(t)) for t in targets]
			idle = self.part(name).get("idle")
			self.clips[name, action] = next((a for a in found if a["loop"] and (a["id"] == idle if action is None and idle else action in (None, a.get("action", a["id"])))), None)
		return self.clips[name, action]

	def _fit(self, place, items, use):
		"""灯りや飾りを並べる。(Item, 再生するものの名前, パーティクルか) の一覧と、置き換えた床を除いた items を返す。"""
		size, out = self.cell["size"], []
		for f in place.fittings:
			name = use.get(f.slot)
			if not name:
				continue
			x, z = f.cell[0] * size, f.cell[1] * size
			if f.slot == "runeFloor":
				items = [i for i in items if not (i.cells == (f.cell,) and self.part(i.part)["kind"] == "floor")]
				at = placement((x, 0, z))
			elif f.side:
				(dx, dz), yaw = STEP[f.side], YAW[f.side]
				edge = np.array([x + dx * size / 2, 0, z + dz * size / 2])
				wall = next((self.part(i.part) for i in items if self.part(i.part)["kind"] in ("wall", "doorWall") and np.allclose(i.matrix[:3, 3], edge) and np.allclose(i.matrix[:3, 2], (-dx, 0, -dz))), {})
				depth = wall.get("surface", wall.get("shape", {}).get("inset", 0.25)) + (0.01 if f.slot == "decal" else 0)
				at = placement(edge, (0, yaw, 0)) @ placement((f.x, f.y, depth), (0, 0, f.turn))
			elif f.slot == "decal":
				at = placement((x + f.x, 0.01, z + f.z), (0, f.turn, 0)) @ placement(angles=(-90, 0, 0))
			else:
				at = placement((x + f.x, 0, z + f.z), (0, f.turn, 0))
			if f.on:
				mounts = self.part(use[f.on[0]])["mounts"] if use.get(f.on[0]) else []
				at = at @ placement(next((m["position"] for m in mounts if m["id"] == f.on[1]), (0, 0, 0)))
			out.append((Item(name, at, 0.0, None, (f.cell,)), f.action, f.slot in formats.PARTICLES))
		return out, items

	def outline(self, kind, name):
		"""置物の、原点から見た頂点。"""
		if (kind, name) not in self.outlines:
			value = self.part(name) if kind == "parts" else self.particle(name)
			self.outlines[kind, name] = trial.bounds(kind, value, lambda one: self.part(one) and self.meshes[one])
		return self.outlines[kind, name]

	def _arranged(self, view):
		"""並べたパーツと、試し置きの計算に使う壁と柱。"""
		place, layout = MAPS[view["map"]], view["layout"]
		self.cell, use = self.assignment(view)
		size, height = self.cell["size"], self.cell["height"]
		items = arrange(place.grid, use, size, height, layout["seed"], layout["pillars"], layout["pillarRatio"], has_ceiling(view), layout["tiers"], place.objects, place.openings)
		opened = set(door_places(view["openDoors"]))
		closed = frozenset(k for k, kind in place.grid.edges.items() if kind == "door" and k not in opened and not layout["doorsOpen"])
		room = trial.Room(place.grid, size, height, has_ceiling(view), closed)
		for item in items:
			room.add(item, self.part(item.part))
		return items, room

	def locate(self, view, target, aspect, on=None):
		"""試し置きの場所を決め、(trial の値, 動かす視点か None, 全体が収まるか) を返す。view は check_view の値。"""
		_, room = self._arranged(view)
		one = trial.thing(self, target, on)
		cell, side, stand, whole = trial.locate(room, one, view["camera"], *camera_state(view), aspect)
		return {"target": target, "on": one.rule["on"], "cell": list(cell), "side": side, "offset": [0, 0, 0], "turn": 0}, stand, whole

	def _tried(self, view):
		"""試し置きのものを、(Item, 再生するものの名前, パーティクルか) の一覧にする。置けないときは、知らせて置かない。"""
		self.placed, value = (), view.get("trial")
		if not value:
			return []
		try:
			one = trial.thing(self, value["target"], value["on"])
		except ToolError as e:
			self.warnings.append({"code": "trial", "target": self.set_name, "message": f"試し置きを表示できません: {e.message}"})
			return []
		cells = self.room.touching(one.root.rule, tuple(value["cell"])) or (tuple(value["cell"]),)
		self.placed = tuple((t, Item(t.name, np.eye(4), 0.0, None, cells)) for t in trial.chain(one))
		return [(item, None, t.kind == "particles") for t, item in self.placed]

	def _settle(self, view):
		"""試し置きのものを、今の位置に動かす。並べ直さずに済むよう、行列だけを変える。"""
		if self.placed:
			value = view["trial"]
			for one, item in self.placed:
				item.matrix[:] = self.room.matrix(one, tuple(value["cell"]), value["side"], value["offset"], value["turn"])

	def eye(self, view, aspect, back=0.0, at=None):
		"""画面の位置と、置いた場所を対応させる視点。"""
		return trial.Eye.of(self.room, view["camera"], *(at or camera_state(view)), aspect, back)

	def holding(self, view, eye, spot, slack):
		"""画面の位置 spot に、試し置きのものがあるか。spot は画面の中央を 0、端を 1 とする。slack は、外側でも含める幅。"""
		for one, item in self.placed:
			spots, depth = eye.project(trial.transform(item.matrix, one.points))
			spots = spots[depth > 0.05]
			if len(spots) and (spots.min(axis=0) - slack <= spot).all() and (spots.max(axis=0) + slack >= spot).all():
				return trial.shown(self.room, eye, one, item.matrix, item.cells)
		return False

	def dragged(self, view, eye, start, offset, shift):
		"""画面の上で shift だけ動かしたときの、試し置きの offset。付いている面に沿って動かす。start は動かし始めの offset。"""
		value = view["trial"]
		return trial.slide(self.room, self.placed[-1][0].root, eye, tuple(value["cell"]), value["side"], start, offset, shift)

	def notes(self, view):
		"""試し置きの、今の場所で気を付けること。(code, 文) の一覧。描いた後に使う。"""
		if not self.placed or "trial" not in view:
			return []
		value = view["trial"]
		return trial.notes(self.room, self.placed[-1][0], tuple(value["cell"]), value["side"], value["offset"], value["turn"])

	def _build(self, view):
		place = MAPS[view["map"]]
		items, self.room = self._arranged(view)
		base = self.store.load(Target(self.set_name)).get("preview", {})
		fittings, items = self._fit(place, items, {**base, **view["use"]})
		tried = self._tried(view)
		if self.placed and self.placed[0][0].rule.get("align") != "pillar":
			# 重ならないよう、同じマスに固定で置くものを隠す
			spots = {i.cells for _, i in self.placed}
			items = [i for i in items if not (i.cells in spots and self.part(i.part)["kind"] == "object")]
			fittings = [f for f in fittings if f[0].cells not in spots or not f[2] and self.part(f[0].part)["kind"] == "floor"]
		self._settle(view)
		loose = {id(i) for i, *_ in tried}
		self.static, self.doors, self.moving = [], [], []
		self.lights, self.clouds, count = [], [], {}
		for item, action, airy in [*((i, None, False) for i in items), *fittings, *tried]:
			spot = item.cells[0]
			seed = motion.place(*spot, 10 + count.get(spot, 0))
			if airy:
				count[spot] = count.get(spot, 0) + 1
				chosen = particle.behavior(self.particle(item.part), action)
				if chosen:
					self.clouds.append((item, chosen, seed))
					self.lights.extend((item, light, None, 0.0, seed) for light in chosen["lights"])
				continue
			if item.door:
				self.doors.append(item)
				continue
			clip, pieces = self.clip(item.part, action), self._pieces(item.part)
			phase = 0.0
			if clip and clip["stagger"]:
				phase = seed % 1000 / 1000 * clip["duration"]
				count[spot] = count.get(spot, 0) + 1
			for light in self.part(item.part)["lights"]:
				self.lights.append((item, light, clip, phase, seed))
			blend = any(self.finishes[n].alpha == "blend" for mesh, _ in pieces for n in self.names(mesh, 0, False).values())
			(self.moving if id(item) in loose or clip or blend or self._flows(item.part) else self.static).append((item, clip, phase))
		self.triangles = sum(m.triangles for i, *_ in (*self.static, *self.moving) for m, _ in self._pieces(i.part))
		self.pictures, self.closed = {}, None
		self.zones = {p: (_rgb(color, power), _rgb(color, power * 0.8)) for p, (color, power) in place.zones.items()}

	@property
	def playing(self):
		"""動き続けるものがあるか。草木の揺れは、動かないパーツとしてまとめて描いていても、動き続ける。"""
		return self.groups is not None and bool((self.fall or self.clouds or any(clip or self._flows(item.part) or any("sway" in i for i in self.part(item.part).get("assembly", ())) for item, clip, _ in (*self.static, *self.moving)) or any("flicker" in light for _, light, *_ in self.lights)))

	def _look(self, item):
		"""置いたものに当たる光を決める (届く点光源の番号, 環境光)。"""
		zone = next((self.zones[p] for p in item.cells if p in self.zones), None) if len(item.cells) == 1 else None
		return frozenset(i for i, cells in enumerate(self.reach) if not cells.isdisjoint(item.cells)), zone

	def _light(self, view, closed):
		"""閉じている扉に合わせて、光の届くマスを求め、動かないパーツを、当たる光ごとにまとめる。板と揺れる部品は、同じ形と画像のものを 1 度に描けるよう、行を求めておく。"""
		grid, variants = MAPS[view["map"]].grid, view["layout"]["variants"]
		self.reach = [grid.lit(*item.cells[0], light["range"], self.cell["size"], closed) for item, light, *_ in self.lights]
		groups, fields = {}, {}
		for item, *_ in self.static:
			look = self._look(item)
			for node, (mesh, m) in zip(self.part(item.part).get("assembly") or [None], self._pieces(item.part)):
				names, matrix = self.names(mesh, item.pick, variants), item.matrix @ m
				if boards.special(node):
					data, top = self._planted(node["part"])
					fields.setdefault((id(data), tuple(names.items()), look), (data, names, []))[2].append(boards.row(matrix, node, top))
				else:
					groups.setdefault(look, []).append((mesh, matrix, names))
		self.planted = [(data, np.array(rows), names, look) for (*_, look), (data, names, rows) in fields.items()]
		self.groups = [(self.renderer.bake(v), k) for k, v in groups.items()]
		self.closed = closed

	def _model(self, name):
		"""描画用に 1 度だけ載せたモデル。"""
		if name not in self.models:
			self.models[name] = self.renderer.upload(self.meshes[name])
		return self.models[name]

	def _posed(self, item, change, pictures, variants, look):
		"""動くパーツを、描画に渡す形にする。"""
		part = self.part(item.part)
		for node in part.get("assembly") or [None]:
			name, state = node["part"] if node else item.part, change.get(node["node"], {}) if node else {}
			if not state.get("visible", True):
				continue
			child = self.part(name)
			used = {m: pictures[k] for m, k in self.names(self.meshes[name], item.pick, variants).items()}
			used.update({child["materials"][slot]: pictures[texture] for slot, texture in state.get("material", {}).items()})
			matrix, used = item.matrix @ (motion.node_matrix(node, state) if node else np.eye(4)), flowing(used, self.flows[name])
			if boards.special(node):
				data, top = self._planted(name)
				self.fields.append((data, boards.row(matrix, node, top)[None], used, look))
			else:
				yield self._model(name), matrix, used, look

	def _sprites(self, time, sharp, light, seen):
		"""粒子を、同じ挙動ごとにまとめて計算する。"""
		if not self.clouds:
			return None
		names = list(dict.fromkeys(t for _, action, _ in self.clouds for e in action["emitters"] for t in e["textures"]))
		key = tuple(names), sharp
		if key not in self.sheets:
			self.sheets[key] = self.renderer.sheet([self.textures[self.variants[n][0]][0] for n in names], sharp)
		groups, layers = {}, {n: i for i, n in enumerate(names)}
		for item, action, seed in self.clouds:
			groups.setdefault((item.part, action["name"]), []).append((item, action, seed, seen(self._look(item))))
		rows = []
		for members in groups.values():
			ambient = [np.multiply(light.sun[1], 0.6) + np.add(*((look.ambient_up, look.ambient_down) if look.ambient_up is not None else (light.ambient_up, light.ambient_down))) / 2 for *_, look in members]
			rows.append(particle.sprites(members[0][1], time, [m[0].matrix for m in members], [m[2] for m in members], layers, ambient, [m[3].lamps for m in members]))
		return self.sheets[key], np.concatenate(rows)

	def _fallen(self, names):
		"""降らせる絵をまとめたものと、その枚数。使えるものがなければ None。"""
		names = tuple(names)
		if names not in self.fallen:
			found = []
			for name in names:
				if self.store.exists(Target(self.set_name, "textures", name)):
					found.append(self.textures[self._textures(name)[0]][0])
				else:
					self.warnings.append({"code": "screen_missing", "target": self.set_name, "message": f"画面に降らせる絵 {name} が見つかりません"})
			self.fallen[names] = (self.renderer.sheet(found), len(found)) if found else None
		return self.fallen[names]

	def _overlay(self, view, light, spot, cell, yaw, pitch, time, part):
		"""画面の最も手前に重ねる粒。明るさは、いるマスに合わせる。spot は、いるマスに当たる光。

		手順の参考: DungeonFloorMaster dungeon_floor_master/preview/scene.py の _screen。変更点: 環境を 1 つだけ使うため、入れ替えの途中を扱わない。
		"""
		sheet = self._fallen(self.fall["texture"]) if self.fall else None
		if sheet is None:
			return None
		up, down = (light.ambient_up, light.ambient_down) if spot.ambient_up is None else (spot.ambient_up, spot.ambient_down)
		around = np.add(up, down) / 2 + np.multiply(light.color, 0.4) + (0 if has_ceiling(view) else np.multiply(light.sun[1], 0.7))
		for i, lamp in enumerate(light.lamps):
			if spot.lamps >> i & 1:
				near = np.linalg.norm(np.subtract(lamp.position, light.position)) / lamp.range
				around = around + np.multiply(lamp.color, 0.3 * max(0.0, 1 - near ** 4) ** 2 / (1 + 10 * near * near))
		size, aspect = self.cell["size"], self.renderer.size[0] / self.renderer.size[1]
		if part:
			aspect *= part[3] / part[2]
		step = None if self.last is None else max(0.0, time - self.last)
		self.last = time
		rows = self.overlay.rows({**self.fall, "color": _rgb(self.fall["color"])}, time, aspect, yaw, pitch, (cell[0] * size, -cell[1] * size), around, 1.0, sheet[1], step)
		if part:
			# 位置と大きさは、画面の高さの半分を 1 とする
			rows[:, 0] -= (2 * part[0] + part[2] - 1) * aspect
			rows[:, 1] -= 1 - 2 * part[1] - part[3]
			rows[:, :4] /= part[3]
		return sheet[0], rows, self.overlay.light

	def draw(self, view, openness=None, eye=None, time=0.0, part=None, back=0.0, output=None):
		"""openness は扉の境界 → 開き具合（0～1。裏から開けた扉は負）。eye は (マス, 向き, 上下) で、移動の途中の値も使える。time は再生の時刻（秒）。

		part は、画像の一部を拡大して描くときの (左, 上, 幅, 高さ)。画像の全体を 1 とする。
		back は、カメラを視線の反対へ下げる長さ（m）。光の位置と、灯りの選び方は変えない。
		output は、画面に直接描くときの描画先の番号。省くと、画像を返す。
		view は、check_view の値なら、セットの環境を重ねて使う。dressed の値なら、そのまま使う。
		"""
		view = view if "fall" in view else self.dress(view)
		self.fall = view["fall"]
		tried = view.get("trial")
		key = jsonio.dumps({**{k: view[k] for k in ("map", "use", "layout")}, "trial": tried and [tried[k] for k in ("target", "on", "cell")]})
		if key != self.key:
			self.warnings.clear()
			self._build(view)
			self.key = key
		self._settle(view)
		sharp, layout = view["texture"]["sharp"], view["layout"]
		opened = door_places(view["openDoors"])
		amounts = {i.door: (openness or {}).get(i.door, self.side(i, opened[i.door][:2]) if i.door in opened else 1.0 if layout["doorsOpen"] else 0.0) for i in self.doors}
		for item in self.doors:
			for mesh, _ in self._pieces(item.part):
				self.names(mesh, 0, False)
		# 少しでも開いた扉は、光を通す
		closed = frozenset(k for k, v in amounts.items() if not v)
		if closed != self.closed:
			self._light(view, closed)
		for name, pair in self.textures.items():
			if (name, sharp) not in self.pictures:
				self.pictures[name, sharp] = (*(self.renderer.texture(p, sharp, tile=name in self.tiled) for p in pair), self.finishes[name])
		pictures = {n: p for (n, s), p in self.pictures.items() if s == sharp}
		cell, yaw, pitch = eye or camera_state(view)
		camera = view["camera"]
		at, look, ahead, right = viewpoint(*cell, yaw, pitch, self.cell["size"], camera["height"], camera["back"])
		light, background, sky, tone = lighting(view, look, ahead, right, at)
		if isinstance(sky, dict):
			sky = air.sky(sky, light.fog_color, view.get("distance") or min(light.fog[1], air.FAR), self._picture)
		# 視点に近いものから、計算できる数だけを使う
		near = sorted(range(len(self.lights)), key=lambda i: np.linalg.norm(self.lights[i][0].matrix[:3, 3] - at))[:LAMPS]
		for i in near:
			item, lamp, clip, phase, seed = self.lights[i]
			change = motion.pose(clip, time + phase).get(lamp["name"]) if clip else None
			light.lamps.append(Lamp((item.matrix @ [*lamp["position"], 1])[:3], *particle.lamp(lamp, time, seed, change)))

		def seen(key):
			lamps, zone = key
			return Look(*(zone or (None, None)), sum(1 << k for k, i in enumerate(near) if i in lamps))
		self.fields = [(data, rows, {m: pictures[n] for m, n in names.items()}, seen(key)) for data, rows, names, key in self.planted]
		groups = [(baked, np.eye(4), pictures, seen(key)) for baked, key in self.groups]
		for item, clip, phase in self.moving:
			groups += self._posed(item, motion.pose(clip, time + phase) if clip else {}, pictures, layout["variants"], seen(self._look(item)))
		for item in self.doors:
			amount = amounts[item.door]
			action = self.opening(item.part, amount < 0)
			groups += self._posed(item, motion.pose({**action, "loop": False}, action["duration"] * abs(amount)) if action else {}, pictures, layout["variants"], seen(self._look(item)))
		# 移動の途中では、近いほうのマスに当たる光を使う
		stand = tuple(round(v) for v in cell)
		zone = self.zones.get(stand)
		spot = Look(*(zone or (None, None)), sum(1 << k for k, i in enumerate(near) if stand in self.reach[i]))
		fall = self._overlay(view, light, spot, cell, yaw, pitch, time, part)
		lens = Camera(at - look * back, look, camera["fov"])
		distance = view.get("distance")
		if part or distance:
			part = part or (0, 0, 1, 1)
			lens = Lens.of(lens, part, self.renderer.size[0] / self.renderer.size[1] * part[3] / part[2], distance + back if distance else air.FAR)
		return self.renderer.draw(groups, lens, light, background, view["texture"]["normal"], sky, sprites=self._sprites(time, sharp, light, seen), tone=tone, time=time, fields=self.fields, overlay=fall, output=output)


def shows(key, view, slot):
	"""フロアのタイプ key に、割り当ての枠 slot を使う場所があるか。"""
	place = MAPS[key]
	edges = {place.grid.edge(*cell, side) for cell in place.grid.cells for side in SIDES}
	openings = {"upperWall": place.openings.shafts, "bridge": place.openings.bridges, "grate": place.openings.grates, "stairsUp": place.openings.stairs_up, "stairsDown": place.openings.stairs_down}
	if slot in openings:
		return bool(openings[slot])
	if slot in (*formats.DECOR, *formats.PARTICLES):
		return any(f.slot == slot for f in place.fittings)
	return {"objects": bool(place.objects), "door": "door" in edges, "doorWall": "door" in edges, "openingArch": "arch" in edges,
		"ceiling": has_ceiling({**view, "map": key})}.get(slot, True)


def merge(base, change):
	"""表示設定に、一部の項目を重ねる。"""
	out = copy.deepcopy(base)
	for k, v in change.items():
		out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else copy.deepcopy(v)
	return out
