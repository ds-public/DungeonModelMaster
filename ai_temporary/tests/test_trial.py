"""置き方（placement）と、試し置き。"""

import json

import numpy as np
import pytest
from dungeon_kit.render import Renderer

from dungeon_model_master import preview, trial
from dungeon_model_master.assets import jsonio, placing
from dungeon_model_master.assets.store import Store, Target
from dungeon_model_master.errors import ToolError

from test_shape import gpu, ready  # noqa: F401

pytestmark = pytest.mark.skipif(not gpu(), reason="この環境では OpenGL 3.3 を使えない")
SET = "stone_ruins"


@pytest.fixture
def scene(ready, store):  # noqa: F811
	with Renderer((320, 180)) as renderer:
		yield preview.Scene(store, SET, renderer)


def look(**values):
	return preview.check_view(values, "試験")


def put(scene, view, target, on=None):
	"""置いて描き、(view, 視点が動いたか, 収まるか) を返す。"""
	view = dict(view)
	view["trial"], stand, whole = scene.locate(view, target, 16 / 9, on)
	if stand:
		view["camera"] = {**view["camera"], "cell": list(stand[0]), "yaw": stand[1], "pitch": stand[2]}
	return view, stand is not None, whole


def issues(dmm, target, *values):
	code, out = dmm("set", target, *values, "--dry-run")
	return [e.get("issues", [{}])[0].get("path") for e in out["errors"]] or [w["path"] for w in out["warnings"]]


def test_placement_rules(dmm):
	torch = f"{SET}/parts/torch"
	assert issues(dmm, torch, 'placement={"on": "ceiling"}') == []
	assert issues(dmm, torch, "placement.on=ceiling") == ["placement.height"]
	assert issues(dmm, torch, 'placement={"on": "floor", "gap": 0.1}') == ["placement.gap"]
	assert issues(dmm, torch, 'placement={"on": "floor", "align": "corner", "gap": 0.1}') == []
	assert issues(dmm, torch, 'placement={"on": "prop"}') == ["placement.parent"]
	assert issues(dmm, torch, 'placement={"align": "wall"}') == ["placement.on"]
	assert issues(dmm, f"{SET}/parts/floor", 'placement={"on": "floor"}') == ["placement"]


def test_parent_checked(dmm, store):
	fire = f"{SET}/particles/torch_fire"
	assert issues(dmm, fire, "placement.parent.part=floor") == ["placement.parent.part"]
	assert issues(dmm, fire, "placement.parent.part=nothing") == ["placement.parent.part"]
	# 親をたどって、自分に戻る
	assert issues(dmm, f"{SET}/parts/torch", 'placement={"on": "prop", "parent": {"part": "torch", "mount": "fire"}}') == ["placement.parent.part"]
	dmm("set", f"{SET}/parts/barrel", 'placement={"on": "prop", "parent": {"part": "torch", "mount": "fire"}}')
	assert issues(dmm, f"{SET}/parts/torch", 'placement={"on": "prop", "parent": {"part": "barrel", "mount": "top"}}') == ["placement.parent.part"]
	# 名前を変えると、参照も変わる
	assert dmm("rename", f"{SET}/parts/torch", "sconce")[0] == 0
	assert store.load(Target(SET, "particles", "torch_fire"))["placement"]["parent"]["part"] == "sconce"


def test_validate_hints(dmm):
	def found():
		code, out = dmm("validate", SET)
		assert code == 0
		return {(w["target"].split("/")[-1], w["code"]) for w in out["warnings"]}
	assert found() == {("stream_shell", "floating")}
	dmm("set", f"{SET}/particles/torch_fire", "placement.parent.mount=nothing")
	dmm("set", f"{SET}/parts/torch", 'placement={"on": "floor"}')
	assert ("torch_fire", "mount_missing") in found()


def test_rule_defaults():
	assert placing.rule({"kind": "object"}) == {"on": "floor", "align": "wall", "gap": 0.0}
	assert placing.rule({"kind": "decal"}) == {"on": "wall", "height": 1.6, "gap": 0.0}
	assert placing.rule({}) == {"on": "floor", "align": "center"}
	torch = {"kind": "object", "placement": {"on": "wall", "height": 2.4}}
	assert placing.rule(torch, "ceiling") == {"on": "ceiling", "align": "center"}
	assert placing.rule(torch, "wall")["height"] == 2.4
	assert placing.short(placing.rule(torch)) == torch["placement"]


