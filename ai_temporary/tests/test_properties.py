"""右側に出す、選んでいるもののプロパティ。"""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QWheelEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QFormLayout, QGroupBox, QLabel, QPushButton  # noqa: E402

from dungeon_model_master.assets import jsonio  # noqa: E402
from dungeon_model_master.assets.store import parse_target  # noqa: E402
from dungeon_model_master.gui import tips  # noqa: E402

from test_gui import S, app, gui  # noqa: E402, F401
from test_shape import gpu, ready  # noqa: E402, F401

pytestmark = pytest.mark.skipif(not gpu(), reason="この環境では OpenGL 3.3 を使えない")
TORCH, LAMP = f"{S}/parts/torch", f"{S}/parts/pillar_stream"


@pytest.fixture
def panel(gui, ready):  # noqa: F811
	ready("export", S)
	ready("work", "end")
	gui.session.poll()
	gui.tabs.setCurrentIndex(0)
	return gui.properties


def field(panel, title, label):
	"""見出しと項目の名前から、その欄を返す。"""
	group = next(g for g in panel.body.findChildren(QGroupBox) if g.title() == title)
	rows = group.layout()
	return next(rows.itemAt(i, QFormLayout.ItemRole.FieldRole).widget() for i in range(rows.rowCount())
		if rows.itemAt(i, QFormLayout.ItemRole.LabelRole) and rows.itemAt(i, QFormLayout.ItemRole.LabelRole).widget().text() == label)


def titles(panel):
	return [g.title() for g in panel.body.findChildren(QGroupBox)]


def press(panel, text):
	next(b for b in panel.body.findChildren(QPushButton) if b.text() == text).click()
	QTest.qWait(20)


def listed(root, name, kind="parts"):
	return next(i for i in jsonio.load(root / "output" / S / "parts.json")[kind] if i["id"] == name)


def test_every_asset(gui, panel):  # noqa: F811
	"""どれを選んでも表示でき、変えられる欄にはすべて説明がある。"""
	s, wrong = gui.session, []
	s.failed.connect(wrong.append)
	for target in s.store.targets(S):
		if target.kind in ("sets", "styles"):
			continue
		s.select(str(target))
		assert "表示できない項目" not in titles(panel), target
		name = field(panel, "基本", "ID") if target.kind == "animations" else panel.labels.id
		assert name.text() == target.name and isinstance(name, QLabel) and not tips.missing(panel)
	assert not wrong and not s.dirty


def test_mounts(gui, panel, root, snapshot):  # noqa: F811
	s, saved = gui.session, snapshot()
	s.select(TORCH)
	before = s.store.load(s.target())["mounts"]
	field(panel, "取り付け位置 1", "Y（上）").setValue(0.25)
	assert s.dirty and snapshot() == saved
	assert s.store.load(s.target())["mounts"][0]["position"] == [before[0]["position"][0], 0.25, before[0]["position"][2]]
	# 元の値に戻すと、変更はなくなる
	field(panel, "取り付け位置 1", "Y（上）").setValue(before[0]["position"][1])
	assert not s.dirty
	press(panel, "取り付け位置を追加")
	assert titles(panel)[-1] == "取り付け位置 2"
	# 重複する識別名と、使えない文字は、理由を示して元に戻す
	s.failed.disconnect()
	wrong = []
	s.failed.connect(wrong.append)
	for text in (before[0]["id"], "火"):
		name = field(panel, "取り付け位置 2", "ID")
		name.setText(text)
		name.textEdited.emit(text)
		panel.commit()
		QTest.qWait(20)
		assert field(panel, "取り付け位置 2", "ID").text() == "point"
	assert len(wrong) == 2
	name = field(panel, "取り付け位置 2", "名前")
	name.setText("飾り")
	name.textEdited.emit("飾り")
	# 打っている途中でも、保存に含め、書き出し済みの一覧にも伝える
	assert gui.save() and not s.dirty
	assert listed(root, "torch")["mounts"] == [*before, {"id": "point", "name": "飾り", "position": [0, 0, 0]}]
	item = next(i for i in gui.assets._each() if i.data(Qt.ItemDataRole.UserRole) == TORCH)
	assert "更新" not in item.text()
	press(panel, "この取り付け位置を削除")
	assert [m["id"] for m in s.store.load(s.target())["mounts"]] == ["point"]
	assert not s.unseen(s.target())
	s.discard()
	assert len(s.store.load(s.target())["mounts"]) == 2 and titles(panel)[-1] == "取り付け位置 2"


