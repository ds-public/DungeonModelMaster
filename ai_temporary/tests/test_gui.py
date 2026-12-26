"""GUI。画面を出さずに、操作と作業中の入力停止を確かめる。"""

import os
import time
import types
from datetime import datetime

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, QRect, QSettings, QTimer, Qt  # noqa: E402
from PySide6.QtGui import QAction, QDragEnterEvent, QKeySequence, QMouseEvent, QWheelEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QMenu, QMessageBox, QPushButton  # noqa: E402

from dungeon_model_master import __version__, backup, changes, preview, work  # noqa: E402
from dungeon_model_master.assets import environments, formats, jsonio  # noqa: E402
from dungeon_model_master.assets.store import parse_target  # noqa: E402
from dungeon_model_master.errors import ToolError  # noqa: E402
from dungeon_model_master.gui import help as helps, panels, placement, tips, window as windows  # noqa: E402
from dungeon_model_master.gui.__main__ import chosen  # noqa: E402
from dungeon_model_master.gui.session import Session  # noqa: E402

from test_shape import gpu, ready  # noqa: E402, F401

pytestmark = pytest.mark.skipif(not gpu(), reason="この環境では OpenGL 3.3 を使えない")
S = "stone_ruins"


@pytest.fixture(scope="session")
def app():
	return QApplication.instance() or QApplication([])


def wait(condition, seconds=20):
	limit = time.monotonic() + seconds
	while not condition():
		assert time.monotonic() < limit, "時間内に終わらない"
		# qWait は待つ間も実行権を手放さず、裏の処理が進まない
		QApplication.processEvents()
		time.sleep(0.01)


@pytest.fixture
def gui(ready, store, app, monkeypatch):
	ready("work", "end")
	errors = []
	monkeypatch.setattr("sys.excepthook", lambda *a: errors.append(a))
	session = Session(store)
	session.failed.connect(errors.append)
	window = windows.MainWindow(session)
	window.resize(1000, 640)
	session.start()
	# 同じプロセスで AI のコマンドを動かすため、待つ間に画面の確認を進める
	monkeypatch.setattr(work, "pause", session.poll)
	window.show()
	QTest.qWait(50)
	yield window
	window._choose = lambda *a, **k: 1
	window.close()
	window.deleteLater()
	QTest.qWait(10)
	assert errors == []


def key(canvas, *codes):
	for code in codes:
		QTest.keyClick(canvas, code)


def test_walk(gui):
	"""DungeonFloorMaster と同じキーで歩く。"""
	s, canvas = gui.session, gui.dungeon
	told = []
	s.notice.connect(told.append)
	canvas.instant = True
	s.choose_map("doors")
	assert canvas.where() == ((2, 4), 0, 0)
	key(canvas, Qt.Key.Key_Up)
	# 閉じた扉へ前進すると開き、もう一度前進すると通る
	assert canvas.where()[0] == (2, 3)
	key(canvas, Qt.Key.Key_W)
	assert canvas.where()[0] == (2, 3) and s.view["openDoors"] == ["2,3,N"]
	key(canvas, Qt.Key.Key_W)
	assert canvas.where()[0] == (2, 2) and s.view["openDoors"] == ["2,3,N"]
	# 扉に面するマスから離れると閉じる
	key(canvas, Qt.Key.Key_Q)
	assert canvas.where() == ((1, 2), 0, 0) and s.view["openDoors"] == []
	key(canvas, Qt.Key.Key_E)
	assert canvas.where() == ((2, 2), 0, 0)
	for code, yaw in ((Qt.Key.Key_A, -90), (Qt.Key.Key_D, 0), (Qt.Key.Key_Left, -90), (Qt.Key.Key_Right, 0)):
		key(canvas, code)
		assert canvas.where() == ((2, 2), yaw, 0)
	# 横と後ろの扉は開かない
	key(canvas, Qt.Key.Key_S)
	assert canvas.where()[0] == (2, 2) and s.view["openDoors"] == [] and "扉が閉じています" in told[-1]
	key(canvas, Qt.Key.Key_Space, Qt.Key.Key_P)
	assert canvas.where()[0] == (2, 2) and s.view["openDoors"] == [] and not canvas.paused


def test_door_opens_before_passing(gui):
	"""開ききるまでは進まず、離れると、閉じる動きを見せる。"""
	s, canvas = gui.session, gui.dungeon
	gui.tabs.setCurrentIndex(1)
	s.choose_map("doors")
	s.view["camera"]["cell"] = [2, 3]
	canvas.grab()
	key(canvas, Qt.Key.Key_W, Qt.Key.Key_W)
	assert canvas.where()[0] == (2, 3) and canvas.swing[2, 3, "N"][0]
	wait(lambda: not canvas.swing)
	key(canvas, Qt.Key.Key_W)
	wait(lambda: not canvas.travel)
	assert canvas.where()[0] == (2, 2)
	key(canvas, Qt.Key.Key_Q)
	assert (2, 3, "N") in canvas.swing and not canvas.swing[2, 3, "N"][0] and "2,3,N" not in s.view["openDoors"]


def test_door_swings_away(gui):
	"""裏の側から開けた扉は、逆向きに開き、閉じるまでその向きを保つ。"""
	s, canvas, door = gui.session, gui.dungeon, (2, 3, "N")
	gui.tabs.setCurrentIndex(1)
	s.choose_map("doors")
	s.view["camera"].update(cell=[2, 2], yaw=180)
	canvas.grab()
	key(canvas, Qt.Key.Key_W)
	assert s.view["openDoors"] == ["2,2,S"] and canvas.swing[door][0]
	wait(lambda: not canvas.swing)
	canvas.grab()
	scene, = canvas.scenes.values()
	item = next(i for i in scene.doors if i.door == door)
	assert scene.side(item, (2, 2)) == -1 and scene.side(item, (2, 3)) == 1
	names = [scene.opening(item.part, back)["id"] for back in (False, True)]
	assert names == ["door_open", "door_open_back"] and scene.opening("gate", True)["id"] == "gate_open"
	key(canvas, Qt.Key.Key_W)
	wait(lambda: not canvas.travel)
	assert canvas.where()[0] == (2, 3) and s.view["openDoors"] == ["2,2,S"]
	key(canvas, Qt.Key.Key_W)
	assert s.view["openDoors"] == [] and -1 <= canvas._openness(scene)[door] < 0


def drag(canvas, button, *points):
	"""points を順にたどって離す。"""
	QTest.mousePress(canvas, button, pos=QPoint(*points[0]))
	for p in points[1:]:
		at = QPointF(*p)
		QApplication.sendEvent(canvas, QMouseEvent(QEvent.Type.MouseMove, at, canvas.mapToGlobal(at), Qt.MouseButton.NoButton, button, Qt.KeyboardModifier.NoModifier))
	QTest.mouseRelease(canvas, button, pos=QPoint(*points[-1]))


def wheel(canvas, steps, at):
	at = QPointF(*at)
	QApplication.sendEvent(canvas, QWheelEvent(at, canvas.mapToGlobal(at), QPoint(), QPoint(0, round(steps * 120)), Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))


