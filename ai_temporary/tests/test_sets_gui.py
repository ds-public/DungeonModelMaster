"""画面での、パーツセットの追加、変更、削除と、パーツの追加、除外。"""

import json
import shutil
from pathlib import Path

import pytest

from test_gui import S, app, gui, pytestmark, ready, wait  # noqa: F401

from PySide6.QtWidgets import QMenu

from dungeon_model_master import opened
from dungeon_model_master.assets.store import Store, Target
from dungeon_model_master.errors import ToolError
from dungeon_model_master.gui import sets, tips, window as windows
from dungeon_model_master.gui.session import Session


def names(gui):
	return [t.split("/")[-1] for t in listed(gui)]


def listed(gui):
	return [i.data(0x0100) for i in gui.assets._each()]


@pytest.fixture
def picked(gui, monkeypatch):  # noqa: F811
	"""ファイルを選ぶ画面と、断りの画面の代わり。"""
	state = {"files": [], "refused": [], "asked": [], "answer": 0}
	monkeypatch.setattr(windows.FileDialog, "getOpenFileNames", staticmethod(lambda parent, title, folder, kinds: (state.update(folder=folder) or [str(f) for f in state["files"]], "")))
	gui._refuse = lambda title, error: state["refused"].append(error)
	gui._choose = lambda *a, **k: state["asked"].append((a, k)) or state["answer"]
	return state


def test_exclude_and_back(gui, picked, root):  # noqa: F811
	s, name = gui.session, f"{S}/parts/gate"		# ほかで使っていない、動きのあるパーツ
	path, before = root / "assets" / S / f"{S}.set.json", (root / "assets" / S / f"{S}.set.json").read_bytes()
	gui.assets.exclude.emit(name)
	assert picked["refused"] == [] and name not in listed(gui) and s.dirty and path.read_bytes() == before
	assert s.disk.includes(Target(*name.split("/"))) and not any(n.startswith(f"{S}/animations/gate") for n in listed(gui))
	# 使っているものは外せない
	gui.assets.exclude.emit(f"{S}/parts/barrel")
	assert picked["refused"][0].code == "referenced" and f"{S}/parts/barrel" in listed(gui)
	# 続けて別のものも外し、まとめて戻せる
	gui.assets.exclude.emit(f"{S}/parts/wall_brick_door")
	assert len(picked["refused"]) == 1 and len(s.pending) == 1 and f"{S}/parts/wall_brick_door" not in listed(gui)
	# フォルダから選ぶと、保存前の変更も含めて元に戻る
	picked["files"] = [s.disk.path(Target(*name.split("/"))), s.disk.path(Target(S, "parts", "wall_brick_door"))]
	gui.assets.add.emit()
	wait(lambda: not s.busy)
	assert Path(picked["folder"]) == root / "assets" / S and name in listed(gui) and not s.dirty and s.view["selected"] == name
	gui.assets.exclude.emit(name)
	assert gui.save() and not s.dirty and name not in listed(gui)
	assert not Store(root).includes(Target(*name.split("/"))) and (picked["files"][0]).is_file()
	assert s.works()[0]["entries"][0]["command"] is not None
	gui.assets.add.emit()
	wait(lambda: not s.busy)
	assert s.dirty and name in listed(gui) and not s.unseen(Target(*name.split("/")))
	s.discard()
	assert name not in listed(gui)


def test_add_edit_delete_set(gui, picked, root, monkeypatch):  # noqa: F811
	s = gui.session
	monkeypatch.setattr(sets.SetDialog, "exec", lambda self: True)
	monkeypatch.setattr(sets.SetDialog, "values", lambda self: ("ice", dict(name="氷の洞窟", memo="青い")))
	gui.assets.add_set.emit()
	assert s.view["set"] == "ice" and gui.assets.sets.currentText() == "氷の洞窟" and "青い" in gui.assets.sets.toolTip()
	assert gui.assets.guide.isVisibleTo(gui.assets) and "空です" in gui.assets.guide.text() and listed(gui) == []
	gui.tabs.setCurrentIndex(1)
	gui.dungeon.grab()
	assert json.loads((root / "assets" / "ice" / "ice.set.json").read_text(encoding="utf-8")) == {"type": "dungeonSet", "formatVersion": 1, "id": "ice", "name": "氷の洞窟", "memo": "青い", "assets": {}}
	# 名前とメモは、保存するまで書かない
	monkeypatch.setattr(sets.SetDialog, "values", lambda self: ("ice", dict(name="氷", memo="")))
	gui.assets.edit_set.emit()
	assert gui.assets.sets.currentText() == "氷" and s.dirty and "氷の洞窟" in (root / "assets" / "ice" / "ice.set.json").read_text(encoding="utf-8")
	assert gui.save() and "memo" not in json.loads((root / "assets" / "ice" / "ice.set.json").read_text(encoding="utf-8"))
	# やめると消さない
	picked["answer"] = None
	gui.assets.delete_set.emit()
	assert (root / "assets" / "ice").is_dir() and picked["asked"][-1][1]["careful"]
	picked["answer"] = 0
	(root / "output" / "ice").mkdir(parents=True)
	gui.assets.delete_set.emit()
	wait(lambda: not s.busy)
	assert not (root / "assets" / "ice").exists() and not (root / "output" / "ice").exists() and s.view["set"] == S and listed(gui)
	# 履歴から戻せる
	s.restore(s.works()[0])
	wait(lambda: not s.busy)
	assert gui.save() and "ice" in Store(root).sets()


