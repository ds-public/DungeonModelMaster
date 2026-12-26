"""プロジェクトの管理ファイルと、選択画面。"""

import datetime
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6")

from test_gui import app  # noqa: E402, F401
from test_shape import gpu  # noqa: E402

from dungeon_model_master import work  # noqa: E402
from dungeon_model_master.assets import about, lock, places  # noqa: E402
from dungeon_model_master.assets.places import FORMER, STATE  # noqa: E402
from dungeon_model_master.assets.store import Store  # noqa: E402
from dungeon_model_master.cli.main import main  # noqa: E402
from dungeon_model_master.errors import ToolError  # noqa: E402
from dungeon_model_master.gui import __main__ as entry, start, tips, window as windows  # noqa: E402
from dungeon_model_master.gui.preferences import preferences  # noqa: E402

screen = pytest.mark.skipif(not gpu(), reason="この環境では OpenGL 3.3 を使えない")
OLD = "2026-01-02T03:04:05Z"


@pytest.fixture(autouse=True)
def home(tmp_path_factory, monkeypatch):
	"""このツールのフォルダにある見本を、一覧に出さない。"""
	monkeypatch.setattr(start, "HOME", tmp_path_factory.mktemp("home"))


@pytest.fixture
def make(tmp_path):
	def run(folder, **values):
		root = tmp_path / folder
		(root / "assets").mkdir(parents=True)
		about.write(root, **values)
		start.remember(root)
		return root
	return run


@pytest.fixture
def raw(capsys):
	def run(root, *args):
		code = main(["--root", str(root), *args, "--json"])
		return code, json.loads(capsys.readouterr().out)
	return run


@pytest.fixture
def dialog(app):  # noqa: F811
	made = []

	def run(**options):
		made.append(start.Start(start.existing(), **options))
		return made[-1]
	yield run
	for box in made:
		box.close()


def age(root):
	"""保存した日時を古くし、次の保存で変わったことを調べられるようにする。"""
	path = about.path(root)
	path.write_text(json.dumps({**json.loads(path.read_text(encoding="utf-8")), "savedAt": OLD}), encoding="utf-8")


#-----------------------------------------------------------
# 管理ファイル


def test_name_of_the_file(make):
	root = make("Game", name="森", memo="説明")
	assert about.path(root) == root / "Game.dmm.json"
	assert {k: v for k, v in about.read(root).items() if k != "savedAt"} == {"name": "森", "memo": "説明"}
	moved = root.rename(root.with_name("Renamed"))
	assert about.path(moved).name == "Game.dmm.json" and about.name(moved) == "森"
	shutil.copy(moved / "Game.dmm.json", moved / "Other.dmm.json")
	with pytest.raises(ToolError, match="複数"):
		about.path(moved)
	(moved / "Other.dmm.json").rename(moved / "Renamed.dmm.json")
	assert about.path(moved).name == "Renamed.dmm.json"


def test_every_save_leaves_the_time(make, raw):
	root = make("Game", name="森")
	age(root)
	assert raw(root, "new", "a", "--dry-run")[0] == 0 and about.read(root)["savedAt"] == OLD
	assert raw(root, "new", "a")[0] == 0
	assert about.read(root)["savedAt"] > OLD and about.name(root) == "森" and Store(root).sets() == ["a"]
	# 壊れた管理ファイルは上書きせず、何も変えない
	about.path(root).write_text("{", encoding="utf-8")
	code, out = raw(root, "new", "b")
	assert code == 1 and out["errors"][0]["code"] == "json_invalid"
	assert Store(root).sets() == ["a"] and about.path(root).read_text(encoding="utf-8") == "{"


def test_former_project(store, root, raw):
	"""管理ファイルのない以前のプロジェクトも開け、次の保存で作る。"""
	assert not about.path(root).exists()
	found = start.examine(root)
	assert not found.problem and found.name == root.name and found.saved
	assert raw(root, "set", "stone_ruins", "description=説明")[0] == 0
	assert about.path(root).name == f"{root.name}.dmm.json" and "name" not in about.read(root)


def test_commands(make, raw):
	root = make("Game", name="森", memo="説明")
	assert raw(root, "project")[1]["data"]["name"] == "森"
	assert raw(root, "project", "--name", "川")[1]["data"]["memo"] == "説明"
	assert raw(root, "project", "--memo", "")[1]["data"]["memo"] == "" and about.name(root) == "川"
	for wrong in (["--name", ""], ["--name", " a"], ["--name", "a\nb"], ["--memo", "あ" * 1001]):
		assert raw(root, "project", *wrong)[0] == 1, wrong
	assert about.name(root) == "川"


