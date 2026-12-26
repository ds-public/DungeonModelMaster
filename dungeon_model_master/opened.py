"""いま画面で開いているプロジェクトの記録。AI が「開いているパーツセット」を知るために使い、ツールのフォルダの .system に置く。"""

from pathlib import Path

from . import preview
from .assets import about, jsonio, lock
from .assets.store import Store, Target
from .errors import ToolError
from .system_folder import system_folder


def _path():
	return system_folder() / "Opened.json"


def _read():
	try:
		value = jsonio.load(_path())
		return [p for p in value["projects"] if isinstance(p, str)]
	except (ToolError, KeyError, TypeError):
		return []


def _write(names):
	jsonio.commit({_path(): jsonio.dumps({"type": "dungeonModelOpened", "formatVersion": 1, "projects": names}).encode("utf-8")})


def note(root):
	"""開いたことを残す。異常終了で残ったものは、ここで除く。"""
	_write([str(root), *(p for p in roots() if p != str(root))])


def forget(root):
	_write([p for p in roots() if p != str(root)])


def roots():
	"""実際に開いているものだけを、新しく開いた順に返す。"""
	return [p for p in _read() if lock.screen(Path(p))]


def current():
	"""開いているプロジェクトと、その画面で選んでいるパーツセット。"""
	out = []
	for text in roots():
		root = Path(text)
		entry = {"project": text, "name": root.name, "set": None, "setName": "", "selected": "", "display": ""}
		try:
			entry["name"] = about.name(root)
			store = Store(root)
			view = preview.current_view(store)
			entry.update(set=view.get("set"), selected=view.get("selected", ""), display=view.get("display", ""))
			if entry["set"] and store.exists(Target(entry["set"])):
				entry["setName"] = store.read(Target(entry["set"])).get("name", "")
		except ToolError as e:
			entry["problem"] = e.message
		out.append(entry)
	return out
