"""JSON 形式のモデル。ツールの間の受け渡しに使う。

材質ごとに、重複を除いた頂点（位置、法線、UV、陰影）と、三角形の頂点番号を持つ。
"""

import json
from pathlib import Path

import numpy as np

from . import fbx
from .mesh import Mesh

TYPE, VERSION = "dungeonModel", 1
SUFFIX = ".mesh.json"
DIGITS = 6
# 名前 → 1 頂点あたりの数
LAYERS = {"position": 3, "normal": 3, "uv": 2, "shade": 1}


class ModelError(ValueError):
	"""読めないモデル。"""


def grouped(mesh):
	"""三角形を材質の順に並べ直した Mesh。同じ材質の中の順番は変えない。JSON から読んだものと同じ並びになる。"""
	order = np.argsort(mesh.slot, kind="stable")
	corner = (order[:, None] * 3 + np.arange(3)).reshape(-1)
	return Mesh(mesh.name, list(mesh.materials), *(getattr(mesh, k)[corner] for k in LAYERS), mesh.slot[order])


def _numbers(values):
	"""末尾の 0 を省き、-0 を 0 にする。"""
	texts = (f"{v:.{DIGITS}f}".rstrip("0").rstrip(".") for v in values.reshape(-1).tolist())
	return "[" + ",".join("0" if t == "-0" else t for t in texts) + "]"


def encode(mesh):
	"""Mesh を JSON にする。同じ Mesh からは、必ず同じ内容になる。"""
	surfaces = []
	for i, material in enumerate(mesh.materials):
		corner = np.repeat(mesh.slot == i, 3)
		rows = np.round(np.hstack([getattr(mesh, k)[corner].reshape(-1, n) for k, n in LAYERS.items()]).astype(float), DIGITS) + 0.0
		_, first, index = np.unique(rows, axis=0, return_index=True, return_inverse=True)
		# 頂点は、最初に使われた順に並べる
		order = np.argsort(first)
		place = np.empty(len(order), int)
		place[order] = np.arange(len(order))
		rows, at = rows[first[order]], 0
		lines = [f'"material": {json.dumps(material, ensure_ascii=False)}']
		for k, n in LAYERS.items():
			lines.append(f'"{k}": {_numbers(rows[:, at:at + n])}')
			at += n
		lines.append('"triangles": [' + ",".join(map(str, place[index.reshape(-1)].tolist())) + "]")
		surfaces.append("\t\t{\n" + ",\n".join("\t\t\t" + line for line in lines) + "\n\t\t}")
	head = f'{{\n\t"type": "{TYPE}",\n\t"formatVersion": {VERSION},\n\t"name": {json.dumps(mesh.name, ensure_ascii=False)},\n\t"surfaces": '
	return (head + ("[\n" + ",\n".join(surfaces) + "\n\t]" if surfaces else "[]") + "\n}\n").encode("utf-8")


def _array(value, what):
	"""数値だけの 1 次元の配列。文字列や真偽値を数値とみなさない。"""
	if not isinstance(value, list) or not all(type(v) in (int, float) for v in value):
		raise ModelError(f"{what} は数値の配列ではない")
	try:
		out = np.array(value, float)
	except OverflowError as e:
		raise ModelError(f"{what} の数値が大きすぎる") from e
	if not np.isfinite(out).all():
		raise ModelError(f"{what} に数値でない値がある")
	return out


def decode(data):
	"""JSON を Mesh に戻す。"""
	try:
		value = json.loads(data.decode("utf-8") if isinstance(data, bytes) else data)
	except (ValueError, RecursionError) as e:
		raise ModelError("JSON を読めない") from e
	if not isinstance(value, dict) or value.get("type") != TYPE:
		raise ModelError("迷宮パーツのモデルではない")
	if value.get("formatVersion") != VERSION:
		raise ModelError(f"対応していない版: {value.get('formatVersion')}")
	try:
		name, surfaces = value["name"], value["surfaces"]
		materials = [s["material"] for s in surfaces]
		if not all(isinstance(t, str) for t in (name, *materials)) or len(set(materials)) != len(materials):
			raise ModelError("名前が正しくないか、材質が重複している")
		layers, slot = {k: [] for k in LAYERS}, []
		for i, s in enumerate(surfaces):
			index = _array(s["triangles"], "triangles")
			arrays = {k: _array(s[k], k) for k in LAYERS}
			count = len(arrays["shade"])
			if any(len(a) != count * LAYERS[k] for k, a in arrays.items()) or len(index) % 3:
				raise ModelError(f"{materials[i]} の要素の数が一致しない")
			if len(index) and (index.min() < 0 or index.max() >= count or (index % 1).any()):
				raise ModelError(f"{materials[i]} の頂点番号が正しくない")
			index = index.astype(int)
			for k, a in arrays.items():
				layers[k].append((a if k == "shade" else a.reshape(-1, LAYERS[k]))[index])
			slot.append(np.full(len(index) // 3, i, np.int64))
	except (KeyError, TypeError) as e:
		raise ModelError(f"必要な項目がない: {e}") from e
	if not surfaces:
		raise ModelError("面がない")
	return Mesh(name, materials, *(np.concatenate(v) for v in layers.values()), np.concatenate(slot))


def load(path):
	"""parts.json の mesh が指すファイルを読む。以前の書き出しの FBX も読める。"""
	path = Path(path)
	try:
		data = path.read_bytes()
	except OSError as e:
		raise ModelError(f"モデルを読めない: {path}") from e
	if path.suffix.lower() == ".fbx":
		try:
			return fbx.decode(data)
		except fbx.FbxError as e:
			raise ModelError(f"{path.name}: {e}") from e
	try:
		return decode(data)
	except ModelError as e:
		raise ModelError(f"{path.name}: {e}") from e
