"""パーツセットの環境。形式と検査、コマンド、書き出し、画面での編集。"""

import copy
import json
import os
import shutil

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QWheelEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox, QDoubleSpinBox, QFormLayout, QInputDialog, QMessageBox, QSpinBox  # noqa: E402

from dungeon_kit import catalog, daytime  # noqa: E402
from dungeon_model_master import preview  # noqa: E402
from dungeon_model_master.assets import environments, formats, jsonio  # noqa: E402
from dungeon_model_master.assets.editing import differences  # noqa: E402
from dungeon_model_master.assets.store import Target, check  # noqa: E402
from dungeon_model_master.errors import ToolError  # noqa: E402
from dungeon_model_master.gui import environments as pages, sets, tips  # noqa: E402

from test_dungeon import needs_gpu  # noqa: E402
from conftest import PROJECT, SAMPLE  # noqa: E402
from test_gui import S, app, gui, wait  # noqa: E402, F401
from test_shape import ready  # noqa: E402, F401

IDS = ["ruins", "altar", "dim", "depths", "hall", "abyss", "garden", "shrine"]


def error(result):
	assert result[0] != 0
	return result[1]["errors"][0]["code"]


def ids(dmm):
	return [e["id"] for e in dmm("environment", "list", S)[1]["data"]["environments"]]


#-----------------------------------------------------------
# 形式

@pytest.mark.parametrize("items, path", [
	([{"id": "a"}, {"id": "a"}], "environments.1.id"),
	([{"id": "A"}], "environments.0.id"),
	([{"id": "a", "fog": {"start": 30}}], "environments.0.fog.end"),
	([{"id": "a", "times": {"night": {"fog": {"end": 3}}}}], "environments.0.times.night.fog.end"),
	([{"id": "a", "sky": {"layers": [{"texture": "wall_stone", "bottom": 5, "top": 5}]}}], "environments.0.sky.layers.0.top"),
	([{"id": "a", "screen": {"motion": "leaf"}}], "environments.0.screen.texture"),
	([{"id": "a", "screen": {"texture": ["x", "x"], "motion": "leaf"}}], "environments.0.screen.texture"),
	([{"id": "a", "screen": {"texture": ["x"], "motion": "leaf", "size": [0.1, 0.05]}}], "environments.0.screen.size"),
	([{"id": f"e{i}"} for i in range(17)], "environments"),
	([], "environments"),
])
def test_invalid(store, items, path):
	target = Target(S)
	value = store.load(target)
	assert check(target, value) == []
	assert path in [i["path"] for i in check(target, {**value, "environments": items})]


def test_values():
	"""省いた項目は補い、時間帯の値、試す値の順に重なる。演出は、動かし方に合う値で補う。"""
	assert environments.listed({}) == [{"id": "base", "name": "基本"}]
	full = environments.full({"id": "a", "time": "clock", "times": {"night": {"fog": {"color": "#112233"}}}, "screen": {"texture": ["x"], "motion": "snow", "wind": 1}})
	assert full["screen"] == {"texture": ["x"], **formats.MOTIONS["snow"], "motion": "snow", "wind": 1}
	night = environments.shown(full, "night")
	assert night["fog"]["color"] == "#112233" and night["fog"]["end"] == pytest.approx(27 * .6)
	assert environments.shown(full, "night", {"fog": {"color": "#445566"}})["fog"]["color"] == "#445566"
	assert environments.shown({**full, "time": "custom"}, "night")["fog"] == full["fog"]


def test_put():
	item = {"id": "a", "screen": {"texture": ["x"], "motion": "leaf", "density": 9, "wind": 1}}
	environments.put(item, {"screen.motion": "snow"})
	assert item["screen"] == {"texture": ["x"], "motion": "snow", "wind": 1}
	environments.put(item, {"times.night.fog.end": 9, "screen": None})
	assert item == {"id": "a", "times": {"night": {"fog": {"end": 9}}}}
	environments.put(item, {"times.night.fog.end": None})
	assert item == {"id": "a"}
	for path in ("fog.none", "none", "fog.end.x"):
		with pytest.raises(ToolError):
			environments.put(item, {path: 1})


