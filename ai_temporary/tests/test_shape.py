"""形状の生成、モデルの形式、書き出し。"""

import copy
import hashlib
import json
import math
import shutil
from pathlib import Path

import numpy as np
import pytest
from dungeon_kit import catalog, fbx, model
from dungeon_kit.mesh import Mesh, placement, problems, rotation
from PIL import Image

from conftest import SAMPLE
from dungeon_model_master import export
from dungeon_model_master.assets import formats
from dungeon_model_master.assets.store import Store, Target
from dungeon_model_master.errors import ToolError
from dungeon_model_master.shape import build, parts
from dungeon_model_master.shape.builder import area, triangulate

S = "stone_ruins"
SIZES = {"a": (5.0, 5.0), "b": (2.4, 2.4)}


def make(generator, kind="wall", **shape):
	part = {"type": "dungeonPart", "formatVersion": 1, "id": "x", "kind": kind, "shape": {"generator": generator, **shape}}
	issues = []
	formats.PART.check(part, (), issues)
	assert issues == []
	part = formats.PART.fill(part)
	slots = formats.SLOTS.get(generator) or list(dict.fromkeys(i["material"] for i in shape["items"]))
	part["materials"] = {s: "b" if s in ("trim", "iron") else "a" for s in slots}
	return build("x", part, SIZES)


def solid(*items, kind="wall"):
	"""kind が object でないと、根元の陰影は付かない。"""
	return make("primitives", kind, items=[{"material": "wood", **i} for i in items])


def volume(mesh):
	"""閉じた形の体積。面の向きが 1 つでも裏返っていると合わない。"""
	p = mesh.position.reshape(-1, 3, 3)
	return float((p[:, 0] * np.cross(p[:, 1], p[:, 2])).sum() / 6)


def open_edges(mesh):
	"""隣の面とつながっていない辺の数。"""
	_, ids = np.unique(np.round(mesh.position, 5), axis=0, return_inverse=True)
	t = ids.reshape(-1, 3)
	edges = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
	count = {}
	for a, b in edges.tolist():
		count[a, b] = count.get((a, b), 0) + 1
		count[b, a] = count.get((b, a), 0) - 1
	return sum(v != 0 for v in count.values()) // 2


SHAPES = {
	"wall": ("wall", {}), "wall bare": ("wall", {"base": {"height": 0}, "cornice": {"height": 0}}), "wall low": ("wall", {"height": 1.5}), "wall tall": ("wall", {"height": 12, "width": 10}),
	"niche": ("wall", {"niche": {}}), "niche square": ("wall", {"niche": {"rise": 0}}), "niche no ring": ("wall", {"niche": {"ringWidth": 0}}), "niche no base": ("wall", {"niche": {}, "base": {"height": 0}}),
	"niche flat ring": ("wall", {"niche": {"ringDepth": 0}}), "niche low arch": ("wall", {"niche": {"rise": 0.4, "segments": 5}}),
	"door": ("doorWall", {}), "door square": ("doorWall", {"opening": {"rise": 0}}), "door no base": ("doorWall", {"base": {"height": 0}}),
	"leaf": ("doorLeaf", {}), "leaf square": ("doorLeaf", {"rise": 0}), "leaf plain": ("doorLeaf", {"bands": []}),
	"portcullis": ("portcullis", {}), "pillar": ("pillar", {}), "pillar short": ("pillar", {"height": 4}), "pillar thin": ("pillar", {"radius": 0.2, "base": 0.35}),
	"opening": ("openingArch", {}), "opening square": ("openingArch", {"rise": 0}), "floor": ("slab", {}), "ceiling": ("slab", {"facing": "down", "height": 5}),
	"side": ("side", {}), "stairs up": ("stairsUp", {}), "stairs down": ("stairsDown", {}), "stairs down no rail": ("stairsDown", {"rail": {"height": 0}, "opening": {"rise": 0}}),
	"decal": ("decal", {}), "cards": ("cards", {}), "cards lean": ("cards", {"count": 3, "lean": 30}),
	"vault": ("vault", {}), "vault x": ("vault", {"axis": "x", "rise": 2}),
}


@pytest.mark.parametrize("name", SHAPES)
def test_generated_shapes_are_clean(name):
	generator, shape = SHAPES[name]
	mesh = make(generator, **copy.deepcopy(shape))
	assert problems(mesh) == []
	assert mesh.triangles <= 500
	assert (mesh.shade >= 0).all() and (mesh.shade <= 1).all()


