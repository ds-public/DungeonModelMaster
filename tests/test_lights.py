"""点光源、透過、発光、デカール、環境光、続けて再生するアニメーション。"""

import json

import numpy as np
import pytest
from dungeon_kit import animation as motion
from dungeon_kit import catalog
from dungeon_kit.dungeon import Grid, edge_key
from dungeon_kit.mesh import Mesh, placement
from dungeon_kit.render import Camera, Finish, Lamp, Lighting, Look, Renderer
from PIL import Image

from dungeon_model_master import preview
from dungeon_model_master.assets.store import Target
from dungeon_model_master.shape import parts
from dungeon_model_master.texture import images

from test_dungeon import needs_gpu, shot
from test_shape import ready  # noqa: F401

S = "stone_ruins"


# 光の届く範囲

def test_light_stays_in_its_room():
	"""壁は越えず、遠回りしないと届かないマスも照らさない。"""
	open_room = Grid.parse(["...", "...", "..."])
	assert open_room.lit(1, 1, 4) == {(1, 1), (1, 0), (0, 1), (2, 1), (1, 2)}
	assert open_room.lit(0, 0, 10) == {(c, r) for c, r in open_room.cells if c + r <= 2}
	walled = Grid.parse(["..", ".."], {(0, 0, "S"): "wall"})
	assert walled.lit(0, 0, 20) == {(0, 0), (1, 0), (1, 1)}


def test_light_passes_open_doors_and_arches():
	grid = Grid.parse(["...."], {(0, 0, "E"): "door", (1, 0, "E"): "arch"})
	assert len(grid.lit(0, 0, 15)) == 4
	assert grid.lit(0, 0, 15, closed={edge_key(0, 0, "E")}) == {(0, 0)}
	assert grid.lit(1, 0, 15, closed={edge_key(0, 0, "E")}) == {(1, 0), (2, 0), (3, 0)}


# アニメーション

def test_tracks():
	action = {"duration": 2, "loop": True, "tracks": [
		{"node": "A", "property": "visible", "keys": [{"time": 0, "value": True}, {"time": 1, "value": False}]},
		{"node": "A", "property": "material", "slot": "surface", "keys": [{"time": 0, "value": "x"}, {"time": 1.5, "value": "y"}]},
		{"node": "L", "property": "power", "keys": [{"time": 0, "value": 1}, {"time": 2, "value": 3}]},
		{"node": "L", "property": "color", "keys": [{"time": 0, "value": "#000000"}, {"time": 2, "value": "#FF0000"}]}]}
	first, later = motion.pose(action, 0.5), motion.pose(action, 3.75)
	assert first["A"] == {"visible": True, "material": {"surface": "x"}} and later["A"] == {"visible": False, "material": {"surface": "y"}}
	assert first["L"]["power"] == pytest.approx(1.5) and np.allclose(first["L"]["color"], (0.25, 0, 0))
	color, distance = motion.lamp({"color": "#00FF00", "power": 2, "range": 7}, first["L"])
	assert np.allclose(color, (0.375, 0, 0)) and distance == 7


def test_stagger_formula():
	"""DungeonFloorMaster の仕様の式と一致する。負の値も 32 ビットで扱う。"""
	assert motion.stagger(0, 0, 0) == 0
	assert motion.stagger(1, 0, 0) == 73856093 % 1000 / 1000
	assert motion.stagger(3, 5, 2) == ((3 * 73856093 & 0xFFFFFFFF) ^ (5 * 19349663 & 0xFFFFFFFF) ^ (2 * 83492791 & 0xFFFFFFFF)) % 1000 / 1000
	assert 0 <= motion.stagger(-4, 100000, 9) < 1
	assert len({motion.stagger(x, y, 0) for x in range(10) for y in range(10)}) > 80


# 入力の検査

@pytest.mark.parametrize("target, change, code", [
	("animations/door_open", {"stagger": True}, "stagger"),
	("animations/floor_rune_cycle", {"tracks": [{"node": "Nothing", "property": "power", "keys": [{"time": 0, "value": 1}]}]}, "node_missing"),
	("animations/floor_rune_cycle", {"tracks": [{"node": "Rune", "property": "power", "keys": [{"time": 0, "value": 1}]}]}, "node_missing"),
	("animations/floor_rune_cycle", {"tracks": [{"node": "Rune", "property": "material", "slot": "none", "keys": [{"time": 0, "value": "rune_a"}]}]}, "slot"),
	("animations/floor_rune_cycle", {"tracks": [{"node": "Rune", "property": "material", "slot": "surface", "keys": [{"time": 0, "value": "flame_a"}]}]}, "texture_size"),
	("parts/floor_rune", {"lights": [{"name": "Rune"}]}, "duplicate"),
	("parts/barrel", {"surface": 0.2}, "kind_mismatch"),
	("textures/wall_stone", {"alpha": {"shape": "ornament"}}, "alpha"),
])
def test_bad_values(dmm, tmp_path, target, change, code):
	file = tmp_path / "patch.json"
	file.write_text(json.dumps(change), encoding="utf-8")
	assert code in str(dmm("apply", f"{S}/{target}", "--file", str(file)))


