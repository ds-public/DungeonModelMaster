"""保存されているパーツから、形状と確認用の画像を作る。"""

import numpy as np
from dungeon_kit import animation as motion
from dungeon_kit import boards, catalog
from dungeon_kit import model as models
from dungeon_kit.mesh import problems
from dungeon_kit import particle
from dungeon_kit.render import PLAIN, Camera, Finish, Lamp, Lighting, Renderer, flowing
from PIL import Image

from ..assets import jsonio, links
from ..assets.store import Target
from ..errors import ToolError
from ..texture import images
from . import build


def load(store, target):
	"""参照が揃っているパーツを、既定値を補って返す。"""
	value = store.load(target)
	issues = links.check(store, target, value)
	if issues:
		raise ToolError("reference_invalid", "参照に誤りがあるため、形状を作れません", str(target), issues)
	return target.format.fill(value)


def make(store, target):
	"""shape を持つパーツの形状。"""
	part = load(store, target)
	sizes = {}
	for name in part["materials"].values():
		texture = Target(target.set, "textures", name)
		sizes[name] = texture.format.fill(store.load(texture))["size"]
	try:
		return build(target.name, part, sizes)
	except ToolError as e:
		e.target = e.target or str(target)
		raise


def check(store, target):
	"""形状の誤りを validate と同じ形で返す。"""
	if "shape" not in store.load(target):
		return []
	try:
		return [{"code": "shape", "path": "shape", "message": m} for m in problems(make(store, target))]
	except ToolError as e:
		return e.issues or [{"code": e.code, "path": "shape", "message": e.message}]


def finish(texture):
	"""テクスチャの設定から、材質の見え方を決める。"""
	return Finish(texture.get("alpha", {}).get("mode", ""), texture["glow"])


def flow(store, target, part):
	"""パーツの流れる絵。材質名 → 1 秒に絵の何枚分だけ動くか。"""
	if not part.get("flow"):
		return {}
	sizes = {}
	for slot in part["flow"]:
		texture = Target(target.set, "textures", part["materials"][slot])
		sizes[texture.name] = texture.format.fill(store.load(texture))["size"]
	return catalog.flow({"slots": part["materials"], "flow": part["flow"]}, sizes)


def idle(store, target):
	"""パーツの既定の動き。なければ None。"""
	name = store.load(target).get("idle")
	source = name and Target(target.set, "animations", name)
	return source.format.fill(store.load(source)) if source and store.exists(source) else None


def lively(store, target):
	"""何も指定しなくても動くパーツか。流れる絵か、既定の動きを持つもの。"""
	part = store.load(target)
	children = (Target(target.set, "parts", i.get("part", "")) for i in part.get("assembly", ()))
	return bool(part.get("idle") or part.get("flow") or any("sway" in i for i in part.get("assembly", ())) or any(store.exists(t) and store.load(t).get("flow") for t in children))


def replaced(textures, slots, change):
	"""アニメーションで切り替えた材質を反映した、材質名 → テクスチャ。"""
	return {**textures, **{slots[slot]: textures[name] for slot, name in change.items()}} if change else textures


def switched(store, target, part):
	"""アニメーションで切り替えるテクスチャの名前。"""
	found = [store.load(Target(target.set, "animations", a)) for a in part["animations"]]
	return {k["value"] for a in found for t in a["tracks"] if t["property"] == "material" for k in t["keys"]}