def test_wall_dimensions():
	low, high = make("wall").bounds()
	assert np.allclose(low, [-2.5, 0, 0.25]) and np.allclose(high, [2.5, 5, 0.37])
	# くぼみも扉の枠も、境界を越えて隣のマスに出ない
	assert make("wall", niche={}).bounds()[0][2] == pytest.approx(0.02)
	assert make("doorWall").bounds()[0][2] == 0


@pytest.mark.parametrize("name", ["niche", "niche square", "niche low arch", "door", "door square", "wall", "wall tall"])
def test_wall_covers_every_direction(name):
	"""正面から見て、開口部のほかに隙間がない。"""
	generator, shape = SHAPES[name]
	mesh = make(generator, **copy.deepcopy(shape))
	width, height = shape.get("width", 5), shape.get("height", 5)
	x, y = np.random.default_rng(1).uniform((-width / 2, 0), (width / 2, height), (4000, 2)).T
	p = mesh.position.reshape(-1, 3, 3)
	hit = np.zeros(len(x), bool)
	for a, b, c in p[mesh.face_cross()[:, 2] > 1e-9][:, :, :2]:
		s = [(q[0] - o[0]) * (y - o[1]) - (q[1] - o[1]) * (x - o[0]) >= -1e-9 for o, q in ((a, b), (b, c), (c, a))]
		hit |= s[0] & s[1] & s[2]
	hole = np.zeros(len(x), bool)
	if generator == "doorWall":
		rise = shape.get("opening", {}).get("rise", 1.15)
		hole = (np.abs(x) < 1.15) & (y < 2.1 + (rise * np.sqrt(np.clip(1 - (x / 1.15) ** 2, 0, 1)) if rise else 0))
	assert hit[~hole].all()
	if generator == "doorWall":
		assert not hit[(np.abs(x) < 1.1) & (y < 2.0)].any()


def test_floor_and_ceiling_direction():
	assert (make("slab").normal == [0, 1, 0]).all()
	assert (make("slab", facing="down", height=5).normal == [0, -1, 0]).all()
	assert (make("vault").normal[:, 1] <= 1e-9).all() and make("vault").bounds()[1][1] == pytest.approx(5)


def test_box():
	mesh = solid({"shape": "box", "size": [1, 2, 3], "position": [0, 1, 0]})
	assert mesh.triangles == 12 and volume(mesh) == pytest.approx(6) and open_edges(mesh) == 0 and problems(mesh) == []
	soft = solid({"shape": "box", "size": [1, 2, 3], "bevel": 0.1})
	assert open_edges(soft) == 0 and problems(soft) == [] and 5.8 < volume(soft) < 6
	assert np.allclose(soft.bounds(), [[-0.5, -1, -1.5], [0.5, 1, 1.5]])


def test_lathe():
	mesh = solid({"shape": "lathe", "profile": [[0, 0], [1, 0], [1, 2], [0, 2]], "segments": 64})
	assert volume(mesh) == pytest.approx(2 * math.pi, rel=0.01) and open_edges(mesh) == 0 and problems(mesh) == []
	with pytest.raises(ToolError):
		solid({"shape": "lathe", "profile": [[-1, 0], [1, 1]]})


def test_prism():
	hollow = [[0, 0], [2, 0], [2, 2], [1, 0.5], [0, 2]]
	for points in (hollow, hollow[::-1]):
		mesh = solid({"shape": "prism", "points": points, "depth": 0.5})
		assert volume(mesh) == pytest.approx(abs(area(hollow)) * 0.5) and open_edges(mesh) == 0 and problems(mesh) == []
	with pytest.raises(ToolError) as e:
		solid({"shape": "prism", "points": [[0, 0], [1, 1], [1, 0], [0, 1]], "depth": 1})
	assert e.value.code == "shape_invalid"


def test_triangulate_random_stars():
	rng = np.random.default_rng(0)
	for n in range(3, 30):
		a = np.linspace(0, 2 * np.pi, n, endpoint=False)
		points = np.stack([np.cos(a), np.sin(a)], -1) * rng.uniform(0.3, 1, (n, 1))
		found = triangulate(points)
		assert len(found) == n - 2 and sum(area(points[list(t)]) for t in found) == pytest.approx(area(points))