def test_differences():
	"""識別名のあるものの一覧は、変わったものだけを示す。並びが変われば、全体を示す。"""
	a, b, c = ({"id": i, "n": 1} for i in "abc")
	assert differences({"e": [a, b]}, {"e": [a, c, {**b, "n": 2}]}) == [{"path": "e.b.n", "before": 1, "after": 2}, {"path": "e.c", "after": c}]
	assert differences({"e": [a, b, c]}, {"e": [a, c]}) == [{"path": "e.b", "before": b}]
	assert [d["path"] for d in differences({"e": [a, b]}, {"e": [b, a, c]})] == ["e"]


#-----------------------------------------------------------
# コマンド

def test_commands(dmm, snapshot, tmp_path):
	start = snapshot()
	assert ids(dmm) == IDS
	assert dmm("environment", "add", S, "cave", "name=洞窟", "fog.end=12", "--dry-run")[0] == 0 and snapshot() == start
	assert dmm("environment", "add", S, "cave", "name=洞窟", "fog.end=12", "times.night.fog.end=9")[0] == 0
	made = dmm("environment", "list", S)[1]["data"]["environments"][-1]
	assert (made["id"], made["name"], made["fog"]["end"], made["fog"]["start"], made["times"]) == ("cave", "洞窟", 12, 5, {"night": {"fog": {"end": 9}}})
	assert dmm("environment", "add", S, "copy", "--from", "cave", "fog.start=2")[0] == 0
	assert dmm("environment", "set", S, "copy", "light.power=3", "--unset", "times.night.fog.end")[0] == 0
	made = dmm("environment", "list", S)[1]["data"]["environments"][-1]
	assert (made["name"], made["fog"]["start"], made["fog"]["end"], made["light"]["power"], made["times"]) == ("", 2, 12, 3, {})
	assert dmm("environment", "move", S, "copy", "0")[0] == 0 and ids(dmm) == ["copy", *IDS, "cave"]
	assert dmm("environment", "remove", S, "copy")[0] == 0 and dmm("environment", "remove", S, "cave")[0] == 0 and ids(dmm) == IDS
	before = snapshot()
	assert error(dmm("environment", "add", S, "ruins")) == "already_exists"
	assert error(dmm("environment", "set", S, "none", "fog.end=9")) == error(dmm("environment", "list", "none")) == "not_found"
	assert error(dmm("environment", "set", S, "ruins", "fog.none=9")) == "path_invalid"
	assert error(dmm("environment", "set", S, "ruins", "fog.end=1")) == "format_invalid"
	assert error(dmm("environment", "set", S, "ruins")) == error(dmm("environment", "add", S)) == error(dmm("environment", "set", S, "ruins", "--unset", "id")) == "arguments"
	assert snapshot() == before


def test_add_file(dmm, snapshot, tmp_path):
	"""配列を書いたファイルから、まとめて加える。1 つでも加えられなければ、何も変えない。"""
	path = tmp_path / "a.json"
	def write(value):
		path.write_text(json.dumps(value), encoding="utf-8")
	before = snapshot()
	for value, code in (({"id": "x"}, "arguments"), ([{"id": "x"}, {"id": "ruins"}], "already_exists"), ([{"id": f"e{i}"} for i in range(9)], "limit")):
		write(value)
		assert error(dmm("environment", "add", S, "--file", str(path))) == code
	assert error(dmm("environment", "add", S, "x", "--file", str(path))) == "arguments" and snapshot() == before
	write([{"id": "x", "fog": {"end": 9}}, {"id": "y"}])
	assert dmm("environment", "add", S, "--file", str(path))[0] == 0 and ids(dmm) == [*IDS, "x", "y"]


def test_last_one(dmm):
	for id in IDS[1:]:
		assert dmm("environment", "remove", S, id)[0] == 0
	assert error(dmm("environment", "remove", S, "ruins")) == "last_environment"


