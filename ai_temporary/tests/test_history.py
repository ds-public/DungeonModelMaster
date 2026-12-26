"""ドット単位の手直し、作業状態、履歴、比較、復元。"""

import json

import numpy as np
import pytest
from PIL import Image

from dungeon_model_master import work
from dungeon_model_master.assets import history
from dungeon_model_master.assets.store import Target
from dungeon_model_master.texture import edits, images

from test_shape import gpu, ready  # noqa: F401

S = "stone_ruins"
WALL = f"{S}/textures/wall_stone"
T = Target(S, "textures", "wall_stone")


def put(dmm, tmp_path, value, *args, target=WALL):
	path = tmp_path / "input.json"
	path.write_text(json.dumps(value), encoding="utf-8")
	return dmm("texture", "set-pixels", target, "--file", str(path), *args)


def pixels(store, variant=None, layer="color"):
	with Image.open(images.image_path(store, T, variant, layer)) as image:
		return np.asarray(image).astype(int)


def test_apply_wraps_and_keeps_input():
	color, height = np.zeros((4, 4, 3)), np.arange(16.0).reshape(4, 4) / 100
	ops = [{"op": "setPixels", "layer": "color", "x": 3, "y": 3, "rows": [["#FFFFFF", "#FF0000"], [None, "#00FF00"]]}]
	out, same = edits.apply(color, height, ops)
	assert out[3, 3].tolist() == [1, 1, 1] and out[3, 0].tolist() == [1, 0, 0] and out[0, 0].tolist() == [0, 1, 0] and out[0, 3].tolist() == [0, 0, 0]
	assert color.max() == 0 and (same == height).all()
	_, moved = edits.apply(color, height, [{"op": "copyRect", "layers": ["height"], "from": [3, 0, 2, 1], "to": [1, 2], "feather": 0}])
	assert moved[2, 1] == height[0, 3] and moved[2, 2] == height[0, 0]
	# 重なる範囲でも、元の値を写す
	_, slid = edits.apply(color, height, [{"op": "copyRect", "layers": ["height"], "from": [0, 0, 3, 1], "to": [1, 0]}])
	assert slid[0].tolist() == [0, 0, 0.01, 0.02]


def test_feather():
	color, height = np.zeros((9, 18, 3)), np.zeros((9, 18))
	height[:, :9] = 0.1
	_, out = edits.apply(color, height, [{"op": "copyRect", "layers": ["height"], "from": [0, 0, 9, 9], "to": [9, 0], "feather": 3}])
	assert np.allclose(out[4, 9:], np.array([1, 2, 3, 4, 4, 4, 3, 2, 1]) / 40)


def test_set_pixels(ready, store, tmp_path):
	before = {k: pixels(store, *k) for k in ((None, "color"), (None, "height"), (None, "normal"), ("b", "color"))}
	code, out = put(ready, tmp_path, {"layer": "color", "x": 10, "y": 12, "rows": [["#123456", None, "#ABCDEF"]]})
	assert code == 0 and out["data"]["operations"] == 1 and out["warnings"] == []
	after = pixels(store)
	assert after[12, 10].tolist() == [0x12, 0x34, 0x56] and after[12, 12].tolist() == [0xAB, 0xCD, 0xEF]
	assert (after != before[None, "color"]).any(-1).sum() == 2
	assert (pixels(store, None, "normal") == before[None, "normal"]).all() and (pixels(store, "b") == before["b", "color"]).all()
	# 高さを変えると、周囲の法線も変わる
	assert put(ready, tmp_path, [{"layer": "height", "x": 20, "y": 20, "rows": [[0.1]]}])[0] == 0
	changed = (pixels(store, None, "normal") != before[None, "normal"]).any(-1)
	assert changed[20, 19] and changed[20, 21] and changed[19, 20] and changed[21, 20] and changed.sum() <= 5
	assert ready("generate")[1]["data"]["generated"] == []
	# 配色を変えて作り直しても、手直しは残る
	ready("set", f"{S}/styles/stone_wall", "mortar=#010203")
	assert ready("generate", WALL)[0] == 0 and pixels(store)[12, 10].tolist() == [0x12, 0x34, 0x56]


