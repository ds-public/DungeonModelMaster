"""バイナリ FBX（7.4）の書き出しと読み戻し。標準ライブラリと NumPy だけを使う。

座標は右手系、Y が上、単位はメートル。Unity は読み込み時に X を反転して左手系へ直す。
"""

import struct
import zlib

import numpy as np

from .mesh import Mesh

VERSION = 7400
MAGIC = b"Kaydara FBX Binary  \x00\x1a\x00"
# 作成日時、ファイル ID、末尾の値は組で整合している必要があるため、固定の組を使う
CREATION_TIME = "1970-01-01 10:00:00:000"
FILE_ID = bytes.fromhex("28b32aebb624ccc2bfc8b02aa92bfcf1")
FOOT_ID = bytes.fromhex("fabcab09d0c8d466b176fb831cf7267e")
FOOT_MAGIC = bytes.fromhex("f85a8c6adef5d97eece90ce3758f290b")


class FbxError(ValueError):
	"""読めない FBX。"""


class Long(int):
	"""64 ビット整数として書く値。"""


def pack_value(v):
	if isinstance(v, np.ndarray):
		code = {"f": b"d", "i": b"i"}[v.dtype.kind]
		raw = v.astype("<f8" if code == b"d" else "<i4").tobytes()
		packed = zlib.compress(raw)
		return code + struct.pack("<III", v.size, 1, len(packed)) + packed
	if isinstance(v, bool):
		return b"C" + struct.pack("<?", v)
	if isinstance(v, Long):
		return b"L" + struct.pack("<q", v)
	if isinstance(v, int):
		return b"I" + struct.pack("<i", v)
	if isinstance(v, float):
		return b"D" + struct.pack("<d", v)
	code, raw = (b"R", v) if isinstance(v, bytes) else (b"S", v.encode("utf-8"))
	return code + struct.pack("<I", len(raw)) + raw


def node(name, *values, children=None):
	return name, values, children


def pack_node(item, offset):
	name, values, children = item
	props = b"".join(pack_value(v) for v in values)
	head = 13 + len(name)
	body = b""
	if children is not None:
		for child in children:
			body += pack_node(child, offset + head + len(props) + len(body))
		body += b"\0" * 13
	end = offset + head + len(props) + len(body)
	return struct.pack("<IIIB", end, len(values), len(props), len(name)) + name.encode("ascii") + props + body


def prop(name, kind, label, flag, *values):
	return node("P", name, kind, label, flag, *values)


def layer(kind, mapping, reference, *data, name=""):
	return node(kind, 0, children=[node("Version", 101), node("Name", name), node("MappingInformationType", mapping),
		node("ReferenceInformationType", reference), *data])