def test_switched_texture_is_a_reference(dmm):
	assert dmm("delete", f"{S}/textures/rune_c")[0] == 1


# 切り抜いた絵

def test_cutouts(ready, store):
	# 細い線が残る大きさで確かめる
	ready("set", f"{S}/textures/rune_a", "pixels=[256,256]", "paintPixels=[256,256]")
	assert ready("generate", f"{S}/textures/rune_a")[0] == 0
	for name in ("moss_patch", "grass_blades", "flame_a", "rune_a"):
		color = images.load(store, Target(S, "textures", name))
		alpha = color[..., 3]
		assert color.shape[-1] == 4 and alpha.min() == 0 and alpha.max() > 0.8
		# 上と左右の端では透明になり、板の形が見えない
		assert max(alpha[0].max(), alpha[:, 0].max(), alpha[:, -1].max()) < 0.12, name
	assert images.load(store, Target(S, "textures", "wall_stone")).shape[-1] == 3


def test_glow_keeps_images(ready):
	assert ready("set", f"{S}/textures/flame_a", "glow=2")[0] == 0
	assert ready("generate")[1]["data"]["generated"] == []


# 書き出し

def test_export_has_lights_and_looks(ready, root):
	assert ready("set", f"{S}/parts/barrel", 'lights=[{"name":"Fire"}]')[0] == 0
	assert ready("export", S)[0] == 0
	folder = root / "output" / S
	value = catalog.load(folder)
	found, materials = {p["id"]: p for p in value["parts"]}, {m["id"]: m for m in value["materials"]}
	assert found["barrel"]["lights"][0]["name"] == "Fire" and found["torch"]["kind"] == "object" and "lights" not in found["torch"]
	assert {a["name"]: a.get("stagger", False) for p in ("floor_rune", "grass") for a in found[p]["animations"]} == {"cycle": False, "sway": True}
	assert found["decal_moss"]["kind"] == "decal" and found["wall_plain"]["surface"] == pytest.approx(0.25, abs=0.3)
	# 切り替えるだけの絵も書き出す
	assert {"flame_a", "flame_b", "flame_c", "rune_a", "rune_b", "rune_c"} <= set(materials)
	assert materials["flame_b"]["alpha"] == "blend" and materials["flame_b"]["glow"] > 1 and materials["grass_blades"]["alpha"] == "clip"
	assert not {"alpha", "glow"} & set(materials["wall_stone"])
	assert Image.open(folder / materials["flame_b"]["color"]).mode == "RGBA"


def test_bounds_cover_looping_moves(store):
	"""草は揺れる範囲まで含め、扉は閉じた形のままとする。"""
	from dungeon_model_master.export import _swept
	part = store.load(Target(S, "parts", "grass"))
	meshes = {"grass_tuft": parts.make(store, Target(S, "parts", "grass_tuft"))}
	action = store.load(Target(S, "animations", "grass_sway"))
	still = np.concatenate([meshes["grass_tuft"].position @ placement(i["position"], i["rotation"])[:3, :3].T + i["position"] for i in part["assembly"]])
	moved = np.concatenate(_swept(meshes, part, action))
	assert moved[:, 0].max() > still[:, 0].max() or moved[:, 2].max() > still[:, 2].max()


# 描画

def plate(size=2.0):
	p = np.array([(-size, -size, 0), (size, -size, 0), (size, size, 0), (-size, size, 0)], float)[[0, 1, 2, 0, 2, 3]]
	uv = np.array([(0, 0), (1, 0), (1, 1), (0, 1)], float)[[0, 1, 2, 0, 2, 3]]
	return Mesh("plate", ["m"], p, np.tile([0.0, 0, 1], (6, 1)), uv, np.ones(6), np.zeros(2, int))


