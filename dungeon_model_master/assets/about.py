"""プロジェクトの管理ファイル。名前、説明、最後に保存した日時を、プロジェクトのフォルダの直下に置く。

なくてもプロジェクトは使える。以前の版で作ったプロジェクトでは、次に保存したときに作る。
手順の参考: SpriteMaster sprite_master/adapters/workspace.py
"""

import datetime

from ..errors import ToolError
from . import jsonio

SUFFIX = ".dmm.json"
HEAD = {"type": "dungeonModelAbout", "formatVersion": 1}
NAME_LIMIT, MEMO_LIMIT, TIME = 100, 1000, "%Y-%m-%dT%H:%M:%SZ"


def path(root):
	"""使う管理ファイル。フォルダの名前を変えても使えるよう、1 つだけなら、フォルダと名前が違っていてもよい。"""
	found = [p for p in root.glob("*" + SUFFIX) if p.is_file()]
	own = root / (root.name + SUFFIX)
	same = [p for p in found if p.name.casefold() == own.name.casefold()]
	if same or len(found) == 1:
		return (same or found)[0]
	if found:
		raise ToolError("about_duplicate", f"プロジェクトの管理ファイルが複数あります。{own.name} だけを残してください", str(root))
	return own


def name_problem(value):
	"""プロジェクトの名前に使えない理由。なければ空。"""
	if isinstance(value, str) and 1 <= len(value) <= NAME_LIMIT and value == value.strip() and len(value.splitlines()) == 1:
		return ""
	return f"名前は、1～{NAME_LIMIT} 文字の 1 行にしてください。前後の空白は使えません"


def check(value, label):
	found = ""
	if not isinstance(value, dict) or {k: value.get(k) for k in HEAD} != HEAD:
		found = f"type は {HEAD['type']}、formatVersion は {HEAD['formatVersion']} にしてください"
	elif unknown := value.keys() - HEAD.keys() - {"name", "memo", "savedAt"}:
		found = f"知らない項目があります: {'、'.join(sorted(unknown))}"
	elif "name" in value and name_problem(value["name"]):
		found = name_problem(value["name"])
	elif not isinstance(value.get("memo", ""), str) or len(value.get("memo", "")) > MEMO_LIMIT:
		found = f"説明は、{MEMO_LIMIT} 文字までの文字列にしてください"
	elif "savedAt" in value:
		try:
			datetime.datetime.strptime(value["savedAt"], TIME)
		except (TypeError, ValueError):
			found = "savedAt は、2026-12-26T03:00:00Z の形の日時にしてください"
	if found:
		raise ToolError("format_invalid", f"プロジェクトの管理ファイルに誤りがあります: {found}", label)
	return {k: v for k, v in value.items() if k not in HEAD}


def read(root):
	"""name、memo、savedAt のうち、あるもの。管理ファイルがなければ空。"""
	place = path(root)
	return check(jsonio.load(place, place.name), place.name) if place.is_file() else {}


def name(root):
	"""プロジェクトの名前。付けていなければ、フォルダの名前。"""
	return read(root).get("name") or root.name


def saved(root, others):
	"""最後に保存した日時。記録がなければ others の、最も新しい更新日時。どちらもなければ None。"""
	text = read(root).get("savedAt")
	if text:
		at = datetime.datetime.strptime(text, TIME).replace(tzinfo=datetime.UTC)
	else:
		times = [p.stat().st_mtime for p in others]
		if not times:
			return None
		at = datetime.datetime.fromtimestamp(max(times), datetime.UTC)
	return at.astimezone()


def stamped(root, changes):
	"""今の内容に changes と保存した日時を加えた、{パス: 内容}。空の値は、項目ごと除く。"""
	values = {**read(root), **changes, "savedAt": f"{datetime.datetime.now(datetime.UTC):{TIME}}"}
	value = {**HEAD, **{k: values[k] for k in ("name", "memo", "savedAt") if values.get(k)}}
	place = path(root)
	check(value, place.name)
	return {place: jsonio.dumps(value).encode("utf-8")}


def write(root, **changes):
	"""名前と説明（name、memo）を変え、保存した日時とともに書く。"""
	jsonio.commit(stamped(root, changes))
