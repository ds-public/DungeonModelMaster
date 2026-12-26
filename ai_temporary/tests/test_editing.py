"""保存、変更、参照、排他。"""

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from conftest import SAMPLE
from dungeon_model_master.assets import editing, jsonio, lock
from dungeon_model_master.assets.store import Target, parse_target
from dungeon_model_master.errors import ToolError

S = "stone_ruins"
PROJECT = Path(__file__).resolve().parents[2]
SOURCES = os.pathsep.join(str(PROJECT / p) for p in (".", "packages/dungeon_kit"))


def codes(results, target):
	return [(i["code"], i["path"]) for r in results if r["target"] == target for i in r["issues"]]


def leftovers(root):
	return [p.name for p in (root / "assets").rglob(".*") if p.is_file()]


def test_project_sample_is_valid():
	from dungeon_model_master.assets.store import Store
	results = editing.validate(Store(SAMPLE))
	assert sum(r["target"].partition("/")[0] == S for r in results) == 98 and not [r for r in results if r["issues"]]


@pytest.mark.parametrize("text", ["", "a/b", "a/parts/b/c", "../x", "a/parts/..", "a/models/b", "a/parts/B", "a\\parts\\b", "/", "a/parts/nul"])
def test_bad_targets(text):
	with pytest.raises(ToolError):
		parse_target(text)


def test_commit_rolls_back(root, snapshot, monkeypatch):
	"""途中のファイルで失敗したら、書き終えた分も削除した分も元に戻る。"""
	parts = root / "assets" / S / "parts"
	before = snapshot()
	real = os.replace

	def broken(a, b):
		if Path(b) == parts / "wall_plain.part.json" and str(a).endswith(".tmp"):
			raise OSError(28, "No space left on device")
		return real(a, b)

	monkeypatch.setattr(os, "replace", broken)
	with pytest.raises(ToolError) as e:
		jsonio.commit({parts / "new.part.json": b"{}", parts / "barrel.part.json": None, parts / "floor.part.json": b"x", parts / "wall_plain.part.json": b"y"})
	assert e.value.code == "write_failed"
	assert snapshot() == before


def test_broken_references(store, root):
	folder = root / "assets" / S
	(folder / "textures" / "trim_stone.texture.json").unlink()
	(folder / "parts" / "pillar.part.json").write_text("{", encoding="utf-8")
	part = store.load(Target(S, "parts", "barrel"))
	del part["materials"]["iron"]
	(folder / "parts" / "barrel.part.json").write_text(json.dumps(part), encoding="utf-8")
	results = editing.validate(store)
	assert codes(results, f"{S}/parts/wall_plain") == [("reference_missing", "materials.trim")]
	assert codes(results, f"{S}/parts/pillar") == [("json_invalid", "")]
	assert codes(results, f"{S}/parts/barrel") == [("material_missing", "materials.iron")]
	# 読めない柱への参照は、種類を調べられないだけで誤りにしない
	assert [c for c, path in codes(results, S)] == ["reference_missing"] and codes(results, S)[0][1].startswith("assets.textures.")


def test_kind_of_reference(dmm):
	code, out = dmm("set", S, "preview.pillar=barrel")
	assert code == 0 and [w["code"] for w in out["warnings"]] == ["reference_kind"]
	assert dmm("validate", S)[0] == 3


# 両開きの扉のアニメーション
DOOR = ("door_open", "door_close", "door_open_back", "door_close_back")


def test_assembly_and_animation_links(dmm):
	dmm("set", f"{S}/parts/door_double", "assembly.0.node=Left")
	dmm("new", f"{S}/parts/nested", "--from", f"{S}/parts/door_double")
	dmm("set", f"{S}/parts/nested", "assembly.0.part=door_double", "animations=[\"door_open\"]")
	code, out = dmm("validate")
	found = {r["target"]: {i["code"] for i in r["issues"]} for r in out["data"]["results"]}
	assert code == 3
	assert found == {**{f"{S}/animations/{a}": {"node_missing"} for a in DOOR}, f"{S}/parts/nested": {"assembly_nested", "animation_target"}}


