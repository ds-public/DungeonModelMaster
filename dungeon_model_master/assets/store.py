"""制作データの場所と読み込み。対象は「セット」または「セット/種類/名前」で表す。"""

import hashlib
import math
import re
from dataclasses import dataclass

from dungeon_kit import catalog, particle

from ..errors import ToolError
from . import environments, fields, formats, jsonio
from .places import SET, STATE, set_file


@dataclass(frozen=True)
class Target:
	set: str
	kind: str = "sets"
	name: str = ""

	def __str__(self):
		return self.set if self.kind == "sets" else f"{self.set}/{self.kind}/{self.name}"

	@property
	def label(self):
		return self.name or self.set

	@property
	def key(self):
		"""識別名を書く項目。セット、テクスチャ、パーツ、パーティクルの name は、表示用の名前になる。"""
		return "id" if self.kind in ("sets", "textures", "parts", "particles") else "name"

	@property
	def format(self):
		return formats.SET if self.kind == "sets" else formats.KINDS[self.kind][0]


def check_name(name, target):
	issues = []
	fields.Name().check(name, (), issues)
	if issues:
		raise ToolError("name_invalid", issues[0]["message"], target)


def parse_target(text):
	parts = text.split("/")
	if len(parts) not in (1, 3):
		raise ToolError("target_invalid", "対象は「セット」か「セット/種類/名前」で指定してください", text)
	check_name(parts[0], text)
	if len(parts) == 1:
		return Target(parts[0])
	if parts[1] not in formats.KINDS:
		raise ToolError("target_invalid", f"種類は {'、'.join(formats.KINDS)} のどれかです", text)
	check_name(parts[2], text)
	return Target(*parts)


def upgrade(target, value):
	"""以前の項目名を、今の項目名に直す。セットの説明は、description に書いていた。"""
	if target.key != "id" or not isinstance(value, dict):
		return value
	value = catalog.upgrade(value)
	if target.kind == "sets" and "description" in value and "memo" not in value:
		value = {"memo" if k == "description" else k: v for k, v in value.items()}
	return value


