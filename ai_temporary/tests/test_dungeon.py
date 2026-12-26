"""マップ、配置、アニメーション、迷宮の描画。"""

import copy
import json

import numpy as np
import pytest
from dungeon_kit import animation as motion
from dungeon_kit.dungeon import SIDES, STEP, Assignment, Grid, arrange, viewpoint
from PIL import Image

from dungeon_model_master import preview
from dungeon_model_master.assets import environments, formats
from dungeon_model_master.errors import ToolError

from test_shape import gpu, ready  # noqa: F401

S = "stone_ruins"
USE = Assignment([("plain", 3), ("niche", 1)], "doorWall", "door", "pillar", "arch", "floor", "ceiling", ["barrel", "chest"])


def count(items, part):
	return sum(i.part == part for i in items)


def test_edges_are_the_same_from_both_sides():
	g = Grid.parse(["..", ".."], {(0, 0, "E"): "door", (0, 1, "N"): "wall"})
	assert g.edge(0, 0, "E") == g.edge(1, 0, "W") == "door"
	assert g.edge(0, 0, "S") == g.edge(0, 1, "N") == "wall"
	assert g.edge(0, 0, "N") == "wall" and g.edge(1, 0, "S") == "open" and g.edge(5, 5, "N") is None
	with pytest.raises(ValueError):
		Grid.parse(["."], {(0, 0, "N"): "window"})


def test_corners():
	assert set(Grid.parse(["."]).corners().values()) == {"optional"}
	# 外向きの角
	assert Grid.parse(["..", ".#"]).corner(1, 1) == "required"
	# 広間の中央には壁がない
	assert Grid.parse(["..", ".."]).corner(1, 1) == "none"
	# 部屋の中で途切れた壁の端
	assert Grid.parse(["..", ".."], {(0, 0, "E"): "wall"}).corner(1, 1) == "required"
	# まっすぐ続く薄い壁、十字に交わる薄い壁
	line = {(0, 0, "E"): "wall", (0, 1, "E"): "wall"}
	assert Grid.parse(["..", ".."], line).corner(1, 1) == "optional"
	assert Grid.parse(["..", ".."], {**line, (0, 0, "S"): "wall", (1, 0, "S"): "wall"}).corner(1, 1) == "optional"
	# 斜めに接する部屋
	assert Grid.parse([".#", "#."]).corner(1, 1) == "optional"
	# アーチの両端
	assert Grid.parse([".", "."], {(0, 0, "S"): "arch"}).corner(0, 1) == "required"


def test_walls_face_the_cell():
	items = arrange(Grid.parse(["."]), USE, pillars="required")
	walls = [i for i in items if i.part in ("plain", "niche")]
	assert len(walls) == 4 and count(items, "pillar") == 0
	for w in walls:
		# 表面の向きは、マスの中央を向く
		assert np.allclose(w.matrix[:3, 3] + w.matrix[:3, :3] @ [0, 0, 2.5], 0)


def test_arrangement_counts():
	g = Grid.parse(["..", ".."], {(0, 0, "E"): "door", (0, 1, "E"): "arch", (0, 0, "S"): "wall"})
	items = arrange(g, USE, pillars="all")
	assert count(items, "doorWall") == 2 and count(items, "door") == 1 and count(items, "arch") == 1
	assert count(items, "plain") + count(items, "niche") == 8 + 2
	assert count(items, "floor") == count(items, "ceiling") == 4 and count(items, "pillar") == len(g.corners())


def test_arrangement_is_stable():
	a, b = (arrange(Grid.parse(["...."]), USE, seed=s) for s in (3, 3))
	assert all(x.part == y.part and x.pick == y.pick and (x.matrix == y.matrix).all() for x, y in zip(a, b, strict=True))
	# 離れた場所のマップを変えても、元の場所の見た目は変わらない
	wide = arrange(Grid.parse(["....", "###.", "###."]), USE, seed=3)
	def west(items):
		return [(i.part, i.pick) for i in items if i.matrix[0, 3] < 4]
	assert west(a) == west(wide)
	ratio = [count(arrange(Grid.parse(["." * 400]), USE, pillar_ratio=r), "pillar") / 802 for r in (0, 0.35, 1)]
	assert ratio[0] == 0 and 0.28 < ratio[1] < 0.42 and ratio[2] == 1


def test_open_top():
	items = arrange(Grid.parse(["."]), USE, ceiling=False, tiers=3, pillars="all")
	assert count(items, "ceiling") == 0 and count(items, "pillar") == 12 and count(items, "plain") + count(items, "niche") == 12
	assert all(i.part == "plain" for i in items if i.matrix[1, 3] > 0 and i.part != "pillar")
	# 天井があるときは積まない
	assert count(arrange(Grid.parse(["."]), USE, tiers=3, pillars="all"), "pillar") == 4


def test_empty_assignment():
	assert arrange(Grid.parse([".."]), Assignment(), objects=((0, 0, 0, 0, 0),)) == []


def test_viewpoint():
	eye, look, ahead, right = viewpoint(2, 3, 90, back=1)
	assert np.allclose(eye, [9, 2, 15]) and np.allclose(look, [1, 0, 0]) and np.allclose(right, [0, 0, 1])


def test_passable():
	g = Grid.parse(["..."], {(0, 0, "E"): "door", (1, 0, "E"): "wall"})
	assert g.passable(0, 0, "E") and not g.passable(0, 0, "E", {(1, 0, "W")})
	assert not g.passable(1, 0, "E") and not g.passable(0, 0, "N")


def test_easing_ends():
	names = next(iter(formats.EASE.options for _ in (0,)))
	assert set(names) == set(motion.EASE)
	for f in motion.EASE.values():
		assert f(0) == pytest.approx(0, abs=1e-9) and f(1) == pytest.approx(1)