def test_import(gui, picked, root, tmp_path_factory):  # noqa: F811
	s = gui.session
	away = tmp_path_factory.mktemp("away") / S
	shutil.copytree(root / "assets" / S, away)
	s.add_set("ice", dict(name="", memo=""))
	assert gui.assets.sets.currentText() == "ice"
	picked["files"] = [away / "parts" / "barrel.part.json", away / "parts" / "chest.part.json"]
	gui.assets.add.emit()
	wait(lambda: not s.busy)
	assert picked["refused"] == [] and {"barrel", "chest"} <= set(names(gui)) and s.view["selected"] == "ice/parts/barrel" and not s.dirty
	assert not gui.assets.guide.isVisibleTo(gui.assets) and not any(s.unseen(Target(*n.split("/"))) for n in listed(gui))
	# 中身が違えば、確かめてから別の名前にする
	path = away / "parts" / "barrel.part.json"
	path.write_text(json.dumps({**json.loads(path.read_text(encoding="utf-8")), "description": "別"}), encoding="utf-8")
	picked["files"], picked["answer"] = [path], None
	gui.assets.add.emit()
	assert "barrel → barrel_2" in picked["asked"][-1][0][2] and not s.busy and "barrel_2" not in names(gui)
	picked["answer"] = 0
	gui.assets.add.emit()
	wait(lambda: not s.busy)
	assert "barrel_2" in names(gui)
	path.write_text("{", encoding="utf-8")
	gui.assets.add.emit()
	assert picked["refused"][-1].code == "json_invalid"


def test_dialog(gui, store):  # noqa: F811
	dialog = sets.SetDialog(gui, store)
	assert not dialog.accept_button.isEnabled()
	for text, good in (("Ice", False), ("氷", False), ("1a", False), (S, False), ("con", False), ("ice_2", True)):
		dialog.id.setText(text)
		assert dialog.accept_button.isEnabled() == good, text
	dialog.name.setText("氷")
	assert dialog.values() == ("ice_2", {"name": "氷", "memo": ""}) and tips.missing(dialog) == []
	dialog = sets.SetDialog(gui, store, S)
	assert dialog.id.isReadOnly() and dialog.accept_button.isEnabled() and tips.missing(dialog) == []


def test_menus(gui, picked):  # noqa: F811
	gui.assets._set_menu()
	item = gui.assets._each()[0]
	gui.assets.items.scrollToItem(item)
	gui.assets._menu(gui.assets.items.visualItemRect(item).center())
	menus = gui.assets.findChildren(QMenu)
	assert ["パーツセットを追加…", "名前と説明を変更…", "パーツセットを削除…"] in [[a.text() for a in m.actions()] for m in menus]
	assert any("パーツセットから除外" in [a.text() for a in m.actions()] for m in menus)
	assert [a.text() for m in menus for a in m.actions() if not a.isSeparator() and not tips.action_message(a)] == []
	for m in menus:
		m.close()


def test_opened(gui, root):  # noqa: F811
	gui.session.remember()
	assert [(e["project"], e["set"]) for e in opened.current()] == [(str(root), S)]
	gui.session.close()
	assert opened.current() == [] and opened._read() == []


def test_refused_while_working(gui, picked, root, ready):  # noqa: F811
	ready("work", "begin", "樽")
	gui.session.poll()
	with pytest.raises(ToolError):
		gui.session.delete_set(S)
	assert (root / "assets" / S).is_dir()
	ready("work", "end")


def test_no_sets(root, app):  # noqa: F811
	"""セットのないプロジェクトも開ける。"""
	shutil.rmtree(root / "assets" / S)
	session = Session(Store(root))
	window = windows.MainWindow(session)
	assert "ありません" in window.assets.guide.text() and not window.assets.join.isEnabled()
	window.close()
	window.deleteLater()
