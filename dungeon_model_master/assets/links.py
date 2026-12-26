"""アセット同士の参照。"""

from ..errors import ToolError
from . import fields, formats, placing
from .store import Target, slots


def outgoing(target, value):
	"""(参照先, 経路, 求めるパーツの種類) の一覧。value は形式が正しいもの。"""
	return [(Target(target.set, f.ref, v), path, f.part_kind)
		for f, v, path in target.format.walk(value, ()) if isinstance(f, fields.Name) and f.ref]


def incoming(store, target, listing=False):
	"""target を参照しているアセットと、読めなかったアセットを返す。listing なら、セットの参照の一覧も含める。"""
	users, broken = [], []
	for other in store.targets(target.set):
		if other == target:
			continue
		try:
			value = store.load(other)
		except ToolError:
			broken.append(other)
			continue
		paths = [path for to, path, _ in outgoing(other, value) if to == target and (listing or path[0] != "assets")]
		if paths:
			users.append((other, value, paths))
	return users, broken


def needed(store, target):
	"""target と、それが直接か間接に参照しているもの。見つからないものがあれば止める。"""
	found, waiting = [], [target]
	while waiting:
		one = waiting.pop()
		if one not in found:
			found.append(one)
			waiting += [to for to, _, _ in outgoing(one, store.load(one))]
	return found


def family(store, target):
	"""target と、それだけのためにあるもの。パーツなら、そのパーツを動かすアニメーション。"""
	out = [target]
	for name in store.names(target.set, "animations") if target.kind == "parts" else []:
		animation = Target(target.set, "animations", name)
		try:
			if store.load(animation)["target"] == target.name:
				out.append(animation)
		except ToolError:
			continue
	return out


def stand_in(target):
	"""利用先で同じ名前空間に入る、もう一方の種類の対象。"""
	other = {"parts": "particles", "particles": "parts"}.get(target.kind)
	return Target(target.set, other, target.name) if other else None


def put(value, path, new):
	for key in path[:-1]:
		value = value[key]
	value[path[-1]] = new


def check(store, target, value, loaded=None):
	"""参照の誤りを返す。loaded は読み込み済みのアセット（対象 → 内容か None）。"""
	issues = []
	loaded = {} if loaded is None else loaded

	def fetch(kind, name):
		"""読めないときは None。読めないこと自体は、そのアセットの検査で報告する。"""
		other = Target(target.set, kind, name)
		if other not in loaded:
			try:
				loaded[other] = store.load(other)
			except ToolError:
				loaded[other] = None
		return loaded[other]

	listed = value.get("assets") if target.kind == "sets" else store.listed(target.set)
	for to, path, kind in outgoing(target, value):
		if not store.exists(to):
			fields.problem(issues, "reference_missing", path, f"{to} がありません")
		elif listed is not None and to.kind in formats.LISTED and to.name not in listed.get(to.kind, ()):
			fields.problem(issues, "reference_unlisted", path, f"{to} は、パーツセットから除外されています。dmm include で戻してください")
		elif kind and (part := fetch("parts", to.name)) and part["kind"] != kind:
			fields.problem(issues, "reference_kind", path, f"{to} の種類は {part['kind']} です（{kind} が必要）")
	if target.kind in ("parts", "particles"):
		placing.check_parent(value, lambda name: fetch("parts", name), issues)
	twin = stand_in(target)
	if twin and store.exists(twin):
		fields.problem(issues, "name_taken", ("id",), f"{twin} と名前が重なっています。パーツとパーティクルには、別の名前を付けてください")
	if target.kind == "parts":
		_check_part(value, fetch, issues)
	elif target.kind == "particles":
		for i, behavior in enumerate(value["behaviors"]):
			for k, emitter in enumerate(behavior.get("emitters", [])):
				for n, name in enumerate(emitter["textures"]):
					texture = fetch("textures", name)
					if texture and "alpha" not in texture:
						fields.problem(issues, "alpha_missing", ("behaviors", i, "emitters", k, "textures", n), f"{name} には透ける部分がありません。alpha を指定したテクスチャを使ってください")
	elif target.kind == "animations":
		_check_animation(value, fetch, issues)
	elif target.kind == "textures":
		if value["pattern"]["kind"] == "image" and (wrong := store.source_problem(target, value["pattern"])):
			fields.problem(issues, wrong[0], ("pattern",), wrong[1])
		for i, v in enumerate(value.get("variants", [])):
			name = f"{target.name}_{v['name']}"
			if store.exists(Target(target.set, "textures", name)):
				fields.problem(issues, "image_name", ("variants", i, "name"), f"画像名 {name} が、同じ名前のテクスチャと重なります")
	return issues