def test_animation():
	action = {"duration": 2, "loop": False, "tracks": [{"node": "A", "property": "rotation", "keys": [{"time": 0, "value": [0, 0, 0]}, {"time": 2, "value": [0, 90, 0], "ease": "Linear"}]}]}
	assert np.allclose(motion.pose(action, 1)["A"]["rotation"], [0, 45, 0]) and np.allclose(motion.pose(action, 9)["A"]["rotation"], [0, 90, 0])
	assert np.allclose(motion.pose({**action, "loop": True}, 2.5)["A"]["rotation"], [0, 22.5, 0])
	# 裏返した部品も、親の軸で回る
	m = motion.node_matrix({"position": [1, 0, 0], "rotation": [0, 180, 0]}, {"rotation": np.array([0, 90, 0])})
	assert np.allclose(m @ [1, 0, 0, 1], [1, 0, 1, 1])


@pytest.mark.parametrize("name", preview.MAPS)
def test_maps(name):
	place = preview.MAPS[name]
	assert tuple(place.start[:2]) in place.grid.cells
	assert all((c, r) in place.grid.cells and max(abs(x), abs(z)) < 2 for c, r, x, z, _ in place.objects)
	seen, todo = set(), [tuple(place.start[:2])]
	while todo:
		at = todo.pop()
		if at in seen:
			continue
		seen.add(at)
		todo += [(at[0] + STEP[s][0], at[1] + STEP[s][1]) for s in SIDES if place.grid.passable(*at, s)]
	assert seen == place.grid.cells - place.grid.blocked


def test_view_settings():
	full = preview.check_view({}, "x")
	assert full["map"] == "corridor" and "cell" not in full["camera"]
	assert preview.check_view(copy.deepcopy(full), "x") == full
	for bad in ({"map": "none"}, {"fog": {"start": 9, "end": 3}}, {"light": {"power": -1}}, {"unknown": 1}, []):
		with pytest.raises(ToolError):
			preview.check_view(bad, "x")
	# 光やフォグは環境で決まり、表示設定には、保存せずに試す値だけを書く
	assert not set(full) & set(formats.AIR)
	base = environments.default()
	tried = preview.dressed(preview.merge(full, {"fog": {"end": 20}}), base)
	assert tried["fog"] == {**base["fog"], "end": 20} and tried["light"] == base["light"] and "fog" not in full and tried["fall"] is None


def shot(dmm, *args):
	code, out = dmm("render", "dungeon", "--size", "160x96", *args)
	assert code == 0, out
	return np.asarray(Image.open(out["data"]["file"]).convert("RGB"), int), out


needs_gpu = pytest.mark.skipif(not gpu(), reason="この環境では OpenGL 3.3 を使えない")


@needs_gpu
def test_render_dungeon(ready):
	base, out = shot(ready)
	assert base.shape == (96, 160, 3) and out["data"]["camera"] == {"cell": [0, 6], "yaw": 0, "pitch": 0} and out["warnings"] == []
	# 通路の奥は闇に溶け、手前の壁は明るい
	assert base[44:50, 78:82].max() < 12 and base[40:56, :10].mean() > 50
	again, _ = shot(ready)
	assert (again == base).all()
	for change in ("light.on=false", "fog.end=12", "texture.normal=false", "texture.sharp=true", "layout.seed=5"):
		assert np.abs(shot(ready, "--set-view", change)[0] - base).max() > 8, change
	assert shot(ready, "--map", "all")[1]["data"]["size"] == [160 * 2 + 8, 96 * 4 + 24]


@needs_gpu
def test_render_sky_and_doors(ready):
	dark, _ = shot(ready, "--map", "hall", "--pitch", "30")
	sky, _ = shot(ready, "--map", "hall", "--pitch", "30", "--set-view", "sky.kind=sky")
	assert dark[:4].max() < 6 and sky[:4, :, 2].min() > 15
	closed, _ = shot(ready, "--map", "doors")
	opened, _ = shot(ready, "--map", "doors", "--set-view", "layout.doorsOpen=true")
	assert np.abs(closed - opened)[50:62, 70:90].max() > 20


@needs_gpu
def test_render_dungeon_errors(ready, root):
	def error(*args):
		code, out = ready("render", "dungeon", *args)
		assert code != 0
		return out["errors"][0]["code"]
	assert error("--cell", "1,1") == "cell_invalid"
	assert error("nothing") == "not_found"
	assert error("--view", "current") == "no_view"
	assert error("--set-view", "fog.end=x") == "format_invalid"
	assert error("--set-view", "map.x.y=1") in ("path_invalid", "format_invalid")
	ready("set", f"{S}/textures/wall_stone", "seed=99")
	assert [w["code"] for w in shot(ready)[1]["warnings"]] == ["stale"]


@needs_gpu
def test_view_command(ready, root):
	assert ready("view")[1]["errors"][0]["code"] == "no_view"
	path = root / ".DungeonModelMaster" / "view.json"
	path.parent.mkdir(exist_ok=True)
	path.write_text(json.dumps({"type": "dungeonView", "set": S, "map": "doors", "camera": {"cell": [2, 2], "yaw": 180}}), encoding="utf-8")
	assert ready("view")[1]["data"]["view"]["map"] == "doors"
	assert shot(ready, "--view", "current")[1]["data"]["camera"] == {"cell": [2, 2], "yaw": 180, "pitch": 0}
	# 別のマップを指定したら、元の位置は使わない
	assert shot(ready, "--view", "current", "--map", "room")[1]["data"]["camera"]["cell"] == [2, 3]
