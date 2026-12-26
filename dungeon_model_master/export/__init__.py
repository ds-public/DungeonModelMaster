"""モデル、テクスチャ、アニメーション、一覧を output/ に書き出し、利用先へ複製する。

output/ のモデルは JSON 形式とし、FBX は利用先へ複製するときに作る。
"""

import hashlib
import json
from pathlib import Path

import numpy as np
from dungeon_kit import animation as motion
from dungeon_kit import boards, catalog, fbx, model
from dungeon_kit.mesh import placement, problems

from ..assets import editing, environments, formats, jsonio, placing
from ..assets.store import Target
from ..errors import ToolError
from ..shape import effects, parts
from ..texture import images

FOLDERS = {"wall": "Wall", "doorWall": "Wall", "openingArch": "Wall", "door": "Door", "pillar": "Pole", "floor": "Floor", "ceiling": "Ceiling", "object": "Object", "floorSide": "Floor", "stairsUp": "Object", "stairsDown": "Object", "decal": "Object"}
PARTICLE_FOLDER, BACKDROP_FOLDER, OVERLAY_FOLDER = "Particle", "Backdrop", "Overlay"
LIST = "parts.json"
# Unity 用のツールが変換できる動き
MOVES = ("position", "rotation")
# 読み戻しで許す誤差（m、UV）。位置と UV は小数 6 桁で書く
TOLERANCE = 2e-6


def digest_of(data):
	return hashlib.sha256(data).hexdigest()


def _closure(store, set_name, names):
	"""指定したパーツと、その部品。種類の順に並べる。"""
	everything = store.names(set_name, "parts")
	todo, found = list(everything if names is None else names), {}
	while todo:
		name = todo.pop()
		if name in found:
			continue
		target = Target(set_name, "parts", name)
		if not store.exists(target):
			raise ToolError("not_found", "見つかりません", str(target))
		found[name] = target.format.fill(store.load(target))
		todo += [i["part"] for i in found[name].get("assembly", [])] + ([found[name]["side"]] if "side" in found[name] else [])
	return dict(sorted(found.items(), key=lambda kv: (formats.PART_KINDS.index(kv[1]["kind"]), kv[0])))


def _match(mesh, back, what, label):
	"""読み戻した形が、元の形と一致することを確かめる。"""
	same = back.name == mesh.name and back.materials == mesh.materials and np.array_equal(back.slot, mesh.slot)
	error = max(np.abs(getattr(mesh, k) - getattr(back, k)).max() for k in model.LAYERS) if same else np.inf
	if error > TOLERANCE:
		raise ToolError("model_mismatch", f"書き出した{what}が元の形と一致しません（誤差 {error:.1e}）", label)


def _encode(mesh, target):
	"""JSON 形式のモデルにする。"""
	issues = problems(mesh)
	if issues:
		raise ToolError("shape_invalid", "形状に誤りがあります: " + "、".join(issues), str(target))
	data = model.encode(mesh)
	_match(model.grouped(mesh), model.decode(data), "モデル", str(target))
	return data


def _to_fbx(data, label):
	"""JSON 形式のモデルを FBX にする。"""
	mesh = model.decode(data)
	out = fbx.encode(mesh)
	_match(mesh, fbx.decode(out), " FBX ", label)
	return out


def _bounds(points):
	return {"min": [round(float(v), 4) for v in points.min(0)], "max": [round(float(v), 4) for v in points.max(0)]}


def _labels(value):
	"""表示用の名前と説明。空のものは書かない。"""
	return {k: value[k] for k in formats.LABELS if value.get(k)}


def _swept(meshes, part, action):
	"""ループするアニメーションで、部品が通る範囲の点。置物が見えているのに消えるのを防ぐ。"""
	keys = {k["time"] for t in action["tracks"] if t["property"] in MOVES for k in t["keys"]}
	if not keys:
		return []
	out = []
	for time in sorted(keys | set(np.linspace(0, action["duration"], 9)[:-1].tolist())):
		change = motion.pose({**action, "loop": False}, time)
		out += [boards.reach(meshes[i["part"]].position, motion.node_matrix(i, change.get(i["node"])), i) for i in part["assembly"] if i["node"] in change]
	return out