class Store:
	def __init__(self, root):
		self.root = root.resolve()
		if not self.root.is_dir():
			raise ToolError("root_missing", "プロジェクトのフォルダがありません", str(root))
		self.assets = self.root / "assets"
		# 一度作った画像の置き場所。過去の状態を再現するときは、元のプロジェクトのものを使う
		self.cache = self.root / STATE / "cache"

	def path(self, target):
		folder = self.assets / target.set
		if target.kind == "sets":
			return folder / set_file(target.set)
		_, sub, suffix = formats.KINDS[target.kind]
		return folder / sub / f"{target.name}{suffix}"

	def edits_paths(self, target):
		"""テクスチャの手直し。色違いの分は {名前}.{色違いの名前}.edits.json に置く。"""
		pattern = re.compile(re.escape(target.name) + r"(\.[a-z0-9_]+)?\.edits\.json")
		folder = self.assets / target.set / "textures"
		return sorted(p for p in folder.glob("*.edits.json") if pattern.fullmatch(p.name)) if folder.is_dir() else []

	def source_path(self, target, suffix):
		"""取り込んだ元の画像。"""
		return self.assets / target.set / "textures" / f"{target.name}.source.{suffix}"

	def source_paths(self, target):
		return [p for p in (self.source_path(target, s) for s in formats.IMAGES) if p.is_file()]

	def source_problem(self, target, pattern):
		"""取り込んだ画像の誤りを、(コード, 説明) で返す。なければ None。"""
		path = self.source_path(target, pattern["format"])
		if not path.is_file():
			return "source_missing", f"元の画像 {path.name} がありません。dmm texture import で取り込んでください"
		if hashlib.sha256(path.read_bytes()).hexdigest() != pattern["hash"]:
			return "source_changed", f"元の画像 {path.name} が、取り込んだときから変わっています。dmm texture import で取り込み直してください"
		return None

	def exists(self, target):
		return self.path(target).is_file()

	def sets(self):
		if not self.assets.is_dir():
			return []
		return sorted(p.parent.name for p in self.assets.glob(f"*/*{SET}") if p.name == set_file(p.parent.name) and fields.NAME.fullmatch(p.parent.name))

	def files(self, set_name, kind):
		"""フォルダにあるすべての名前。セットが参照していないものも含む。"""
		_, sub, suffix = formats.KINDS[kind]
		found = (p.name[:-len(suffix)] for p in (self.assets / set_name / sub).glob(f"*{suffix}"))
		return sorted(n for n in found if fields.NAME.fullmatch(n))

	def listed(self, set_name):
		"""{id}.set.json の、参照しているものの一覧 {種類: 名前}。一覧のない以前のセットと、読めないセットでは None。"""
		try:
			value = self.read(Target(set_name))
		except ToolError:
			return None
		found = value.get("assets") if isinstance(value, dict) else None
		return {k: [n for n in v if isinstance(n, str)] for k in formats.LISTED if isinstance(v := found.get(k, []), list)} if isinstance(found, dict) else None

	def names(self, set_name, kind):
		"""セットが参照しているものの名前。"""
		found = self.files(set_name, kind)
		listed = self.listed(set_name) if kind in formats.LISTED else None
		return found if listed is None else [n for n in found if n in listed.get(kind, ())]

	def includes(self, target):
		"""ファイルがあり、セットが参照しているか。"""
		return self.exists(target) and (target.kind not in formats.LISTED or target.name in self.names(target.set, target.kind))

	def unlisted(self, set_name):
		"""フォルダにあるが、セットが参照していないもの。"""
		return [Target(set_name, k, n) for k in formats.LISTED for n in sorted({*self.files(set_name, k)} - {*self.names(set_name, k)})]

	def enroll(self, set_name, add=(), drop=()):
		"""参照の一覧に対象を加え、外す変更 {場所: 内容}。変わらなければ空。一覧のない以前のセットでは、今あるすべてから一覧を作る。"""
		target = Target(set_name)
		value, old = self.read(target), self.listed(set_name)
		if not isinstance(value, dict):
			raise ToolError("format_invalid", f"{set_file(set_name)} の内容を読めないため、参照の一覧を直せません", set_name)
		base = {k: self.files(set_name, k) for k in formats.LISTED} if old is None else old
		new = {k: sorted(({*base.get(k, ())} | {t.name for t in add if t.kind == k}) - {t.name for t in drop if t.kind == k}) for k in formats.LISTED}
		if old is not None and all(sorted(old.get(k, ())) == new[k] for k in formats.LISTED):
			return {}
		return {self.path(target): jsonio.dumps({**value, "assets": new}).encode("utf-8")}

	def targets(self, set_name):
		return [Target(set_name)] + [Target(set_name, k, n) for k in formats.KINDS for n in self.names(set_name, k)]

	def read(self, target):
		"""形式を調べずに読む。以前の項目名で書かれたセット、テクスチャ、パーツ、パーティクルは、今の項目名に直す。"""
		value = jsonio.load(self.path(target), str(target))
		return upgrade(target, value)

	def load(self, target):
		"""読み込み、形式が正しいことを確かめる。"""
		value = self.read(target)
		issues = check(target, value)
		if issues:
			raise ToolError("format_invalid", "形式の誤りがあります", str(target), issues)
		return value


def check(target, value):
	"""1 つのアセットの中だけで分かる誤りを返す。"""
	issues = []
	target.format.check(value, (), issues)
	if issues:
		return issues
	if value[target.key] != target.label:
		fields.problem(issues, "name_mismatch", (target.key,), f"ファイルの名前 {target.label} と一致していません")
	special = {"sets": _check_set, "textures": _check_texture, "parts": _check_part, "animations": _check_animation, "particles": _check_particle}.get(target.kind)
	if special:
		special(value, issues)
	return issues


def _check_set(value, issues):
	environments.check(environments.listed(value), issues)