def test_look(gui):
	"""DungeonFloorMaster と同じマウスの操作で見る。"""
	s, canvas, stage = gui.session, gui.dungeon, gui.stage
	R, M, L = Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton, Qt.MouseButton.LeftButton
	gui.tabs.setCurrentIndex(1)
	QTest.qWait(20)
	canvas.instant = True
	s.choose_map("room")
	cell = canvas.where()[0]
	# 4 画素までは、クリックとみなす
	drag(canvas, R, (100, 100), (102, 101))
	assert canvas.where()[1:] == (0, 0)
	drag(canvas, R, (100, 100), (140, 80))
	assert canvas.where()[1:] == (10, 5)
	drag(canvas, L, (100, 100), (140, 80))
	assert canvas.where()[1:] == (10, 5)
	key(canvas, Qt.Key.Key_R)
	assert canvas.where() == (cell, 0, 0)
	# 見回した向きに最も近い方角へ歩き、視線は正面に戻る
	canvas.drag(R, 240, 40)
	assert canvas.where()[1:] == (60, -10) and canvas.facing() == 90
	key(canvas, Qt.Key.Key_W)
	assert canvas.where()[1:] == (90, 0)
	# 拡大。マウスの下にあるものは動かない
	size = canvas.size()
	wheel(canvas, 4, (200, 150))
	assert abs(canvas.zoom - 1.2 ** 4) < 1e-9 and gui.closeness.text() == "倍率 207%"
	assert abs(canvas.corner[0] * canvas.extent()[0] - (200 * canvas.zoom - 200)) < 1.5
	assert stage.across.isVisible() and stage.down.isVisible() and canvas.width() < size.width() and canvas.canvas == size
	before, corner = canvas.where(), canvas.corner
	drag(canvas, R, (200, 200), (170, 180))
	assert canvas.where() == before and canvas.corner[0] > corner[0] and canvas.corner[1] > corner[1]
	corner = canvas.corner
	drag(canvas, M, (170, 180), (200, 200))
	assert canvas.corner[0] < corner[0] and stage.across.value() == round(canvas.offset()[0])
	drag(canvas, L, (200, 200), (240, 200))
	assert 90 < canvas.where()[1] < 100
	stage.across.setValue(stage.across.maximum())
	assert abs(canvas.corner[0] + canvas.part()[2] - 1) < 0.01
	wheel(canvas, 40, (200, 150))
	assert canvas.zoom == 10
	# 1 回目のクリックで拡大を、2 回目で視線を戻す
	QTest.mouseClick(canvas, M, pos=QPoint(100, 100))
	assert canvas.zoom == 1 and canvas.where()[1] != 90 and canvas.size() == size and not stage.across.isVisible()
	QTest.mouseClick(canvas, M, pos=QPoint(100, 100))
	assert canvas.where()[1:] == (90, 0)
	# 後退
	wheel(canvas, -3, (100, 100))
	assert canvas.back == 1.5 and canvas.zoom == 1 and gui.closeness.text() == "後退 1.5 m"
	wheel(canvas, -20, (100, 100))
	assert canvas.back == 5
	wheel(canvas, 1, (100, 100))
	assert canvas.back == 4.5 and canvas.zoom == 1
	QTest.mouseClick(canvas, M, pos=QPoint(100, 100))
	assert canvas.back == 0 and gui.closeness.text() == "倍率 100%"


def test_time_and_distance(gui):
	"""上の欄の時間帯と表示距離は、右の設定と連動し、表示設定に残る。"""
	s = gui.session
	assert gui.auto.isChecked() and not gui.distance.isEnabled() and gui.distance.value() == 27 and gui.meters.text() == "27 m"
	# フォグと時間帯の値に付いていく
	def change(values):
		assert s.change_airs(lambda items: environments.put(items[0], values))
	change({"fog.end": 40})
	assert gui.distance.value() == 40 and not gui.clock.isEnabled()
	change({"time": "clock"})
	assert gui.clock.isEnabled() and s.view.get("distance") is None
	gui.clock.setCurrentIndex(gui.clock.findData("night"))
	gui.clock.activated.emit(gui.clock.currentIndex())
	assert s.view["time"] == "night" and gui.distance.value() == 24
	# ゲームの時刻に従わない環境では、見る時間帯を選べない
	change({"time": None})
	assert not gui.clock.isEnabled() and gui.distance.value() == 40
	change({"fog.on": False})
	assert gui.meters.text() == "制限なし" and gui.distance.value() == 60
	gui.auto.click()
	assert gui.distance.isEnabled() and s.view["distance"] == 60
	gui.distance.setValue(15)
	assert s.view["distance"] == 15 and gui.meters.text() == "15 m"
	s.remember()
	assert preview.current_view(s.store)["distance"] == 15
	gui.auto.click()
	assert s.view.get("distance") is None and not gui.distance.isEnabled()
	s.remember()
	assert "distance" not in preview.current_view(s.store)


def test_distance_hides_far_things(gui):
	"""フォグがあれば表示距離で色が付ききり、なければ、その先を描かない。"""
	view = preview.dressed(preview.check_view({"distance": 12}, ""), environments.default())
	light = preview.lighting(view, *np.eye(3), np.zeros(3))[0]
	assert light.fog[1] == 12 and abs(light.fog[0] - 5 * 12 / 27) < 1e-9
	canvas = gui.dungeon
	scene = preview.Scene(gui.session.store, S, canvas.renderer)
	canvas.renderer.resize((320, 240))
	def draw(**change):
		return np.asarray(scene.draw(preview.check_view({"fog": {"on": False}, "ambient": {"power": 3}, **change}, "")), float)
	near, far, free = draw(distance=10), draw(distance=60), draw()
	assert np.abs(far - free).max() <= 1
	# 正面の奥は消え、手前の壁は変わらない
	assert near[110:130, 150:170].max() == 0 and far[110:130, 150:170].max() > 0
	assert np.abs(near[:, :15] - far[:, :15]).max() <= 1


def test_aspect(gui, monkeypatch):
	"""「全体表示」を外すと、決めた縦横比で中央に描く。"""
	s, canvas, stage = gui.session, gui.dungeon, gui.stage
	gui.tabs.setCurrentIndex(1)
	QTest.qWait(20)
	assert gui.whole.isChecked() and canvas.geometry() == stage.rect()
	def decide(wide, tall, angle, button="決定"):
		def run(dialog):
			dialog.wide.setValue(wide)
			dialog.tall.setValue(tall)
			dialog.angle.setValue(angle)
			next(b for b in dialog.findChildren(QPushButton) if b.text() == button).click()
		monkeypatch.setattr(windows.PreviewDialog, "exec", run)
		next(b for b in gui.findChildren(QPushButton) if b.text() == "設定…").click()
	decide(400, 400, 75, "やめる")
	assert s.view["screen"]["size"] == [1920, 1080] and s.view["camera"]["fov"] == 60
	decide(400, 400, 75.5)
	assert s.view["screen"]["size"] == [400, 400] and s.view["camera"]["fov"] == 75.5 and gui.maps.loaders["camera.fov"][0].value() == 75.5
	assert canvas.geometry() == stage.rect()
	gui.whole.click()
	assert not s.view["screen"]["whole"] and canvas.width() == canvas.height() == min(stage.width(), stage.height())
	assert abs(canvas.geometry().center().x() - stage.rect().center().x()) <= 1
	decide(400, 100, 60)
	assert canvas.width() == stage.width() and abs(canvas.height() - stage.width() / 4) <= 1
	# 拡大しても、100% の大きさは変わらない
	size = canvas.size()
	canvas.magnify(3.0)
	assert canvas.canvas == size and stage.down.isVisible()
	canvas.recover()
	# 比較中は、1 枚ごとに縦横比を保つ
	monkeypatch.setattr(s, "stores", lambda: [s.store, s.store])
	stage.arrange()
	w, h = canvas.pane()
	assert abs(w / h - 4) < 0.1 and canvas.width() <= stage.width()
	monkeypatch.undo()
	gui.whole.click()
	assert canvas.geometry() == stage.rect()