def test_action_names(dmm):
	"""再生するときの名前は、パーツの中で重ならなければよい。"""
	assert dmm("validate")[0] == 0
	dmm("set", f"{S}/animations/door_close", "action=open")
	code, out = dmm("validate")
	assert code == 3 and [(r["target"], i["code"], i["path"]) for r in out["data"]["results"] for i in r["issues"]] == [(f"{S}/parts/door_double", "duplicate", "animations.1")]


def test_variant_image_name_clash(dmm):
	code, out = dmm("new", f"{S}/textures/wall_stone_b", "--from", f"{S}/textures/floor_stone")
	assert code == 0
	code, out = dmm("validate", f"{S}/textures/wall_stone")
	assert out["data"]["results"][0]["issues"][0]["code"] == "image_name"


def test_set_changes_only_requested_items(dmm, store, snapshot):
	before = snapshot()
	code, out = dmm("set", f"{S}/styles/stone_wall", "mortar=#112233", "paint.stroke=0.2", "moss.amount=0.3", "palette.0.weight=2", "description=001 の壁")
	assert code == 0
	after = snapshot()
	assert [k for k in after if after[k] != before[k]] == [f"assets/{S}/styles/stone_wall.style.json"]
	value = store.load(Target(S, "styles", "stone_wall"))
	assert value["mortar"] == "#112233" and value["moss"] == {"amount": 0.3} and value["description"] == "001 の壁"
	assert {c["path"] for c in out["data"]["changes"]} == {"mortar", "paint.stroke", "moss", "palette.0.weight", "description"}
	code, out = dmm("set", f"{S}/styles/stone_wall", "--unset", "moss", "--unset", "palette.0")
	assert code == 0 and "moss" not in store.load(Target(S, "styles", "stone_wall"))


def test_append_to_array(dmm, store):
	assert dmm("set", S, 'preview.walls.2={"part": "wall_arch"}')[0] == 0
	assert len(store.load(Target(S))["preview"]["walls"]) == 3


@pytest.mark.parametrize("args, code", [
	(("set", "mortar=red"), "format_invalid"), (("set", "name=other"), "fixed_item"), (("set", "palette.x=1"), "path_invalid"), (("set", "palette.9=1"), "path_invalid"),
	(("set", "palette.6.color=#000000"), "path_invalid"), (("set", "mortar.x=1"), "path_invalid"), (("set", "a..b=1"), "path_invalid"), (("set", "=1"), "path_invalid"),
	(("set", "paint={"), "json_invalid"), (("set", "--unset", "moss"), "path_missing"), (("set", "--unset", "palette.6"), "path_missing"), (("set", "--unset", "palette"), "format_invalid"),
])
def test_refused_changes_do_not_write(dmm, snapshot, args, code):
	before = snapshot()
	status, out = dmm(args[0], f"{S}/styles/stone_wall", *args[1:])
	assert status == 1 and out["errors"][0]["code"] == code
	assert snapshot() == before


def test_apply_patch(dmm, store, tmp_path):
	patch = tmp_path / "patch.json"
	patch.write_text('{"mortar": null, "paint": {"stroke": 0.3, "bleed": null}}', encoding="utf-8")
	assert dmm("apply", f"{S}/styles/stone_wall", "--file", str(patch))[0] == 0
	value = store.load(Target(S, "styles", "stone_wall"))
	assert "mortar" not in value and value["paint"]["stroke"] == 0.3 and "bleed" not in value["paint"] and value["paint"]["smoothing"] == 0.8


def test_same_value_does_not_write(dmm, snapshot):
	before = snapshot()
	code, out = dmm("set", f"{S}/styles/stone_wall", "mortar=#3A3422")
	assert code == 0 and out["data"]["files"] == [] and snapshot() == before


@pytest.mark.parametrize("args", [
	("new", "moss"), ("new", f"{S}/parts/wall_b", "--from", f"{S}/parts/wall_plain"), ("set", f"{S}/styles/stone_wall", "mortar=#112233"),
	("rename", f"{S}/textures/trim_stone", "trim"), ("delete", f"{S}/parts/barrel", "--force"), ("delete", S, "--force"),
])
def test_dry_run(dmm, snapshot, args):
	before = snapshot()
	code, out = dmm(*args, "--dry-run")
	assert code == 0 and out["data"]["dryRun"] and out["data"]["files"] and snapshot() == before