SQUARE = [[-0.1, -0.1], [0.1, -0.1], [0.1, 0.1], [-0.1, 0.1]]


def test_sweep():
	straight = solid({"shape": "sweep", "section": SQUARE, "path": [[0, 0, 0], [0, 0, -2]]})
	assert volume(straight) == pytest.approx(0.08) and open_edges(straight) == 0 and problems(straight) == []
	bent = solid({"shape": "sweep", "section": SQUARE, "path": [[0, 0, 0], [0, 0, -2], [2, 0, -2], [2, 1, -2], [2, 2, -1]]})
	assert open_edges(bent) == 0 and problems(bent) == []
	# 角は斜めに継ぐため、体積は中心線の長さに比例する
	assert volume(bent) == pytest.approx(0.04 * (2 + 2 + 1 + math.sqrt(2)))
	frame = solid({"shape": "sweep", "section": SQUARE, "closed": True, "path": [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]]})
	assert volume(frame) == pytest.approx(0.16) and open_edges(frame) == 0 and problems(frame) == []


@pytest.mark.parametrize("path, closed", [([[0, 0, 0], [0, 0, 0]], False), ([[0, 0, 0], [1, 0, 0], [0, 0, 0]], False), ([[0, 0, 0], [1, 0, 0]], True), ([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 1]], True)])
def test_sweep_errors(path, closed):
	with pytest.raises(ToolError):
		solid({"shape": "sweep", "section": SQUARE, "path": path, "closed": closed})


def test_mirror_and_repeat():
	one = {"shape": "box", "size": [0.2, 0.4, 0.2], "position": [1, 0, 0], "bevel": 0.02}
	base = volume(solid(one))
	for extra, count, high in (({"mirror": "x"}, 2, 1.1), ({"repeat": {"kind": "linear", "count": 3, "step": [1, 0, 0]}}, 3, 3.1), ({"repeat": {"kind": "radial", "count": 6}}, 6, 1.1), ({"mirror": "x", "repeat": {"kind": "linear", "count": 2, "step": [0, 1, 0]}}, 4, 1.1)):
		mesh = solid({**one, **extra})
		assert volume(mesh) == pytest.approx(base * count) and problems(mesh) == [] and open_edges(mesh) == 0
		assert mesh.bounds()[1][0] == pytest.approx(high)


def test_rotation_order():
	"""Z、X、Y の順に回す。"""
	assert np.allclose(rotation((0, 90, 0)) @ [1, 0, 0], [0, 0, -1])
	assert np.allclose(rotation((90, 0, 90)) @ [1, 0, 0], [0, 0, 1])
	assert np.allclose(placement((1, 2, 3), (0, 180, 0)) @ [1, 0, 0, 1], [0, 2, 3, 1])


def test_uv_rotation_keeps_scale():
	a, b = (solid({"shape": "box", "size": [1, 1, 1], "uvRotation": r}) for r in (0, 90))
	assert np.allclose(np.abs(a.uv_cross()), np.abs(b.uv_cross())) and not np.allclose(a.uv, b.uv)
	assert (a.uv_cross() > 0).all() and (b.uv_cross() > 0).all()


def test_object_is_darker_at_the_bottom():
	box = {"shape": "box", "size": [1, 1, 1], "position": [0, 0.5, 0]}
	mesh, plain = solid(box, kind="object"), solid(box)
	assert (plain.shade == 1).all()
	y = mesh.position[:, 1]
	assert mesh.shade[y < 0.1].max() < 0.6 and mesh.shade[y > 0.9].min() > 0.9


def test_problems_are_found():
	good = make("wall")
	def broken(**change):
		return problems(Mesh(**{**good.__dict__, **change}))
	assert broken(normal=-good.normal)[0].startswith("面の向き")
	assert broken(normal=good.normal * 2)[0].startswith("長さが 1")
	assert broken(uv=good.uv * 0)[0].startswith("絵がつぶれ")
	assert "数値でない" in broken(position=good.position * np.nan)[0]
	assert "面積のない" in broken(position=good.position * 0)[0]
	# 左右対称の絵が中央でつながると、法線マップの向きが打ち消し合う
	p = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 0], [0, 1, 0], [-1, 0, 0]], float)
	uv = np.array([[0, 0], [1, 0], [0, 1], [0, 0], [0, -1], [1, 0]], float)
	mesh = Mesh("m", ["a"], p, np.tile([0, 0, 1.0], (6, 1)), uv, np.ones(6), np.zeros(2, int))
	assert any("向きが定まらない" in t for t in problems(mesh))