@pytest.mark.parametrize("target", ["parts/barrel", "parts/torch", "particles/torch_fire", "parts/decal_moss", "parts/stream_shell", "parts/grass"])
def test_seen_everywhere(scene, target):
	"""どのタイプでも全体が画面に収まり、置く前と後で画像が変わる。"""
	for key in preview.MAPS:
		view, _, whole = put(scene, look(map=key), target)
		assert whole, key
		assert put(scene, look(map=key), target)[0]["trial"] == view["trial"]
		after = np.asarray(scene.draw(view), int)
		assert not [w for w in scene.warnings if w["code"] == "trial"]
		# 扉のある部屋の柱は、どれも壁に埋もれている
		buried = "pillar_buried" in {c for c, _ in scene.notes(view)}
		before = np.asarray(scene.draw({k: v for k, v in view.items() if k != "trial"}), int)
		assert buried == ((target, key) == ("parts/stream_shell", "doors"))
		assert buried or (np.abs(after - before).max(axis=2) > 12).sum() > 15, key


def test_touches_surface(scene):
	"""壁際に置いたものの背が壁の表面に、天井に吊るしたものの上端が天井に付く。"""
	view, moved, _ = put(scene, look(), "parts/barrel")
	assert not moved and view["trial"]["cell"] == [0, 5]
	scene.draw(view)
	one, item = scene.placed[0]
	room, cell, side = scene.room, (0, 5), view["trial"]["side"]
	points = trial.transform(np.linalg.inv(room.frame(cell, side)), trial.transform(item.matrix, one.points))
	assert points[:, 2].min() + room.size / 2 == pytest.approx(room.walls[cell, side])
	assert scene.notes(view) == []
	view, _, _ = put(scene, look(), "parts/barrel", "ceiling")
	scene.draw(view)
	assert scene.placed[0][1].matrix[1, 3] == pytest.approx(5)


def test_notes(scene):
	def codes(on=None, offset=(0, 0, 0), target="parts/barrel", **values):
		view, _, _ = put(scene, look(**values), target, on)
		view["trial"]["offset"] = list(offset)
		scene.draw(view)
		return {c for c, _ in scene.notes(view)}
	assert codes() == set()
	assert codes(offset=(0, 0, -0.1)) == {"in_wall"}
	assert codes(offset=(0, -0.1, 0)) == {"in_floor"}
	assert codes(offset=(0, 0.1, 0)) == {"floating"}
	assert codes(offset=(0, 4.5, 0)) == {"floating", "in_ceiling"}
	assert codes("wall", (0, 0, 0.5), "parts/torch") == {"floating"}
	assert "no_ceiling" in codes("ceiling", map="hall")
	assert "no_ceiling" not in codes("ceiling")


def test_hides_fixed(scene):
	"""同じマスに固定で置くものを、試し置きの間だけ隠す。"""
	def props(view):
		scene.draw(view)
		return [i.cells[0] for i, *_ in (*scene.static, *scene.moving) if scene.part(i.part)["kind"] == "object"]
	view = look(map="room", camera={"cell": [2, 0], "yaw": 90, "pitch": 0})
	assert props(view).count((3, 0)) == 2
	view, moved, _ = put(scene, view, "parts/barrel")
	assert not moved and view["trial"]["cell"] == [3, 0]
	assert props(view).count((3, 0)) == 1


def test_lights_around(scene):
	"""炎は台座と一緒に置かれ、周りを照らす。"""
	view, _, _ = put(scene, look(), "particles/torch_fire")
	bright = np.asarray(scene.draw(view)).mean()
	assert [t.name for t, _ in scene.placed] == ["torch", "torch_fire"] and scene.playing
	assert bright > np.asarray(scene.draw({k: v for k, v in view.items() if k != "trial"})).mean() + 3


def test_slide(scene):
	"""画面の上で動かした分だけ、面に沿って動く。"""
	view, _, _ = put(scene, look(), "parts/torch")
	scene.draw(view)
	eye = scene.eye(view, 16 / 9)
	item = scene.placed[0][1]
	start = eye.project(item.matrix[:3, 3][None])[0][0]
	assert scene.holding(view, eye, start, 0.0) and not scene.holding(view, eye, start + 0.5, 0.0)
	view["trial"]["offset"] = scene.dragged(view, eye, [0, 0, 0], [0, 0, 0], np.array([0.2, 0.1]))
	assert view["trial"]["offset"][2] == 0
	scene.draw(view)
	assert eye.project(item.matrix[:3, 3][None])[0][0] - start == pytest.approx([0.2, 0.1], abs=0.01)
	# 床のものは、床から離れない
	view, _, _ = put(scene, look(), "parts/barrel")
	scene.draw(view)
	moved = scene.dragged(view, scene.eye(view, 16 / 9), [0, 0, 0], [0, 0, 0], np.array([0.1, 0.05]))
	assert moved[1] == 0 and moved[0] and moved[2]


