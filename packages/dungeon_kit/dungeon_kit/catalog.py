"""書き出した一覧 parts.json の読み込みと検証。"""

import json
from pathlib import Path, PurePosixPath

VERSION = 1


class CatalogError(ValueError):
	"""使えない一覧。"""


def _require(ok, message):
	if not ok:
		raise CatalogError(message)


def _path(text):
	path = PurePosixPath(text) if isinstance(text, str) else None
	_require(path is not None and text and "\\" not in text and ":" not in text and not path.is_absolute() and ".." not in path.parts, f"ファイルの場所が正しくない: {text}")
	return text


def _lights(owner):
	for light in owner.get("lights", []):
		_require(len(light["position"]) == 3 and light["range"] > 0 and light["power"] >= 0 and len(light["color"]) == 7 and light["name"], f"{owner.get('id') or owner['name']} の点光源が正しくない")


def flow(part, sizes):
	"""パーツの流れる絵。材質名 → 1 秒に絵の何枚分だけ右と上へ動くか。sizes は 材質名 → 絵の大きさ（m）。"""
	return {(name := part["slots"][slot]): (v[0] / sizes[name][0], v[1] / sizes[name][1]) for slot, v in part.get("flow", {}).items()}


def upgrade(item):
	"""テクスチャ、パーツ、パーティクルのどれかを、今の項目名に直す。以前は、識別名を name、表示用の名前を displayName に、取り付け位置の識別名を name に持っていた。"""
	if "id" not in item and "name" in item:
		labels = {new: item[old] for new, old in (("name", "displayName"), ("memo", "memo")) if old in item}
		rest = {k: v for k, v in item.items() if k not in ("displayName", "memo")}
		item = {k: v for old, value in rest.items() for k, v in ((("id", value), *labels.items()) if old == "name" else ((old, value),))}
	mounts = item.get("mounts")
	if isinstance(mounts, list) and any(isinstance(m, dict) and "id" not in m and "name" in m for m in mounts):
		item = {**item, "mounts": [{"id" if k == "name" else k: v for k, v in m.items()} if isinstance(m, dict) and "id" not in m else m for m in mounts]}
	return item


def check(value):
	"""形式と、一覧の中の参照を確かめる。以前の書き出しは、今の項目名に直す。"""
	_require(isinstance(value, dict) and value.get("type") == "dungeonPartList", "迷宮パーツの一覧ではない")
	_require(value.get("formatVersion") == VERSION, f"対応していない版: {value.get('formatVersion')}")
	try:
		value.update({k: [upgrade(p) for p in value[k]] for k in ("parts", "particles") if k in value})
		value["materials"] = [{**upgrade(m), "variants": [upgrade(v) for v in m["variants"]]} for m in value["materials"]]
		materials = {m["id"]: m for m in value["materials"]}
		parts = {p["id"]: p for p in value["parts"]}
		_require(len(materials) == len(value["materials"]) and len(parts) == len(value["parts"]), "名前が重複している")
		_require(value["cell"]["size"] > 0 and value["cell"]["height"] > 0, "マスの大きさが正しくない")
		for m in materials.values():
			for image in (m, *m["variants"]):
				_path(image["color"])
				_path(image["normal"])
			_require(m.get("alpha", "") in ("", "clip", "blend"), f"{m['id']} の透過の種類が正しくない: {m.get('alpha')}")
			_require(m.get("glow", 0) >= 0, f"{m['id']} の光る強さが正しくない")
		for p in parts.values():
			_require(("mesh" in p) != ("assembly" in p), f"{p['id']} に mesh と assembly のどちらか 1 つが必要")
			if "mesh" in p:
				_path(p["mesh"])
				_require(set(p["materials"]) <= set(materials), f"{p['id']} の材質が一覧にない")
			if "side" in p:
				_require("mesh" in parts.get(p["side"], {}), f"{p['id']} の側面 {p['side']} が一覧にない")
			_lights(p)
			for mount in p.get("mounts", []):
				_require(mount["id"] and len(mount["position"]) == 3, f"{p['id']} の取り付け位置が正しくない")
			for item in p.get("assembly", []):
				_require("mesh" in parts.get(item["part"], {}), f"{p['id']} の部品 {item['part']} が一覧にない")
				_require(item.get("facing", "upright") in ("upright", "camera"), f"{p['id']} の部品の向き方が正しくない: {item.get('facing')}")
				_require("sway" not in item or item["sway"]["amount"] >= 0 and item["sway"]["cycle"] > 0, f"{p['id']} の部品の揺れが正しくない")
			for animation in p.get("animations", []):
				_path(animation["file"])
			_require("idle" not in p or any(a["name"] == p["idle"] and a["loop"] for a in p.get("animations", [])), f"{p['id']} の既定の動き {p.get('idle')} がない")
			for slot, speed in p.get("flow", {}).items():
				_require(p["slots"].get(slot) in p["materials"] and len(speed) == 2, f"{p['id']} の流れる絵の枠 {slot} が正しくない")
		particles = value.get("particles", [])
		_require(len({p["id"] for p in particles} | set(parts)) == len(particles) + len(parts), "パーティクルの名前が重複している")
		for p in particles:
			_path(p["file"])
			_require(set(p["materials"]) <= set(materials), f"{p['id']} の材質が一覧にない")
			_require(p["behaviors"] and all(b["name"] for b in p["behaviors"]), f"{p['id']} に挙動がない")
			_require(len(p["bounds"]["min"]) == len(p["bounds"]["max"]) == 3, f"{p['id']} の範囲が正しくない")
			for b in p["behaviors"]:
				_lights(b)
		_require(set(value.get("backdrops", [])) <= set(materials), "背景の絵が一覧にない")
		_require(set(value.get("overlays", [])) <= set(materials), "画面に重ねる絵が一覧にない")
		for name, digest in value["files"].items():
			_path(name)
			_require(isinstance(digest, str), "ファイルの照合値が正しくない")
	except (KeyError, TypeError, AttributeError) as e:
		raise CatalogError(f"必要な項目がない: {e}") from e
	return value


def load(folder):
	"""書き出したフォルダの parts.json を読む。"""
	path = Path(folder) / "parts.json"
	try:
		return check(json.loads(path.read_text(encoding="utf-8")))
	except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
		raise CatalogError(f"一覧を読めない: {path}") from e