def _check_texture(value, issues):
	full = formats.TEXTURE.fill(value)
	(w, h), (pw, ph) = full["size"], full["pixels"]
	if abs(w / h - pw / ph) > 1e-6 * (w / h):
		fields.problem(issues, "aspect", ("pixels",), "size と pixels の縦横比を揃えてください")
	art = full["paintPixels"]
	if art[0] % pw or art[1] % ph or art[0] // pw != art[1] // ph:
		fields.problem(issues, "paint_pixels", ("paintPixels",), f"pixels {pw}×{ph} の整数倍にしてください（現在 {art[0]}×{art[1]}）")
	seen = set()
	for i, v in enumerate(full["variants"]):
		if ("colorSeed" in v) == ("layoutSeed" in v):
			fields.problem(issues, "variant", ("variants", i), "colorSeed と layoutSeed のどちらか 1 つを指定してください")
		if v["name"] in seen:
			fields.problem(issues, "duplicate", ("variants", i, "name"), f"{v['name']} が重複しています")
		seen.add(v["name"])
	pattern = full["pattern"]
	if full.get("alpha", {}).get("shape") == "ornament" and pattern["kind"] != "ornament":
		fields.problem(issues, "alpha", ("alpha", "shape"), "ornament の切り抜きには、pattern.kind も ornament にしてください")
	if pattern["kind"] == "image":
		if full["variants"]:
			fields.problem(issues, "variant", ("variants",), "取り込んだ画像には、色違いと絵柄違いを付けられません")
	elif full.get("alpha", {}).get("shape") == "image":
		fields.problem(issues, "alpha", ("alpha", "shape"), "image の切り抜きには、pattern.kind も image にしてください")
	limits = {"courses": (("rowHeight", h), ("blockWidth", w)), "planks": (("plankWidth", w),)}.get(pattern["kind"], ())
	for key, limit in limits:
		if pattern[key] > limit:
			fields.problem(issues, "range", ("pattern", key), f"絵の大きさ {limit} m を超えています")
	if "corner" in pattern and pattern["corner"][0] > pattern["corner"][1]:
		fields.problem(issues, "range", ("pattern", "corner"), "小さい値、大きい値の順に指定してください")


def slots(part):
	"""パーツが使う材質の枠。"""
	shape = part.get("shape")
	if not shape:
		return []
	if shape["generator"] == "primitives":
		return list(dict.fromkeys(i["material"] for i in shape["items"]))
	return list(formats.SLOTS[shape["generator"]])


def _check_part(value, issues):
	if ("shape" in value) == ("assembly" in value):
		fields.problem(issues, "shape", (), "shape と assembly のどちらか 1 つを指定してください")
		return
	if "assembly" in value:
		seen = set()
		for i, item in enumerate(value["assembly"]):
			if item["node"] in seen:
				fields.problem(issues, "duplicate", ("assembly", i, "node"), f"{item['node']} が重複しています")
			if "facing" in item and any(item.get("rotation", ())):
				fields.problem(issues, "facing", ("assembly", i, "rotation"), "カメラを向く部品には、rotation を指定できません")
			seen.add(item["node"])
		if value.get("materials"):
			fields.problem(issues, "materials", ("materials",), "assembly の材質は、部品のほうに指定してください")
	_unique(value.get("mounts", []), ("mounts",), issues, "id")
	names = [v["name"] for v in value.get("lights", [])]
	if len(set(names)) != len(names) or set(names) & {i["node"] for i in value.get("assembly", [])}:
		fields.problem(issues, "duplicate", ("lights",), "点光源の名前が、ほかの点光源か部品と重複しています")
	if "assembly" in value:
		return
	if value.get("animations"):
		fields.problem(issues, "animations", ("animations",), "アニメーションは assembly を持つパーツに指定してください")
	names = slots(value)
	for name in value.get("materials", {}):
		if name not in names:
			fields.problem(issues, "slot", ("materials", name), f"この形状に {name} という材質の枠はありません（{'、'.join(names)}）")
	shape = formats.SHAPE.fill(value["shape"])
	for key in ("niche", "opening"):
		hole = shape.get(key)
		if not hole:
			continue
		if hole["halfWidth"] + hole["ringWidth"] > shape.get("width", shape.get("size")) / 2:
			fields.problem(issues, "range", ("shape", key, "halfWidth"), "開口部と縁が壁の幅に収まりません")
		if hole["spring"] + hole["rise"] + hole["ringWidth"] > shape["height"] - shape["cornice"]["height"] - shape["cornice"]["depth"]:
			fields.problem(issues, "range", ("shape", key, "rise"), "開口部と縁が壁の高さに収まりません")
		if key == "niche" and hole["depth"] > shape["inset"]:
			fields.problem(issues, "range", ("shape", key, "depth"), "くぼみが隣のマスにはみ出します。inset 以下にしてください")
	if "landing" in shape and shape["landing"] >= shape["size"]:
		fields.problem(issues, "range", ("shape", "landing"), "踊り場は size より小さくしてください")
	if "rail" in shape and shape["rail"]["width"] >= shape["size"] / 2:
		fields.problem(issues, "range", ("shape", "rail", "width"), "手すりの幅は size の半分より小さくしてください")