def test_tangents_follow_the_picture():
	mesh = make("slab")
	tangent, agree = mesh.tangents()
	assert np.allclose(tangent, [1, 0, 0, 1]) and np.allclose(agree, 1)


@pytest.mark.parametrize("name", ["niche", "leaf", "pillar"])
def test_fbx_round_trip(name):
	generator, shape = SHAPES[name]
	mesh = make(generator, **copy.deepcopy(shape))
	data = fbx.encode(mesh)
	back = fbx.decode(data)
	for key in ("position", "normal", "uv", "shade"):
		assert np.abs(getattr(mesh, key) - getattr(back, key)).max() < 2e-6
	assert back.name == mesh.name and back.materials == mesh.materials and np.array_equal(back.slot, mesh.slot)
	assert fbx.encode(mesh) == data


def assert_same(a, b):
	assert a.name == b.name and a.materials == b.materials and np.array_equal(a.slot, b.slot)
	for key in ("position", "normal", "uv", "shade"):
		assert np.abs(getattr(a, key) - getattr(b, key)).max() < 2e-6


@pytest.mark.parametrize("name", ["niche", "leaf", "pillar"])
def test_model_round_trip(name):
	generator, shape = SHAPES[name]
	mesh = make(generator, **copy.deepcopy(shape))
	data = model.encode(mesh)
	back = model.decode(data)
	assert_same(model.grouped(mesh), back)
	assert model.encode(back) == data and data.endswith(b"}\n") and b"-0," not in data
	assert problems(back) == []
	# 頂点の重複を除いている
	assert all(len(s["shade"]) < len(s["triangles"]) for s in json.loads(data)["surfaces"])


def test_every_sample_model_matches_fbx():
	"""見本の全パーツで、JSON と FBX の頂点と面が一致する。"""
	store = Store(SAMPLE)
	count = 0
	for name in store.names(S, "parts"):
		target = Target(S, "parts", name)
		if "shape" in store.load(target):
			mesh = parts.make(store, target)
			back = model.decode(model.encode(mesh))
			assert_same(model.grouped(mesh), back)
			assert_same(back, fbx.decode(fbx.encode(back)))
			count += 1
	assert count == 30


@pytest.mark.parametrize("change", [
	lambda v: v.update(type="x"), lambda v: v.update(formatVersion=2), lambda v: v.pop("name"), lambda v: v.update(surfaces=[]), lambda v: v.update(surfaces=None),
	lambda v: v["surfaces"].append(v["surfaces"][0]), lambda v: v["surfaces"][0].pop("uv"), lambda v: v["surfaces"][0]["uv"].pop(), lambda v: v["surfaces"][0]["triangles"].pop(),
	lambda v: v["surfaces"][0]["triangles"].__setitem__(0, 999), lambda v: v["surfaces"][0]["triangles"].__setitem__(0, -1), lambda v: v["surfaces"][0]["triangles"].__setitem__(0, 0.5),
	lambda v: v["surfaces"][0]["shade"].__setitem__(0, "1"), lambda v: v["surfaces"][0]["shade"].__setitem__(0, True), lambda v: v["surfaces"][0]["shade"].__setitem__(0, float("nan")), lambda v: v["surfaces"][0]["shade"].__setitem__(0, 10 ** 400),
])
def test_bad_models_are_refused(change):
	value = json.loads(model.encode(make("slab")))
	model.decode(json.dumps(value))
	change(value)
	with pytest.raises(model.ModelError):
		model.decode(json.dumps(value))


def test_unreadable_models_are_refused(tmp_path):
	for data in (b"", b"{", b"[]", b"\xff", b"[" * 100000):
		with pytest.raises(model.ModelError):
			model.decode(data)
	(tmp_path / "a.fbx").write_bytes(b"x")
	for name in ("a.fbx", "none.mesh.json"):
		with pytest.raises(model.ModelError):
			model.load(tmp_path / name)


