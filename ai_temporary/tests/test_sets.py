"""パーツセットの、参照の一覧、インポート、除外、削除と、開いているプロジェクトの記録。"""

import json
import shutil

import pytest

from dungeon_model_master import opened
from dungeon_model_master.assets import formats, history, jsonio, lock
from dungeon_model_master.assets.gathering import Plan
from dungeon_model_master.assets.store import Target
from dungeon_model_master.cli.main import main

S = "stone_ruins"


@pytest.fixture(autouse=True)
def small(root):
	"""絵を小さくして、生成を早く終わらせる。"""
	for path in (root / "assets" / S / "textures").glob("*.texture.json"):
		value = json.loads(path.read_text(encoding="utf-8"))
		w, h = formats.TEXTURE.fill(value)["pixels"]
		size = [32, 32] if w == h else [w // 4, h // 4]
		edit(path, pixels=size, paintPixels=size)


@pytest.fixture
def away(root, tmp_path_factory):
	"""別のプロジェクトのセット。"""
	folder = tmp_path_factory.mktemp("away") / S
	shutil.copytree(root / "assets" / S, folder)
	return folder


def raw_set(root, name=S):
	return json.loads((root / "assets" / name / f"{name}.set.json").read_text(encoding="utf-8"))


def edit(path, **values):
	value = {**json.loads(path.read_text(encoding="utf-8")), **values}
	path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def test_former_set(dmm, store, root):
	"""以前の形式も読め、変更したときに今の形式になる。"""
	path = root / "assets" / S / f"{S}.set.json"
	value = {k: v for k, v in raw_set(root).items() if k not in ("id", "name", "memo", "assets")}
	path.write_text(json.dumps({"name": S, "description": "石", **value}, ensure_ascii=False), encoding="utf-8")
	assert store.load(Target(S))["memo"] == "石" and store.listed(S) is None and dmm("validate")[0] == 0
	(root / "assets" / S / "parts" / "extra.part.json").write_bytes((root / "assets" / S / "parts" / "barrel.part.json").read_bytes().replace(b'"barrel"', b'"extra"', 1))
	assert "extra" in store.names(S, "parts")
	assert dmm("set", S, "name=遺跡")[0] == 0 and "assets" not in raw_set(root)
	assert dmm("exclude", f"{S}/parts/extra")[0] == 0
	now = raw_set(root)
	assert (now["id"], now["name"], now["memo"]) == (S, "遺跡", "石") and "description" not in now
	assert "extra" not in now["assets"]["parts"] and "barrel" in now["assets"]["parts"]


def test_new_registers(dmm, store, root):
	assert dmm("new", "ice")[0] == 0 and raw_set(root, "ice")["assets"] == {}
	assert dmm("new", "ice/parts/a")[0] == 0 and dmm("new", "ice/styles/default")[0] == 0 and dmm("new", "ice/textures/t")[0] == 0
	assert store.names("ice", "parts") == ["a"] and store.listed("ice")["textures"] == ["t"]
	assert dmm("rename", "ice/parts/a", "b")[0] == 0 and store.listed("ice")["parts"] == ["b"]
	assert dmm("delete", "ice/parts/b")[0] == 0 and store.listed("ice")["parts"] == []
	assert dmm("new", "ice/parts/c", "--dry-run")[0] == 0 and store.listed("ice")["parts"] == []


def test_exclude(dmm, store, root):
	path = store.path(Target(S, "parts", "chest"))
	code, out = dmm("exclude", f"{S}/parts/barrel")
	assert code == 1 and out["errors"][0]["code"] == "referenced"		# 初期の割り当てで使っている
	assert dmm("exclude", f"{S}/textures/wall_stone")[1]["errors"][0]["code"] == "referenced"
	assert dmm("exclude", f"{S}/styles/stone_wall")[1]["errors"][0]["code"] == "target_invalid"
	free = next(t for t in store.targets(S) if t.kind == "parts" and dmm("exclude", str(t), "--dry-run")[0] == 0)
	assert dmm("exclude", str(free))[0] == 0
	assert store.exists(free) and not store.includes(free) and free not in store.targets(S) and store.unlisted(S) == [free]
	assert dmm("exclude", str(free))[1]["errors"][0]["code"] == "not_found"
	assert "除外" in dmm("new", str(free))[1]["errors"][0]["message"]
	assert dmm("list")[1]["data"]["sets"][0]["unlisted"] == [str(free)] and dmm("validate")[0] == 0
	assert dmm("include", str(free))[0] == 0 and store.includes(free)
	assert path.is_file()


def test_lost_file(dmm, store, root):
	"""外で消されたファイルは、検査で知らせ、一覧から外せる。"""
	path = store.path(Target(S, "animations", store.names(S, "animations")[0]))
	name = f"{S}/animations/{path.name.split('.')[0]}"
	path.unlink()
	assert ("reference_missing" in {i["code"] for r in dmm("validate")[1]["data"]["results"] if r["target"] == S for i in r["issues"]})
	assert dmm("exclude", name)[0] == 0 and dmm("validate", S)[0] in (0, 3)
	assert not any(r["target"] == S for r in dmm("validate")[1]["data"]["results"])


def test_unlisted_reference(dmm, store, root):
	"""除外されたものを使っていれば、検査で分かる。"""
	value = raw_set(root)
	value["assets"]["textures"].remove("wall_stone")
	(root / "assets" / S / f"{S}.set.json").write_text(json.dumps(value), encoding="utf-8")
	code, out = dmm("validate")
	assert code == 3 and "reference_unlisted" in {i["code"] for r in out["data"]["results"] for i in r["issues"]}
	user = next(t for t in store.targets(S) if t.kind == "parts" and "wall_stone" in store.load(t).get("materials", {}).values())
	assert dmm("include", str(user))[0] == 0 and dmm("validate")[0] == 0


def test_import(dmm, store, root, away):
	dmm("new", "ice")
	code, out = dmm("import", str(away / "parts" / "door_double.part.json"), "--set", "ice")
	assert code == 0 and out["warnings"] == []
	names = {n for n in out["data"]["imported"]}
	# 部品、動き、テクスチャ、質感も一緒に入る
	assert {n.split("/")[1] for n in names} == {"parts", "animations", "textures", "styles"}
	assert dmm("validate", "ice")[0] == 0 and "door_double" in store.names("ice", "parts")
	assert store.listed("ice")["animations"] == store.files("ice", "animations")
	assert dmm("generate", "ice")[0] == 0 and dmm("export", "ice")[0] == 0
	# 同じものは増えない
	before = (root / "assets" / "ice" / "ice.set.json").read_bytes()
	code, out = dmm("import", str(away / "parts" / "door_double.part.json"), "--set", "ice")
	assert code == 0 and out["data"]["imported"] == [] and (root / "assets" / "ice" / "ice.set.json").read_bytes() == before


def test_import_conflict(dmm, store, root, away, snapshot):
	"""中身の違う同名のものは上書きせず、別の名前にして、参照も直す。"""
	part = json.loads((away / "parts" / "barrel.part.json").read_text(encoding="utf-8"))
	texture = next(iter(part["materials"].values()))
	edit(away / "textures" / f"{texture}.texture.json", seed=987)
	(away / "textures" / f"{texture}.edits.json").write_text(json.dumps({"type": "dungeonTextureEdits", "formatVersion": 1, "texture": texture, "strokes": []}), encoding="utf-8")
	before = snapshot()
	code, out = dmm("import", str(away / "parts" / "barrel.part.json"), "--set", S)
	assert code == 1 and out["errors"][0]["code"] == "import_conflict" and snapshot() == before
	plan = Plan(store, S, [away / "parts" / "barrel.part.json"])
	assert plan.renamed[Target(S, "parts", "barrel")] == "barrel_2" and plan.renamed[Target(S, "textures", texture)] == f"{texture}_2"
	files = plan.changes()
	new = json.loads(files[store.path(Target(S, "parts", "barrel_2"))])
	assert new["id"] == "barrel_2" and f"{texture}_2" in new["materials"].values() and texture not in new["materials"].values()
	edits = files[store.path(Target(S, "textures", f"{texture}_2")).with_name(f"{texture}_2.edits.json")]
	assert json.loads(edits)["texture"] == f"{texture}_2"
	(away / "textures" / f"{texture}.edits.json").unlink()
	assert dmm("import", str(away / "parts" / "barrel.part.json"), "--set", S, "--rename")[0] == 0
	assert store.includes(Target(S, "parts", "barrel_2")) and dmm("validate")[0] == 0
	assert all(snapshot()[n] == d for n, d in before.items() if not n.endswith("set.json"))


def test_import_refused(dmm, store, root, away, snapshot):
	before = snapshot()
	(away / "textures").rename(away / "gone")
	dmm("new", "ice")
	code, out = dmm("import", str(away / "parts" / "barrel.part.json"), "--set", "ice")
	assert code == 1 and out["errors"][0]["code"] == "import_incomplete" and out["errors"][0]["issues"]
	assert dmm("import", str(away / f"{S}.set.json"), "--set", "ice")[1]["errors"][0]["code"] == "file_kind"
	(away / "parts" / "barrel.part.json").write_text("{", encoding="utf-8")
	assert dmm("import", str(away / "parts" / "barrel.part.json"), "--set", "ice")[1]["errors"][0]["code"] == "json_invalid"
	assert dmm("import", str(away / "parts" / "chest.part.json"), "--set", "none")[1]["errors"][0]["code"] == "set_missing"
	assert {n: d for n, d in snapshot().items() if not n.startswith("assets/ice/")} == before


def test_import_cell(store, root, away):
	edit(away / f"{S}.set.json", cell={"size": 3, "height": 4})
	assert Plan(store, S, [away / "parts" / "barrel.part.json"]).warnings[0]["code"] == "cell_differs"


def test_import_restores_excluded(dmm, store, root, away):
	"""除外されていた同じものは、複製せずに戻す。"""
	free = next(t for t in store.targets(S) if t.kind == "parts" and dmm("exclude", str(t))[0] == 0)
	code, out = dmm("import", str(away / "parts" / f"{free.name}.part.json"), "--set", S)
	assert code == 0 and out["data"]["imported"] == [] and store.includes(free)


def test_delete_set(dmm, store, root):
	dmm("new", "ice")
	dmm("import", str(root / "assets" / S / "parts" / "barrel.part.json"), "--set", "ice")
	assert dmm("generate", "ice")[0] == 0 and dmm("export", "ice")[0] == 0
	(root / "output" / "ice" / "memo.txt").write_text("x", encoding="utf-8")
	assert dmm("delete", "ice")[1]["errors"][0]["code"] == "not_empty" and (root / "output" / "ice").is_dir()
	code, out = dmm("delete", "ice", "--force")
	assert code == 0 and [w["message"].split(" ")[0] for w in out["warnings"]] == ["output/ice/memo.txt"]
	assert not (root / "assets" / "ice").exists() and not (root / "output" / "ice").exists() and store.sets() == [S]
	assert not list((root / ".DungeonModelMaster").glob("deleted-*"))
	number = dmm("history")[1]["data"]["entries"][0]["number"]
	assert dmm("restore", str(number), "ice")[0] == 0 and store.names("ice", "parts") == ["barrel"]


def test_restore_part(dmm, store, root):
	"""1 つだけ戻したときも、セットの一覧に戻る。"""
	free = next(t for t in store.targets(S) if t.kind == "parts" and dmm("exclude", str(t), "--dry-run")[0] == 0)
	number = dmm("delete", str(free))[1]["data"]["history"]
	assert free.name not in store.listed(S)["parts"]
	assert dmm("restore", str(number), str(free))[0] == 0 and store.includes(free)


def test_labels_exported(dmm, root):
	dmm("set", S, "name=遺跡", "memo=石")
	assert dmm("generate", S)[0] == 0 and dmm("export", S)[0] == 0
	value = json.loads((root / "output" / S / "parts.json").read_text(encoding="utf-8"))
	assert (value["set"], value["name"], value["memo"]) == (S, "遺跡", "石")


def test_current(root, capsys, store):
	def current():
		assert main(["current", "--json"]) == 0
		return json.loads(capsys.readouterr().out)["data"]["open"]
	assert current() == []
	screen = lock.Presence(root)
	opened.note(root)
	jsonio.commit({root / ".DungeonModelMaster" / "view.json": json.dumps({"set": S}).encode()})
	found = current()
	assert found[0]["project"] == str(root) and found[0]["set"] == S and found[0]["setName"] == store.read(Target(S)).get("name", "")
	screen.close()
	# 異常終了で記録が残っても、開いているとはみなさない
	assert current() == []
	opened.forget(root)
	assert opened._read() == []




def test_former_set_file(dmm, store):
	"""以前の版の set.json は、対象にしたときに {id}.set.json に変え、以前の履歴からも戻せる。"""
	folder = store.assets / S
	now, former = folder / f"{S}.set.json", folder / "set.json"
	assert dmm("set", S, "memo=新しい説明")[0] == 0
	last = history.numbers(store)[-1]
	# 以前の版が残した形にする
	now.rename(former)
	for path in history.folder(store).glob("0*.json"):
		path.write_text(path.read_text(encoding="utf-8").replace(f"{S}/{S}.set.json", f"{S}/set.json"), encoding="utf-8")
	assert dmm("list")[0] == 0 and now.is_file() and not former.exists()
	assert len(history.numbers(store)) == last
	assert dmm("restore", str(last))[0] == 0
	assert "新しい説明" not in now.read_text(encoding="utf-8") and not former.exists()
	# 画面で開いている間は、変えずに止める
	now.rename(former)
	presence = lock.Presence(store.root)
	try:
		code, out = dmm("list")
	finally:
		presence.close()
	assert code != 0 and out["errors"][0]["code"] == "state_busy" and former.is_file()