def test_export(ready, root):  # noqa: F811
	"""書き出す一覧には、省いた項目も書く。使う絵も書き出し、変えると、作り直さずに書き直せる。"""
	folder = root / "output" / S
	assert ready("environment", "add", S, "cave", 'screen={"texture":["none"],"motion":"leaf"}')[0] == 0
	assert error(ready("export", S)) == "validation_failed"
	assert ready("environment", "set", S, "cave", "--unset", "screen", 'sky.layers=[{"texture":"dust_mote"}]')[0] == 0
	assert error(ready("delete", f"{S}/textures/dust_mote")) == "referenced"
	assert ready("export", S)[0] == 0
	value = catalog.load(folder)
	assert [e["id"] for e in value["environments"]] == [*IDS, "cave"] and "dust_mote" in [m["id"] for m in value["materials"]]
	assert all(set(formats.AIR) | {"id", "time", "times"} <= set(e) and "name" not in e or e["name"] for e in value["environments"])
	made = value["environments"][-1]
	assert made["fog"] == environments.default()["fog"] and made["sky"]["layers"][0]["top"] > made["sky"]["layers"][0]["bottom"]
	# パーツだけの書き出しでも、環境は最新になる
	assert ready("environment", "set", S, "cave", "fog.end=11", "name=洞窟")[0] == 0
	assert ready("export", S, "--parts", "barrel")[0] == 0
	assert catalog.load(folder)["environments"][-1]["fog"]["end"] == 11


@needs_gpu
def test_render(ready):  # noqa: F811
	"""環境を選んで描ける。画面の演出も描き、時間帯は、時刻に従う環境だけに効く。"""
	from test_dungeon import shot
	base = shot(ready)[0]
	assert (shot(ready, "--set-view", "environment=ruins")[0] == base).all() and (shot(ready, "--set-view", "time=night")[0] == base).all()
	assert np.abs(shot(ready, "--set-view", "environment=altar")[0] - base).max() > 8
	garden = shot(ready, "--set-view", "environment=garden", "--set-view", "time=day")[0]
	assert np.abs(shot(ready, "--set-view", "environment=garden", "--set-view", "time=night")[0] - garden).max() > 8
	assert ready("environment", "set", S, "garden", "--unset", "screen")[0] == 0
	assert np.abs(shot(ready, "--set-view", "environment=garden", "--set-view", "time=day")[0] - garden).max() > 8


#-----------------------------------------------------------
# 画面

@needs_gpu
def test_panel(gui, monkeypatch):  # noqa: F811
	"""環境を加え、複製し、名前と順を変え、消す。保存するまで、ファイルには書かない。"""
	s, p = gui.session, gui.lights
	path = s.store.path(Target(S))
	before = path.read_bytes()
	names = lambda: [e["id"] for e in s.airs()]
	assert names() == IDS and p.chooser.currentData() == "ruins" and [p.chooser.itemText(i) for i in range(2)] == ["石の遺跡", "祭壇の間"]
	assert not p.buttons["前へ"].isEnabled() and p.buttons["後へ"].isEnabled()
	monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("新しい部屋", True))
	p.add()
	assert names() == [*IDS, "environment_9"] and p.chooser.currentText() == "新しい部屋" and gui.air.currentText() == "新しい部屋" and s.dressed()["fog"] == environments.default()["fog"]
	p.id.setText("new_room")
	p.id.editingFinished.emit()
	p.memo.setPlainText("説明")
	p.commit()
	assert names()[-1] == "new_room" and s.airs()[-1]["memo"] == "説明" and s.view["environment"] == "new_room" and "説明" in p.chooser.itemData(8, Qt.ItemDataRole.ToolTipRole)
	# 使えない識別名は、元に戻る
	told = []
	s.failed.disconnect()
	s.failed.connect(told.append)
	p.id.setText("ruins")
	p.id.editingFinished.emit()
	p.commit()
	assert told == ["ruins が重複しています"]
	assert names()[-1] == "new_room" and p.id.text() == "new_room"
	p.loaders["fog.end"][0].setValue(12)
	p.commit()
	p.copy()
	assert len(names()) == 10 and s.airs()[-1]["fog"] == {"end": 12} and "memo" not in s.airs()[-1]
	p.shift(-1)
	assert names()[-1] == "new_room" and p.chooser.currentIndex() == 8
	monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
	p.remove()
	assert names() == [*IDS, "new_room"]
	p.clear()
	assert s.airs()[-1] == {"id": "new_room", "name": "新しい部屋", "memo": "説明"}
	assert path.read_bytes() == before and s.dirty
	assert s.save() is not False
	assert [e["id"] for e in jsonio.load(path)["environments"]] == [*IDS, "new_room"] and not s.dirty
	assert tips.missing(gui) == []


