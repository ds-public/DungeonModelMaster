"""置き方（placement）。どこへどう置くものかの決まりと、使えない組み合わせの検査。"""

from . import fields

HEIGHT, GAP = 1.6, 0.0
# 付ける相手 → 一緒に指定できる項目
USED = {"floor": ("align", "gap"), "wall": ("height", "gap"), "ceiling": ("align", "gap"), "prop": ("parent",)}
SIDED = ("wall", "corner")		# 壁との間を使う寄せ方
KINDS = ("object", "decal")		# 置き方を持てるパーツの種類


def default(kind):
	"""省略したときの置き方。kind はパーツの種類で、パーティクルは空とする。"""
	return {"decal": {"on": "wall"}, "object": {"on": "floor", "align": "wall"}}.get(kind, {"on": "floor"})


def rule(value, on=None):
	"""実際に使う置き方。使わない項目は含めない。on は、試しに変える付ける相手。"""
	usual, own = default(value.get("kind", "")), value.get("placement")
	base = own or usual
	if on and on != base["on"]:
		base = usual if usual["on"] == on else {"on": on, **({"align": "wall"} if on == "floor" and value.get("kind") == "object" else {})}
	out = {"on": base["on"]}
	if out["on"] in ("floor", "ceiling"):
		out["align"] = base.get("align", "center")
	if out["on"] == "wall":
		out["height"] = base.get("height", HEIGHT)
	if out["on"] == "wall" or out.get("align") in SIDED:
		out["gap"] = base.get("gap", GAP)
	if out["on"] == "prop":
		out["parent"] = base["parent"]
	return out


def short(value):
	"""既定と同じ項目を省いた、ファイルに書く形。"""
	usual = {"align": "center", "height": HEIGHT, "gap": GAP}
	return {k: v for k, v in value.items() if k not in usual or v != usual[k]}


def check(value, issues):
	"""value は、形式の正しいパーツかパーティクル。"""
	own = value.get("placement")
	if own is None:
		return
	if value.get("kind", "object") not in KINDS:
		fields.problem(issues, "placement", ("placement",), "置き方は、置物（object）、デカール（decal）、パーティクルだけに指定できます")
		return
	on = own["on"]
	for key in own:
		if key != "on" and key not in USED[on]:
			fields.problem(issues, "placement", ("placement", key), f"on が {on} のときは、{key} を指定できません")
	if "gap" in own and on != "wall" and "gap" in USED[on] and own.get("align") not in SIDED:
		fields.problem(issues, "placement", ("placement", "gap"), "gap は、on が wall のときと、align が wall か corner のときに指定できます")
	if on == "prop" and "parent" not in own:
		fields.problem(issues, "placement", ("placement", "parent"), "on が prop のときは、parent を指定してください")


def check_parent(value, fetch, issues):
	"""親をたどって、自分に戻らないかを調べる。fetch(名前) は、パーツの内容か None。"""
	name = value.get("placement", {}).get("parent", {}).get("part")
	seen = {value["id"]} if "kind" in value else set()
	while name:
		if name in seen:
			fields.problem(issues, "placement_loop", ("placement", "parent", "part"), "親をたどると、自分に戻ります")
			return
		seen.add(name)
		name = ((fetch(name) or {}).get("placement") or {}).get("parent", {}).get("part")
