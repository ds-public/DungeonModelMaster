"""パーティクル単体の、確認用の画像。松明の台座などのパーツと重ねても描ける。"""

import numpy as np
from dungeon_kit import particle
from dungeon_kit.render import Renderer
from PIL import Image

from ..assets import links
from ..assets.store import Target
from ..errors import ToolError
from ..texture import images
from .parts import Model

BACKGROUNDS = {"dark": (0.03, 0.03, 0.035), "gray": (0.13, 0.14, 0.16), "light": (0.55, 0.57, 0.6)}


def load(store, target):
	"""参照が揃っているパーティクルを、既定値を補って返す。"""
	value = store.load(target)
	issues = links.check(store, target, value)
	if issues:
		raise ToolError("reference_invalid", "参照に誤りがあるため、表示できません", str(target), issues)
	return target.format.fill(value)


def textures(value):
	"""使う絵の名前。並べた順を、絵の番号とする。"""
	return list(dict.fromkeys(t for b in value["behaviors"] for e in b["emitters"] for t in e["textures"]))


def bounds(value):
	"""すべての挙動の粒子が通る範囲。粒子がなければ、原点の周りとする。"""
	found = [b for b in map(particle.bounds, value["behaviors"]) if b is not None]
	return (np.min([f[0] for f in found], axis=0), np.max([f[1] for f in found], axis=0)) if found else (np.full(3, -0.25), np.full(3, 0.25))


def choose(value, name, label):
	"""名前の挙動。省くと先頭。"""
	found = particle.behavior(value, name)
	if found is None:
		raise ToolError("not_found", f"挙動 {name} はありません（{'、'.join(b['name'] for b in value['behaviors'])}）", label)
	return found


class Effect(Model):
	"""パーティクルの表示。behavior を変えると、挙動が切り替わる。"""

	def __init__(self, renderer, store, target, on=None):
		"""on は (重ねて描くパーツの名前, 取り付け位置の名前)。取り付け位置が空なら、パーツの原点とする。"""
		self.value, self.behavior, self.count = load(store, target), None, 0
		self.label, self.origin, base = str(target), np.zeros(3), None
		if on:
			base = Model.from_store(renderer, store, Target(target.set, "parts", on[0]))
			mounts = {m["id"]: m["position"] for m in store.load(Target(target.set, "parts", on[0])).get("mounts", [])}
			if on[1]:
				if on[1] not in mounts:
					raise ToolError("not_found", f"取り付け位置 {on[1]} はありません（{'、'.join(mounts) or 'なし'}）", f"{target.set}/parts/{on[0]}")
				self.origin = np.array(mounts[on[1]], float)
		names = textures(self.value)
		self.layers = {n: i for i, n in enumerate(names)}
		self.images = [Image.fromarray(images.to_bytes(images.load(store, Target(target.set, "textures", n)))) for n in names]
		self.sheets = {}
		low, high = bounds(self.value)
		super().__init__(renderer, *((base.pieces, base.pictures, base.lights, base.slots) if base else ([], {})), extra=np.array([low, high]) + self.origin)
		# 端まで届く粒子は少なく、薄いため、中ほどを大きく見せる
		self.radius *= 0.6
		self.base_lights = self.lights

	def draw(self, *args, **options):
		action = choose(self.value, self.behavior, self.label)
		self.lights = [*self.base_lights, *({**v, "position": (np.add(v["position"], self.origin)).tolist()} for v in action["lights"])]
		return super().draw(*args, **options)

	def _sprites(self, time, sharp, light):
		if not self.images:
			return None
		if sharp not in self.sheets:
			self.sheets[sharp] = self.renderer.sheet(self.images, sharp)
		matrix = np.eye(4)
		matrix[:3, 3] = self.origin
		ambient = np.add(light.ambient_up, light.ambient_down) / 2
		rows = particle.sprites(choose(self.value, self.behavior, self.label), time, [matrix], [0], self.layers, [ambient], [(1 << len(light.lamps)) - 1])
		self.count = len(rows)
		return self.sheets[sharp], rows


def picture(store, target, behavior=None, times=(1.0,), on=None, size=768, yaw=30.0, pitch=10.0, background="dark"):
	"""指定した時刻の画像を、左上から順に並べる。"""
	with Renderer((size, size)) as renderer:
		model = Effect(renderer, store, target, on)
		model.behavior = behavior
		shots = [model.draw(yaw, pitch, time=t, background=BACKGROUNDS[background]) for t in times]
		return images.grid(shots, min(4, len(shots))) if len(shots) > 1 else shots[0]
