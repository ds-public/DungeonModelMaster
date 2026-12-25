"""ドット単位の手直し。生成した絵に、記録した操作を順番に重ねる。

座標は出力する画像の画素で、左上が原点。端を越えた分は反対側へ続く。
"""

import numpy as np

from ..assets import fields, formats, jsonio
from ..errors import ToolError
from .noise import to_rgb

HEIGHT_LIMIT = 0.5


def path(store, target, variant=None):
	return store.assets / target.set / "textures" / f"{target.name}{'.' + variant if variant else ''}.edits.json"


def base_hash(texture, variant=None):
	"""石の並びと画素の位置を決める項目から求める。配色を変えても変わらない。"""
	value = {k: texture[k] for k in ("size", "pixels", "paintPixels", "seed", "pattern")}
	if variant and "layoutSeed" in variant:
		value["layoutSeed"] = variant["layoutSeed"]
	return jsonio.digest(value)


def check(value, target, texture, variant, label):
	"""手直しの誤りを返す。texture は既定値を補った値で、読めない場合は None。"""
	issues = []
	formats.EDITS.check(value, (label,), issues)
	if issues:
		return issues
	if value["texture"] != target.name:
		fields.problem(issues, "name_mismatch", (label, "texture"), f"テクスチャの名前 {target.name} と一致していません")
	if value.get("variant") != variant:
		fields.problem(issues, "name_mismatch", (label, "variant"), "ファイル名の絵柄違いと一致していません")
	if texture is None:
		return issues
	if variant and variant not in [v["name"] for v in texture["variants"]]:
		fields.problem(issues, "variant_missing", (label, "variant"), f"絵柄違い {variant} はありません")
	width, height = texture["pixels"]
	for i, op in enumerate(value["operations"]):
		at = (label, "operations", i)
		if op["op"] == "setPixels":
			_check_pixels(op, at, width, height, issues)
			continue
		_, _, w, h = op["from"]
		if not (1 <= w <= width and 1 <= h <= height):
			fields.problem(issues, "range", (*at, "from"), f"幅と高さは 1～{width}、1～{height} で指定してください")
		elif op.get("feather", 0) * 2 > min(w, h):
			fields.problem(issues, "range", (*at, "feather"), "範囲の短い辺の半分以下にしてください")
		if len(set(op["layers"])) != len(op["layers"]):
			fields.problem(issues, "duplicate", (*at, "layers"), "同じ層が重複しています")
		for key in ("from", "to"):
			if op[key][0] >= width or op[key][1] >= height:
				fields.problem(issues, "range", (*at, key), f"位置が画像 {width}×{height} の外です")
	return issues


def _check_pixels(op, at, width, height, issues):
	rows = op["rows"]
	if op["x"] >= width or op["y"] >= height:
		fields.problem(issues, "range", at, f"位置が画像 {width}×{height} の外です")
	if any(len(r) != len(rows[0]) for r in rows):
		fields.problem(issues, "rows", (*at, "rows"), "各行の画素の数を揃えてください")
	if len(rows) > height or len(rows[0]) > width:
		fields.problem(issues, "range", (*at, "rows"), f"画像 {width}×{height} より大きくできません")
	for y, row in enumerate(rows):
		for x, cell in enumerate(row):
			if cell is None:
				continue
			good = isinstance(cell, str) if op["layer"] == "color" else not isinstance(cell, str) and abs(cell) <= HEIGHT_LIMIT
			if not good:
				text = "#RRGGBB か null" if op["layer"] == "color" else f"-{HEIGHT_LIMIT}～{HEIGHT_LIMIT} の数値か null"
				fields.problem(issues, "cell", (*at, "rows", y, x), f"{text} を指定してください")
				return


def load(store, target, texture, variant=None):
	"""手直しの内容。なければ None。"""
	file = path(store, target, variant)
	if not file.is_file():
		return None
	value = jsonio.load(file, file.name)
	issues = check(value, target, texture, variant, file.name)
	if issues:
		raise ToolError("format_invalid", "手直しに誤りがあります", str(target), issues)
	return value


def _cells(x, y, w, h, shape):
	return np.ix_((np.arange(h) + y) % shape[0], (np.arange(w) + x) % shape[1])


def apply(color, height, operations):
	"""操作を重ねた (色, 高さ) を返す。元の配列は変えない。"""
	layers = {"color": color.copy(), "height": height.copy()}
	for op in operations:
		if op["op"] == "setPixels":
			image, rows = layers[op["layer"]], op["rows"]
			at = _cells(op["x"], op["y"], len(rows[0]), len(rows), image.shape)
			mask = np.array([[c is not None for c in row] for row in rows])
			if op["layer"] == "color":
				new = np.array([[to_rgb(c or "#000000") for c in row] for row in rows])
			else:
				new = np.array([[c or 0.0 for c in row] for row in rows], float)
			part = image[at]
			part[mask] = new[mask]
			image[at] = part
			continue
		(x, y, w, h), feather = op["from"], op.get("feather", 0)
		# 縁からの距離に応じて、元の絵となじませる
		far = np.minimum(np.minimum(np.arange(w), np.arange(w)[::-1])[None, :], np.minimum(np.arange(h), np.arange(h)[::-1])[:, None])
		weight = np.clip((far + 1) / (feather + 1), 0, 1)
		for name in op["layers"]:
			image = layers[name]
			source, at = image[_cells(x, y, w, h, image.shape)], _cells(*op["to"], w, h, image.shape)
			k = weight[..., None] if image.ndim == 3 else weight
			image[at] = image[at] * (1 - k) + source * k
	return layers["color"], layers["height"]


def touched(operations, width):
	"""書き換える画素の列（0～幅-1）。"""
	out = set()
	for op in operations:
		x, w = (op["x"], len(op["rows"][0])) if op["op"] == "setPixels" else (op["to"][0], op["from"][2])
		out |= {(x + i) % width for i in range(w)}
	return out
