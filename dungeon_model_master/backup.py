"""未保存の変更のバックアップ。異常終了に備えて、画面が一定の間隔で 1 つだけ残す。

最後に保存した後の変更（変わったファイルの全文。消したファイルは null）だけを残す。その後に保存されていたら、使わない。
"""

import base64
import datetime
import time
from pathlib import PurePosixPath

from .assets import history, jsonio
from .assets.places import STATE, renewed
from .errors import ToolError

KIND = {"type": "dungeonBackup", "formatVersion": 1}


def path(store):
	return store.root / STATE / "backup.json"


def write(store, pending, text):
	files = {p: None if data is None else base64.b64encode(data).decode("ascii") for p, data in pending.items()}
	jsonio.commit({path(store): jsonio.dumps({**KIND, "time": time.time(), "text": text, "files": files}).encode("utf-8")})


def drop(store):
	path(store).unlink(missing_ok=True)


def _known(name):
	"""制作データのファイルか。書き換えられたバックアップから、ほかのファイルに触れない。"""
	parts = name.split("/")
	return len(parts) in (2, 3) and not {"", ".", ".."} & {*parts} and not any(c in name for c in "\\:") and any(PurePosixPath("/".join(parts[1:])).full_match(p) for p in history.SOURCES)


def newer(store):
	"""最後に保存した後のバックアップを、(その日時, 最後に保存した日時, 内容, 説明) で返す。ないか、壊れていれば None。"""
	if not path(store).is_file():
		return None
	try:
		value = jsonio.load(path(store))
		if not isinstance(value, dict) or {k: value.get(k) for k in KIND} != KIND or not value["files"] or not all(map(_known, map(renewed, value["files"]))):
			return None
		files = {renewed(p): None if data is None else base64.b64decode(data, validate=True) for p, data in value["files"].items()}
		last = max(((store.assets / p).stat().st_mtime for p in history.scan(store)), default=0)
		if last >= value["time"]:
			return None
		return datetime.datetime.fromtimestamp(value["time"]), datetime.datetime.fromtimestamp(last), files, str(value["text"])
	except (ToolError, KeyError, TypeError, ValueError, AttributeError, OSError, OverflowError):
		return None