def _texture(store, target, folder, out):
	"""画像を加え、一覧の項目を返す。"""
	states = images.state(store, target)
	old = [s["variant"] or "元の絵" for s in states if s["state"] != "current"]
	if old:
		raise ToolError("not_generated", f"画像が最新ではありません（{'、'.join(old)}）。先に dmm generate {target.set} を実行してください", str(target))

	def entry(variant):
		name = f"{target.name}{'_' + variant if variant else ''}"
		item = {"id": name, **(_labels(texture) if variant is None else {})}
		for layer in ("color", "normal"):
			path = f"Models/{folder}/Textures/{name}_{layer}.png"
			out[path] = images.image_path(store, target, variant, layer).read_bytes()
			item[layer] = path
		return item

	texture = target.format.fill(store.load(target))
	first, *others = [entry(s["variant"]) for s in states]
	look = {**({"alpha": texture["alpha"]["mode"]} if "alpha" in texture else {}), **({"glow": texture["glow"]} if texture["glow"] else {})}
	return {**first, "size": texture["size"], **look, "variants": others}


def _particles(store, set_name, names):
	"""書き出すパーティクル。names を省くと、すべて。"""
	return {n: effects.load(store, Target(set_name, "particles", n)) for n in store.names(set_name, "particles") if names is None or n in names}


def _particle(store, set_name, name, value, out):
	"""定義のファイルを加え、一覧の項目を返す。"""
	path = f"Models/{PARTICLE_FOLDER}/{name}.particle.json"
	# 名前と説明は一覧にだけ書き、変えても定義のファイルが変わらないようにする。置き方も同じ
	out[path] = jsonio.dumps({k: v for k, v in value.items() if k not in (*formats.LABELS, "placement")}).encode("utf-8")
	low, high = effects.bounds(value)
	return {"id": name, **_labels(value), "description": value["description"], "file": path, "bounds": _bounds(np.array([low, high])), "materials": effects.textures(value),
		"behaviors": [{"name": b["name"], **({"lights": b["lights"]} if b["lights"] else {})} for b in value["behaviors"]], **_placement(value)}


def _placement(value):
	"""置き方。利用先が既定値を知らなくてよいよう、省いた項目も補う。指定がなければ書かない。"""
	return {"placement": placing.rule(value)} if value.get("placement") else {}


def _backdrops(store, set_name):
	return formats.SET.fill(store.load(Target(set_name)))["backdrops"]


def _overlays(store, set_name):
	return formats.SET.fill(store.load(Target(set_name)))["overlays"]


def _airs(store, set_name):
	"""環境の一覧。利用先で補わなくて済むよう、省いた項目も書く。名前と説明は、空なら書かない。"""
	return [{k: v for k, v in e.items() if v or k not in formats.LABELS} for e in environments.filled(store.load(Target(set_name)))]


def _texture_folders(store, set_name, old):
	"""テクスチャ名 → 置き場所。複数の種類で使うものは、最初の種類に置く。

	場所が変わると利用先の参照が切れるため、一度決めた場所は変えない。
	"""
	out = {m["id"]: m["color"].split("/")[1] for m in old["materials"]} if old else {}
	for part in _closure(store, set_name, None).values():
		for texture in (*part["materials"].values(), *sorted(parts.switched(store, Target(set_name), part))):
			out.setdefault(texture, FOLDERS[part["kind"]])
	for value in _particles(store, set_name, None).values():
		for texture in effects.textures(value):
			out.setdefault(texture, PARTICLE_FOLDER)
	for texture in _backdrops(store, set_name):
		out.setdefault(texture, BACKDROP_FOLDER)
	for texture in _overlays(store, set_name):
		out.setdefault(texture, OVERLAY_FOLDER)
	airs = _airs(store, set_name)
	fallen = {t for e in airs for t in e.get("screen", {}).get("texture", ())}
	for texture in environments.textures(airs):
		out.setdefault(texture, OVERLAY_FOLDER if texture in fallen else BACKDROP_FOLDER)
	return out


