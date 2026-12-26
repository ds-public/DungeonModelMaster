"""部品の説明（TIPS）と、ライトモードとダークモードの切り替え。"""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QEnterEvent, QHelpEvent, QHoverEvent, QImage, QPainter, QPalette  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QMenu, QPushButton, QStyle  # noqa: E402

from dungeon_model_master.gui.panels import PreviewDialog  # noqa: E402
from dungeon_model_master.gui import start, theme, tips  # noqa: E402
from dungeon_model_master.gui.tips import Tips  # noqa: E402

from test_gui import S, app, gui  # noqa: E402, F401
from test_shape import gpu, ready  # noqa: E402, F401

screen = pytest.mark.skipif(not gpu(), reason="この環境では OpenGL 3.3 を使えない")


@pytest.fixture(autouse=True)
def fresh(app, monkeypatch):  # noqa: F811
	# 画面を出さない試験の環境では、アプリが使用中にならない
	monkeypatch.setattr(tips, "active", lambda: True)
	old, Tips.enabled = app.palette(), True
	yield
	Tips.shared().hide()
	Tips.enabled = True
	theme.apply(theme.DEFAULT)
	app.setPalette(old)


def enter(widget, at=(2, 2)):
	p = QPointF(*at)
	QApplication.sendEvent(widget, QEnterEvent(p, p, p))


def rest(items, at):
	"""一覧の上で、マウスを止める。"""
	QApplication.sendEvent(items.viewport(), QHelpEvent(QEvent.Type.ToolTip, at, items.viewport().mapToGlobal(at)))


def shown(window):
	label = window.findChild(QLabel, "tips", Qt.FindChildOption.FindDirectChildrenOnly)
	return label.text() if label and label.isVisible() else None


def button(root, text):
	return next(b for b in root.findChildren(QPushButton) if b.text() == text)


@screen
def test_everything_is_described(gui):  # noqa: F811
	"""操作できるすべての部品とメニューの項目に、説明がある。"""
	assert tips.missing(gui) == [] and tips.missing(start.Start([str(gui.session.disk.root)], gui)) == []
	assert tips.missing(PreviewDialog(gui.session, gui)) == []
	assert all(t.tabBar().tabToolTip(i) for t in (gui.tabs, gui.settings) for i in range(t.count()))
	for menu in (a.menu() for a in gui.menuBar().actions()):
		assert [a.text() for a in menu.actions() if not a.isSeparator() and not tips.action_message(a)] == []
	for items in (gui.assets.items, gui.maps.walls, gui.maps.objects, gui.records.panel.items):
		assert tips.message(items)


@screen
def test_shows_at_once_and_hides(gui):  # noqa: F811
	target = button(gui.asset, "向きを戻す")
	for kind in (QEvent.Type.Leave, QEvent.Type.Hide):
		enter(target)
		assert shown(gui) == tips.VIEW["向きを戻す"]
		QApplication.sendEvent(target, QEvent(kind))
		assert shown(gui) is None
	bar = gui.tabs.tabBar()
	enter(bar, bar.tabRect(1).center().toTuple())
	assert shown(gui) == tips.TABS[1]
	enter(gui.split.handle(1))
	assert shown(gui) == tips.BORDER
	assert "入力できる範囲: 0～20" in tips.message(gui.lights.loaders["light.power"][0])
	gui.records.panel.items.setCurrentRow(-1)
	assert not gui.records.panel.compare.isEnabled() and "今は使えません: 一覧から" in tips.message(gui.records.panel.compare)


@screen
def test_list_shows_each_description(gui):  # noqa: F811
	"""一覧では、マウスが止まったときに、その項目の説明を出す。"""
	items = gui.assets.items
	enter(items.viewport())
	assert shown(gui) is None
	at = items.visualItemRect(items.item(0)).center()
	rest(items, at)
	assert shown(gui) == items.item(0).toolTip() != ""
	p = QPointF(at)
	QApplication.sendEvent(items.viewport(), QHoverEvent(QEvent.Type.HoverMove, p, p, p))
	assert shown(gui) is None
	gui.assets.search.setText("どれにも当たらない言葉")
	rest(items, at)
	assert shown(gui) == tips.ASSETS["items"]


@screen
def test_menus(gui):  # noqa: F811
	bar = gui.menuBar()
	bar.hovered.emit(bar.actions()[1])
	assert shown(gui) == tips.MENUS["表示"]
	menu = bar.actions()[1].menu()
	menu.popup(gui.mapToGlobal(gui.rect().center()))
	menu.hovered.emit(menu.actions()[0])
	assert shown(menu) == "明るい配色にする"
	menu.hide()
	assert shown(menu) is None
	items = gui.assets.items
	item = next(i for i in gui.assets._each() if i.data(Qt.ItemDataRole.UserRole) == f"{S}/parts/pillar")
	items.scrollToItem(item)
	gui.assets._menu(items.visualItemRect(item).center())
	menu = next(m for m in gui.assets.findChildren(QMenu) if m.isVisible())
	assert tips.action_message(menu.actions()[0]) == tips.ASSET_MENU["迷宮で使う"]
	menu.close()


