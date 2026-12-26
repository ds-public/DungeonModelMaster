"""制作データを変える操作の共通の手順。作業状態を確かめ、変わった内容を履歴に残す。"""

import shutil
import uuid
from pathlib import Path

from . import export, work
from .assets import about, formats, history, jsonio, lock
from .assets.places import STATE
from .assets.store import Store, Target
from .errors import ToolError
from .texture import images


RELIST = "パーツセットに含めるものの変更"
PROPERTY = "プロパティの変更"
RELABEL = "名前とメモの変更"		# GUI で名前とメモだけを変えたときの説明


def _human():
	"""画面からの操作の印。同じ秒に続けた操作も、別の作業として戻せるようにする。"""
	return f"human-{uuid.uuid4().hex[:12]}"


def recorded(store, text, state, action):
	"""action を実行し、(結果, 履歴の番号) を返す。番号は、変更がなければ None。"""
	about.read(store.root)		# 管理ファイルが壊れていれば、何も変えずに止める
	before = history.scan(store)
	history.catch_up(store, before, work.now())
	number = None
	try:
		result = action()
	finally:
		# 途中で失敗しても、済んだ変更は残す
		number = history.record(store, before, history.scan(store), text, state, work.now())
		if number:
			about.write(store.root)		# 保存した日時を残す
	return result, number


def by_ai(store, text, action):
	"""CLI からの変更。排他は呼び出し側で取る。"""
	state = work.touch(store, text)
	return recorded(store, text, {"id": state["id"], "text": state["text"]}, action)


def refresh(store, sets):
	"""セットの古くなった画像を作り直す。一度作ったものは、控えから戻す。"""
	for name in sets:
		for target in store.targets(name) if store.exists(Target(name)) else []:
			if target.kind == "textures":
				images.generate(store, target, keep_edits=True)


def differences(old, new):
	"""old を new にする変更。{相対パス: 内容（None は削除）}。"""
	return {p: new.get(p) for p in sorted({*old, *new}) if old.get(p) != new.get(p)}


def draft(store, files, folder, fresh=True):
	"""files の内容を folder に置き、画像も揃えた下書きを返す。履歴や表示設定の場所は、元のプロジェクトのままとする。fresh でなければ、画像は今のものを使う。"""
	history.place(files, folder)
	other = Store(store.root)
	other.assets = Path(folder) / "assets"
	other.assets.mkdir(parents=True, exist_ok=True)
	for name in other.sets():
		if (store.assets / name / "generated").is_dir():
			shutil.copytree(store.assets / name / "generated", other.assets / name / "generated")
		jsonio.commit({p: None for p in history.leftovers(other, name)})
	if fresh:
		refresh(other, other.sets())
	return other


def save_by_human(store, pending, base, text, force=False):
	"""GUI の未保存の変更を書き、履歴に残す。base は、変更を始めたときの内容。外でも変わっていれば、force でない限り書かない。

	書き出し済みの一覧の名前とメモも揃え、マップエディタにすぐ伝わるようにする。プロパティを変えたものは、書き出し直す。揃えられなかったセットを返す。
	"""
	with lock.exclusive(store.root, 3):
		if work.read(store)["state"] == "active":
			raise ToolError("working", "AI が作業中のため、保存できません")
		now = history.scan(store)
		moved = [p for p in pending if now.get(p) != base.get(p)]
		if moved and not force:
			raise ToolError("file_changed", "画面の外で変わったファイルがあるため、保存できません", "、".join(moved[:5]))
		sets = sorted({p.split("/")[0] for p in pending})

		def action():
			jsonio.commit({store.assets / p: data for p, data in pending.items()})
			for name in sets:
				jsonio.commit({p: None for p in history.leftovers(store, name)})
			refresh(store, sets)
		recorded(store, text, {"id": _human(), "text": "GUI で名前とメモを変更" if text == RELABEL else "GUI で復元" if text.startswith("履歴 ") else f"GUI で{text}"}, action)
		failed = []
		for name in sets:
			try:
				if store.exists(Target(name)):
					if PROPERTY in text:
						# パスは {セット}/{種類}/{名前}.… の形
						touched = [p.split("/") for p in pending if p.split("/")[0] == name and p.count("/") == 2]
						export.renew(store, name, [Target(name, kind, file.split(".")[0]) for _, kind, file in touched if kind in formats.KINDS])
					export.relabel(store, name)
			except ToolError:
				failed.append(name)
		return failed


def by_human(store, text, action):
	"""画面から直ちに行う変更。セットの追加と削除、インポートに使う。"""
	with lock.exclusive(store.root, 3):
		if work.read(store)["state"] == "active":
			raise ToolError("working", "AI が作業中のため、変更できません")
		return recorded(store, text, {"id": _human(), "text": f"GUI で{text}"}, action)[0]


def presets_path(store):
	return store.root / STATE / "presets.json"


def load_presets(store):
	"""名前を付けた表示設定。壊れている場合は空とする。"""
	try:
		value = jsonio.load(presets_path(store))
	except ToolError:
		return {}
	return value["presets"] if isinstance(value, dict) and isinstance(value.get("presets"), dict) else {}


def save_presets(store, presets):
	jsonio.commit({presets_path(store): jsonio.dumps({"type": "dungeonPresets", "formatVersion": 1, "presets": presets}).encode("utf-8")})