def test_zoom_keeps_composition(gui):
	"""拡大した絵は、全体の絵の同じ部分と同じ構図になる。後退すると、絵が変わる。"""
	canvas = gui.dungeon
	gui.tabs.setCurrentIndex(1)
	QTest.qWait(20)
	scene = preview.Scene(gui.session.store, S, canvas.renderer)
	canvas.renderer.resize((800, 600))
	whole = scene.draw(gui.session.view)
	canvas.renderer.resize((400, 300))
	part = scene.draw(gui.session.view, part=(0.5, 0.25, 0.25, 0.25))
	crop = whole.crop((400, 150, 600, 300)).resize((400, 300))
	other = whole.crop((200, 150, 400, 300)).resize((400, 300))
	def gap(a, b):
		return np.abs(np.asarray(a, float) - np.asarray(b, float)).mean()
	assert gap(part, crop) < 6 and gap(part, crop) < gap(part, other) / 3
	assert gap(scene.draw(gui.session.view), scene.draw(gui.session.view, back=3.0)) > 3


def test_missing_pictures_keep_telling(store, app):
	"""絵を生成していないセットは、描き直しても、理由を示し続ける。"""
	window = windows.MainWindow(Session(store))
	window.tabs.setCurrentIndex(1)
	window.show()
	for _ in range(3):
		window.dungeon.redraw()
		window.dungeon.grab()
		assert "generate" in window.dungeon.pictures[0]
	window.close()


def test_controls(gui, ready):
	"""操作方法は、開いたまま歩ける。AI の作業が始まると閉じる。"""
	gui.tabs.setCurrentIndex(1)
	button = next(b for b in gui.findChildren(QPushButton) if b.text() == "プレビューの操作方法")
	assert {w.focusPolicy() for w in (button, gui.halt)} == {Qt.FocusPolicy.NoFocus}
	button.click()
	box = gui.controls
	assert box.isVisible() and not box.isModal()
	box.resize(620, 200)
	QTest.qWait(20)
	assert box.area.verticalScrollBar().maximum() > 0 and box.area.widget().width() <= box.area.viewport().width()
	ready("work", "begin", "x")
	gui.session.poll()
	assert not box.isVisible()
	ready("work", "end")
	gui.session.poll()


def test_animated_move(gui):
	canvas = gui.dungeon
	key(canvas, Qt.Key.Key_Up)
	assert canvas.travel and canvas.where()[0] == (0, 5)
	# 動いている間の入力は無視する
	key(canvas, Qt.Key.Key_Up)
	assert canvas.where()[0] == (0, 5)
	wait(lambda: canvas.travel is None, 3)
	key(canvas, Qt.Key.Key_Left)
	start, end, _ = canvas.travel
	assert abs(end[1] - start[1]) == 90


def test_view_is_shared(gui, ready, store):
	s = gui.session
	s.choose_map("room")
	s.choose_air("altar")
	s.select(f"{S}/parts/pillar")
	gui.tabs.setCurrentIndex(0)
	wait(lambda: not s.saver.isActive(), 3)
	value = ready("view")[1]["data"]["view"]
	assert (value["map"], value["environment"], value["selected"], value["display"], value["set"]) == ("room", "altar", f"{S}/parts/pillar", "asset", S)
	assert ready("render", "dungeon", "--view", "current", "--size", "96x64")[0] == 0
	assert Session(store).view == s.view


def test_settings(gui):
	"""環境の値は、パーツセットの未保存の変更になる。始まりと終わりの順は、逆にならない。"""
	s = gui.session
	gui.lights.loaders["fog.start"][0].setValue(40)
	gui.lights.commit()
	assert s.airs()[0]["fog"]["start"] == 40 and s.dressed()["fog"]["end"] == 40.5 and gui.lights.loaders["fog.end"][0].value() == 40.5 and s.dirty
	assert not set(s.view) & set(formats.AIR)
	preview.check_view({k: v for k, v in s.view.items()}, "x")


def test_assignment_shows_names(gui, ready):
	"""割り当ては表示用の名前で示し、識別名とメモを説明に出す。同じ名前でも、選んだものを割り当てる。"""
	ready("work", "end")
	s, maps, tip = gui.session, gui.maps, Qt.ItemDataRole.ToolTipRole
	s.poll()
	for name in ("door_double", "portcullis"):
		assert s.relabel(parse_target(f"{S}/parts/{name}"), name="同じ扉", memo=f"{name} の説明")
	assert s.relabel(parse_target(f"{S}/parts/chest"), name="", memo="")
	door = maps.combos["door"]
	assert door.itemText(0) == "初期値（同じ扉）" and door.itemData(0, tip) == "ID: door_double\ndoor_double の説明"
	at = door.findData("portcullis")
	assert door.itemText(at) == "同じ扉" and door.itemData(at, tip) == "ID: portcullis\nportcullis の説明"
	door.setCurrentIndex(at)
	door.activated.emit(at)
	assert s.view["use"]["door"] == "portcullis" and door.currentData() == "portcullis" and "ID: portcullis" in door.toolTip()
	assert maps.combos["fire"].itemText(0) == "初期値（松明の炎）"
	assert maps.rates["wall_brick"][0].text() == "苔むしたレンガの壁" and "ID: wall_brick" in maps.rates["wall_brick"][0].toolTip()
	chest = next(i for i in (maps.objects.item(k) for k in range(maps.objects.count())) if i.data(Qt.ItemDataRole.UserRole) == "chest")
	assert chest.text() == "chest" and chest.toolTip() == "ID: chest"
	barrel = maps.objects.item(0)
	assert barrel.text() == "樽"
	barrel.setCheckState(Qt.CheckState.Unchecked if barrel.checkState() == Qt.CheckState.Checked else Qt.CheckState.Checked)
	QTest.qWait(30)
	assert set(s.view["use"]["objects"]) <= {"barrel", "chest"}
	s.discard()


def test_assignment(gui):
	s, maps = gui.session, gui.maps
	check, rate = maps.rates["wall_brick"]
	check.setChecked(True)
	wait(lambda: len(s.view["use"].get("walls", [])) == 3, 3)
	maps.rates["wall_brick"][1].setValue(5)
	wait(lambda: {"part": "wall_brick", "weight": 5.0} in s.view["use"]["walls"], 3)
	gui._use(f"{S}/parts/wall_brick")
	assert s.view["use"]["walls"] == [{"part": "wall_brick", "weight": 1}] and gui.tabs.currentIndex() == 1
	maps.rates["wall_brick"][0].setChecked(False)
	QTest.qWait(30)
	assert s.view["use"]["walls"] == [{"part": "wall_brick", "weight": 1}] and maps.rates["wall_brick"][0].isChecked()
	gui._use(f"{S}/parts/portcullis")
	assert maps.combos["door"].currentData() == "portcullis"
	QTest.qWait(50)
	assert all(not isinstance(p, str) for p in gui.dungeon.pictures)
	s.set("use", {})
	assert maps.combos["door"].currentData() is None