def test_new(dmm, store, snapshot):
	assert dmm("new", "ice_cave")[0] == 0
	assert dmm("new", "ice_cave/styles/ice")[0] == 0
	code, out = dmm("new", "ice_cave/textures/wall")
	assert code == 0 and out["warnings"][0]["code"] == "reference_missing"
	before = snapshot()
	for args, expected in (
		(("new", "ice_cave"), "already_exists"), (("new", "ice_cave/styles/ice"), "already_exists"), (("new", "lava/styles/a"), "set_missing"),
		(("new", "ice_cave/parts/a", "--from", f"{S}/textures/wood_plank"), "source_invalid"), (("new", f"{S}/parts/a", "--from", f"{S}/parts/none"), "not_found"),
	):
		code, out = dmm(*args)
		assert code == 1 and out["errors"][0]["code"] == expected
	assert snapshot() == before


def test_copy_from_another_set(dmm, store):
	"""ほかのセットからも複製できる。まだない参照先は警告で知らせる。"""
	dmm("new", "ice_cave")
	code, out = dmm("new", "ice_cave/parts/floor", "--from", f"{S}/parts/floor")
	assert code == 0 and [w["code"] for w in out["warnings"]] == ["reference_missing"] * 2
	assert store.load(Target("ice_cave", "parts", "floor")) == store.load(Target(S, "parts", "floor"))
	assert dmm("new", "ice_cave/textures/floor_stone", "--from", f"{S}/textures/floor_stone")[0] == 0
	assert dmm("new", "ice_cave/styles/stone_floor", "--from", f"{S}/styles/stone_floor")[0] == 0
	assert dmm("validate", "ice_cave")[0] == 3
	for name in ("parts/floor_side", "textures/wall_stone", "textures/trim_stone", "styles/stone_wall", "styles/stone_trim"):
		assert dmm("new", f"ice_cave/{name}", "--from", f"{S}/{name}")[0] == 0
	assert dmm("validate", "ice_cave")[0] == 0


def test_copy_drops_animations(dmm, store):
	assert dmm("new", f"{S}/parts/door_copy", "--from", f"{S}/parts/door_double")[0] == 0
	value = store.load(Target(S, "parts", "door_copy"))
	assert value["id"] == "door_copy" and "animations" not in value and len(value["assembly"]) == 2


def test_rename_updates_references(dmm, store, root):
	edits = {"type": "dungeonTextureEdits", "formatVersion": 1, "texture": "trim_stone", "baseHash": "x", "operations": []}
	folder = root / "assets" / S / "textures"
	for name in ("trim_stone.edits.json", "trim_stone.b.edits.json"):
		(folder / name).write_text(json.dumps(edits), encoding="utf-8")
	code, out = dmm("rename", f"{S}/textures/trim_stone", "trim")
	assert code == 0 and not store.exists(Target(S, "textures", "trim_stone"))
	assert store.load(Target(S, "parts", "pillar"))["materials"]["trim"] == "trim"
	assert sorted(p.name for p in folder.glob("trim*")) == ["trim.b.edits.json", "trim.edits.json", "trim.texture.json"]
	# 仮の baseHash と、存在しない絵柄違いを見つける
	assert {i["code"] for r in dmm("validate")[1]["data"]["results"] for i in r["issues"]} == {"edits_base_changed", "name_mismatch", "variant_missing"}
	assert leftovers(root) == []


def test_rename_part_updates_set_assembly_and_animation(dmm, store):
	assert dmm("rename", f"{S}/parts/door_double", "twin_door")[0] == 0
	assert dmm("rename", f"{S}/parts/wall_arch", "niche")[0] == 0
	assert store.load(Target(S))["preview"]["door"] == "twin_door"
	assert store.load(Target(S))["preview"]["walls"][1]["part"] == "niche"
	assert store.load(Target(S, "animations", "door_open"))["target"] == "twin_door"
	assert dmm("validate")[0] == 0