def test_shows():
	view = look()
	assert [k for k in preview.MAPS if preview.shows(k, view, "objects")] == ["corridor", "room", "doors", "hall"]
	assert [k for k in preview.MAPS if preview.shows(k, view, "stairsUp")] == ["openings"]
	assert [k for k in preview.MAPS if preview.shows(k, view, "decal")] == ["decor"]
	assert not preview.shows("hall", view, "ceiling") and preview.shows("hall", view, "walls")


def test_place_command(ready, dmm, root, tmp_path):  # noqa: F811
	out = tmp_path / "a.png"
	code, got = dmm("render", "dungeon", SET, "--place", "parts/torch", "--size", "320x180", "--out", str(out))
	assert code == 0 and out.is_file()
	one = got["data"]["trials"][0]
	assert one["target"] == "parts/torch" and one["on"] == "wall" and one["whole"] and one["camera"]["cell"]
	code, got = dmm("render", "dungeon", SET, "--place", "parts/stream_shell", "--map", "all", "--size", "160x90", "--out", str(out))
	assert code == 0 and [t["map"] for t in got["data"]["trials"]] == list(preview.MAPS)
	assert {w["code"] for w in got["warnings"]} >= {"floating"}
	for bad, code in (("parts/floor", 2), ("parts/nothing", 1), ("torch", 2)):
		assert dmm("render", "dungeon", SET, "--place", bad)[0] == code
	# 画面の試し置きも描く。ほかのタイプでは、置き直す
	view = {"type": "dungeonView", "formatVersion": 1, "set": SET, "map": "corridor", "trial": {"target": "parts/barrel", "on": "floor", "cell": [0, 5], "side": "W", "offset": [0.1, 0, 0]}}
	jsonio.commit({preview.view_path(Store(root)): json.dumps(view).encode()})
	code, got = dmm("render", "dungeon", "--view", "current", "--size", "160x90", "--out", str(out))
	assert code == 0 and got["data"]["trials"][0]["offset"] == [0.1, 0, 0]
	code, got = dmm("render", "dungeon", "--view", "current", "--map", "hall", "--size", "160x90", "--out", str(out))
	assert code == 0 and got["data"]["trials"][0]["offset"] == [0, 0, 0]


def test_exported(ready, dmm, root):  # noqa: F811
	"""置き方は、省いた項目も補って一覧にだけ書き、変えてもモデル、画像、パーティクルの定義は変わらない。"""
	def read():
		assert dmm("export", SET)[0] == 0
		folder = root / "output" / SET
		value = json.loads((folder / "parts.json").read_text(encoding="utf-8"))
		return {i["id"]: i.get("placement") for key in ("parts", "particles") for i in value[key]}, value["files"], folder
	places, files, folder = read()
	assert not [p for p in folder.rglob("*.json") if p.name != "parts.json" and '"placement"' in p.read_text(encoding="utf-8")]
	assert places["wall_arch"] is None
	assert dmm("set", f"{SET}/parts/barrel", 'placement={"on": "wall"}')[0] == 0
	name = next(n for n in places if (root / f"assets/{SET}/particles/{n}.particle.json").is_file())
	assert dmm("set", f"{SET}/particles/{name}", 'placement={"on": "ceiling", "align": "corner"}')[0] == 0
	new, after, _ = read()
	assert new["barrel"] == {"on": "wall", "height": 1.6, "gap": 0} and new[name] == {"on": "ceiling", "align": "corner", "gap": 0}
	assert after == files and {k: v for k, v in new.items() if k not in ("barrel", name)} == {k: v for k, v in places.items() if k not in ("barrel", name)}


def test_missing_target(scene):
	"""なくなったものは、知らせて置かない。"""
	view, _, _ = put(scene, look(), "parts/barrel")
	view["trial"]["target"] = "parts/nothing"
	scene.draw(view)
	assert [w["code"] for w in scene.warnings if w["code"] == "trial"] and not scene.notes(view)
	with pytest.raises(ToolError):
		trial.split("torch")