def test_animation_starts_when_chosen(gui, ready):
	"""アニメーションを選ぶと再生する。繰り返さないものは 1 回で止まり、繰り返すものは続ける。"""
	ready("work", "end")
	s, view = gui.session, gui.asset
	s.poll()
	gui.tabs.setCurrentIndex(0)
	s.select(f"{S}/animations/gate_close")
	assert view.play.isChecked() and view.part.time == 0
	wait(lambda: not view.play.isChecked(), 8)
	assert view.part.time == view.duration == 0.9
	# 読み直しでは、もう一度再生せず、終わりの形を保つ
	s.reload()
	assert not view.play.isChecked() and view.part.time == 0.9
	# 選び直すと、始めから再生する
	s.select(f"{S}/animations/gate_close")
	assert view.play.isChecked() and view.part.time == 0
	s.select(f"{S}/animations/grass_sway")
	view._show_time(view.duration - 0.05)
	wait(lambda: 0 < view.part.time < 1, 8)
	assert view.play.isChecked()
	s.reload()
	assert view.play.isChecked() and view.part.time > 0
	# ほかの種類を選ぶと止まる。隠れている間に選んだものは、表示したときに始める
	s.select(f"{S}/parts/chest")
	assert not view.play.isChecked() and view.part.time == 0
	gui.tabs.setCurrentIndex(1)
	s.select(f"{S}/animations/gate_open")
	gui.tabs.setCurrentIndex(0)
	assert view.play.isChecked() and view.part.time < 0.5


def test_asset_view(gui, ready):
	s, view = gui.session, gui.asset
	ready("export", S)
	ready("work", "end")
	s.poll()
	gui.tabs.setCurrentIndex(0)
	for target in s.store.targets(S):
		if target.kind in ("parts", "textures", "animations"):
			s.select(str(target))
			view.canvas().grab()
			assert view.canvas().pictures and not isinstance(view.canvas().pictures[0], str), (target, view.canvas().pictures)
	s.select(f"{S}/animations/door_open")
	view.play.setChecked(False)
	view.time.setValue(0)
	first = view.part.grab().toImage()
	view.play.setChecked(True)
	wait(lambda: not view.play.isChecked(), 8)
	assert view.part.time == pytest.approx(view.duration) and view.part.grab().toImage() != first
	s.select(f"{S}/parts/chest")
	for name in ("exported", "wire", "sharp"):
		view.part.option(name, True)
		view.part.grab()
		assert not isinstance(view.part.pictures[0], str)
	s.select(f"{S}/textures/wall_stone")
	for name, value in (("layer", "lit"), ("variant", "b"), ("tile", True)):
		view.texture.option(name, value)
		view.texture.grab()
		assert not isinstance(view.texture.pictures[0], str)


def test_list(gui):
	items = gui.assets
	items.search.setText("pillar")
	assert [i.toolTip().splitlines()[0] for i in items._each() if not i.isHidden()] == ["ID: pillar", "ID: pillar_stream"]
	items.search.clear()
	items.kind.setCurrentIndex(items.kind.findData("animations"))
	assert len([i for i in items._each() if not i.isHidden()]) == 8