def encode(mesh):
	"""Mesh をバイナリ FBX にする。"""
	name, materials, slots = mesh.name, mesh.materials, mesh.slot.astype(np.int64)
	uv = mesh.uv.astype(float)
	points, index = np.unique(np.round(mesh.position.astype(float), 6), axis=0, return_inverse=True)
	index = index.reshape(-1).copy()
	# 各多角形の最後の番号は、ビット反転して区切りを示す
	index[2::3] = -index[2::3] - 1
	coords, uv_index = np.unique(np.round(uv, 6), axis=0, return_inverse=True)
	colors = np.repeat(mesh.shade.astype(float)[:, None], 4, axis=1)
	colors[:, 3] = 1.0
	sequence = np.arange(len(mesh.position))
	geometry_id, model_id = Long(1000001), Long(1000002)
	material_ids = [Long(2000001 + i) for i in range(len(materials))]

	geometry = node("Geometry", geometry_id, f"{name}\0\1Geometry", "Mesh", children=[
		node("Properties70", children=[]), node("GeometryVersion", 124),
		node("Vertices", points.reshape(-1)), node("PolygonVertexIndex", index),
		layer("LayerElementNormal", "ByPolygonVertex", "Direct", node("Normals", mesh.normal.astype(float).reshape(-1))),
		layer("LayerElementColor", "ByPolygonVertex", "IndexToDirect", node("Colors", colors.reshape(-1)), node("ColorIndex", sequence), name="AO"),
		layer("LayerElementUV", "ByPolygonVertex", "IndexToDirect", node("UV", coords.reshape(-1)), node("UVIndex", uv_index.reshape(-1)), name="UVMap"),
		layer("LayerElementMaterial", "ByPolygon", "IndexToDirect", node("Materials", slots)),
		node("Layer", 0, children=[node("Version", 100)] + [
			node("LayerElement", children=[node("Type", k), node("TypedIndex", 0)])
			for k in ("LayerElementNormal", "LayerElementColor", "LayerElementUV", "LayerElementMaterial")]),
	])
	model = node("Model", model_id, f"{name}\0\1Model", "Mesh", children=[
		node("Version", 232), node("Properties70", children=[
			prop("DefaultAttributeIndex", "int", "Integer", "", 0),
			prop("Lcl Translation", "Lcl Translation", "", "A", 0.0, 0.0, 0.0),
			prop("Lcl Rotation", "Lcl Rotation", "", "A", 0.0, 0.0, 0.0),
			prop("Lcl Scaling", "Lcl Scaling", "", "A", 1.0, 1.0, 1.0)]),
		node("Shading", True), node("Culling", "CullingOff")])
	surfaces = [node("Material", i, f"{m}\0\1Material", "", children=[
		node("Version", 102), node("ShadingModel", "Phong"), node("MultiLayer", 0),
		node("Properties70", children=[prop("DiffuseColor", "Color", "", "A", 0.8, 0.8, 0.8)])]) for i, m in zip(material_ids, materials)]
	settings = [("UpAxis", 1), ("UpAxisSign", 1), ("FrontAxis", 2), ("FrontAxisSign", 1), ("CoordAxis", 0), ("CoordAxisSign", 1), ("OriginalUpAxis", -1), ("OriginalUpAxisSign", 1)]
	links = [(model_id, Long(0)), (geometry_id, model_id)] + [(i, model_id) for i in material_ids]
	stamp = [node(k, v) for k, v in (("Version", 1000), ("Year", 1970), ("Month", 1), ("Day", 1), ("Hour", 10), ("Minute", 0), ("Second", 0), ("Millisecond", 0))]

	tree = [
		node("FBXHeaderExtension", children=[node("FBXHeaderVersion", 1003), node("FBXVersion", VERSION), node("EncryptionType", 0),
			node("CreationTimeStamp", children=stamp), node("Creator", "DungeonModelMaster")]),
		node("FileId", FILE_ID), node("CreationTime", CREATION_TIME), node("Creator", "DungeonModelMaster"),
		# UnitScaleFactor は 1 単位の長さ（cm）。100 でメートルになる
		node("GlobalSettings", children=[node("Version", 1000), node("Properties70", children=[prop(k, "int", "Integer", "", v) for k, v in settings] + [
			prop("UnitScaleFactor", "double", "Number", "", 100.0), prop("OriginalUnitScaleFactor", "double", "Number", "", 100.0)])]),
		node("Documents", children=[node("Count", 1), node("Document", Long(3000001), "", "Scene", children=[node("RootNode", Long(0))])]),
		node("References", children=[]),
		node("Definitions", children=[node("Version", 100), node("Count", 3 + len(materials))] + [
			node("ObjectType", k, children=[node("Count", c)]) for k, c in (("GlobalSettings", 1), ("Geometry", 1), ("Model", 1), ("Material", len(materials)))]),
		node("Objects", children=[geometry, model, *surfaces]),
		node("Connections", children=[node("C", "OO", a, b) for a, b in links]),
		node("Takes", children=[node("Current", "")]),
	]
	out = bytearray(MAGIC + struct.pack("<I", VERSION))
	for item in tree:
		out += pack_node(item, len(out))
	out += b"\0" * 13 + FOOT_ID + b"\0" * 4
	out += b"\0" * (16 - len(out) % 16)
	out += struct.pack("<I", VERSION) + b"\0" * 120 + FOOT_MAGIC
	return bytes(out)