def test_values(gui, panel, root):  # noqa: F811
	"""光源、テクスチャの明るさ、既定の動き、アニメーションの設定。"""
	s = gui.session
	s.select(LAMP)
	field(panel, "光源 Glow", "明るさ").setValue(2)
	s.select(f"{S}/textures/wall_brick")
	field(panel, "設定", "光る明るさ").setValue(0.5)
	s.select(f"{S}/animations/grass_sway")
	box = field(panel, "設定", "繰り返す")
	assert isinstance(box, QCheckBox) and box.isChecked() and not box.isEnabled()
	field(panel, "設定", "開始をずらす").click()
	s.select(f"{S}/parts/grass")
	idle = field(panel, "設定", "既定の動き")
	assert isinstance(idle, QComboBox) and idle.currentData() == "grass_sway"
	idle.setCurrentIndex(0)
	idle.activated.emit(0)
	assert "idle" not in s.store.load(s.target())
	s.select(f"{S}/animations/grass_sway")
	assert field(panel, "設定", "繰り返す").isEnabled()
	s.select(f"{S}/particles/torch_fire")
	field(panel, "光源 burn: Fire", "届く距離").setValue(5)
	assert gui.save()
	assert listed(root, "pillar_stream")["lights"][0]["power"] == 2 and "idle" not in listed(root, "grass")
	assert listed(root, "wall_brick", "materials")["glow"] == 0.5 and "stagger" not in listed(root, "grass")["animations"][0]
	assert listed(root, "torch_fire", "particles")["behaviors"][0]["lights"][0]["range"] == 5
	assert not s.unseen(parse_target(LAMP))


def test_not_exported(gui, panel, root):  # noqa: F811
	"""書き出していないパーツは、保存しても書き出さない。"""
	path = root / "output" / S / "parts.json"
	value = jsonio.load(path)
	value["parts"] = [p for p in value["parts"] if p["id"] != "torch"]
	path.write_bytes(jsonio.dumps(value).encode("utf-8"))
	gui.session.select(TORCH)
	field(panel, "取り付け位置 1", "X（右）").setValue(1)
	assert gui.save()
	assert "torch" not in [p["id"] for p in jsonio.load(path)["parts"]]


def test_typing_and_wheel(gui, panel):  # noqa: F811
	s = gui.session
	s.select(TORCH)
	text = field(panel, "基本", "制作用の説明")
	text.setPlainText("掛ける松明")
	# 打った直後にほかを選んでも、元のものに付く
	s.select(LAMP)
	assert s.store.load(parse_target(TORCH))["description"] == "掛ける松明" and s.store.load(s.target())["description"] != "掛ける松明"
	box = field(panel, "光源 Glow", "明るさ")
	box.clearFocus()
	before = box.value()
	QApplication.sendEvent(box, QWheelEvent(QPointF(5, 5), box.mapToGlobal(QPointF(5, 5)), QPoint(), QPoint(0, 120), Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))
	assert box.value() == before


def test_pins(gui, panel):  # noqa: F811
	"""取り付け位置の印は、持っているパーツでだけ切り替えられる。"""
	s, asset = gui.session, gui.asset
	s.select(TORCH)
	assert not asset.pins.isHidden()
	shown = asset.part.grab().toImage()
	asset.pins.click()
	assert asset.part.grab().toImage() != shown
	for name in (LAMP, f"{S}/particles/torch_fire", f"{S}/animations/door_open"):
		s.select(name)
		assert asset.pins.isHidden()