def test_part_groups(gui):
	"""「パーツ」のときだけ、種類のタブで絞り込める。どのパーツも、「すべて」のほかの 1 つだけに入る。"""
	items, tabs = gui.assets, gui.assets.groups
	def shown():
		return {i.toolTip().splitlines()[0].removeprefix("ID: ") for i in items._each() if not i.isHidden()}
	assert list(tabs.buttons) == ["すべて", "壁", "床", "天井", "柱", "階段", "置物", "環境"] and not tabs.isVisible()
	assert sorted(k for text, kinds in panels.GROUPS.items() if text != "すべて" for k in kinds) == sorted(panels.formats.PART_KINDS)
	items.kind.setCurrentIndex(items.kind.findData("parts"))
	every = shown()
	assert tabs.isVisible() and tabs.buttons["すべて"].isChecked()
	found = {}
	for text in list(tabs.buttons)[1:-1]:
		tabs.buttons[text].click()
		found[text] = shown()
	assert set().union(*found.values()) == every and sum(map(len, found.values())) == len(every) and all(found.values())
	assert found["柱"] == {"pillar", "pillar_stream"} and {"door_double", "wall_stone"} & found["壁"] and "decal_rune" in found["床"]
	# 検索と組み合わせ、種類を切り替えても、タブを覚えている
	tabs.buttons["柱"].click()
	items.search.setText("stream")
	assert shown() == {"pillar_stream"}
	items.search.clear()
	items.kind.setCurrentIndex(items.kind.findData("textures"))
	assert not tabs.isVisible() and len(shown()) > 2
	items.kind.setCurrentIndex(items.kind.findData("parts"))
	items.reload()
	assert tabs.isVisible() and shown() == found["柱"]
	# 「環境」では、検索と一覧の代わりに、環境の画面を出す
	tabs.buttons["環境"].click()
	QTest.qWait(20)
	assert gui.lights.width() <= items.environments.viewport().width()
	assert gui.lights.isVisible() and not any(w.isVisible() for w in (items.search, items.items, items.join, items.see, items.guide))
	items.reload()
	assert gui.lights.isVisible() and not items.items.isVisible()
	items.kind.setCurrentIndex(items.kind.findData("textures"))
	assert not gui.lights.isVisible() and items.items.isVisible() and items.search.isVisible() and items.join.isVisible() and len(shown()) > 2
	items.kind.setCurrentIndex(items.kind.findData("parts"))
	assert gui.lights.isVisible()
	tabs.buttons["柱"].click()
	assert not gui.lights.isVisible() and shown() == found["柱"]
	# 狭いと折り返し、広いと 1 行になる
	flow = tabs.layout()
	wide = sum(b.sizeHint().width() for b in tabs.buttons.values())
	assert flow.heightForWidth(wide) < flow.heightForWidth(wide - 1) < flow.heightForWidth(wide // 3)
	assert all(b.geometry().right() < tabs.width() and b.geometry().bottom() < tabs.height() for b in tabs.buttons.values())


def test_see_button_follows_the_visible_list(gui):
	"""印を消すボタンは、一覧に見えている項目に「更新」の印があるときだけ出す。"""
	items, s = gui.assets, gui.session
	name = f"{S}/parts/pillar"
	items.see.click()
	assert items.see.isHidden()
	for clear in (lambda: s.select(name), items.see.click):
		s.seen.pop(name)
		items.reload()
		assert not items.see.isHidden()
		# 絞り込みで見えなくなった印は数えない
		items.kind.setCurrentIndex(items.kind.findData("textures"))
		assert items.see.isHidden()
		items.kind.setCurrentIndex(0)
		items.search.setText("どれにも当たらない言葉")
		assert items.see.isHidden()
		items.search.clear()
		assert not items.see.isHidden()
		clear()
		assert items.see.isHidden()


def test_see_button_clears_only_the_visible_list(gui):
	"""絞り込みで隠れた項目と、ほかのセットの印は残す。"""
	items, s = gui.assets, gui.session
	shown, hidden, other = f"{S}/parts/pillar", f"{S}/textures/wall_stone", "other/parts/pillar"
	s.seen.pop(shown)
	s.seen.pop(hidden)
	s.seen[other] = "以前の記録"
	items.reload()
	items.kind.setCurrentIndex(items.kind.findData("parts"))
	items.see.click()
	assert items.see.isHidden() and shown in s.seen
	assert hidden not in s.seen and s.seen[other] == "以前の記録"
	items.kind.setCurrentIndex(0)
	assert not items.see.isHidden()


def test_changes_are_noticed(gui, ready):
	s = gui.session
	ready("work", "begin", "柱を調整中")
	wait(lambda: gui.overlay.isVisible(), 1)
	assert gui.overlay.text.text() == "柱を調整中"
	ready("set", f"{S}/parts/pillar", "description=new")
	ready("work", "end")
	wait(lambda: not gui.overlay.isVisible(), 1)
	assert "pillar" in gui.news.text()
	row = next(i for i in gui.assets._each() if i.toolTip().splitlines()[0] == "ID: pillar")
	assert "更新" in row.text()
	s.select(f"{S}/parts/pillar")
	assert "更新" not in row.text()


def test_everything_is_blocked_while_working(gui, ready):
	s = gui.session
	hits = []
	action = QAction("x", gui, shortcut=QKeySequence("Ctrl+K"), triggered=lambda: hits.append("shortcut"))
	gui.addAction(action)
	menu = QMenu(gui)
	menu.addAction("y")
	menu.popup(gui.mapToGlobal(QPoint(50, 50)))
	before = dict(s.view["camera"])
	ready("work", "begin", "x")
	s.poll()
	assert gui.overlay.isVisible() and not menu.isVisible()
	assert gui.overlay.geometry() == gui.rect()
	key(gui.dungeon, Qt.Key.Key_Up, Qt.Key.Key_Space)
	key(gui, Qt.Key.Key_Tab)
	QTest.keyClick(gui, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
	tab = gui.tabs.currentIndex()
	QTest.mouseClick(gui.tabs.tabBar(), Qt.MouseButton.LeftButton, pos=gui.tabs.tabBar().tabRect(0).center())
	QTest.mouseClick(gui.windowHandle(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, gui.tabs.tabBar().mapTo(gui, gui.tabs.tabBar().tabRect(0).center()))
	drop = QDragEnterEvent(QPoint(5, 5), Qt.DropAction.CopyAction, QMimeData(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
	assert QApplication.sendEvent(gui.dungeon, drop)
	assert s.view["camera"] == before and gui.tabs.currentIndex() == tab and hits == []
	ready("work", "end")
	s.poll()
	key(gui.dungeon, Qt.Key.Key_Up)
	assert s.view["camera"] != before


def test_release(gui, ready):
	s, overlay = gui.session, gui.overlay
	ready("work", "begin", "x")
	s.poll()
	def press(button):
		# 窓を経た実際の経路で押す
		QTest.mouseClick(gui.windowHandle(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, button.mapTo(gui, button.rect().center()))
	QTest.qWait(30)
	press(overlay.ask)
	QTest.qWait(30)
	assert overlay.yes.isVisible() and work.read(s.store)["state"] == "active"
	press(overlay.no)
	QTest.qWait(30)
	press(overlay.ask)
	QTest.qWait(30)
	press(overlay.yes)
	assert work.read(s.store)["state"] == "released" and not overlay.isVisible()
	assert ready("set", f"{S}/parts/pillar", "description=new")[0] == 4


def test_stale_work(gui, ready):
	ready("work", "begin", "x")
	value = work.read(gui.session.store)
	jsonio.commit({work.path(gui.session.store): jsonio.dumps({**value, "updated": "2020-01-01T00:00:00+09:00"}).encode()})
	gui.session.poll()
	assert gui.overlay.stale and "強制解除してください" in gui.overlay.elapsed.text()
	ready("work", "note", "y")
	gui.session.poll()
	assert not gui.overlay.stale


def test_starts_covered(ready, store, app):
	ready("work", "begin", "x")
	window = windows.MainWindow(Session(store))
	window.show()
	assert window.guard.active and window.overlay.isVisible()
	window.close()


def test_settings_only_beside_preview(gui):
	"""右の領域は、プレビュー表示のときだけ出す。隠す設定と幅は、行き来しても保つ。"""
	assert gui.settings.widget() is gui.maps
	gui.tabs.setCurrentIndex(1)
	QTest.qWait(20)
	width = gui.settings.width()
	assert gui.settings.isVisible() and width > 100
	gui.tabs.setCurrentIndex(0)
	assert not gui.settings.isVisible() and gui.properties.isVisible() and gui.properties.width() == width
	gui.tabs.setCurrentIndex(1)
	QTest.qWait(20)
	assert gui.settings.isVisible() and gui.settings.width() == width and not gui.properties.isVisible()
	gui.settings_box.click()
	assert not gui.settings.isVisible()
	for index in (0, 1):
		gui.tabs.setCurrentIndex(index)
		assert not gui.settings.isVisible()
	gui.settings_box.click()
	assert gui.settings.isVisible()


def test_settings_width_when_opened_on_asset(store, app):
	"""アセット表示で開いても、プレビュー表示に切り替えると、はじめの幅で出る。"""
	session = Session(store)
	session.set("display", "asset")
	window = windows.MainWindow(session)
	window.resize(1400, 640)
	window.show()
	QTest.qWait(20)
	assert not window.settings.isVisible()
	window.tabs.setCurrentIndex(1)
	QTest.qWait(20)
	assert 200 < window.settings.width() < 500
	window.close()


def test_history_dialog(gui, ready):
	"""開いたままメイン画面を使え、AI の作業が始まると閉じる。"""
	records = gui.records
	button = next(b for b in gui.tabs.cornerWidget().findChildren(QPushButton) if b.text() == "履歴")
	for index in (0, 1):
		gui.tabs.setCurrentIndex(index)
		button.click()
		assert records.isVisible() and not records.isModal()
		records.close()
	button.click()
	ready("work", "begin", "x")
	gui.session.poll()
	assert gui.guard.active and not records.isVisible()
	ready("work", "end")
	gui.session.poll()
	assert not gui.guard.active and not records.isVisible()
	button.click()
	gui.close()
	assert not records.isVisible()


def test_compare_and_restore(gui, ready, snapshot, monkeypatch):
	s, panel = gui.session, gui.records.panel
	before = snapshot()
	ready("work", "begin", "壁を低く")
	ready("set", f"{S}/parts/wall_plain", "shape.height=3")
	ready("set", f"{S}/styles/stone_wall", "mortar=#FFFFFF")
	ready("generate")
	ready("work", "end")
	s.poll()
	after = snapshot()
	assert panel.works[0]["entries"][0]["work"]["text"] == "壁を低く"
	assert [e["number"] for e in panel.works[0]["entries"]] == [panel.works[0]["last"], panel.works[0]["first"]]
	panel.items.setCurrentRow(0)
	panel._compare()
	assert gui.guard.active
	wait(lambda: not s.busy)
	gui.dungeon.grab()
	left, right = gui.dungeon.pictures
	assert left.size() == right.size() and left != right and gui.banner.isVisible() and snapshot() == after
	# 右側で拡大しても、左右の同じ部分を同じ大きさで見せる
	w = gui.dungeon.pane()[0]
	wheel(gui.dungeon, 3, (w + 4 + w / 2, 100))
	gui.dungeon.grab()
	left, right = gui.dungeon.pictures
	assert left.size() == right.size() and abs(gui.dungeon.corner[0] + gui.dungeon.part()[2] / 2 - 0.5) < 0.02
	gui.dungeon.recover()
	folder = s.comparison.folder.name
	s.end_comparison()
	assert not os.path.exists(folder) and len(gui.dungeon.session.stores()) == 1
	monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)
	panel.items.setCurrentRow(0)
	panel._restore()
	wait(lambda: not s.busy)
	# 保存するまで、ファイルは変わらない
	assert snapshot() == after and s.dirty and "未保存" in gui.windowTitle() and panel.items.item(0).text().startswith("未保存")
	assert s.store.path(parse_target(f"{S}/parts/wall_plain")).read_bytes() == before[f"assets/{S}/parts/wall_plain.part.json"]
	panel.items.setCurrentRow(0)
	assert not panel.compare.isEnabled() and panel.restore.isEnabled()
	gui.dungeon.grab()
	assert gui.save() and snapshot() == before and not s.dirty and "未保存" not in gui.windowTitle()
	assert panel.works[0]["entries"][0]["work"]["text"] == "GUI で復元"
	panel.items.setCurrentRow(0)
	panel._restore()
	wait(lambda: not s.busy)
	assert gui.save() and snapshot() == after


@pytest.fixture
def staged(gui, ready, snapshot):
	"""履歴から戻し、まだ保存していない状態。(画面, 保存した内容) を返す。"""
	ready("set", f"{S}/parts/pillar", "description=new")
	ready("work", "end")
	s = gui.session
	s.poll()
	s.restore(s.works()[0])
	wait(lambda: not s.busy)
	assert s.dirty and list(s.pending) == [f"{S}/parts/pillar.part.json"]
	return gui, snapshot()


def test_close_asks(staged, snapshot, monkeypatch):
	(gui, saved), asked = staged, []
	def answer(value):
		monkeypatch.setattr(gui, "_choose", lambda *a, **k: asked.append(a) or value)
	answer(None)
	assert not gui.close() and gui.session.dirty and len(asked) == 1
	answer(1)
	assert gui.close() and snapshot() == saved and len(asked) == 2


def test_ai_waits_for_answer(staged, ready, snapshot, monkeypatch):
	"""AI が作業を始める前に、未保存の変更の扱いを選ぶ。"""
	(gui, saved), s, shown = staged, staged[0].session, []
	def press(text):
		def show(box):
			shown.append(box.text())
			QTimer.singleShot(0, next(b for b in box.buttons() if b.text() == text).click)
			box.open()
		monkeypatch.setattr(gui, "_show_box", show)
	def pause():
		s.poll()
		QApplication.processEvents()
	monkeypatch.setattr(work, "pause", pause)
	press("始めさせない")
	code, out = ready("work", "begin", "x")
	assert code == 4 and out["errors"][0]["code"] == "work_refused" and s.dirty and snapshot() == saved
	assert ready("set", f"{S}/parts/pillar", "description=ai")[0] == 4 and snapshot() == saved
	press("保存せずに始める")
	assert ready("work", "begin", "x")[1]["data"]["work"]["unsaved"] == "discarded"
	assert not s.dirty and gui.overlay.isVisible() and snapshot() == saved and len(shown) == 3
	ready("work", "end")
	s.poll()
	s.restore(s.works()[0])
	wait(lambda: not s.busy)
	press("保存して始める")
	assert ready("work", "begin", "y")[0] == 0 and not s.dirty and snapshot() != saved and len(shown) == 4
	ready("work", "end")
	s.poll()
	# 未保存の変更がなければ、尋ねない
	assert ready("work", "begin", "z")[0] == 0 and len(shown) == 4
	ready("work", "end")
	# 答えがなければ、AI が取り下げる
	ready("set", f"{S}/parts/pillar", "description=again")
	ready("work", "end")
	s.poll()
	s.restore(s.works()[0])
	wait(lambda: not s.busy)
	monkeypatch.setattr(gui, "_show_box", lambda box: box.open())
	with pytest.raises(ToolError, match="答えがありません"):
		work.begin(s.disk, "x", wait=.3)
	s.poll()
	assert gui.handing is None and s.dirty


def test_changed_outside(staged, snapshot, monkeypatch):
	"""画面で変えたファイルが外でも変わっていたら、保存するときに尋ねる。"""
	(gui, _), s = staged, staged[0].session
	path = s.disk.path(parse_target(f"{S}/parts/pillar"))
	path.write_bytes(path.read_bytes().replace(b"new", b"outside"))
	s.poll()
	wait(lambda: not s.busy)
	assert s.dirty and b"outside" not in s.store.path(parse_target(f"{S}/parts/pillar")).read_bytes()
	monkeypatch.setattr(gui, "_choose", lambda *a, **k: None)
	with pytest.MonkeyPatch.context() as m:
		m.setattr(s, "failed", types.SimpleNamespace(emit=lambda *_: None))
		assert not gui.save() and b"outside" in path.read_bytes()
		monkeypatch.setattr(gui, "_choose", lambda *a, **k: 0)
		assert gui.save() and b"outside" not in path.read_bytes() and not s.dirty


def test_backup(staged, snapshot, monkeypatch, store):
	(gui, saved), s, asked = staged, staged[0].session, []
	path = s.disk.root / ".DungeonModelMaster" / "backup.json"
	s.backup()
	assert path.is_file() and s.guarder.interval() == 600000
	raw, pending = path.read_bytes(), dict(s.pending)
	s.discard()
	assert not path.exists() and not s.dirty
	# 異常終了の後に開いた状態
	path.write_bytes(raw)
	def answer(value):
		monkeypatch.setattr(gui, "_choose", lambda *a, **k: asked.append(a) or value)
	answer(None)
	gui.offer()
	assert len(asked) == 1 and not s.dirty and path.is_file()
	answer(0)
	gui.offer()
	wait(lambda: not s.busy)
	assert s.pending == pending and snapshot() == saved
	assert gui.save() and not path.exists() and snapshot() != saved
	# 保存した日時のほうが新しいものと、壊れたものは使わない
	path.write_bytes(raw)
	gui.offer()
	path.write_bytes(raw.replace(b"/parts/", b"/../../"))
	assert backup.newer(s.disk) is None
	path.write_text("{", encoding="utf-8")
	gui.offer()
	assert len(asked) == 2


def test_backup_interval(gui, monkeypatch):
	"""間隔は「ファイル」で選ぶ。既定は 10 分。無しなら、残さず、開いた直後にも尋ねない。"""
	s, asked, kept = gui.session, [], []
	monkeypatch.setattr(gui, "_choose", lambda *a, **k: asked.append(a))
	monkeypatch.setattr(gui, "keep_backup", kept.append)
	menu = next(a.menu() for a in gui.menuBar().actions()[0].menu().actions() if a.text() == "バックアップ間隔")
	texts = [a.text() for a in menu.actions()]
	assert texts == ["無し", "5 分", "10 分", "30 分", "60 分"]
	assert [a.text() for a in menu.actions() if a.isChecked()] == ["10 分"] and all(a.toolTip() for a in menu.actions())
	s.start() if s.presence is None else None
	assert s.guarder.isActive() and s.guarder.interval() == 600000
	for action, minutes in zip(menu.actions()[1:], (5, 10, 30, 60)):
		action.trigger()
		assert s.guarder.isActive() and s.guarder.interval() == minutes * 60000
	menu.actions()[0].trigger()
	assert not s.guarder.isActive() and [a.text() for a in menu.actions() if a.isChecked()] == ["無し"]
	assert kept == [5, 10, 30, 60, 0]
	monkeypatch.setattr(s, "found_backup", lambda: (datetime.now(), datetime.now()))
	gui.offer()
	assert not asked
	menu.actions()[2].trigger()
	gui.offer()
	assert len(asked) == 1
	# 選べない値は、既定とみなす
	s.guard(7)
	assert s.minutes == 10 and s.guarder.interval() == 600000


def test_backup_setting(tmp_path):
	settings = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
	assert chosen(settings) is None
	for value, expected in ((0, 0), (30, 30), ("abc", None), ("-5", None)):
		settings.setValue("backup", value)
		settings.sync()
		assert chosen(QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)) == expected


def test_one_screen(gui, store):
	with pytest.raises(ToolError, match="別の画面"):
		Session(store).start()


def test_human_cannot_restore_while_working(ready, store):
	ready("set", f"{S}/parts/pillar", "description=new")
	with pytest.raises(ToolError, match="作業中"):
		changes.save_by_human(store, {f"{S}/parts/pillar.part.json": None}, {}, "x")


def test_missing_part_is_dropped(ready, store, app):
	path = preview.view_path(store)
	path.parent.mkdir(exist_ok=True)
	path.write_text('{"type":"dungeonView","set":"stone_ruins","selected":"stone_ruins/parts/none","use":{"door":"none","walls":[{"part":"none"}]}}', encoding="utf-8")
	s = Session(store)
	assert s.view["use"] == {} and s.view["selected"] == ""
	path.write_text("{", encoding="utf-8")
	assert Session(store).view["map"] == "corridor"


def test_empty_project(tmp_path, app):
	from dungeon_model_master.assets.store import Store
	window = windows.MainWindow(Session(Store(tmp_path)))
	window.show()
	window.grab()
	assert "セットがありません" in window.dungeon.pictures[0]
	window.close()


def test_reading_does_not_break_saving(tmp_path):
	"""GUI が開いているファイルも、閉じるまで待って置き換える。"""
	import threading
	path = tmp_path / "a.json"
	path.write_bytes(b"old")
	handle = open(path, "rb")
	threading.Timer(0.2, handle.close).start()
	jsonio.commit({path: b"new"})
	assert path.read_bytes() == b"new" and [p.name for p in tmp_path.iterdir()] == ["a.json"]


def test_window_stays_on_screen():
	"""拡大率 125% の画面でも、タイトルバーが画面の外に出ない。"""
	area = QRect(0, 0, 1536, 816)
	assert placement.initial(area, 1.25) == QRect(128, 48, 1280, 720)
	assert placement.initial(QRect(1920, 0, 1536, 816), 1.25).x() == 2048
	assert placement.initial(QRect(0, 0, 1280, 680), 1.0) == QRect(0, 0, 1280, 680)
	assert placement.fit(QRect(-384, -30, 1600, 874), area) == area
	assert placement.fit(QRect(1400, 700, 800, 600), area) == QRect(736, 216, 800, 600)


def test_window_size_is_restored(store, app):
	def opened():
		window = windows.MainWindow(Session(store))
		placement.show(window, store)
		return window
	area = app.primaryScreen().availableGeometry()
	window = opened()
	assert area.contains(window.frameGeometry().topLeft())
	# 試験用の仮想の画面は、ウィンドウの最小の幅より狭い
	window.setGeometry(area.x(), area.y() + 40, 400, 500)
	target = window.geometry()
	assert target.height() == 500
	window.close()
	window = opened()
	assert (window.geometry().size(), window.geometry().y()) == (target.size(), target.y())
	window.showMaximized()
	window.close()
	window = opened()
	assert window.isMaximized()
	window.close()
	# 外した画面の位置や、壊れた記録でも画面内に出す
	for text in ('{"x": 9000, "y": -5000, "width": 900, "height": 500}', '{"x": "a"}', "{"):
		placement.path(store).write_text(text, encoding="utf-8")
		window = opened()
		assert area.contains(window.frameGeometry().topLeft())
		window.close()


def test_openings_map(gui):
	"""穴と階段のマップ。穴と階段には入れず、専用の枠に割り当てられる。"""
	s, canvas, panel = gui.session, gui.dungeon, gui.maps
	canvas.instant = True
	s.choose_map("openings")
	QTest.qWait(30)
	canvas.grab()
	key(canvas, Qt.Key.Key_W, Qt.Key.Key_W, Qt.Key.Key_W)
	assert s.view["camera"]["cell"] == [2, 1]
	key(canvas, Qt.Key.Key_A, Qt.Key.Key_W, Qt.Key.Key_D, Qt.Key.Key_W)
	assert s.view["camera"]["cell"] == [1, 1]
	assert panel.combos["bridge"].findData("bridge") > 0 and panel.combos["upperWall"].findData("wall_upper") > 0 and panel.combos["stairsUp"].findData("stairs_up") > 0
	for part, slot in (("stairs_down", "stairsDown"), ("ceiling_grate", "grate"), ("ceiling", "ceiling")):
		panel.assign(f"stone_ruins/parts/{part}")
		assert s.view["use"][slot] == part
	told = []
	s.failed.disconnect()
	s.failed.connect(told.append)
	before = dict(s.view["use"])
	panel.assign("stone_ruins/parts/floor_side")
	assert told and s.view["use"] == before


@pytest.mark.skipif(not gpu(), reason="この環境では OpenGL 3.3 を使えない")
def test_decor_keeps_moving(gui):
	"""灯りと草は動き続け、「アニメーション停止」で止まる。動くもののないマップでは描き直さない。"""
	canvas = gui.dungeon
	gui.tabs.setCurrentIndex(1)
	gui.session.choose_map("decor")
	wait(lambda: canvas.time > 0.1)
	gui.halt.click()
	QTest.qWait(80)
	still = canvas.time
	QTest.qWait(120)
	assert canvas.time == still and "停止中" in canvas.describe() and not canvas.player.isActive()
	gui.halt.click()
	wait(lambda: canvas.time > still)
	gui.session.choose_map("corridor")
	wait(lambda: not canvas.player.isActive())


def test_assign_decal(gui):
	gui.maps.assign(f"{S}/parts/decal_moss")
	assert gui.session.view["use"]["decal"] == "decal_moss"


def test_particle(gui, store):
	"""選ぶと動き出し、挙動と背景を変えられる。AI の作業中は止まる。"""
	s, asset, part = gui.session, gui.asset, gui.asset.part
	gui.tabs.setCurrentIndex(0)
	s.select(f"{S}/particles/torch_fire")
	assert asset.particle_bar.isVisible() and not asset.play_bar.isVisible() and not asset.solid[0].isVisible()
	wait(lambda: part.time > 0.2)
	assert "粒子" in part.describe() and next(iter(part.models.values())).count > 5
	asset.flow.setChecked(False)
	QTest.qWait(80)
	still = part.time
	QTest.qWait(120)
	assert part.time == still
	asset._particle("background", "light")
	QTest.qWait(30)
	assert part.pictures[0].pixelColor(2, 2).lightness() > 100
	asset.flow.setChecked(True)
	asset.frozen = True
	QTest.qWait(120)
	assert part.time == still
	asset.frozen = False
	s.select(f"{S}/parts/torch")
	assert not asset.particle_bar.isVisible() and asset.solid[0].isVisible() and not asset.stream.isActive()


def test_lively_part(gui):
	"""流れる絵と既定の動きを持つパーツは、選ぶと動き続ける。"""
	s, asset, part = gui.session, gui.asset, gui.asset.part
	gui.tabs.setCurrentIndex(0)
	for name in ("floor_stream", "grass"):
		s.select(f"{S}/parts/{name}")
		assert asset.flow.isVisible() and asset.stream.isActive()
		wait(lambda: part.time > 0.1)
	s.select(f"{S}/parts/barrel")
	assert not asset.flow.isVisible() and not asset.stream.isActive()


def test_help(gui, monkeypatch):
	"""説明書を開く。場所は、ツールのフォルダから求める。"""
	opened, shown = [], []
	monkeypatch.setattr("dungeon_model_master.gui.window.QDesktopServices.openUrl", lambda url: opened.append(url.toLocalFile()) or True)
	monkeypatch.setattr(helps.AboutDialog, "exec", lambda dialog: shown.append(dialog))
	menu = next(a.menu() for a in gui.menuBar().actions() if a.text() == "ヘルプ")
	assert [a.text() for a in menu.actions()] == ["このソフトウェアについて", "", "マニュアル", "リリースノート", "", "プレビューの操作方法…"]
	for action in menu.actions():
		if not action.isSeparator():
			action.trigger()
	assert [p.rsplit("/", 2)[-2] for p in opened] == ["Manual", "ReleaseNote"] and gui.controls.isVisible()
	texts = [w.text() for w in shown[0].findChildren(QLabel)]
	assert len(shown) == 1 and {"DungeonModelMaster", f"Version {__version__}", "DS-Works", "MIT", "Copyright (c) 2026 DS-Works"} <= {*texts} and not tips.missing(shown[0])


def test_help_missing(gui, monkeypatch, tmp_path):
	"""説明書がなければ、理由を示す。"""
	monkeypatch.setattr(windows, "ROOT", tmp_path)
	gui._page("Manual")
	assert "開けません" in gui.news.text()


def test_license(gui, monkeypatch, tmp_path):
	"""ライセンスの全文を、日本語訳と英語の原文で示す。"""
	opened = []
	monkeypatch.setattr(helps.LicenseDialog, "exec", lambda dialog: opened.append(dialog))
	helps.AboutDialog(gui).full.click()
	tabs = opened[0].tabs
	assert [tabs.tabText(i) for i in range(tabs.count())] == ["日本語（参考訳）", "English"] and not tips.missing(opened[0])
	japanese, english = (tabs.widget(i).toPlainText() for i in range(2))
	assert "無償で許可" in japanese and "Permission is hereby granted" in english and all(helps.RIGHTS in t for t in (japanese, english))
	# ファイルがなくても、画面は開ける
	monkeypatch.setattr(helps, "ROOT", tmp_path)
	assert "読み込めません" in helps.LicenseDialog(gui).tabs.widget(0).toPlainText()


@pytest.mark.parametrize("tab", (0, 1))
def test_status_names_selected(gui, tab):
	"""左下には、どちらの表示でも、選んだものの名前をすぐに示す。名前がなければ ID を示す。"""
	s = gui.session
	gui.tabs.setCurrentIndex(tab)
	QTest.qWait(50)
	def shown():
		return gui.info.text().split("  |  ")[:2]
	def pick(id):
		row = next(i for i in gui.assets._each() if i.data(Qt.ItemDataRole.UserRole) == f"{S}/parts/{id}")
		gui.assets.items.setCurrentItem(row)
		gui.assets.items.scrollToItem(row)
		QTest.mouseClick(gui.assets.items.viewport(), Qt.MouseButton.LeftButton, pos=gui.assets.items.visualItemRect(row).center())
	assert s.relabel(parse_target(f"{S}/parts/pillar"), name="石の円柱", memo="")
	assert s.relabel(parse_target(f"{S}/parts/chest"), name="", memo="")
	for id, name in (("pillar", "石の円柱"), ("chest", "chest")):
		pick(id)
		assert shown() == ["石の遺跡", name]
	# 描き直しても、名前を変えても、合った内容を保つ
	QTest.qWait(300)
	assert shown() == ["石の遺跡", "chest"] and gui.info.text().count("chest") == 1
	assert s.relabel(parse_target(f"{S}/parts/chest"), name="宝箱", memo="") and shown() == ["石の遺跡", "宝箱"]


@pytest.mark.parametrize("target", ("parts/barrel", "particles/torch_fire"))
def test_asset_mouse(gui, ready, target):
	"""アセットの 3D 表示は、右ドラッグで動かし、ホイールのクリックで、向き、拡大、位置を初めに戻す。"""
	R, M, L = Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton, Qt.MouseButton.LeftButton
	if not gui.session.store.exists(parse_target(f"{S}/{target}")):
		pytest.skip("試験用のセットにない")
	gui.tabs.setCurrentIndex(0)
	gui.session.select(f"{S}/{target}")
	canvas = gui.asset.part
	QTest.qWait(100)
	def state():
		return canvas.yaw, canvas.pitch, canvas.zoom, tuple(canvas.shift)
	first = state()
	drag(canvas, R, (100, 100), (140, 80))
	assert state()[:3] == first[:3] and canvas.shift[0] > 0 and canvas.shift[1] > 0
	moved = state()
	# 右ボタンを続けて押しても、位置を戻さない
	QTest.mouseDClick(canvas, R, pos=QPoint(100, 100))
	assert state() == moved
	drag(canvas, L, (100, 100), (150, 130))
	canvas.zoom = 2.0
	assert canvas.yaw != first[0] and canvas.pitch != first[1]
	# 中ボタンでも動かせ、動かしたときは戻さない
	before = canvas.shift[0]
	drag(canvas, M, (100, 100), (140, 100))
	assert canvas.shift[0] > before and canvas.zoom == 2.0
	QTest.mouseClick(canvas, M, pos=QPoint(100, 100))
	QTest.qWait(50)
	assert state() == first
