"""パーツセットの環境（光、フォグ、空、色味、画面の演出）。CLI と GUI で共有する。

一覧の先頭を、選ばないときに使う環境とする。どの環境も、それだけで決まり、ほかの環境の値を引き継がない。
省いた項目は、formats.py の既定値で補う。
"""

import copy

from dungeon_kit import daytime

from ..errors import ToolError
from . import fields, formats

LIMIT = formats.ENVIRONMENTS
TEXTS = ("id", "name", "memo")


def listed(value):
	"""セットの内容から、環境の一覧の写し。書いていなければ、既定の環境 1 つ。"""
	return copy.deepcopy(value.get("environments") or formats.FIRST)


def full(environment):
	"""既定値を補った環境。演出の省いた項目は、動かし方に合わせて補う。"""
	out = formats.ENVIRONMENT.fill(environment)
	if "screen" in out:
		out["screen"] = {**copy.deepcopy(formats.MOTIONS[out["screen"]["motion"]]), **out["screen"]}
		out["screen"] = {k: out["screen"][k] for k in formats.SCREEN}
	return out


def filled(value):
	"""セットの内容から、既定値を補った一覧。"""
	return [full(v) for v in listed(value)]


def default():
	"""どのセットにもよらない、既定の環境。"""
	return full(formats.FIRST[0])


def find(items, id):
	"""識別名の番号。"""
	for i, item in enumerate(items):
		if item["id"] == id:
			return i
	raise ToolError("not_found", f"環境 {id} はありません", id)


def pick(items, id=None):
	"""識別名の環境。指定がないか、見つからなければ、先頭のもの。"""
	return next((v for v in items if v["id"] == id), items[0])


def textures(items):
	"""環境で使うテクスチャの名前。"""
	out = []
	for item in items:
		for own in (item, *item.get("times", {}).values()):
			out += [v["texture"] for v in own.get("sky", {}).get("layers", ())]
		out += item.get("screen", {}).get("texture", ())
	return list(dict.fromkeys(out))


def shown(environment, time=None, trial=None):
	"""実際に使う {組: {項目: 値}}。environment は full の値、time は、ゲームの時刻に従う環境を見る時間帯。

	trial は、保存せずに試す {組: {項目: 値}} で、時間帯の値よりも優先する。
	"""
	trial, time = trial or {}, daytime.chosen(environment["time"], time)
	own = environment["times"].get(time, {})
	values = {g: {**environment[g], **trial.get(g, {})} for g in daytime.GROUPS}
	return daytime.settings(values, time, {time: {g: {**own.get(g, {}), **trial.get(g, {})} for g in daytime.GROUPS}})


#-----------------------------------------------------------
# 一覧を変える操作。どれも、渡された一覧をその場で変える

def _field(path, item):
	"""「fog.end」や「times.night.fog.color」が指す項目。"""
	at = formats.ENVIRONMENT
	for key in path.split("."):
		at = at.fields.get(key) if isinstance(at, fields.Record) else None
		if at is None:
			raise ToolError("path_invalid", f"環境の項目が正しくありません: {path}", item["id"])
	return at


def put(item, assignments):
	"""assignments は {経路: 値}。値が None なら、項目を取り除いて既定値に戻す。"""
	for path, value in assignments.items():
		_field(path, item)
		*parents, last = path.split(".")
		if value is None and path == "id":
			raise ToolError("arguments", "id は省けません", item["id"])
		if path == "screen.motion" and "screen" in item and item["screen"].get("motion") != value:
			# 動かし方に合う値へ変わるよう、同時に指定していないものは取り除く
			for key in formats.SUITED:
				if f"screen.{key}" not in assignments:
					item["screen"].pop(key, None)
		chain = [item]
		for key in parents:
			chain.append(chain[-1].setdefault(key, {}))
		if value is None:
			chain[-1].pop(last, None)
		else:
			chain[-1][last] = copy.deepcopy(value)
		for key, above, below in reversed(list(zip(parents, chain, chain[1:]))):
			if not below:
				del above[key]


def free(items, text):
	"""一覧にない識別名。"""
	found, n = text, 2
	while any(v["id"] == found for v in items):
		found, n = f"{text[:58]}_{n}", n + 1
	return found


def add(items, item):
	if len(items) >= LIMIT:
		raise ToolError("limit", f"環境は {LIMIT} 個までです")
	if any(v["id"] == item.get("id") for v in items):
		raise ToolError("already_exists", f"環境 {item['id']} がすでにあります", item["id"])
	items.append(copy.deepcopy(item))


def move(items, index, to):
	items.insert(min(max(0, to), len(items) - 1), items.pop(index))


def remove(items, index):
	if len(items) == 1:
		raise ToolError("last_environment", "最後の 1 つは消せません", items[index]["id"])
	del items[index]


#-----------------------------------------------------------
# 検査

def check(items, issues):
	"""形式の正しい一覧の、項目どうしの関係を調べる。"""
	seen = set()
	for i, item in enumerate(items):
		at, value = ("environments", i), full(item)
		if value["id"] in seen:
			fields.problem(issues, "duplicate", (*at, "id"), f"{value['id']} が重複しています")
		seen.add(value["id"])
		for path, own in ((at, {}), *(((*at, "times", t), v) for t, v in value["times"].items())):
			for group, low, high in (("fog", "start", "end"), ("sky", "darkStart", "darkEnd")):
				both = {**value[group], **own.get(group, {})}
				if both[low] >= both[high]:
					fields.problem(issues, "range", (*path, group, high), f"{low} より大きくしてください")
			for k, layer in enumerate((own or value).get("sky", {}).get("layers", ())):
				if layer["bottom"] >= layer["top"]:
					fields.problem(issues, "range", (*path, "sky", "layers", k, "top"), "bottom より大きくしてください")
		screen = value.get("screen")
		if screen and len(set(screen["texture"])) != len(screen["texture"]):
			fields.problem(issues, "duplicate", (*at, "screen", "texture"), "同じ絵を重ねて指定できません")
		if screen and screen["size"][0] > screen["size"][1]:
			fields.problem(issues, "range", (*at, "screen", "size"), "小さい値、大きい値の順に指定してください")
