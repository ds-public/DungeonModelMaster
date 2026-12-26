"""画像を読み戻さず、画面側の描画先へ直接描く。"""

import json
import os
import subprocess
import sys

import moderngl
import numpy as np
import pytest
from dungeon_kit.render import Camera, Lighting, Renderer
from PIL import Image

from test_shape import gpu, make

pytestmark = pytest.mark.skipif(not gpu(), reason="この環境では OpenGL 3.3 を使えない")
SIZE = (160, 120)


def scene(renderer):
	"""描画する内容。引数の一覧を返す。"""
	mesh = make("pillar")
	rng = np.random.default_rng(1)
	pictures = tuple(renderer.texture(Image.fromarray(rng.integers(0, 256, (32, 32, 3), "u1"))) for _ in range(2))
	camera = Camera(np.array([2.0, 3.0, 6.0]), np.array([-2.0, -1.0, -6.0]))
	return [(renderer.upload(mesh), np.eye(4), {m: pictures for m in mesh.materials})], camera, Lighting(np.array([2.0, 3.0, 4.0])), (0.2, 0.3, 0.4)


def read(framebuffer):
	return np.frombuffer(framebuffer.read(components=3, alignment=1), "u1").reshape(SIZE[1], SIZE[0], 3)[::-1]


def test_output_matches_image():
	with Renderer(SIZE) as renderer:
		args = scene(renderer)
		image = np.asarray(renderer.draw(*args))
		assert len(np.unique(image.reshape(-1, 3), axis=0)) > 100
		screen = renderer.ctx.framebuffer([renderer.ctx.texture(SIZE, 4)])
		assert renderer.draw(*args, output=screen.glo) is None
		assert np.array_equal(read(screen), image)


def test_given_context_is_kept():
	"""画面側の環境を渡した場合、閉じた後も、画面側はそのまま使える。設定も引き継がない。"""
	ctx = moderngl.create_standalone_context()
	other = moderngl.create_standalone_context()
	with Renderer(SIZE) as own:
		expected = np.asarray(own.draw(*scene(own)))
	with ctx:
		screen = ctx.framebuffer([ctx.texture(SIZE, 4)])
		ctx.enable(moderngl.BLEND)
		ctx.blend_func = moderngl.ONE, moderngl.ONE
	with other:
		with Renderer(SIZE, context=ctx) as renderer:
			renderer.draw(*scene(renderer), output=screen.glo)
	with ctx:
		assert np.array_equal(read(screen), expected)
		screen.clear(1.0, 0.0, 0.0)
		assert (read(screen) == (255, 0, 0)).all()
	ctx.release()
	other.release()


QT = """
import json, sys
import moderngl, numpy as np
from PySide6.QtGui import QImage, QOffscreenSurface, QOpenGLContext, QSurfaceFormat
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import QApplication
from dungeon_kit.render import Renderer
sys.path.insert(0, sys.argv[1])
from test_screen import SIZE, scene
form = QSurfaceFormat(); form.setVersion(3, 3); form.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
QSurfaceFormat.setDefaultFormat(form)
app = QApplication([])
context, surface = QOpenGLContext(), QOffscreenSurface()
surface.create()
if not context.create() or not context.makeCurrent(surface):
	print(json.dumps(None)); sys.exit()
context.doneCurrent()
class View(QOpenGLWidget):
	def initializeGL(self):
		self.renderer = Renderer(SIZE, context=moderngl.create_context(require=330))
		self.args = scene(self.renderer)
	def paintGL(self):
		self.renderer.draw(*self.args, output=self.defaultFramebufferObject())
view = View()
view.resize(*(round(v / view.devicePixelRatioF()) for v in SIZE))
# 画面に出さずに描かせる
out = []
for _ in range(2):
	image = view.grabFramebuffer().convertToFormat(QImage.Format.Format_RGB888)
	out.append(np.frombuffer(image.constBits(), "u1").reshape(image.height(), image.bytesPerLine())[:, :image.width() * 3].reshape(image.height(), image.width(), 3).copy())
with Renderer(SIZE) as own:
	truth = np.asarray(own.draw(*scene(own)))
same = [o.shape == truth.shape and int(np.abs(o.astype(int) - truth).max()) for o in out]
view.makeCurrent(); view.renderer.close(); view.doneCurrent()
print(json.dumps(same))
"""


def test_qt_widget():
	"""PySide6 の画面に、同じ内容が直接描かれる。"""
	pytest.importorskip("PySide6")
	env = {k: v for k, v in os.environ.items() if k != "QT_QPA_PLATFORM"}
	env.update(PYTHONPATH=os.pathsep.join(sys.path), PYTHONIOENCODING="utf-8", QT_SCALE_FACTOR="1", QT_ENABLE_HIGHDPI_SCALING="0")
	run = subprocess.run([sys.executable, "-c", QT, os.path.dirname(__file__)], env=env, capture_output=True, text=True, encoding="utf-8", timeout=60)
	assert run.returncode == 0, run.stderr
	found = json.loads(run.stdout.splitlines()[-1])
	if found is None:
		pytest.skip("画面側の OpenGL を使えない")
	assert found == [0, 0], run.stderr