def build(store, set_name, names=None, old=None):
	"""書き出す内容 {相対パス: データ} と一覧を作る。old は前回の一覧。"""
	particles = _particles(store, set_name, names)
	scope = _closure(store, set_name, names if names is None else [n for n in names if n not in particles])
	if not scope and not particles:
		raise ToolError("empty", "書き出すパーツがありません", set_name)
	out, meshes, part_items, materials = {}, {}, [], {}
	folders = _texture_folders(store, set_name, old)
	for name, part in scope.items():
		if "shape" not in part:
			continue
		target, folder = Target(set_name, "parts", name), FOLDERS[part["kind"]]
		mesh = meshes[name] = parts.make(store, target)
		path = f"Models/{folder}/Meshs/{name}{model.SUFFIX}"
		out[path] = _encode(mesh, target)
		part_items.append({"id": name, **_labels(part), "kind": part["kind"], "description": part["description"], "mesh": path, "bounds": _bounds(mesh.position),
			"triangles": mesh.triangles, "materials": mesh.materials, "slots": part["materials"]})
	switched = sorted({t for p in scope.values() for t in parts.switched(store, Target(set_name), p)})
	for texture in dict.fromkeys([*(t for m in meshes.values() for t in m.materials), *switched, *(t for v in particles.values() for t in effects.textures(v)), *_backdrops(store, set_name), *_overlays(store, set_name), *environments.textures(_airs(store, set_name))]):
		materials[texture] = _texture(store, Target(set_name, "textures", texture), folders[texture], out)
	for name, part in scope.items():
		if "shape" in part:
			continue
		points = [boards.reach(meshes[i["part"]].position, placement(i["position"], i["rotation"]), i) for i in part["assembly"]]
		animations = []
		for animation in part["animations"]:
			target = Target(set_name, "animations", animation)
			path = f"Models/{FOLDERS[part['kind']]}/Animations/{animation}.anim.json"
			action = target.format.fill(store.load(target))
			# 利用先が読む形式は変えない。ID は name に書き、名前と説明は書かない
			out[path] = jsonio.dumps({"name" if k == "id" else k: v for k, v in action.items() if k not in formats.LABELS}).encode("utf-8")
			animations.append({"name": action.get("action", animation), "file": path, "loop": action["loop"], **({"stagger": True} if action["stagger"] else {})})
			if action["loop"]:
				points += _swept(meshes, part, action)
		part_items.append({"id": name, **_labels(part), "kind": part["kind"], "description": part["description"], "bounds": _bounds(np.concatenate(points)),
			"triangles": sum(meshes[i["part"]].triangles for i in part["assembly"]), "assembly": part["assembly"], "animations": animations})
	for item in part_items:
		part = scope[item["id"]]
		item.update({k: part[k] for k in ("side", "openAbove", "lights", "flow") if part.get(k)})
		item.update(_placement(part))
		if part["mounts"]:
			# 表示用の名前と説明は、空なら書き出さない
			item["mounts"] = [{k: v for k, v in m.items() if v or k not in ("name", "memo")} for m in part["mounts"]]
		if "idle" in part:
			idle = Target(set_name, "animations", part["idle"])
			item["idle"] = store.load(idle).get("action", part["idle"])
		if part["kind"] in ("wall", "doorWall"):
			depth = part.get("surface", part.get("shape", {}).get("inset"))
			item.update({} if depth is None else {"surface": depth})
	whole = formats.SET.fill(store.load(Target(set_name)))
	value = {"type": "dungeonPartList", "formatVersion": catalog.VERSION, "set": set_name, **_labels(whole), "cell": whole["cell"],
		"materials": list(materials.values()), "parts": part_items, "particles": [_particle(store, set_name, n, v, out) for n, v in particles.items()],
		**({"backdrops": whole["backdrops"]} if whole["backdrops"] else {}), **({"overlays": whole["overlays"]} if whole["overlays"] else {}), "environments": _airs(store, set_name), "files": {}}
	return value, out


def _used(value):
	"""一覧が参照しているファイル。"""
	found = {image[layer] for m in value["materials"] for image in (m, *m["variants"]) for layer in ("color", "normal")}
	found |= {p["mesh"] for p in value["parts"] if "mesh" in p}
	found |= {p["file"] for p in value.get("particles", [])}
	return found | {a["file"] for p in value["parts"] for a in p.get("animations", [])}


def _merge(old, new):
	"""一部だけ書き出したとき、ほかのパーツは前回の内容を残す。"""
	out = dict(new)
	for key in ("materials", "parts", "particles"):
		names = {i["id"]: i for i in old.get(key, [])}
		names.update({i["id"]: i for i in new[key]})
		out[key] = list(names.values())
	return out


def read_list(folder, label):
	"""前回の一覧。なければ None。"""
	if not (folder / LIST).is_file():
		return None
	try:
		return catalog.load(folder)
	except catalog.CatalogError as e:
		raise ToolError("list_invalid", f"前回の一覧を読めないため、上書きしません: {e}", label) from e