#-----------------------------------------------------------
# 一覧


def test_list_keeps_only_usable_projects(make, monkeypatch):
	good, gone, empty, broken = (make(n) for n in ("good", "gone", "empty", "broken"))
	shutil.rmtree(gone)
	shutil.rmtree(empty / "assets")
	about.path(empty).unlink()
	about.path(broken).write_text("{", encoding="utf-8")
	away = next(f"{c}:\\Game" for c in "QRSTUVWXYZ" if not Path(f"{c}:\\").exists())
	start.keep([away, *start.recent()])
	assert start.existing() == start.recent() == [away, str(good)]
	preferences().setValue(start.RECENT, "{")
	assert start.recent() == []
	# 始めは、見本を並べる。見本を消していれば、何も並べない
	preferences().remove(start.RECENT)
	monkeypatch.setattr(start, "HOME", good / "none")
	assert start.recent() == []
	monkeypatch.setattr(start, "HOME", good)
	assert start.recent() == []
	(good / "assets" / "a").mkdir()
	(good / "assets" / "a" / "set.json").write_text("{}", encoding="utf-8")
	assert start.recent() == [str(good)]


def test_rows_and_rename(make, dialog, monkeypatch):
	one, two = make("one", name="一", memo="最初の行\n<b>次</b>"), make("two", name="二", memo="\n".join(map(str, range(20))))
	box = dialog()
	assert not any(action.icon().isNull() for action in box.menu(box.rows.item(0)).actions())
	rows = [box.rows.item(i) for i in range(2)]
	assert [r.data(start.PARTS)[0] for r in rows] == ["二", "一"] and box.path == str(two)
	assert rows[1].toolTip() == "最初の行\n<b>次</b>" and rows[0].toolTip().count("\n") == start.MEMO_LINES

	def fill(opened):
		assert tips.missing(opened) == []
		for wrong in (" ",):
			opened.name.setText(wrong)
			assert not opened.accept_button.isEnabled()
		opened.name.setText("新しい名前")
		opened.memo.setPlainText("新しい説明")
		assert opened.accept_button.isEnabled()
		return True
	monkeypatch.setattr(start.Describe, "exec", fill)
	box.rename(str(one))
	assert (about.read(one)["name"], about.read(one)["memo"], box.path) == ("新しい名前", "新しい説明", str(one))
	# AI の作業中は変えられない
	work.touch(Store(one), "作業")
	box.rename(str(one))
	assert "AI が作業中" in box.notice.text()
	box.remove(str(one))
	assert start.recent() == [str(two)] and one.is_dir()


def test_create_and_browse(make, dialog, tmp_path, monkeypatch):
	make("one")
	box = dialog()

	def fill(opened):
		opened.name.setText("-新作")
		for folder in ("日本語", "con", "one", ""):
			opened.folder.setText(folder)
			assert not opened.accept_button.isEnabled()
		opened.folder.setText("New_1")
		opened.memo.setPlainText("--説明")
		assert not (tmp_path / "New_1").exists() and tips.missing(opened) == []
		opened.finish()
		return opened.result()
	monkeypatch.setattr(start.NewProject, "exec", fill)
	monkeypatch.setattr(start.FileDialog, "getExistingDirectory", lambda *a: str(tmp_path))
	box.create()
	made = tmp_path / "New_1"
	assert (box.path, about.name(made), about.read(made)["memo"]) == (str(made), "-新作", "--説明") and tips.missing(box) == []
	(made / "assets" / "a").mkdir()
	(made / "assets" / "a" / "set.json").write_text("{}", encoding="utf-8")
	for file in ("New_1.dmm.json", "assets/a/set.json"):
		box.path = None
		monkeypatch.setattr(start.FileDialog, "getOpenFileName", lambda *a, file=file: (str(made / file), ""))
		box.browse()
		assert box.path == str(made)
	shutil.rmtree(made / "assets")
	about.path(made).unlink()
	box.path = None
	box.browse()
	assert box.path is None and "開けません" in box.notice.text()


#-----------------------------------------------------------
# 起動と切り替え