def test_read_round_trip(ready, store, tmp_path):
	code, out = ready("texture", "read", WALL, "--rect", "28,30,8,4")
	assert code == 0 and len(out["data"]["rows"]) == 4 and len(out["data"]["rows"][0]) == 8
	before = pixels(store)
	assert out["data"]["rows"][0][4] == "#%02X%02X%02X" % tuple(before[30, 0])
	assert Image.open(out["data"]["file"]).size == (34 + 64, 16 + 32)
	code, _ = put(ready, tmp_path, {"layer": "color", "x": 28, "y": 30, "rows": out["data"]["rows"]})
	assert code == 0 and (pixels(store) == before).all()
	heights = ready("texture", "read", WALL, "--rect", "0,0,4,4", "--layer", "height")[1]["data"]["rows"]
	assert np.allclose(heights, images.load(store, T, layer="height")[:4, :4], atol=1e-5)
	for rect in ("0,0,0,1", "0,0,33,1", "32,0,1,1"):
		assert ready("texture", "read", WALL, "--rect", rect)[0] == 1


def test_copy_rect_and_undo(ready, store, root):
	before = pixels(store)
	assert ready("texture", "copy-rect", WALL, "--from", "4,4,6,5", "--to", "18,20")[0] == 0
	assert (pixels(store)[20:25, 18:24] == before[4:9, 4:10]).all()
	assert ready("texture", "copy-rect", WALL, "--from", "4,4,6,5", "--to", "18,20", "--layers", "color", "--feather", "2", "--variant", "c")[0] == 0
	assert (root / "assets" / S / "textures" / "wall_stone.c.edits.json").is_file()
	assert ready("validate")[0] == 0
	assert ready("texture", "undo", WALL, "--count", "2")[1]["errors"][0]["code"] == "no_edits"
	assert ready("texture", "undo", WALL, "--dry-run")[0] == 0 and (pixels(store) != before).any()
	assert ready("texture", "undo", WALL)[0] == 0
	assert (pixels(store) == before).all() and not edits.path(store, T).exists()


def test_edge_warning(ready, tmp_path):
	_, out = put(ready, tmp_path, {"layer": "color", "x": 0, "y": 4, "rows": [["#000000"]]})
	assert [w["code"] for w in out["warnings"]] == ["edge_edited"]


@pytest.mark.parametrize("value", [
	{"layer": "color", "x": 40, "y": 0, "rows": [["#000000"]]}, {"layer": "color", "x": 0, "y": 0, "rows": [[0.1]]}, {"layer": "height", "x": 0, "y": 0, "rows": [["#000000"]]},
	{"layer": "height", "x": 0, "y": 0, "rows": [[0.9]]}, {"layer": "color", "x": 0, "y": 0, "rows": [["#000000"], ["#000000", None]]}, {"layer": "color", "x": 0, "y": 0, "rows": [[None] * 33]},
	{"layer": "normal", "x": 0, "y": 0, "rows": [["#000000"]]}, {}, [], "x",
])
def test_bad_pixels(ready, snapshot, tmp_path, value):
	before = snapshot()
	assert put(ready, tmp_path, value)[0] == 1 and snapshot() == before


def test_bad_copies(ready, snapshot):
	before = snapshot()
	for args in (("0,0,40,4", "0,0"), ("0,0,4,4", "32,0"), ("0,0,4,4", "0,0", "--feather", "3"), ("0,0,4,4", "0,0", "--layers", "color,color")):
		assert ready("texture", "copy-rect", WALL, "--from", args[0], "--to", *args[1:])[0] == 1, args
	assert ready("texture", "copy-rect", WALL, "--from", "0,0,4,4", "--to", "0,0", "--variant", "z")[1]["errors"][0]["code"] == "not_found"
	assert snapshot() == before


def test_moved_base(ready, store, tmp_path):
	put(ready, tmp_path, {"layer": "color", "x": 10, "y": 12, "rows": [["#123456"]]})
	ready("set", WALL, "seed=99")
	# 古い絵を見たままでの手直しは受け付けない
	assert put(ready, tmp_path, {"layer": "color", "x": 1, "y": 1, "rows": [["#123456"]]})[1]["errors"][0]["code"] == "not_generated"
	old = pixels(store)
	for args in ((WALL,), ()):
		assert ready("generate", *args)[1]["errors"][0]["code"] == "edits_base_changed"
	assert (pixels(store) == old).all()
	assert ready("validate", WALL)[1]["data"]["results"][0]["issues"][0]["code"] == "edits_base_changed"
	code, out = ready("generate", "--keep-edits")
	assert code == 0 and out["warnings"][0]["code"] == "edits_kept" and pixels(store)[12, 10].tolist() == [0x12, 0x34, 0x56]
	assert ready("validate")[0] == 0 and ready("generate")[1]["data"]["generated"] == []
	ready("set", WALL, "seed=98")
	assert ready("texture", "undo", WALL, "--all")[0] == 0
	assert ready("validate")[0] == 0 and not edits.path(store, T).exists()