@needs_gpu
def test_panel_times(gui):  # noqa: F811
	"""「変える設定」で選んだ時間帯だけの値を変え、個別に戻せる。"""
	s, p = gui.session, gui.lights
	s.choose_air("garden")
	base = copy.deepcopy(s.airs()[6])
	assert p.chooser.currentData() == "garden"
	p.part.setCurrentIndex(p.part.findData("evening"))
	p.part.activated.emit(p.part.currentIndex())
	assert s.view["time"] == "evening" and gui.clock.currentData() == "evening"
	p.loaders["ambient.power"][0].setValue(1.5)
	p.commit()
	now = s.airs()[6]
	assert now["times"]["evening"]["ambient"]["power"] == 1.5 and now.get("ambient") == base.get("ambient") and s.dressed()["ambient"]["power"] == 1.5
	button = p.backs["ambient.power"][0]
	assert button.isEnabled()
	button.click()
	assert "power" not in s.airs()[6].get("times", {}).get("evening", {}).get("ambient", {}) and not button.isEnabled()
	p.part.setCurrentIndex(0)
	p.part.activated.emit(0)
	assert p.value("ambient.power") == environments.full(s.airs()[6])["ambient"]["power"]
	assert set(daytime.TIMES) == {p.part.itemData(i) for i in range(1, p.part.count())}


@needs_gpu
def test_panel_screen(gui):  # noqa: F811
	"""画面の演出を、付け外しし、絵と動かし方を選ぶ。プレビューにも出す。"""
	s, p = gui.session, gui.lights
	assert not p.fall.isChecked() and s.dressed()["fall"] is None
	p.fall.setChecked(True)
	fall = s.dressed()["fall"]
	assert len(fall["texture"]) == 1 and fall["motion"] == "leaf" and p.fall.isChecked()
	box = p.loaders["screen.motion"][0]
	box.setCurrentIndex(box.findData("spore"))
	p.commit()
	assert s.dressed()["fall"]["density"] == formats.MOTIONS["spore"]["density"] and p.value("screen.density") == 50
	p.sizes[0].setValue(.3)
	p.commit()
	assert s.dressed()["fall"]["size"] == [.3, .3]
	for i in range(p.falling.count()):
		p.falling.item(i).setCheckState(Qt.CheckState.Unchecked)
	p.commit()
	assert s.dressed()["fall"] is None and not p.fall.isChecked() and "screen" not in s.airs()[0]


@needs_gpu
def test_layers(gui, monkeypatch):  # noqa: F811
	s, p = gui.session, gui.lights
	monkeypatch.setattr(pages.LayerDialog, "exec", lambda self: 1)
	p.layers.add()
	made, = s.dressed()["sky"]["layers"]
	assert made["texture"] in s.store.names(S, "textures")
	assert preview.check_view(s.view, "x")
	p.backs["sky.layers"][0].click()
	assert s.dressed()["sky"]["layers"] == []


@needs_gpu
def test_names(gui, ready):  # noqa: F811
	"""降らせる絵と背景の絵は名前で示し、TIPS に識別名とメモを出す。名前を変えると、すぐに反映する。"""
	s, p = gui.session, gui.lights
	row = next(i for i in range(p.falling.count()) if p.falling.item(i).data(pages.ROLE) == "snow")
	item = p.falling.item(row)
	assert item.text() == "雪" and item.toolTip().splitlines()[0] == "ID: snow" and len(item.toolTip().splitlines()) == 2
	note = item.toolTip()
	p.put("sky.layers", [{"texture": "snow", "bottom": 0, "top": 9}])
	p.commit()
	assert p.layers.items.item(0).text().startswith("雪　") and p.layers.items.item(0).toolTip() == note
	box = pages.LayerDialog(gui, s.dressed()["sky"]["layers"][0], pages.pictures(s, "backdrops")).fields["texture"]
	at = box.findData("snow")
	assert box.itemText(at) == "雪" and box.itemData(at, Qt.ItemDataRole.ToolTipRole) == note
	s.relabel(Target(S, "textures", "snow"), name="粉雪", memo="")
	assert p.falling.item(row).text() == "粉雪" and p.falling.item(row).toolTip() == "ID: snow"