@pytest.fixture
def screen():
	with Renderer((64, 64)) as r:
		flat = r.texture(Image.new("RGB", (4, 4), (128, 128, 255)), False)

		def paint(items, lamps=(), ambient=0.0):
			"""items は (奥行き, 色, Finish, Look)。明るさを読みやすいよう、ほかの光は消す。"""
			light = Lighting(position=np.array([0, 0, 5.0]), color=(0, 0, 0), range=1.0, ambient_up=(ambient,) * 3, ambient_down=(ambient,) * 3, fog=(1e5, 2e5), fog_color=(0, 0, 0))
			light.lamps = list(lamps)
			drawn = [(r.upload(plate()), placement((0, 0, z)), {"m": (r.texture(Image.new("RGBA" if len(c) == 4 else "RGB", (4, 4), c), False), flat, finish)}, look) for z, c, finish, look in items]
			return np.asarray(r.draw(drawn, Camera(np.array([0, 0, 4.0]), np.array([0, 0, -1.0]), 40), light, (0, 0, 0)).convert("RGB"), int)[32, 32]
		yield paint


GRAY = (128, 128, 128)


@needs_gpu
def test_lamps(screen):
	lamps = [Lamp(np.array([0, 0, 2.0]), (1, 0, 0), 6), Lamp(np.array([0, 0, 2.0]), (0, 1, 0), 6)]
	both = screen([(0, GRAY, Finish(), Look())], lamps)
	red = screen([(0, GRAY, Finish(), Look(lamps=1))], lamps)
	assert both[0] > 30 and both[1] > 30 and red[0] > 30 and red[1] == 0
	assert screen([(0, GRAY, Finish(), Look(lamps=0))], lamps).max() == 0
	# 届く距離の外は照らさない
	assert screen([(0, GRAY, Finish(), Look())], [Lamp(np.array([0, 0, 2.0]), (1, 1, 1), 1.9)]).max() == 0


@needs_gpu
def test_glow_and_zone(screen):
	assert abs(screen([(0, GRAY, Finish(glow=1.0), Look())]) - 128).max() <= 2
	zone = screen([(0, GRAY, Finish(), Look(ambient_up=(0, 0, 0.5), ambient_down=(0, 0, 0.5)))], ambient=0.5)
	assert zone[0] == 0 and zone[2] > 20


@needs_gpu
def test_transparency(screen):
	back = (-1, (0, 255, 0), Finish(glow=1.0), Look())
	half = screen([(0, (255, 0, 0, 128), Finish("blend", 1.0), Look()), back])
	assert abs(half - (128, 127, 0)).max() <= 3
	# 渡す順によらず、手前のものが上に重なる
	near, far = (0.5, (255, 0, 0, 128), Finish("blend", 1.0), Look()), (0, (0, 0, 255, 255), Finish("blend", 1.0), Look())
	assert screen([near, back, far])[0] > 100
	assert screen([(0, (255, 0, 0, 40), Finish("clip", 1.0), Look()), back]).tolist() == [0, 255, 0]
	assert screen([(0, (255, 0, 0, 220), Finish("clip", 1.0), Look()), back]).tolist() == [255, 0, 0]


@needs_gpu
def test_decor_map_moves(ready):
	dark = ("--map", "decor", "--set-view", "light.on=false", "--cell", "3,3", "--yaw", "90")
	a, out = shot(ready, *dark)
	b, _ = shot(ready, *dark, "--time", "0.7")
	again, _ = shot(ready, *dark, "--time", "0.7")
	assert out["warnings"] == [] and (a != b).any() and (b == again).all()
	still = ("--map", "corridor")
	assert (shot(ready, *still)[0] == shot(ready, *still, "--time", "0.7")[0]).all()


@needs_gpu
def test_open_door_lets_light_out(ready, store):
	view = preview.check_view({"set": S, "map": "decor", "light": {"on": False}}, "試験")
	with Renderer((64, 48)) as r:
		scene = preview.Scene(store, S, r)
		scene.draw(view)
		west = next(i for i, (item, *_) in enumerate(scene.lights) if item.cells[0] == (0, 3))
		assert (2, 3) not in scene.reach[west]
		scene.draw(view, {edge_key(1, 3, "E"): 0.5})
		assert (2, 3) in scene.reach[west] and scene.playing


@needs_gpu
def test_render_part_animation(ready):
	def draw(*args):
		code, out = ready("render", "part", f"{S}/parts/floor_rune", "--size", "96", "--pitch", "60", *args)
		assert code == 0, out
		return np.asarray(Image.open(out["data"]["file"]).convert("RGB"), int)
	assert (draw() == draw("--animation", "cycle")).all() and (draw() != draw("--animation", "cycle", "--time", "2.5")).any()
	assert ready("render", "part", f"{S}/parts/floor_rune", "--animation", "none")[1]["errors"][0]["code"] == "not_found"