class Model:
	"""パーツ単体の表示。GUI では、向きを変えながら描き続ける。"""

	def __init__(self, renderer, pieces, pictures, lights=(), slots=None, extra=(), flows=None):
		"""pieces は (組み立ての項目か None, Mesh) の一覧、pictures は 材質名 → (色と法線の Pillow の画像, Finish)。

		lights は点光源、slots は部品ごとの、材質の枠 → 材質名。extra は、モデルのほかに画面に収める点。
		flows は pieces と同じ順の、材質名 → 流れる速さ。
		"""
		self.renderer, self.pieces, self.pictures, self.lights, self.slots = renderer, pieces, pictures, lights, slots or {}
		self.flows = flows or [{}] * len(pieces)
		self.camera = None		# 最後に描いたときのもの
		self.uploaded = [(renderer.plant if boards.special(i) else renderer.upload)(m) for i, m in pieces]
		self.textures = {}
		points = np.concatenate([boards.reach(m.position, t, i) for (i, m), t in zip(pieces, self.matrices())] + [np.reshape(extra, (-1, 3))])
		self.low, self.high = points.min(0), points.max(0)
		self.center, self.radius = (self.low + self.high) / 2, max(np.linalg.norm(self.high - self.low) / 2, 0.05)
		self.triangles = sum(m.triangles for _, m in pieces)
		# 下だけを向いた面（天井）は、見上げないと映らない
		self.pitch = -35.0 if pieces and all((m.normal[:, 1] < 0.1).all() and (m.normal[:, 1] < -0.5).any() for _, m in pieces) else 15.0

	@classmethod
	def from_store(cls, renderer, store, target):
		part = load(store, target)
		if "shape" in part:
			pieces, slots, sources = [(None, make(store, target))], {}, [target]
		else:
			pieces = [(i, make(store, Target(target.set, "parts", i["part"]))) for i in part["assembly"]]
			sources = [Target(target.set, "parts", i["part"]) for i in part["assembly"]]
			slots = {i["node"]: store.load(Target(target.set, "parts", i["part"])).get("materials", {}) for i in part["assembly"]}
		pictures = {}
		for name in {n for _, m in pieces for n in m.materials} | switched(store, target, part):
			source = Target(target.set, "textures", name)
			layers = images.load(store, source), images.load(store, source, layer="normal") * 0.5 + 0.5
			pictures[name] = tuple(Image.fromarray(images.to_bytes(a)) for a in layers), finish(source.format.fill(store.load(source)))
		return cls(renderer, pieces, pictures, part["lights"], slots, flows=[flow(store, t, store.load(t)) for t in sources])

	@classmethod
	def from_output(cls, renderer, folder, name):
		"""書き出したモデルとテクスチャを読み直す。"""
		try:
			value = catalog.load(folder)
			found = {p["id"]: p for p in value["parts"]}
			if name not in found:
				raise ToolError("not_exported", "まだ書き出していません", name)
			items = [(i, found[i["part"]]) for i in found[name]["assembly"]] if "assembly" in found[name] else [(None, found[name])]
			pieces = [(i, models.load(folder / p["mesh"])) for i, p in items]
			materials = {m["id"]: m for m in value["materials"]}
			tracks = [t for a in found[name].get("animations", []) for t in jsonio.load(folder / a["file"])["tracks"] if t["property"] == "material"]
			pictures = {}
			for material in {n for _, m in pieces for n in m.materials} | {k["value"] for t in tracks for k in t["keys"]}:
				one = materials[material]
				pictures[material] = tuple(Image.open(folder / one[k]) for k in ("color", "normal")), Finish(one.get("alpha", ""), one.get("glow", 0.0))
			slots = {i["node"]: p["slots"] for i, p in items if i}
			flows = [catalog.flow(p, {n: m["size"] for n, m in materials.items()}) for _, p in items]
		except (OSError, KeyError, catalog.CatalogError, models.ModelError) as e:
			raise ToolError("not_exported", f"書き出した内容を読めません: {e}", name) from e
		return cls(renderer, pieces, pictures, found[name].get("lights", ()), slots, flows=flows)

	def matrices(self, change=None):
		"""change はアニメーションの pose。"""
		return [np.eye(4) if item is None else motion.node_matrix(item, (change or {}).get(item["node"])) for item, _ in self.pieces]

	def _textures(self, sharp):
		if sharp not in self.textures:
			tiled = {m for f in self.flows for m in f}
			self.textures[sharp] = {n: (*(self.renderer.texture(p, sharp, tile=n in tiled) for p in pair), look) for n, (pair, look) in self.pictures.items()}
		return self.textures[sharp]

	def draw(self, yaw, pitch, zoom=1.0, shift=(0.0, 0.0), bumps=True, sharp=False, wire=False, grid=False, change=None, time=0.0, background=(0.13, 0.14, 0.16)):
		"""zoom は拡大率、shift は画面の右と上へずらす量（m）、time は灯りの揺らぎと粒子の時刻（秒）。"""
		a, p = np.radians(yaw), np.radians(pitch)
		look = -np.array([np.sin(a) * np.cos(p), np.sin(p), np.cos(a) * np.cos(p)])
		right, up, _ = Camera(self.center, look).axes()
		center = self.center - right * shift[0] - up * shift[1]
		# 横長の画面では高さに、縦長の画面では幅に収める
		narrow = min(1.0, self.renderer.size[0] / self.renderer.size[1])
		distance = self.radius / np.sin(np.arctan(np.tan(np.radians(17.5)) * narrow)) / zoom
		camera = self.camera = Camera(center - look * distance, look, 35.0)
		lamp = self.center - look * self.radius * 1.6 + right * self.radius * 1.1 + up * self.radius * 1.3
		light = Lighting(lamp, (2.2, 2.0, 1.65), self.radius * 2.4, look, ambient_up=(0.36, 0.40, 0.46), ambient_down=(0.26, 0.26, 0.24))
		textures = self._textures(sharp)
		change = change or {}
		light.lamps = [Lamp(np.array(v["position"], float), *particle.lamp(v, time, 0, change.get(v["name"]))) for v in self.lights]
		items, fields = [], []
		for (item, mesh), u, t, f in zip(self.pieces, self.uploaded, self.matrices(change), self.flows):
			state = change.get(item["node"], {}) if item else {}
			if state.get("visible", True):
				used = flowing(replaced(textures, self.slots.get(item["node"]) if item else None, state.get("material")), f)
				if boards.special(item):
					fields.append((u, boards.row(t, item, boards.tall(mesh.position))[None], used, PLAIN))
				else:
					items.append((u, t, used))
		return self.renderer.draw(items, camera, light, background, bumps, wire=wire, lines=self._grid() if grid else None, sprites=self._sprites(time, sharp, light), time=time, fields=fields)

	def _sprites(self, time, sharp, light):
		"""重ねて描く粒子。派生側で用意する。"""
		return None

	def _grid(self):
		"""床の高さに置く 1 m の格子。原点を通る線だけ色を変える。"""
		reach = int(np.ceil(max(abs(self.low[[0, 2]]).max(), abs(self.high[[0, 2]]).max()))) + 1
		rows = []
		for i in range(-reach, reach + 1):
			for a, b, tint in (((i, 0, -reach), (i, 0, reach), (0.25, 0.4, 0.7)), ((-reach, 0, i), (reach, 0, i), (0.7, 0.3, 0.3))):
				tint = tint if i == 0 else (0.28, 0.3, 0.33)
				rows += [(*a, *tint), (*b, *tint)]
		return np.array(rows, float)


def picture(store, target, angles=1, size=768, yaw=30.0, pitch=15.0, bumps=True, sharp=False, change=None, time=0.0):
	"""周囲から見た画像を横に並べる。壁とデカールは片面しかないため、表側だけを左右に振って見る。"""
	single = angles > 1 and store.load(target).get("kind") in ("wall", "doorWall", "decal")
	turns = [120 * i / (angles - 1) - 60 if single else yaw + 360 / angles * i for i in range(angles)]
	with Renderer((size, size)) as renderer:
		model = Model.from_store(renderer, store, target)
		return images.join([model.draw(turn, pitch, bumps=bumps, sharp=sharp, change=change, time=time) for turn in turns])