def test_work(dmm, store):
	assert dmm("work", "note", "x")[1]["errors"][0]["code"] == "not_working"
	dmm("work", "begin", "壁を作成中")
	dmm("set", f"{S}/parts/barrel", "description=a")
	first = work.read(store)
	assert first["state"] == "active" and first["text"] == "壁を作成中" and not first["automatic"]
	dmm("work", "note", "柱を作成中")
	dmm("set", f"{S}/parts/pillar", "description=b")
	assert work.read(store)["id"] == first["id"] and work.read(store)["text"] == "柱を作成中"
	_, out = dmm("work", "end")
	assert out["data"]["changed"] == [f"{S}/parts/barrel.part.json", f"{S}/parts/pillar.part.json"] and work.read(store)["state"] == "idle"
	assert dmm("work", "end")[1]["data"] == {"work": None, "changed": []}


def test_work_starts_by_itself(dmm, store, snapshot):
	for args in (("list",), ("validate",), ("history",), ("set", f"{S}/parts/barrel", "description=a", "--dry-run")):
		dmm(*args)
		assert work.read(store)["state"] == "idle"
	dmm("set", f"{S}/parts/barrel", "description=a")
	state = work.read(store)
	assert state["state"] == "active" and state["automatic"] and state["text"].startswith("set stone_ruins/parts/barrel")


def test_release(dmm, store, snapshot):
	dmm("work", "begin", "x")
	work.release(store)
	before = snapshot()
	code, out = dmm("set", f"{S}/parts/barrel", "description=a")
	assert code == 4 and out["errors"][0]["code"] == "work_released" and snapshot() == before
	assert dmm("list")[0] == 0 and dmm("work", "note", "y")[0] == 1
	dmm("work", "begin", "再開")
	assert dmm("set", f"{S}/parts/barrel", "description=a")[0] == 0
	# 壊れた状態のファイルは、作業なしとして扱う
	work.path(store).write_text("{", encoding="utf-8")
	assert dmm("set", f"{S}/parts/barrel", "description=b")[0] == 0


def test_history(dmm, store, root):
	dmm("work", "begin", "樽")
	assert dmm("set", f"{S}/parts/barrel", "description=a")[1]["data"]["history"] == 1
	assert "history" not in dmm("set", f"{S}/parts/barrel", "description=a")[1]["data"]
	dmm("set", f"{S}/parts/nothing", "description=a")
	dmm("delete", f"{S}/parts/portcullis", "--force")
	entries = dmm("history")[1]["data"]["entries"]
	assert [e["number"] for e in entries] == [2, 1] and entries[0]["files"] == [{"path": f"{S}/parts/portcullis.part.json", "change": "delete"}, {"path": f"{S}/{S}.set.json", "change": "edit"}] and entries[1]["work"]["text"] == "樽"
	assert [e["number"] for e in dmm("history", f"{S}/parts/barrel")[1]["data"]["entries"]] == [1]
	assert len(dmm("history", "--limit", "1")[1]["data"]["entries"]) == 1
	# dmm の外での変更も、次の変更のときに残す
	path = root / "assets" / S / "parts" / "pillar.part.json"
	path.write_bytes(path.read_bytes().replace(b"dungeonPart", b"dungeonPart ", 1).replace(b"dungeonPart ", b"dungeonPart", 1) + b"\n")
	dmm("set", f"{S}/parts/barrel", "description=c")
	entries = dmm("history")[1]["data"]["entries"]
	assert [(e["number"], e["command"] is None) for e in entries[:2]] == [(4, False), (3, True)]


def test_history_names():
	name = f"{S}/textures/wall_stone"
	assert history.belongs(name + ".texture.json", T) and history.belongs(name + ".b.edits.json", T) and history.belongs(name + ".edits.json", T)
	assert not history.belongs(name + "_b.texture.json", T) and history.belongs(name + ".texture.json", Target(S)) and not history.belongs("other/other.set.json", Target(S))


def test_restore(dmm, store, snapshot):
	first = snapshot()
	dmm("set", f"{S}/parts/barrel", "description=a")
	dmm("rename", f"{S}/textures/trim_stone", "trim")
	second = snapshot()
	dmm("set", f"{S}/parts/pillar", "description=b")
	third = snapshot()
	code, out = dmm("restore", "1", "--dry-run")
	assert code == 0 and len(out["data"]["files"]) > 3 and snapshot() == third
	assert dmm("restore", "1")[1]["data"]["history"] == 4 and snapshot() == first
	# 戻した操作も取り消せる
	dmm("restore", "4")
	assert snapshot() == third
	# 1 つのアセットだけを戻す
	dmm("restore", "3", f"{S}/parts/pillar")
	assert snapshot() == second
	assert dmm("restore", "99")[1]["errors"][0]["code"] == "not_found"
	assert dmm("validate")[0] == 0