def export(store, set_name, names=None, dry_run=False):
	"""output/{セット}/ に書き出す。変わったファイルだけを書き換える。

	(一覧, 書き換えたファイル, 削除したファイル, 今回作った内容) を返す。
	"""
	if not store.exists(Target(set_name)):
		raise ToolError("not_found", "セットが見つかりません", set_name)
	issues = [{**i, "path": f"{r['target']}: {i['path']}"} for r in editing.validate(store, Target(set_name)) for i in r["issues"]]
	if issues:
		raise ToolError("validation_failed", "検査で誤りが見つかったため、書き出しませんでした", set_name, issues)
	folder = store.root / "output" / set_name
	old = read_list(folder, set_name)
	value, out = build(store, set_name, names, old)
	if names is not None and old:
		value = _merge(old, value)
	keep = _used(value)
	digests = {**(old["files"] if old else {}), **{k: digest_of(v) for k, v in out.items()}}
	value["files"] = {k: digests[k] for k in sorted(keep)}
	catalog.check(value)
	out[LIST] = jsonio.dumps(value).encode("utf-8")
	changes = {folder / k: v for k, v in out.items() if not (folder / k).is_file() or (folder / k).read_bytes() != v}
	gone = [k for k in (old["files"] if old else {}) if k not in keep and (folder / k).is_file()]
	changes.update({folder / k: None for k in gone})
	missing = [k for k in keep if k not in out and not (folder / k).is_file()]
	if missing:
		raise ToolError("output_incomplete", f"前回書き出したファイルがありません。--parts を付けずに書き出してください: {missing[0]}", set_name)
	if not dry_run:
		jsonio.commit(changes)
	return value, sorted(p.relative_to(store.root).as_posix() for p, v in changes.items() if v is not None), gone, out


def renew(store, set_name, targets):
	"""変えたものに関わるパーツとパーティクルのうち、書き出し済みのものだけを、書き出し直す。書き出していなければ、何もしない。"""
	old = read_list(store.root / "output" / set_name, set_name)
	if old is None:
		return
	listed = {key: [i["id"] for i in old[key] if store.exists(Target(set_name, key, i["id"]))] for key in ("parts", "particles")}
	names = set()
	for target in targets:
		if not store.exists(target):
			continue
		if target.kind == "animations":
			names.add(store.load(target)["target"])
		elif target.kind == "textures":
			for name in listed["parts"]:
				part = Target(set_name, "parts", name)
				value = part.format.fill(store.load(part))
				if target.name in value["materials"].values() or target.name in parts.switched(store, part, value):
					names.add(name)
			names |= {n for n in listed["particles"] if target.name in effects.textures(effects.load(store, Target(set_name, "particles", n)))}
		else:
			names.add(target.name)
	names &= {*listed["parts"], *listed["particles"]}
	# 環境で使い始めた絵は、パーツを書き出すときに、一緒に書き出す
	missing = set(environments.textures(_airs(store, set_name))) - {m["id"] for m in old["materials"]}
	if missing and not names:
		names = {*listed["parts"][:1]} or {*listed["particles"][:1]}
	if names:
		export(store, set_name, sorted(names))


def relabel(store, set_name):
	"""書き出し済みの一覧の、表示用の名前と説明と、環境だけを、今の内容に揃える。変えたら True。モデルや画像は作り直さない。"""
	path = store.root / "output" / set_name / LIST
	value = read_list(path.parent, set_name)
	if value is None:
		return False
	data = path.read_bytes()
	labels = _labels(store.load(Target(set_name)))
	value = {k: v for one, old in value.items() if one not in (*formats.LABELS, "description") for k, v in ((one, old), *(labels.items() if one == "set" else ()))}
	for key, kind in (("materials", "textures"), ("parts", "parts"), ("particles", "particles")):
		names = store.names(set_name, kind)
		for i, item in enumerate(value.get(key, [])):
			if item["id"] in names:
				rest = {k: v for k, v in item.items() if k not in formats.LABELS}
				labels = _labels(store.load(Target(set_name, kind, item["id"])))
				# 書き出したときと同じ並びにする
				value[key][i] = {k: v for one, old in rest.items() for k, v in ((one, old), *(labels.items() if one == "id" else ()))}
	airs = _airs(store, set_name)
	if set(environments.textures(airs)) <= {m["id"] for m in value["materials"]}:
		files = value.pop("files")
		value.update(environments=airs, files=files)
	out = jsonio.dumps(value).encode("utf-8")
	if out == data:
		return False
	jsonio.commit({path: out})
	return True


