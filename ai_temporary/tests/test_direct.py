"""迷宮のプレビューの、画面への直接描画と、板をまとめる描き方。"""

import json
import os
import shutil
import subprocess
import sys

import numpy as np
import pytest

from conftest import SAMPLE
from test_dungeon import needs_gpu
from test_shape import ready  # noqa: F401

from dungeon_kit.render import Renderer
from dungeon_model_master import preview
from dungeon_model_master.assets.store import Store

QT = """
import json, sys
from pathlib import Path
import numpy as np
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from dungeon_model_master.assets.store import Store
from dungeon_model_master.errors import ToolError
from dungeon_model_master.gui import canvas, window as windows
from dungeon_model_master.gui.session import Session
canvas.surface()
app = QApplication([])
if not canvas.drawable():
	print(json.dumps(None)); sys.exit()
def pixels(image):
	image = image.convertToFormat(QImage.Format.Format_RGB888)
	return np.frombuffer(image.constBits(), "u1").reshape(image.height(), image.bytesPerLine())[:, :image.width() * 3].astype(int)
session = Session(Store(Path(sys.argv[1])))
window = windows.MainWindow(session)
# 画面には出さず、描画だけを行う
window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
window.resize(1200, 800)
session.start()
window.show()
window.tabs.setCurrentIndex(1)
view, out = window.dungeon, {}
QTest.qWait(300)
view.set_paused(True)
session.set("map", "doors")
QTest.qWait(100)
out["direct"] = view.direct and view.screen.isVisible() and view.pictures == [None] and view.elapsed > 0
shown = pixels(view.screen.grabFramebuffer())
# 比較中は、2 枚の画像にして並べる
one, stores = session.store, session.stores
session.stores = lambda: [one, one]
window._comparison()
QTest.qWait(100)
out["compare"] = not view.screen.isVisible() and not view.layer.isVisible() and [type(p).__name__ for p in view.pictures] == ["QImage"] * 2 and all(s.renderer is view.renderer for s in view.scenes.values())
session.stores = stores
window._comparison()
QTest.qWait(100)
out["back"] = view.direct and view.pictures == [None] and np.array_equal(pixels(view.screen.grabFramebuffer()), shown)
# 描けない理由を重ねて示し、直ると消える
real = view.render
def broken(*_):
	raise ToolError("empty", "描けません")
view.render = broken
view.redraw()
QTest.qWait(50)
out["message"] = view.pictures == ["描けません"] and view.layer.shown[0] == "描けません"
view.render = real
view.redraw()
QTest.qWait(50)
out["mended"] = view.pictures == [None] and view.layer.shown[0] is None
# マウスは、重ねた部品を通り抜けて届く
at = view.rect().center()
out["mouse"] = view.childAt(at) is None
# 動くものがあれば、30 fps より細かく描き直す
view.set_paused(False)
session.set("map", "decor")
count = []
view.status.connect(lambda _: count.append(1))
# 開いた直後は、一覧の縮小画像を作る間、描き直しが遅れる
for _ in range(20):
	count.clear()
	QTest.qWait(1000)
	if len(count) > 40:
		break
out["frames"] = len(count)
# 直接描くのをやめても、画像で表示を続ける
view.give_up()
QTest.qWait(100)
image = view.pictures[0]
out["fallback"] = not view.direct and type(image).__name__ == "QImage"
view.set_paused(True)
session.set("map", "doors")
QTest.qWait(100)
out["same"] = int(np.abs(pixels(view.pictures[0]) - shown).max()) if pixels(view.pictures[0]).shape == shown.shape else "大きさが違う"
window._choose = lambda *a, **k: 1
window.close()
window.deleteLater()
app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
print(json.dumps(out))
"""


@needs_gpu
def test_screen(ready, root):  # noqa: F811
	"""画面に直接描いた内容は、画像にしたときと同じ。比較中と、直接描けないときは、画像に切り替わる。"""
	pytest.importorskip("PySide6")
	ready("work", "end")
	env = {k: v for k, v in os.environ.items() if k != "QT_QPA_PLATFORM"}
	env.update(PYTHONPATH=os.pathsep.join(sys.path), PYTHONIOENCODING="utf-8", QT_SCALE_FACTOR="1", QT_ENABLE_HIGHDPI_SCALING="0")
	run = subprocess.run([sys.executable, "-c", QT, str(root)], env=env, capture_output=True, text=True, encoding="utf-8", timeout=90)
	assert run.returncode == 0 and "Traceback" not in run.stderr, run.stderr
	found = json.loads(run.stdout.splitlines()[-1])
	if found is None:
		pytest.skip("この環境では、画面に直接描けない")
	assert found.pop("frames") > 40, "描き直す間隔が長い"
	assert found.pop("same") <= 1
	assert all(v is True for v in found.values()), found


@needs_gpu
def test_boards_are_drawn_together(tmp_path):
	"""森の草木は、同じ形と画像ごとに 1 度で描く。時刻を進めると揺れ、扉などで組み直しても増えない。"""
	shutil.copytree(SAMPLE / "assets/forest", tmp_path / "assets/forest")
	with Renderer((320, 200)) as renderer:
		scene = preview.Scene(Store(tmp_path), "forest", renderer)
		view = preview.check_view({"map": "hall"}, "表示設定")
		first = np.asarray(scene.draw(view, time=0.0))
		assert not scene.moving and scene.playing
		count = sum(len(rows) for _, rows, _, _ in scene.fields)
		assert count > 200 and len(scene.fields) < 30
		# 降らせる絵を除いても、草木が動く
		still = {**scene.dress(view), "fall": None}
		a, b = (np.asarray(scene.draw(still, time=t)) for t in (0.0, 0.8))
		assert (a != b).any() and scene.playing and first.shape == a.shape
		scene._light(still, frozenset())
		assert sum(len(rows) for _, rows, _, _ in scene.planted) == count