def test_restore_keeps_other_sets(dmm, store):
	dmm("set", f"{S}/parts/barrel", "description=a")
	dmm("new", "other")
	dmm("restore", "1")
	assert store.sets() == ["other", S]


def test_restore_removes_images(ready, store):
	ready("new", f"{S}/textures/extra", "--from", f"{S}/textures/trim_stone")
	ready("generate", f"{S}/textures/extra")
	number = ready("history", f"{S}/textures/extra")[1]["data"]["entries"][-1]["number"]
	assert list((store.assets / S / "generated").glob("extra*"))
	_, out = ready("restore", str(number))
	assert not list((store.assets / S / "generated").glob("extra*")) and out["warnings"] == []
	ready("set", WALL, "seed=5")
	assert [w["code"] for w in ready("restore", str(number + 2))[1]["warnings"]] == []
	ready("set", WALL, "seed=5")
	ready("generate")
	last = ready("history")[1]["data"]["entries"][0]["number"]
	assert [w["code"] for w in ready("restore", str(last))[1]["warnings"]] == ["generate_needed"]


def test_damaged_history(dmm, store, snapshot):
	dmm("set", f"{S}/parts/barrel", "description=a")
	now = snapshot()
	entry = history.load(store, 1)
	(history.folder(store) / "objects" / entry["changes"][0]["before"]).write_bytes(b"x")
	assert dmm("restore", "1")[1]["errors"][0]["code"] == "history_invalid" and snapshot() == now


def test_diff_texture(ready, store, tmp_path, snapshot):
	assert ready("diff", WALL, "--with", "999")[0] == 1
	put(ready, tmp_path, {"layer": "color", "x": 10, "y": 12, "rows": [["#FF00FF", "#FF00FF"]]})
	now = snapshot()
	code, out = ready("diff", WALL, "--size", "256")
	data = out["data"]
	assert code == 0 and data["changedPixels"] == {"pixels": 2, "rect": [10, 12, 2, 1]} and snapshot() == now
	assert data["changes"] == [{"file": f"{WALL}.edits.json", "changes": [{"path": "operations", "before": 0, "after": 1}]}]
	sheet = np.asarray(Image.open(data["file"]).convert("RGB"), int)
	assert sheet.shape[1] == 256 * 2 + 8 and np.abs(sheet[20:276, :256] - sheet[20:276, 264:520]).max() > 60
	# 様式の変更も、テクスチャの見た目への影響として比べる
	ready("set", f"{S}/styles/stone_wall", "mortar=#010203")
	data = ready("diff", WALL, "--size", "128")[1]["data"]
	assert [c["file"] for c in data["changes"]] == [f"{S}/styles/stone_wall.style.json"] and data["changedPixels"]["pixels"] > 100
	assert snapshot()[f"assets/{S}/generated/wall_stone_color.png"] == now[f"assets/{S}/generated/wall_stone_color.png"]


@pytest.mark.skipif(not gpu(), reason="この環境では OpenGL 3.3 を使えない")
def test_diff_other_kinds(ready):
	ready("set", f"{S}/parts/wall_plain", "shape.height=3")
	for target in (f"{S}/parts/wall_plain", S):
		code, out = ready("diff", target, "--size", "128")
		assert code == 0 and Image.open(out["data"]["file"]).width == 264
	assert {"path": "shape.height", "after": 3} in ready("diff", f"{S}/parts/wall_plain", "--size", "128")[1]["data"]["changes"][0]["changes"]
	ready("delete", f"{S}/parts/portcullis")
	assert ready("diff", f"{S}/parts/portcullis", "--size", "128")[0] == 0
	ready("set", f"{S}/animations/door_open", "duration=9")
	assert "file" not in ready("diff", f"{S}/animations/door_open")[1]["data"]
	assert ready("diff", f"{S}/styles/iron_none")[1]["errors"][0]["code"] == "no_history"


def test_stop_hook_is_valid():
	from conftest import PROJECT
	path = PROJECT / ".claude" / "settings.json"
	if not path.exists():
		pytest.skip("Claude Code の設定は Git で管理しないため、この環境にはない")
	hooks = json.loads(path.read_text(encoding="utf-8"))["hooks"]
	assert "work end" in hooks["Stop"][0]["hooks"][0]["command"]