def test_sample_names():
	"""見本のテクスチャには、すべて名前があり、セットの中で重ならない。"""
	for folder in sorted((SAMPLE / "assets").glob("*/textures")):
		names = [jsonio.load(f).get("name") for f in folder.glob("*.texture.json")]
		assert names and all(names) and len(set(names)) == len(names), folder


@needs_gpu
def test_wheel_needs_focus(gui):  # noqa: F811
	"""外観設定と「環境」の入力欄は、フォーカスがある間だけホイールで変わる。"""
	gui.tabs.setCurrentIndex(1)
	gui.assets.kind.setCurrentIndex(gui.assets.kind.findData("parts"))
	gui.assets.groups.buttons["環境"].click()
	for panel in (gui.maps, gui.lights):
		assert panel.isVisible()
		boxes = [w for kind in (QSpinBox, QDoubleSpinBox, QComboBox) for w in panel.findChildren(kind)]
		assert len(boxes) > 8
		for w in boxes:
			value = w.currentIndex if isinstance(w, QComboBox) else w.value
			w.clearFocus()
			before, at = value(), QPointF(5, 5)
			event = QWheelEvent(at, w.mapToGlobal(at), QPoint(), QPoint(0, -120), Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
			QApplication.sendEvent(w, event)
			assert value() == before and w.focusPolicy() == Qt.FocusPolicy.StrongFocus
	box = gui.lights.loaders["fog.end"][0]
	box.setFocus()
	before = box.value()
	QApplication.sendEvent(box, QWheelEvent(at, box.mapToGlobal(at), QPoint(), QPoint(0, 120), Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))
	assert box.value() > before


@needs_gpu
def test_labels_in_order(gui):  # noqa: F811
	"""ID、名前、説明は、この順と表記で並べる。左下には、セットの名前を示し、なければ ID を示す。"""
	s = gui.session
	def labels(form):
		return [w.widget().text() for i in range(form.rowCount()) if (w := form.itemAt(i, QFormLayout.ItemRole.LabelRole))]
	wanted = ["ID", "名前", "説明"]
	assert labels(gui.lights.id.parentWidget().layout()) == wanted and labels(gui.properties.labels.layout()) == wanted
	dialog = sets.SetDialog(gui, s.store, S)
	assert labels(dialog.layout()) == wanted
	assert gui.info.text().startswith("石の遺跡  |  ") and gui.told
	assert s.relabel(Target(S), name="新しい名前") and gui.info.text().startswith("新しい名前  |  ")
	assert s.relabel(Target(S), name="") and gui.info.text().startswith(f"{S}  |  ")
	# 画面に出る文に、以前の表記が残っていない
	for path in (PROJECT / "dungeon_model_master/gui").glob("*.py"):
		assert not [w for w in ("識別名", "識別子", "メモ") if w in path.read_text(encoding="utf-8")], path.name


@needs_gpu
def test_fall_moves_without_still_parts(gui, dmm, root):  # noqa: F811
	"""草木の板をまとめて描く森でも、降らせる絵と草木が動き続ける。"""
	s, canvas = gui.session, gui.dungeon
	shutil.copytree(SAMPLE / "assets/forest", root / "assets/forest")
	assert dmm("generate", "forest")[0] == 0
	dmm("work", "end")
	s.poll()
	s.choose_set("forest")
	assert s.view["set"] == "forest"
	gui.tabs.setCurrentIndex(1)
	canvas.grab()
	scene, = canvas.scenes.values()
	assert scene.moving == [] and scene.planted and scene.fall and scene.playing and canvas.player.isActive()
	gui.lights.fall.setChecked(False)
	canvas.grab()
	assert not scene.fall and scene.playing
	gui.lights.fall.setChecked(True)
	canvas.grab()
	before = canvas.time
	# 混み合っていると、描き直しが遅れる
	wait(lambda: canvas.time > before)
	assert scene.fall["texture"] == ["leaf_green"]