def test_rename_refuses_existing_and_unreadable(dmm, snapshot, root):
	assert dmm("rename", f"{S}/parts/floor", "ceiling")[1]["errors"][0]["code"] == "already_exists"
	(root / "assets" / S / "parts" / "pillar.part.json").write_text("{", encoding="utf-8")
	before = snapshot()
	assert dmm("rename", f"{S}/parts/floor", "floor_a")[1]["errors"][0]["code"] == "references_unknown"
	assert snapshot() == before


def test_delete(dmm, store, snapshot):
	before = snapshot()
	code, out = dmm("delete", f"{S}/textures/wood_plank")
	assert code == 1 and [i["path"] for i in out["errors"][0]["issues"]] == [f"{S}/parts/{n}:materials.wood" for n in ("barrel", "bridge", "chest", "door_leaf", "torch")]
	assert dmm("delete", S)[1]["errors"][0]["code"] == "not_empty"
	assert snapshot() == before
	assert dmm("delete", f"{S}/textures/wood_plank", "--force")[0] == 0
	assert not store.exists(Target(S, "textures", "wood_plank"))
	assert dmm("delete", S, "--force")[0] == 0 and store.sets() == []


def test_list_survives_broken_file(dmm, root):
	(root / "assets" / S / "parts" / "pillar.part.json").write_text("{", encoding="utf-8")
	code, out = dmm("list", S)
	assert code == 0 and len(out["data"]["sets"][0]["assets"]) == 97 and out["warnings"][0]["target"] == f"{S}/parts/pillar"


def test_show(dmm):
	code, out = dmm("show", f"{S}/parts/door_double")
	assert code == 0
	assert out["data"]["references"] == [f"{S}/parts/door_leaf", *(f"{S}/animations/{a}" for a in DOOR)]
	assert set(out["data"]["referencedBy"]) == {S, *(f"{S}/animations/{a}" for a in DOOR)}


def test_capabilities(dmm):
	code, out = dmm("capabilities", "textures")
	assert code == 0 and list(out["data"]["formats"]) == ["textures"]
	assert out["data"]["formats"]["textures"]["fields"]["pattern"]["cases"]["courses"]["rowHeight"]["default"] == 0.4


def test_arguments_error_is_json(dmm):
	for args in (("nope",), ("set", S), ("set", S, "x"), ("new",)):
		code, out = dmm(*args)
		assert code == 2 and out["errors"][0]["code"] == "arguments"


def test_lock(root):
	with lock.exclusive(root):
		failed = []

		def other():
			try:
				with lock.exclusive(root, timeout=0.1):
					pass
			except ToolError as e:
				failed.append(e.code)

		thread = threading.Thread(target=other)
		thread.start()
		thread.join()
		assert failed == ["busy"]
	with lock.exclusive(root, timeout=0.1):
		pass


def test_parallel_writers(root, store):
	"""別々のプロセスが同時に変更しても、どの変更も失われない。"""
	env = {**os.environ, "PYTHONPATH": SOURCES, "DMM_ROOT": str(root)}
	keys = ("stroke", "bleed", "smoothing", "valueJitter", "hueJitter", "temperature")
	running = [subprocess.Popen([sys.executable, "-m", "dungeon_model_master", "set", f"{S}/styles/stone_wall", f"paint.{k}=0.123"], env=env, stdout=subprocess.DEVNULL) for k in keys]
	assert [p.wait(60) for p in running] == [0] * len(keys)
	paint = store.load(Target(S, "styles", "stone_wall"))["paint"]
	assert [paint[k] for k in keys] == [0.123] * len(keys)


def test_command_line_encoding(root):
	"""文字コードの設定によらず、UTF-8 で入出力する。"""
	env = {**os.environ, "PYTHONPATH": SOURCES, "DMM_ROOT": str(root), "PYTHONIOENCODING": "cp932"}
	data = json.dumps({"description": "苔の壁 🌿"}, ensure_ascii=False).encode("utf-8")
	p = subprocess.run([sys.executable, "-m", "dungeon_model_master", "apply", f"{S}/styles/stone_wall", "--file", "-", "--json"], env=env, input=data, capture_output=True)
	assert p.returncode == 0 and json.loads(p.stdout.decode("utf-8"))["data"]["changes"][0]["after"] == "苔の壁 🌿"