def check_destination(store, destination):
	folder = Path(destination).absolute()
	if not folder.is_dir():
		raise ToolError("destination_missing", "複製先のフォルダがありません", str(destination))
	if folder.is_relative_to(store.root) or store.root.is_relative_to(folder):
		raise ToolError("destination_invalid", "複製先に、このプロジェクトのフォルダは指定できません", str(destination))
	return folder


def place(folder, digests, read, known, list_path, listed, dry_run=False):
	"""ファイルと一覧を folder に置き、書き換えるファイルの数を返す。

	digests は {相対パス: 照合値}、read は中身を返す関数。known は前回こちらが置いた内容の照合値で、
	それと違うファイルがあれば、何も書き換えずに止める。
	"""
	changes, edited = [], []
	for name, digest in digests.items():
		path = folder / name
		if path.is_file():
			found = digest_of(path.read_bytes())
			if found == digest:
				continue
			# 前回こちらが置いた内容と違えば、利用先で変更されたか、もともとあったファイル
			if found != known.get(name):
				edited.append({"code": "destination_edited", "path": name, "message": "利用先で変更されたか、もともとあったファイルです"})
		changes.append(name)
	if edited:
		raise ToolError("destination_edited", "利用先のファイルを上書きしてしまうため、複製しませんでした", str(folder), edited)
	if not dry_run:
		data = {folder / name: read(name) for name in changes}
		wrong = [p for (p, content), name in zip(data.items(), changes) if digest_of(content) != digests[name]]
		if wrong:
			raise ToolError("output_changed", f"output の内容が一覧と一致しません: {wrong[0].name}", str(folder))
		text, path = jsonio.dumps(listed).encode("utf-8"), folder / list_path
		if data or not path.is_file() or path.read_bytes() != text:
			jsonio.commit({**data, path: text})
	return len(changes)


def delivery(store, set_name, value=None, fresh=None):
	"""利用先に渡す一覧と、中身を返す関数。モデルを FBX に変え、ほかはそのまま渡す。

	value は書き出した一覧、fresh は、まだ保存していない内容（試し書きのとき）。
	"""
	source = store.root / "output" / set_name
	value = value or read_list(source, set_name)
	if value is None:
		return None, None

	def read(name):
		return fresh[name] if fresh and name in fresh else (source / name).read_bytes()
	models, listed_parts = {}, []
	files = dict(value["files"])
	for part in value["parts"]:
		if part.get("animations"):
			# Unity 用のツールが対応するまで、部品の移動と回転だけのものを渡す
			usable = [a for a in part["animations"] if all(t["property"] in MOVES for t in json.loads(read(a["file"]))["tracks"])]
			for a in part["animations"]:
				if a not in usable:
					files.pop(a["file"], None)
			part = {**part, "animations": usable}
			if part.get("idle") not in (None, *(a["name"] for a in usable)):
				del part["idle"]
		path = part.get("mesh", "")
		if path.endswith(model.SUFFIX):
			data, new = read(path), path[:-len(model.SUFFIX)] + ".fbx"
			if digest_of(data) != files.pop(path):
				raise ToolError("output_changed", f"output の内容が一覧と一致しません: {path}", set_name)
			models[new] = _to_fbx(data, f"{set_name}/parts/{part['id']}")
			files[new] = digest_of(models[new])
			part = {**part, "mesh": new}
		listed_parts.append(part)
	# パーティクルも、Unity 側に再生するものができるまで渡さない
	for item in value.get("particles", []):
		files.pop(item["file"], None)
	return {**{k: v for k, v in value.items() if k not in ("particles", "backdrops", "overlays", "environments")}, "parts": listed_parts, "files": dict(sorted(files.items()))}, lambda name: models[name] if name in models else read(name)


def deliver(store, set_name, destination, value=None, fresh=None, dry_run=False):
	"""書き出し済みの内容を利用先のフォルダへ複製する。一覧にないファイルには触れない。"""
	folder = check_destination(store, destination)
	value, read = delivery(store, set_name, value, fresh)
	old = read_list(folder, str(destination))
	if old and old["set"] != set_name:
		raise ToolError("destination_invalid", f"複製先には別のセット {old['set']} が入っています", str(destination))
	known = old["files"] if old else {}
	count = place(folder, value["files"], read, known, LIST, value, dry_run)
	return count, [k for k in known if k not in value["files"] and (folder / k).is_file()]
