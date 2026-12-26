"""変更の履歴。変更のたびに、レシピ全体の状態を番号付きで .DungeonModelMaster/history に残す。

生成した画像はレシピから作り直せるため含めない。内容は objects に照合値の名前で 1 つずつ置く。
"""

import hashlib
import re
from pathlib import Path

from ..errors import ToolError
from . import formats, jsonio
from .places import STATE, renewed
from .store import Store, Target

SOURCES = ("*.set.json", "styles/*.style.json", "textures/*.texture.json", "textures/*.edits.json", "textures/*.source.*", "parts/*.part.json", "animations/*.anim.json", "particles/*.particle.json")


def folder(store):
	return store.root / STATE / "history"


def _object(store, digest):
	return folder(store) / "objects" / digest


def scan(store):
	"""今のレシピ。{assets からの相対パス: 内容}。"""
	found = {}
	for name in store.sets():
		for pattern in SOURCES:
			for path in sorted((store.assets / name).glob(pattern)):
				found[path.relative_to(store.assets).as_posix()] = path.read_bytes()
	return found


def _digests(files):
	return {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}


def numbers(store):
	return sorted(int(p.stem) for p in folder(store).glob("*.json") if re.fullmatch(r"\d{6}", p.stem)) if folder(store).is_dir() else []


def load(store, number):
	path = folder(store) / f"{number:06d}.json"
	if not path.is_file():
		raise ToolError("not_found", f"履歴 {number} はありません")
	value = jsonio.load(path, f"履歴 {number}")
	if not isinstance(value, dict) or not isinstance(value.get("files"), dict) or not isinstance(value.get("changes"), list):
		raise ToolError("history_invalid", f"履歴 {number} を読めません")
	# 以前の版の履歴も、今のファイル名として扱う
	value["files"] = {renewed(p): d for p, d in value["files"].items()}
	value["changes"] = [{**c, "path": renewed(c["path"])} for c in value["changes"]]
	return value


def record(store, before, after, command, work, time):
	"""変更があれば履歴に加え、番号を返す。"""
	old, new = _digests(before), _digests(after)
	changes = [{"path": p, "before": old.get(p), "after": new.get(p)} for p in sorted({*old, *new}) if old.get(p) != new.get(p)]
	if not changes:
		return None
	number = (numbers(store) or [0])[-1] + 1
	contents = {d: files[p] for files, digests in ((before, old), (after, new)) for p, d in digests.items()}
	out = {_object(store, d): data for d, data in contents.items() if not _object(store, d).is_file()}
	entry = {"type": "dungeonHistory", "formatVersion": 1, "number": number, "time": time, "command": command, "work": work, "changes": changes, "files": new}
	out[folder(store) / f"{number:06d}.json"] = jsonio.dumps(entry).encode("utf-8")
	jsonio.commit(out)
	return number


def catch_up(store, current, time):
	"""dmm の外で変わっていたら、その変更も 1 つの履歴として残す。"""
	last = numbers(store)[-1:]
	if not last:
		return None
	old = load(store, last[0])["files"]
	if old == _digests(current):
		return None
	return record(store, contents(store, old), current, None, None, time)


def contents(store, files):
	"""{相対パス: 照合値} を {相対パス: 内容} にする。"""
	out = {}
	for name, digest in files.items():
		try:
			data = _object(store, digest).read_bytes()
		except OSError as e:
			raise ToolError("history_invalid", f"履歴の内容がありません: {name}") from e
		if hashlib.sha256(data).hexdigest() != digest:
			raise ToolError("history_invalid", f"履歴の内容が壊れています: {name}")
		out[name] = data
	return out


def before(store, number):
	"""その変更の直前の状態。"""
	entry = load(store, number)
	files = dict(entry["files"])
	for change in entry["changes"]:
		files.pop(change["path"], None)
		if change["before"]:
			files[change["path"]] = change["before"]
	return contents(store, files)


def belongs(name, target):
	"""相対パスが対象のファイルか。セットを指定した場合は中のすべて。"""
	head = f"{target.set}/"
	if target.kind == "sets":
		return name.startswith(head)
	return re.fullmatch(rf"{re.escape(head + target.kind + '/' + target.name)}(\.[a-z0-9_]+)?\.(style|texture|edits|part|anim|particle)\.json|{re.escape(head + target.kind + '/' + target.name)}\.source\.\w+", name) is not None


def entries(store, keep=lambda name: True):
	"""条件に合うファイルを変えた履歴を、新しい順に返す。"""
	for number in reversed(numbers(store)):
		value = load(store, number)
		if any(keep(c["path"]) for c in value["changes"]):
			yield value


def place(files, root):
	"""状態を別のフォルダに再現する。"""
	for name, data in files.items():
		path = Path(root) / "assets" / name
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_bytes(data)
	return Store(Path(root))


def restore(store, number, target=None, dry_run=False, sets=None):
	"""番号の変更を行う前の状態に戻す。変えるファイルを返す。

	対象を省略した場合は、その変更が触れたセット（sets を指定した場合はそのセット）の全体を戻す。
	"""
	old, now = before(store, number), scan(store)
	if target is None:
		heads = {s + "/" for s in sets or {c["path"].split("/")[0] for c in load(store, number)["changes"]}}
		def keep(name):
			return any(name.startswith(h) for h in heads)
	else:
		def keep(name):
			return belongs(name, target)
	names = sorted(p for p in {*old, *now} if keep(p) and old.get(p) != now.get(p))
	changes = {store.assets / p: old.get(p) for p in names}
	if names and target and target.kind in formats.LISTED and store.exists(Target(target.set)) and store.listed(target.set) is not None:
		# 戻したものはセットに含め、なくなったものは外す
		back = store.path(target).relative_to(store.assets).as_posix() in old
		for path, data in store.enroll(target.set, *(([target], ()) if back else ((), [target]))).items():
			changes[path] = data
			names.append(path.relative_to(store.assets).as_posix())
	for p in names:
		# なくなるテクスチャの画像も消す
		if p.endswith(".texture.json") and p not in old:
			name, _, rest = p.partition("/textures/")
			generated = store.assets / name / "generated"
			changes.update({f: None for f in _images(generated, rest[:-len(".texture.json")])})
	if not dry_run:
		jsonio.commit(changes)
	return names


def leftovers(store, name):
	"""設定のなくなったテクスチャの、生成した画像。"""
	generated, known = store.assets / name / "generated", store.files(name, "textures")
	return [f for p in generated.glob("*.generated.json") for f in _images(generated, p.name[:-len(".generated.json")]) if p.name[:-len(".generated.json")] not in known]


def _images(generated, name):
	manifest = generated / f"{name}.generated.json"
	try:
		variants = [e["variant"] for e in jsonio.load(manifest)["images"]]
	except (ToolError, KeyError, TypeError):
		return []
	found = [generated / f"{name}{'_' + v if v else ''}_{layer}.png" for v in variants for layer in ("color", "normal", "height")]
	return [p for p in [*found, manifest] if p.is_file()]