def _unique(items, path, issues, key="name"):
	seen = set()
	for i, item in enumerate(items):
		if item[key] in seen:
			fields.problem(issues, "duplicate", (*path, i, key), f"{item[key]} が重複しています")
		seen.add(item[key])


def _check_particle(value, issues):
	full = formats.PARTICLE.fill(value)
	_unique(full["behaviors"], ("behaviors",), issues)
	for i, behavior in enumerate(full["behaviors"]):
		at = ("behaviors", i)
		_unique(behavior["emitters"], (*at, "emitters"), issues)
		_unique(behavior["lights"], (*at, "lights"), issues)
		for k, emitter in enumerate(behavior["emitters"]):
			here = (*at, "emitters", k)
			for key in ("lifetime", "speed", "size", "rotation", "spin"):
				if emitter[key][0] > emitter[key][1]:
					fields.problem(issues, "range", (*here, key), "小さい値、大きい値の順に指定してください")
			for key in ("sizeOverLife", "opacityOverLife", "colorOverLife"):
				times = [v["time"] if key == "colorOverLife" else v[0] for v in emitter[key]]
				if any(b <= a for a, b in zip(times, times[1:])) or any(t > 1 for t in times):
					fields.problem(issues, "order", (*here, key), "寿命の割合は 0～1 とし、重複させず、昇順に並べてください")
			if math.hypot(*emitter["direction"]) < 1e-3:
				fields.problem(issues, "range", (*here, "direction"), "長さのある向きを指定してください")
		total = sum(particle.count(e) for e in behavior["emitters"])
		if total > formats.CROWD:
			fields.problem(issues, "crowd", (*at, "emitters"), f"同時に出る粒子が {total} 個になります。rate と lifetime を減らし、{formats.CROWD} 個までにしてください")


def _check_animation(value, issues):
	seen = set()
	for i, track in enumerate(value["tracks"]):
		key = (track["node"], track["property"], track.get("slot"))
		if key in seen:
			fields.problem(issues, "duplicate", ("tracks", i), f"{key[0]} の {key[1]} が重複しています")
		seen.add(key)
		times = [k["time"] for k in track["keys"]]
		if any(b <= a for a, b in zip(times, times[1:])):
			fields.problem(issues, "order", ("tracks", i, "keys"), "時刻は重複させず、昇順に並べてください")
		if max(times) > value["duration"]:
			fields.problem(issues, "range", ("tracks", i, "keys"), f"時刻が長さ {value['duration']} 秒を超えています")
		if track["property"] == "rotation" and sum(any(k["value"][a] != 0 for k in track["keys"]) for a in range(3)) > 1:
			fields.problem(issues, "axis", ("tracks", i, "keys"), "1 つのトラックで回す軸は 1 本にしてください")
	if value.get("stagger") and not value.get("loop"):
		fields.problem(issues, "stagger", ("stagger",), "loop が true のときだけ指定できます")
	for i, e in enumerate(value.get("events", [])):
		if e["time"] > value["duration"]:
			fields.problem(issues, "range", ("events", i, "time"), f"時刻が長さ {value['duration']} 秒を超えています")