def test_damaged_fbx_is_refused():
	data = fbx.encode(make("slab"))
	rng = np.random.default_rng(0)
	for cut in (0, 10, 27, 30, 100, 1000, len(data) // 2):
		with pytest.raises(fbx.FbxError):
			fbx.decode(data[:cut])
	for _ in range(300):
		bad = bytearray(data)
		bad[rng.integers(0, len(data))] ^= int(rng.integers(1, 256))
		try:
			fbx.decode(bytes(bad))
		except fbx.FbxError:
			pass


@pytest.fixture
def ready(dmm, store):
	"""小さな画像を生成した見本のセット。"""
	for name in store.names(S, "textures"):
		# 正方形でない絵も、縦横の比を保って小さくする
		target = Target(S, "textures", name)
		w, h = target.format.fill(store.load(target))["pixels"]
		small = "[32,32]" if w == h else f"[{w // 4},{h // 4}]"
		assert dmm("set", f"{S}/textures/{name}", f"pixels={small}", f"paintPixels={small}")[0] == 0
	assert dmm("generate")[0] == 0
	return dmm


def test_export(ready, root):
	folder = root / "output" / S
	code, out = ready("export", S, "--dry-run")
	assert code == 0 and out["data"]["written"] and not folder.exists()
	code, out = ready("export", S)
	assert code == 0, out
	value = catalog.load(folder)
	on_disk = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
	assert on_disk == set(value["files"]) | {"parts.json"}
	by_name = {p["id"]: p for p in value["parts"]}
	assert by_name["door_double"]["assembly"][1]["rotation"] == [0, 180, 0]
	assert by_name["door_double"]["bounds"]["min"][0] == pytest.approx(-1.15) and by_name["door_double"]["bounds"]["max"][0] == pytest.approx(1.15)
	assert by_name["wall_arch"]["mesh"] == "Models/Wall/Meshs/wall_arch.mesh.json" and not list(folder.rglob("*.fbx"))
	assert model.load(folder / by_name["wall_arch"]["mesh"]).materials == ["wall_stone", "trim_stone"]
	for name, more in (("door_double", ["open_back", "close_back"]), ("gate", [])):
		assert [(a["name"], a["loop"]) for a in by_name[name]["animations"]] == [(a, False) for a in ("open", "close", *more)]
	assert [v["id"] for v in next(m for m in value["materials"] if m["id"] == "wall_stone")["variants"]] == ["wall_stone_b", "wall_stone_c"]
	assert ready("export", S)[1]["data"]["written"] == []


def test_partial_export_and_removal(ready, root):
	folder = root / "output" / S
	assert ready("export", S, "--parts", "door_double")[0] == 0
	assert {p["id"] for p in catalog.load(folder)["parts"]} == {"door_leaf", "door_double"}
	assert ready("export", S, "--parts", "barrel")[0] == 0
	assert catalog.load(folder)["materials"][0]["color"].startswith("Models/Door/")
	ready("export", S)
	before = (folder / "Models/Wall/Meshs/wall_plain.mesh.json").read_bytes()
	ready("set", f"{S}/parts/wall_plain", "shape.height=4")
	ready("set", f"{S}/parts/barrel", "description=x")
	ready("export", S, "--parts", "barrel")
	value = catalog.load(folder)
	assert len(value["parts"]) == 37 and (folder / "Models/Wall/Meshs/wall_plain.mesh.json").read_bytes() == before
	assert next(p for p in value["parts"] if p["id"] == "barrel")["description"] == "x"
	ready("set", S, "preview.objects=[]")
	assert ready("delete", f"{S}/parts/chest")[0] == 0
	# 共用のテクスチャを最初に使っていたパーツがなくなっても、置き場所は変えない
	for name in ("animations/gate_open", "animations/gate_close", "parts/gate", "parts/portcullis"):
		assert ready("delete", f"{S}/{name}", "--force")[0] == 0
	code, out = ready("export", S)
	assert out["data"]["removed"] == ["Models/Door/Animations/gate_close.anim.json", "Models/Door/Animations/gate_open.anim.json", "Models/Door/Meshs/portcullis.mesh.json", "Models/Object/Meshs/chest.mesh.json"] and not (folder / "Models/Object/Meshs/chest.mesh.json").exists()
	assert not any("portcullis" in k for k in catalog.load(folder)["files"])


def test_export_refuses_unfinished_sets(ready, root):
	ready("set", f"{S}/styles/stone_wall", "mortar=#010203")
	assert ready("export", S)[1]["errors"][0]["code"] == "not_generated"
	ready("set", f"{S}/parts/barrel", "materials.wood=none")
	code, out = ready("export", S)
	assert code == 1 and out["errors"][0]["code"] == "validation_failed"
	assert ready("export", "nothing")[1]["errors"][0]["code"] == "not_found"
	assert not (root / "output").exists()


def check_delivery(source, folder):
	"""渡したものは、モデルが FBX になり、Unity 用のツールが扱えない動きとパーティクルを除くほかは、書き出した内容と同じ。"""
	old, new = catalog.load(source), catalog.load(folder)
	for part in old["parts"]:
		for a in list(part.get("animations", [])):
			if any(t["property"] not in ("position", "rotation") for t in json.loads((source / a["file"]).read_text(encoding="utf-8"))["tracks"]):
				part["animations"].remove(a)
				del old["files"][a["file"]]
		if part.get("idle") not in (None, *(a["name"] for a in part.get("animations", []))):
			del part["idle"]
	for item in old.pop("particles"):
		del old["files"][item["file"]]
	# 背景と、画面に降らせる絵の一覧と、環境も、Unity 用のツールが扱えないため渡さない
	del old["backdrops"], old["overlays"], old["environments"]
	assert {k: v for k, v in new.items() if k not in ("parts", "files")} == {k: v for k, v in old.items() if k not in ("parts", "files")}
	for a, b in zip(old["parts"], new["parts"], strict=True):
		assert {k: v for k, v in a.items() if k != "mesh"} == {k: v for k, v in b.items() if k != "mesh"}
		if "mesh" in a:
			assert b["mesh"] == a["mesh"].replace(".mesh.json", ".fbx")
			assert_same(model.load(source / a["mesh"]), model.load(folder / b["mesh"]))
	assert all(hashlib.sha256((folder / k).read_bytes()).hexdigest() == v for k, v in new["files"].items())
	assert {k.replace(".mesh.json", ".fbx") for k in old["files"]} == set(new["files"])


def test_damaged_output_is_not_delivered(ready, root, tmp_path_factory):
	other = tmp_path_factory.mktemp("game")
	ready("export", S)
	path = root / "output" / S / "Models/Wall/Meshs/wall_plain.mesh.json"
	path.write_bytes(path.read_bytes().replace(b"wall_plain", b"wall_other"))
	assert ready("unity", S, "--to", str(other))[1]["errors"][0]["code"] == "not_delivered"
	with pytest.raises(ToolError) as e:
		export.deliver(Store(root), S, other)
	assert e.value.code == "output_changed" and not list(other.iterdir())


def test_previous_fbx_output_is_replaced(ready, root, tmp_path_factory):
	"""FBX を書き出していた以前の output から、そのまま移れる。"""
	folder, old = root / "output" / S, tmp_path_factory.mktemp("old")
	assert ready("export", S, "--to", str(old))[0] == 0
	shutil.rmtree(folder)
	shutil.copytree(old, folder)
	# 一部だけ書き出した場合は、残りは FBX のまま使える
	assert ready("export", S, "--parts", "barrel", "--to", str(old))[0] == 0
	assert {p["mesh"].split(".", 1)[1] for p in catalog.load(folder)["parts"] if "mesh" in p} == {"fbx", "mesh.json"}
	code, out = ready("export", S)
	assert code == 0 and all(k.endswith(".fbx") for k in out["data"]["removed"]) and len(out["data"]["removed"]) == 29
	assert not list(folder.rglob("*.fbx"))


def test_deliver(ready, root, tmp_path_factory):
	other = tmp_path_factory.mktemp("game")
	mine = other / "Models" / "Wall" / "Meshs" / "mine.fbx"
	mine.parent.mkdir(parents=True)
	mine.write_bytes(b"mine")
	code, out = ready("export", S, "--to", str(other), "--dry-run")
	# parts.json の数え方の差 1 と、Unity 用のツールが扱えない光る床の動きとパーティクル 3 つの、4 つ
	assert code == 0 and out["data"]["delivered"] == len(out["data"]["written"]) - 5 and len(list(other.rglob("*.*"))) == 1
	assert ready("export", S, "--to", str(other))[0] == 0
	assert mine.read_bytes() == b"mine" and not list(other.rglob("*.mesh.json"))
	check_delivery(root / "output" / S, other)
	assert ready("export", S, "--to", str(other))[1]["data"]["delivered"] == 0
	# 利用先で変更されたファイルがあれば、何も書き換えない
	path = other / "Models" / "Object" / "Meshs" / "barrel.fbx"
	ready("set", f"{S}/parts/wall_plain", "shape.height=4")
	path.write_bytes(b"edited")
	wall = (other / "Models/Wall/Meshs/wall_plain.fbx").read_bytes()
	code, out = ready("export", S, "--to", str(other))
	assert code == 1 and [i["path"] for i in out["errors"][0]["issues"]] == ["Models/Object/Meshs/barrel.fbx"]
	assert path.read_bytes() == b"edited" and (other / "Models/Wall/Meshs/wall_plain.fbx").read_bytes() == wall
	path.unlink()
	ready("set", S, "preview.objects=[]")
	assert ready("delete", f"{S}/parts/chest")[0] == 0
	code, out = ready("export", S, "--to", str(other))
	assert code == 0 and out["warnings"][0]["code"] == "leftover" and (other / "Models/Object/Meshs/chest.fbx").exists()
	for bad in (root, root / "assets", root.parent, other / "none"):
		assert ready("export", S, "--to", str(bad))[0] == 1


@pytest.mark.parametrize("change", [
	lambda v: v.update(type="x"), lambda v: v.update(formatVersion=2), lambda v: v.pop("cell"), lambda v: v["parts"][0].update(mesh="../a.fbx"), lambda v: v["parts"][0].update(mesh="C:/a.fbx"),
	lambda v: v["parts"].append(v["parts"][0]), lambda v: v["parts"][0].update(materials=["none"]), lambda v: v["parts"][0].pop("mesh"), lambda v: v.update(files={"/a": "x"}), lambda v: v.update(parts=None),
])
def test_bad_lists_are_refused(change):
	value = {"type": "dungeonPartList", "formatVersion": 1, "cell": {"size": 5, "height": 5}, "files": {}, "materials": [{"id": "m", "color": "a.png", "normal": "b.png", "variants": []}],
		"parts": [{"id": "p", "mesh": "p.fbx", "materials": ["m"]}]}
	catalog.check(copy.deepcopy(value))
	change(value)
	with pytest.raises(catalog.CatalogError):
		catalog.check(value)


def test_validate_reports_shape(dmm):
	dmm("set", f"{S}/parts/chest", "shape.items.1.points=[[0,0],[1,1],[1,0],[0,1]]")
	code, out = dmm("validate", f"{S}/parts/chest")
	assert code == 3 and out["data"]["results"][0]["issues"][0]["code"] == "shape_invalid"


def test_project_sample_shapes():
	store = Store(SAMPLE)
	for name in store.names(S, "parts"):
		assert parts.check(store, Target(S, "parts", name)) == [], name


def gpu():
	import moderngl
	try:
		moderngl.create_standalone_context().release()
		return True
	except Exception:
		return False


@pytest.mark.skipif(not gpu(), reason="この環境では OpenGL 3.3 を使えない")
def test_render_part(ready):
	code, out = ready("render", "part", f"{S}/parts/door_double", "--angles", "2", "--size", "128")
	assert code == 0 and out["data"]["size"] == [264, 128]
	image = np.asarray(Image.open(out["data"]["file"]).convert("RGB"), int)
	background = image[2, 2]
	# 中央には扉が描かれ、隅は背景のままになる
	assert np.abs(image[54:74, 54:74] - background).max() > 30 and (image[:4, :4] == background).all()
	# 片面だけの壁は、どの向きの画像にも表側が写る
	image = np.asarray(Image.open(ready("render", "part", f"{S}/parts/wall_plain", "--angles", "4", "--size", "128")[1]["data"]["file"]).convert("RGB"), int)
	assert all(np.abs(image[54:74, x + 54:x + 74] - background).max() > 10 for x in range(0, 4 * 136, 136))
	assert ready("render", "part", f"{S}/textures/wall_stone")[1]["errors"][0]["code"] == "target_invalid"


def test_folders_cover_all_kinds():
	assert set(export.FOLDERS) == set(formats.PART_KINDS)
	json.dumps(formats.describe())