def read_value(data, at):
	code = data[at:at + 1]
	at += 1
	simple = {b"C": "<?", b"Y": "<h", b"I": "<i", b"L": "<q", b"F": "<f", b"D": "<d"}
	if code in simple:
		return struct.unpack_from(simple[code], data, at)[0], at + struct.calcsize(simple[code])
	if code in (b"S", b"R"):
		size = struct.unpack_from("<I", data, at)[0]
		raw = data[at + 4:at + 4 + size]
		return raw.decode("utf-8") if code == b"S" else raw, at + 4 + size
	kinds = {b"d": "<f8", b"f": "<f4", b"i": "<i4", b"l": "<i8", b"b": "?"}
	if code not in kinds:
		raise FbxError(f"未対応の値の種類: {code!r}")
	count, encoding, size = struct.unpack_from("<III", data, at)
	raw = data[at + 12:at + 12 + size]
	values = np.frombuffer(zlib.decompress(raw) if encoding else raw, kinds[code])
	if len(values) != count:
		raise FbxError("配列の要素数が一致しない")
	return values, at + 12 + size


def read_nodes(data, at, end):
	nodes = []
	while at < end:
		stop, count, size, length = struct.unpack_from("<IIIB", data, at)
		if stop == 0:
			return nodes
		if not at < stop <= end:
			raise FbxError("データの範囲が正しくない")
		name = data[at + 13:at + 13 + length].decode("ascii")
		at += 13 + length
		values, limit = [], at + size
		for _ in range(count):
			value, at = read_value(data, at)
			values.append(value)
		if at != limit:
			raise FbxError(f"{name} の値の長さが一致しない")
		nodes.append((name, values, read_nodes(data, at, stop)))
		at = stop
	return nodes


def decode(data):
	"""encode が書いた FBX を Mesh に戻す。ほかのソフトの FBX は、同じ構成のものだけを読める。"""
	try:
		return _decode(data)
	except FbxError:
		raise
	except (struct.error, zlib.error, ValueError, IndexError, KeyError, StopIteration, TypeError, RecursionError) as e:
		raise FbxError(f"FBX を読めない: {type(e).__name__}") from e


def _decode(data):
	if not data.startswith(MAGIC) or struct.unpack_from("<I", data, 23)[0] != VERSION:
		raise FbxError("対応していない FBX")
	root = {n: (v, c) for n, v, c in read_nodes(data, 27, len(data))}

	def find(items, key):
		return next((v, c) for n, v, c in items if n == key)

	geometry = find(root["Objects"][1], "Geometry")[1]

	def array(layer_name, key):
		return find(find(geometry, layer_name)[1], key)[0][0]

	index = find(geometry, "PolygonVertexIndex")[0][0].astype(np.int64)
	if len(index) % 3 or (index[2::3] >= 0).any() or (index[0::3] < 0).any() or (index[1::3] < 0).any():
		raise FbxError("三角形だけで構成された FBX ではない")
	index[2::3] = -index[2::3] - 1
	unit = next(c[4] for _, c, _ in find(root["GlobalSettings"][1], "Properties70")[1] if c[0] == "UnitScaleFactor")
	if unit != 100.0:
		raise FbxError("単位がメートルではない")
	title = next(v[1] for n, v, _ in root["Objects"][1] if n == "Model")
	mesh = Mesh(
		name=title.split("\0")[0],
		materials=[v[1].split("\0")[0] for n, v, _ in root["Objects"][1] if n == "Material"],
		position=find(geometry, "Vertices")[0][0].reshape(-1, 3)[index],
		normal=array("LayerElementNormal", "Normals").reshape(-1, 3),
		uv=array("LayerElementUV", "UV").reshape(-1, 2)[array("LayerElementUV", "UVIndex")],
		shade=array("LayerElementColor", "Colors").reshape(-1, 4)[array("LayerElementColor", "ColorIndex")][:, 0],
		slot=array("LayerElementMaterial", "Materials"),
	)
	count = len(index)
	if not (len(mesh.normal) == len(mesh.uv) == len(mesh.shade) == len(mesh.slot) * 3 == count) or (count and not 0 <= mesh.slot.min() <= mesh.slot.max() < len(mesh.materials)):
		raise FbxError("要素の数が一致しない")
	return mesh
