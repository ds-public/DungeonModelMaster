"""画面の「試しに置く」と「置き方」。"""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QGroupBox  # noqa: E402

from dungeon_model_master.assets.store import parse_target  # noqa: E402
from dungeon_model_master.gui import tips  # noqa: E402
from dungeon_model_master.gui.session import Session  # noqa: E402
from dungeon_model_master.gui.trial import TrialBox  # noqa: E402

from test_gui import S, app, drag, gui  # noqa: E402, F401
from test_properties import field  # noqa: E402
from test_shape import gpu, ready  # noqa: E402, F401

pytestmark = pytest.mark.skipif(not gpu(), reason="この環境では OpenGL 3.3 を使えない")
TORCH, BARREL, FIRE = f"{S}/parts/torch", f"{S}/parts/barrel", f"{S}/particles/torch_fire"
L = Qt.MouseButton.LeftButton


def settle():
	for _ in range(5):
		QApplication.processEvents()
		QTest.qWait(10)


def start(gui, text):  # noqa: F811
	gui.dungeon.instant = True
	gui._try_out(text)
	settle()
	return gui.session.view["trial"]


def at(gui):  # noqa: F811
	"""置いたものの中央の、画面の画素。"""
	canvas = gui.dungeon
	scene, eye = canvas._aim()
	one, item = scene.placed[0]
	points = eye.project((one.box.mean(axis=0) @ item.matrix[:3, :3].T + item.matrix[:3, 3])[None])[0][0]
	(w, h), (x, y) = canvas.extent(), canvas.offset()
	return round((points[0] + 1) / 2 * w - x), round((1 - points[1]) / 2 * h - y)


def test_menu(gui):  # noqa: F811
	def texts(name):
		listed = gui.assets.items
		item = next(listed.item(i) for i in range(listed.count()) if listed.item(i).data(Qt.ItemDataRole.UserRole) == name)
		listed.scrollToItem(item)
		gui.assets._menu(listed.visualItemRect(item).center())
		menu = QApplication.activePopupWidget()
		out = [a.text() for a in menu.actions() if a.text()]
		assert all(a.toolTip() != a.text() for a in menu.actions() if a.text())
		menu.close()
		return out
	assert texts(TORCH)[:2] == ["試しに置く", "迷宮で使う"]
	assert texts(FIRE)[0] == "試しに置く"
	assert texts(f"{S}/parts/floor")[0] == "迷宮で使う"


def test_try_out(gui):  # noqa: F811
	assert gui.trial.isHidden()
	gui.tabs.setCurrentIndex(0)
	gui.dungeon.magnify(3)
	value = start(gui, BARREL)
	assert gui.tabs.currentIndex() == 1 and gui.dungeon.zoom == 1 and value["cell"] == [0, 5]
	assert not gui.trial.isHidden() and gui.trial.title.text() == (gui.session.store.load(parse_target(BARREL)).get("name") or "barrel")
	assert tips.missing(gui.trial) == []
	# 1 つだけ置く。壁に付けるものは、壁の見える向きに変わる
	value = start(gui, TORCH)
	assert value["target"] == "parts/torch" and gui.dungeon.where()[1] == -90
	assert [t.name for t, _ in gui.dungeon._aim()[0].placed] == ["torch"]
	gui.trial.away.click()
	settle()
	assert "trial" not in gui.session.view and gui.trial.isHidden()
	assert not gui.session.dirty


def test_numbers_and_notes(gui):  # noqa: F811
	start(gui, BARREL)
	box = gui.trial
	assert box.notes.isHidden()
	box.offset[1].setValue(-0.2)
	settle()
	assert gui.session.view["trial"]["offset"] == [0, -0.2, 0] and "床に 0.20 m 埋まっています" in box.notes.text() and not box.notes.isHidden()
	box.turn.setValue(45)
	assert gui.session.view["trial"]["turn"] == 45
	# 付ける相手を変えると、見える所に置き直す。パーツは変わらない
	box.on.setCurrentIndex(box.on.findData("ceiling"))
	box.on.activated.emit(box.on.currentIndex())
	settle()
	assert gui.session.view["trial"] | {"cell": 0, "side": 0} == {"target": "parts/barrel", "on": "ceiling", "cell": 0, "side": 0, "offset": [0, 0, 0], "turn": 0}
	assert not gui.session.dirty and box.on.findData("prop") < 0


def test_drag(gui):  # noqa: F811
	start(gui, TORCH)
	s, canvas = gui.session, gui.dungeon
	for zoom in (1, 2):
		s.set("trial.offset", [0, 0, 0])
		canvas.magnify(zoom)
		settle()
		x, y = at(gui)
		if zoom > 1:
			canvas.scroll_to(canvas.offset()[0] + x - canvas.width() / 2, canvas.offset()[1] + y - canvas.height() / 2)
			settle()
			x, y = at(gui)
		camera = dict(s.view["camera"])
		drag(canvas, L, (x, y), (x + 20, y), (x + 50, y - 30))
		settle()
		moved = at(gui)
		assert abs(moved[0] - x - 50) <= 5 and abs(moved[1] - y + 30) <= 5
		right, up, front = s.view["trial"]["offset"]
		assert right > 0 and up > 0 and front == 0 and s.view["camera"] == camera
	# 置いたものの外では、これまでどおり見回す
	drag(canvas, L, (10, 10), (40, 10))
	assert s.view["camera"]["yaw"] != camera["yaw"]