def _check_part(value, fetch, issues):
	for key, kind, text in (("side", "floor", "床"), ("openAbove", "ceiling", "天井")):
		if key in value and value["kind"] != kind:
			fields.problem(issues, "kind_mismatch", (key,), f"{key} は{text}だけに指定できます")
	if "surface" in value and value["kind"] not in ("wall", "doorWall"):
		fields.problem(issues, "kind_mismatch", ("surface",), "surface は壁と扉付き壁だけに指定できます")
	side = fetch("parts", value["side"]) if "side" in value else None
	if side and "shape" not in side:
		fields.problem(issues, "side_invalid", ("side",), "側面には、shape を持つパーツを指定してください")
	for name in slots(value):
		if name not in value.get("materials", {}):
			fields.problem(issues, "material_missing", ("materials", name), f"材質の枠 {name} にテクスチャが割り当てられていません")
	for i, item in enumerate(value.get("assembly", [])):
		child = fetch("parts", item["part"])
		if child and "assembly" in child:
			fields.problem(issues, "assembly_nested", ("assembly", i, "part"), "assembly の中に、別の assembly は入れられません")
	used = {}
	for name, speed in value.get("flow", {}).items():
		if name not in slots(value):
			fields.problem(issues, "slot", ("flow", name), f"材質の枠 {name} はありません。flow は、shape を持つパーツの枠に指定してください")
			continue
		for other in slots(value):
			if value.get("materials", {}).get(other) == value.get("materials", {}).get(name) and value["flow"].get(other) != speed:
				fields.problem(issues, "flow_mixed", ("flow", name), f"枠 {name} と {other} は同じテクスチャを使うため、同じ速さにしてください")
	if "idle" in value:
		animation = fetch("animations", value["idle"])
		if value["idle"] not in value.get("animations", []):
			fields.problem(issues, "idle", ("idle",), f"{value['idle']} は、このパーツの animations にありません")
		elif animation and not animation.get("loop"):
			fields.problem(issues, "idle", ("idle",), f"{value['idle']} は loop ではないため、既定の動きにできません")
	actions = {}
	for i, name in enumerate(value.get("animations", [])):
		animation = fetch("animations", name)
		if animation and animation["target"] != value["id"]:
			fields.problem(issues, "animation_target", ("animations", i), f"{name} の対象は {animation['target']} です")
		action = (animation or {}).get("action", name)
		if action in actions:
			fields.problem(issues, "duplicate", ("animations", i), f"{name} と {actions[action]} の、再生するときの名前 {action} が重複しています")
		actions.setdefault(action, name)


def _check_animation(value, fetch, issues):
	part = fetch("parts", value["target"])
	if not part:
		return
	if "assembly" not in part:
		fields.problem(issues, "animation_target", ("target",), f"{value['target']} は assembly を持っていません")
		return
	nodes = {item["node"]: item["part"] for item in part["assembly"]}
	lights = {v["name"] for v in part.get("lights", [])}
	for i, track in enumerate(value["tracks"]):
		light = track["property"] in ("color", "power")
		if track["node"] not in (lights if light else nodes):
			fields.problem(issues, "node_missing", ("tracks", i, "node"), f"{value['target']} に{'点光源' if light else '部品'} {track['node']} はありません")
		elif track["property"] == "material":
			used = (fetch("parts", nodes[track["node"]]) or {}).get("materials", {}).get(track["slot"])
			if used is None:
				fields.problem(issues, "slot", ("tracks", i, "slot"), f"部品 {track['node']} に材質の枠 {track['slot']} はありません")
				continue
			for k, key in enumerate(track["keys"]):
				a, b = fetch("textures", used), fetch("textures", key["value"])
				if a and b and _size(a) != _size(b):
					fields.problem(issues, "texture_size", ("tracks", i, "keys", k, "value"), f"{key['value']} の size を、元の {used} と同じにしてください")


def _size(texture):
	return formats.TEXTURE.fill(texture)["size"]