def test_begin(app, make, monkeypatch):  # noqa: F811
	one, two = make("one"), make("two")
	asked, answers = [], []

	def choose(parent=None, notice="", opened=None):
		asked.append(notice)
		return answers.pop(0)
	monkeypatch.setattr(start, "choose", choose)
	answers[:] = [None]
	assert entry.begin(None, None) is None and asked == [""]
	preferences().setValue(start.AUTO, True)
	session = entry.begin(None, 5)
	assert session.disk.root == two and session.minutes == 5 and len(asked) == 1
	# 自動で開けなければ、理由を添えて選び直す
	answers[:] = [str(one)]
	other = entry.begin(None, None)
	assert other.disk.root == one and "別の画面で開いています" in asked[-1]
	session.close()
	other.close()
	with pytest.raises(ToolError):
		entry.begin(str(one.with_name("none")), None)
	# 画面で選んだものを、自動で開くものより優先する
	session = entry.begin(None, None, str(one))
	assert session.disk.root == one
	session.close()


@screen
def test_state_folder(app, make, raw):  # noqa: F811
	"""作業用のフォルダは、新しいプロジェクトでも、以前の版のものを開いても、今の名前になる。"""
	new, old, both = make("new"), make("old"), make("both")
	(old / FORMER / "history").mkdir(parents=True)
	(old / FORMER / "history/x.json").write_text("{}", encoding="utf-8")
	(both / FORMER).mkdir()
	(both / STATE).mkdir()
	entry.begin(str(new), 0).close()
	assert (new / STATE).is_dir() and not (new / FORMER).exists()
	# 一覧に並べるだけなら変えず、開いたときに、中身ごと引き継ぐ
	start.examine(old)
	assert (old / FORMER).is_dir()
	assert raw(old, "list")[0] == 0
	assert (old / STATE / "history/x.json").is_file() and not (old / FORMER).exists()
	# すでに今のフォルダがあれば、どちらも変えない
	places.adopt(both)
	assert (both / FORMER).is_dir() and (both / STATE).is_dir()


@pytest.mark.skipif(sys.platform != "win32", reason="開いているファイルがあっても、名前を変えられる")
def test_former_state_in_use(make, raw):
	"""以前の版の画面で開いている間は、変えずに止める。"""
	old = make("old")
	(old / FORMER).mkdir()
	with open(old / FORMER / "gui.lock", "a+b"):
		code, out = raw(old, "list")
	assert code != 0 and out["errors"][0]["code"] == "state_busy" and (old / FORMER).is_dir() and not (old / STATE).exists()


def test_open_project(app, make, monkeypatch):  # noqa: F811
	"""起動し、画面から別のプロジェクトに切り替える。パーツセットがまだなくても開ける。"""
	one, two = make("one", name="一"), make("two", name="二")
	opened, answers, acts = [], [str(one)], []
	choose = start.choose
	monkeypatch.setattr(start, "choose", lambda *a, **k: answers.pop(0))
	monkeypatch.setattr(entry, "prepare", lambda *_: None)
	monkeypatch.setattr(entry, "QApplication", type("App", (), {"__new__": lambda *_: app}))
	monkeypatch.setattr(entry.placement, "show", lambda window, store: (opened.append(window), window.show()))
	monkeypatch.setattr(type(app), "exec", lambda *_: acts.pop(0)(opened[-1]) or 0)
	monkeypatch.delenv("DMM_ROOT", raising=False)

	def rename(window):
		def act(box):
			assert "開いています" in box.rows.item(0).data(start.PARTS)[0]
			with monkeypatch.context() as patch:
				patch.setattr(start.Describe, "exec", lambda self: self.name.setText("改名") or True)
				box.rename(str(one))
			box.path = str(two)
			return True
		monkeypatch.setattr(start, "choose", choose)
		monkeypatch.setattr(start.Start, "exec", act)
		monkeypatch.setattr(window, "settle", lambda: False)
		window.open_project()
		assert window.next_root is None and window.isVisible() and window.windowTitle() == "改名 - DungeonModelMaster"
		monkeypatch.setattr(window, "settle", lambda: True)
		window.open_project()
		assert window.next_root == str(two) and not lock.screen(one)

	def last(window):
		assert window.windowTitle() == "二 - DungeonModelMaster" and lock.screen(two)
		window.close()
	acts[:] = [rename, last]
	hook = entry.sys.excepthook
	try:
		assert entry.main([]) == 0
	finally:
		entry.sys.excepthook = hook
	assert len(opened) == 2 and acts == [] and start.recent()[0] == str(two) and not lock.screen(two)