def test_reflect(gui):  # noqa: F811
	start(gui, TORCH)
	s, box = gui.session, gui.trial
	assert not box.write.isEnabled()
	s.set("trial.offset", [0.3, 0.25, 0.1])
	assert box.write.isEnabled()
	before = gui.dungeon._aim()[0].placed[0][1].matrix.copy()
	settle()
	before = gui.dungeon._aim()[0].placed[0][1].matrix.copy()
	box.write.click()
	settle()
	# 見た目の位置は変わらず、右への移動だけが残る
	assert s.store.load(parse_target(TORCH))["placement"] == {"on": "wall", "height": 2.65, "gap": 0.1}
	assert s.view["trial"]["offset"] == [0.3, 0, 0] and s.dirty and not box.write.isEnabled()
	assert gui.dungeon._aim()[0].placed[0][1].matrix == pytest.approx(before)
	assert s.disk.load(parse_target(TORCH))["placement"] == {"on": "wall", "height": 2.4}


def test_reflect_other_side(gui):  # noqa: F811
	"""付ける相手を変えて反映しても、置き直さない。"""
	start(gui, TORCH)
	gui.trial.place.emit("parts/torch", "floor")
	s = gui.session
	s.set("trial.offset", [0.5, 0, 0.2])
	value = dict(s.view["trial"])
	gui.trial.write.click()
	settle()
	assert s.store.load(parse_target(TORCH))["placement"] == {"on": "floor", "align": "wall", "gap": 0.2}
	assert s.view["trial"] == {**value, "offset": [0.5, 0, 0]}


def test_follow_map_and_missing(gui, ready):  # noqa: F811
	# どこからも使っていないものだけを、除外できる
	ready("new", f"{S}/parts/barrel_extra", "--from", BARREL)
	ready("work", "end")
	gui.session.poll()
	settle()
	start(gui, TORCH)
	s = gui.session
	for key in ("hall", "openings", "corridor"):
		s.choose_map(key)
		settle()
		assert gui.dungeon._aim()[0].room.fits({"on": "wall"}, tuple(s.view["trial"]["cell"]), s.view["trial"]["side"])
	start(gui, f"{S}/parts/barrel_extra")
	s.exclude(f"{S}/parts/barrel_extra")
	settle()
	assert "trial" not in s.view and gui.trial.isHidden()


def test_kept(gui):  # noqa: F811
	"""次の起動でも、同じ所に置く。"""
	value = dict(start(gui, BARREL))
	gui.session.remember()
	other = Session(gui.session.store)
	assert other.view["trial"] == value and TrialBox(other, gui.maps).title.text() == gui.trial.title.text()


def test_property(gui):  # noqa: F811
	gui.tabs.setCurrentIndex(0)
	s, panel = gui.session, gui.properties
	start(gui, TORCH)
	gui.tabs.setCurrentIndex(0)
	s.select(TORCH)

	def pick(label, value):
		w = field(panel, "置き方", label)
		w.setCurrentIndex(w.findData(value))
		assert w.currentData() == value
		w.activated.emit(w.currentIndex())
		settle()

	def labels():
		group = next(g for g in panel.body.findChildren(QGroupBox) if g.title() == "置き方")
		rows = group.layout()
		return [rows.itemAt(i, rows.ItemRole.LabelRole).widget().text() for i in range(rows.rowCount())]

	def value():
		return s.store.load(s.target()).get("placement")
	assert labels() == ["付ける相手", "高さ", "壁との間"] and tips.missing(panel) == []
	field(panel, "置き方", "高さ").setValue(3)
	assert value() == {"on": "wall", "height": 3}
	pick("付ける相手", "ceiling")
	# 試し置きも、新しい置き方に従う
	assert value() == {"on": "ceiling"} and labels() == ["付ける相手", "寄せ方"] and s.view["trial"]["on"] == "ceiling"
	pick("寄せ方", "corner")
	assert value() == {"on": "ceiling", "align": "corner"} and labels() == ["付ける相手", "寄せ方", "壁との間"]
	pick("付ける相手", None)
	assert value() is None and labels() == ["付ける相手"] and "床の壁際" in field(panel, "置き方", "付ける相手").currentText()
	s.select(FIRE)
	assert labels() == ["付ける相手", "付ける置物"]
	pick("付ける相手", "floor")
	assert value() == {"on": "floor"}
	pick("付ける相手", "prop")
	assert value()["parent"]["mount"]
	s.select(f"{S}/parts/floor")
	assert not [g for g in panel.body.findChildren(QGroupBox) if g.title() == "置き方"]


def test_use_switches_type(gui):  # noqa: F811
	s, told = gui.session, []
	s.notice.connect(told.append)
	assert s.view["map"] == "corridor"
	gui._use(BARREL)
	assert s.view["map"] == "corridor"
	gui._use(f"{S}/parts/decal_moss")
	assert s.view["map"] == "decor" and "灯りと装飾" in told[-1]
	stairs = next(n for n in s.store.names(S, "parts") if s.store.load(parse_target(f"{S}/parts/{n}"))["kind"] == "stairsUp")
	gui._use(f"{S}/parts/{stairs}")
	assert s.view["map"] == "openings"
	gui._use(BARREL)
	assert s.view["map"] == "corridor"