@screen
def test_switch(gui):  # noqa: F811
	kept, target = [], gui.asset.flow
	gui.keep_tips = kept.append
	assert gui.tips_action.isChecked() and gui.tips_box.isChecked()
	enter(target)
	assert shown(gui)
	gui.tips_box.click()
	assert shown(gui) is None and not gui.tips_action.isChecked()
	enter(target)
	assert shown(gui) is None
	gui.tips_action.trigger()
	assert gui.tips_box.isChecked() and Tips.enabled and kept == [False, True]


@screen
def test_nothing_is_left_over_the_cover(gui, ready):  # noqa: F811
	"""AI の作業が始まると説明を消し、メニューも開かせない。"""
	enter(gui.asset.flow)
	assert shown(gui)
	ready("work", "begin", "x")
	gui.session.poll()
	assert gui.overlay.isVisible() and shown(gui) is None
	bar = gui.menuBar()
	at = bar.mapTo(gui, bar.actionGeometry(bar.actions()[0]).center())
	assert gui.overlay.geometry().contains(at)
	for target, pos in ((gui.windowHandle(), at), (bar, bar.mapFrom(gui, at))):
		QTest.mouseClick(target, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pos)
	assert not bar.actions()[0].menu().isVisible()
	enter(gui.overlay.ask)
	assert "強制解除" not in (shown(gui) or "") and "AI" in shown(gui)
	ready("work", "end")
	gui.session.poll()


@screen
def test_theme(gui):  # noqa: F811
	kept = []
	gui.keep_theme = kept.append
	item = gui.assets.items.item(0)
	# 「更新」の印を付ける
	gui.session.seen.pop(item.data(Qt.ItemDataRole.UserRole), None)
	for name in ("light", "dark", "light"):
		gui.theme_actions[name].trigger()
		assert [k for k, a in gui.theme_actions.items() if a.isChecked()] == [name] and theme.current() == name
		assert QApplication.palette().color(QPalette.ColorRole.Window) == QColor(theme.PALETTES[name]["Window"])
		assert theme.COLORS[name]["notice"] in gui.news.styleSheet()
		assert "● 更新" in item.text() and item.foreground().color() == QColor(theme.COLORS[name]["notice"])
	assert kept == ["light", "dark", "light"]
	gui.assets.see.click()
	# 一覧は作り直される
	item = gui.assets.items.item(0)
	assert "更新" not in item.text() and item.data(Qt.ItemDataRole.ForegroundRole) is None
	theme.apply("?")
	assert theme.current() == theme.DEFAULT


def contrast(a, b):
	"""WCAG の明暗比。"""
	def light(c):
		parts = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in QColor(c).getRgbF()[:3]]
		return sum(v * k for v, k in zip(parts, (.2126, .7152, .0722)))
	x, y = sorted((light(a), light(b)), reverse=True)
	return (x + .05) / (y + .05)


@pytest.mark.parametrize("name", theme.PALETTES)
def test_readable(name):
	colors, palette = theme.COLORS[name], theme.PALETTES[name]
	assert palette.keys() == theme.PALETTES["dark"].keys() and colors.keys() == theme.COLORS["dark"].keys()
	assert min(contrast(colors[k], palette["Window"]) for k in ("notice", "frame")) > 4.5
	# 「更新」の印は、一覧の地の上に出す
	assert contrast(colors["notice"], palette["Base"]) > 4.5
	for front, ground in (("WindowText", "Window"), ("Text", "Base"), ("ButtonText", "Button"), ("HighlightedText", "Highlight")):
		assert contrast(palette[front], palette[ground]) > 4.5, front


@pytest.mark.parametrize("name", theme.PALETTES)
def test_check_box_has_frame(app, name):  # noqa: F811
	"""印の有無によらず、周りの色と見分けられる枠がある。"""
	theme.apply(name)
	flag, seen = QStyle.StateFlag, []
	for state in (flag.State_Enabled, flag.State_Enabled | flag.State_On):
		image = QImage(26, 26, QImage.Format.Format_RGB32)
		image.fill(QColor(theme.PALETTES[name]["Window"]))
		painter = QPainter(image)
		theme.check_box(painter, QRectF(3, 3, 20, 20), state, app.palette())
		painter.end()
		assert max(contrast(image.pixelColor(x, 12), theme.PALETTES[name]["Window"]) for x in range(9)) > 4.5
		seen.append(image)
	assert seen[0] != seen[1]
