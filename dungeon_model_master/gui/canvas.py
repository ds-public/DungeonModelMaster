"""プレビューの描画面。比較中は、変更前と変更後を左右に並べ、同じ操作で動かす。"""

import math
import sys
import time

import moderngl
import numpy as np
from dungeon_kit import animation as motion
from dungeon_kit.dungeon import SIDES, STEP, edge_key
from dungeon_kit.render import Renderer
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QImage, QOpenGLContext, QPainter, QPen, QPolygonF, QSurfaceFormat
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import QSizePolicy, QWidget

from .. import preview
from ..assets.store import Target
from ..errors import ToolError
from ..trial import NOT_WHOLE
from ..shape.effects import BACKGROUNDS, Effect
from ..shape.parts import Model, idle
from ..texture import images

GAP = 4
MOVE_TIME = 0.25
CLOSEST, ZOOM_STEP = 10.0, 1.2		# 拡大の上限と、ホイールの 1 目盛りの倍率
FARTHEST, BACK_STEP = 5.0, 0.5		# カメラを後ろへ下げる上限と、ホイールの 1 目盛りの長さ（m）
GRAB = 6		# 試し置きの範囲の外側でも、つかめる幅（画素）
SLIP = 4		# この距離（画素）を超えて動かすまでは、クリックとみなす
SAMPLE = 0.5		# 直接描くときに、処理時間を測る間隔（秒）
WALK = {Qt.Key.Key_W: 0, Qt.Key.Key_Up: 0, Qt.Key.Key_S: 180, Qt.Key.Key_Down: 180, Qt.Key.Key_Q: -90, Qt.Key.Key_E: 90}
TURN = {Qt.Key.Key_A: -90, Qt.Key.Key_Left: -90, Qt.Key.Key_D: 90, Qt.Key.Key_Right: 90}


def surface():
	"""画面に直接描くための設定。QApplication を作る前に呼ぶ。"""
	form = QSurfaceFormat()
	form.setVersion(3, 3)
	form.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
	QSurfaceFormat.setDefaultFormat(form)


def drawable():
	"""画面に直接描けるか。描けなければ、画像にしてから表示する。"""
	if QGuiApplication.platformName() in ("offscreen", "minimal"):
		return False
	context = QOpenGLContext()
	return context.create() and context.format().version() >= (3, 3)


def to_qimage(image):
	image = image.convert("RGB")
	return QImage(image.tobytes(), image.width, image.height, image.width * 3, QImage.Format.Format_RGB888).copy()


class Canvas(QWidget):
	"""画像を作る render を派生側で用意する。表示中のときだけ描き直す。"""

	status = Signal(str)

	def __init__(self, session, renderer):
		super().__init__()
		self.session, self.renderer = session, renderer
		self.pictures, self.error, self.dirty = [], "", True
		self.setMinimumSize(320, 240)
		self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
		self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
		self.grip = None

	def redraw(self):
		self.dirty = True
		self.update()

	def pane(self):
		"""1 枚の大きさ（画面の画素）。"""
		count = len(self.session.stores())
		return (self.width() - GAP * (count - 1)) / count, self.height()

	def paintEvent(self, event):
		if self.dirty:
			self.dirty = False
			self._render()
		painter = QPainter(self)
		painter.fillRect(self.rect(), QColor(18, 19, 22))
		w, h = self.pane()
		for i, picture in enumerate(self.pictures):
			area = QRectF(i * (w + GAP), 0, w, h)
			if isinstance(picture, QImage):
				self.place(painter, picture, area)
			else:
				self._message(painter, area, picture)
			if len(self.pictures) > 1:
				self._tag(painter, area, "変更前" if i == 0 else "変更後")
		self.overlay(painter)
		painter.end()

	def _render(self):
		ratio = self.devicePixelRatioF()
		w, h = self.pane()
		size = (max(1, round(w * ratio)), max(1, round(h * ratio)))
		start = time.perf_counter()
		self.pictures = []
		for i, store in enumerate(self.session.stores()):
			try:
				self.pictures.append(to_qimage(self.render(i, store, size)))
			except (ToolError, OSError, ValueError, KeyError) as e:
				self.pictures.append(self._failed(e))
		self.elapsed = (time.perf_counter() - start) * 1000
		self.status.emit(self.describe())

	def _failed(self, error):
		"""描けなかった理由の文。直った後に、描き直せるようにする。"""
		if not isinstance(error, ToolError):
			self.session.again()
			return f"表示できません: {error}"
		if len(self.session.stores()) == 1:
			self.session.again()
		return error.message

	def describe(self):
		return f"{self.elapsed:.0f} ms"

	def render(self, index, store, size):
		raise NotImplementedError

	def place(self, painter, picture, area):
		painter.drawImage(area, picture)

	def overlay(self, painter):
		pass

	def _message(self, painter, area, text):
		painter.setPen(QColor(190, 190, 190))
		painter.drawText(area.adjusted(24, 24, -24, -24), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, text)

	def _tag(self, painter, area, text):
		box = QRectF(area.left() + 10, 10, 64, 24)
		painter.fillRect(box, QColor(0, 0, 0, 170))
		painter.setPen(QColor(255, 255, 255))
		painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)

	def mousePressEvent(self, event):
		self.setFocus()
		self.grip = (event.button(), event.position())

	def mouseReleaseEvent(self, event):
		self.grip = None

	def mouseMoveEvent(self, event):
		if self.grip:
			button, last = self.grip
			self.grip = (button, event.position())
			moved = event.position() - last
			self.drag(button, moved.x(), moved.y())

	def drag(self, button, dx, dy):
		pass


class Screen(QOpenGLWidget):
	"""迷宮を直接描く面。描画の環境と描画先だけを持ち、描く内容と操作は view に任せる。

	手順の参考: DungeonFloorMaster dungeon_floor_master/gui/preview.py
	"""

	def __init__(self, view):
		super().__init__(view)
		self.view, self.renderer = view, None
		self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

	def initializeGL(self):
		self._close()
		try:
			self.renderer = Renderer((64, 64), context=moderngl.create_context(require=330))
		except Exception as e:
			# 環境によって、さまざまな例外になる。描いている間は部品を変えられないため、後で切り替える
			print(f"画面に直接描けないため、画像にして表示します: {e}", file=sys.stderr)
			QTimer.singleShot(0, self.view, self.view.give_up)
			return
		self.context().aboutToBeDestroyed.connect(self._lost)

	def _lost(self):
		self.makeCurrent()
		self._close()
		self.doneCurrent()

	def _close(self):
		if self.renderer:
			# 載せたものは、環境がなくなる前に手放す
			self.view.forget(self.renderer)
			self.renderer.close()
			self.renderer = None

	def paintGL(self):
		if self.renderer:
			self.view.paint_screen(self.renderer, self.defaultFramebufferObject())


class Layer(QWidget):
	"""直接描いた面の上に重ねる、小さな地図と、表示できない理由。"""

	def __init__(self, view):
		super().__init__(view)
		self.view, self.shown = view, None
		self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

	def show_state(self, state):
		"""内容が変わったときだけ描き直す。"""
		if state != self.shown:
			self.shown = state
			self.update()

	def paintEvent(self, event):
		painter = QPainter(self)
		for text in self.view.pictures:
			if isinstance(text, str):
				painter.fillRect(self.rect(), QColor(18, 19, 22))
				self.view._message(painter, QRectF(self.rect()), text)
		self.view.overlay(painter)
		painter.end()


class DungeonCanvas(Canvas):
	"""迷宮の中を歩く表示。画面に直接描く。比較中と、直接描けない環境では、画像にしてから表示する。

	拡大では、画像を引き伸ばさず、見える部分だけを画面の解像度で描き直す。
	操作の参考: DungeonFloorMaster dungeon_floor_master/gui/preview.py
	コミット: c13a12866c569982e6ba43c658326624b6e9e94d
	変更点: 歩く操作と見る操作だけを使う。比較中は、左右の表示を同じ倍率と位置にする。扉は、パーツのアニメーションの長さで開閉する。
	"""

	zoomed = Signal()		# 倍率か、カメラを下げた長さ
	scrolled = Signal()		# 拡大した画像の中の、表示する位置
	noted = Signal(list)		# 試し置きで気を付けること

	def __init__(self, session, renderer):
		super().__init__(session, renderer)
		self.scenes = {}
		self.swing, self.travel = {}, None
		self.clock = QTimer(self, timeout=self._tick, timerType=Qt.TimerType.PreciseTimer)
		self.instant = False
		# 100% の大きさ、倍率、表示する部分の左上（全体を 1 とする）、カメラを下げた長さ（m）
		self.canvas, self.zoom, self.corner, self.back = QSize(1, 1), 1.0, (0.0, 0.0), 0.0
		self.pressed = None		# 押した位置。動かし始めたら None
		self.hold = None		# 動かしている試し置きの、(始めの offset, 動かした画素)
		# 松明や草など、続けて再生するもの。paused は「アニメーション停止」、frozen は AI の作業中
		self.time, self.last, self.paused, self.frozen = 0.0, None, False, False
		self.player = QTimer(self, timeout=self._play, timerType=Qt.TimerType.PreciseTimer)
		self.elapsed, self.sampled = 0.0, 0.0		# 処理時間と、それを測った時刻
		self.screen, self.layer = (Screen(self), Layer(self)) if drawable() else (None, None)
		self._switch()

	@property
	def direct(self):
		"""画面に直接描くか。"""
		return self.screen is not None and len(self.session.stores()) == 1

	def _switch(self):
		"""描き方に合わせて、重ねる部品と、描き直す間隔を変える。"""
		for w in (self.screen, self.layer):
			if w:
				w.setVisible(self.direct)
		# 直接描くときは、画面の更新を待つ分だけ間が空くため、短くして取りこぼさない
		for timer in (self.clock, self.player):
			timer.setInterval(8 if self.direct else 16)

	def give_up(self):
		"""直接描くのをやめ、画像にして表示する。"""
		for w in (self.screen, self.layer):
			w.hide()
			w.deleteLater()
		self.screen = self.layer = None
		self.reload()

	def forget(self, renderer):
		"""renderer に載せたものを手放す。"""
		self.scenes = {k: s for k, s in self.scenes.items() if s.renderer is not renderer}

	def resizeEvent(self, event):
		super().resizeEvent(event)
		for w in (self.screen, self.layer):
			if w:
				w.setGeometry(self.rect())

	def redraw(self):
		if self.direct:
			self.screen.update()
		else:
			super().redraw()

	def paintEvent(self, event):
		if not self.direct:
			super().paintEvent(event)

	def paint_screen(self, renderer, output):
		"""画面に直接描く。output は、描画先の番号。"""
		if not self.direct:
			return
		ratio, began = self.devicePixelRatioF(), time.perf_counter()
		size = max(1, round(self.width() * ratio)), max(1, round(self.height() * ratio))
		try:
			self.pictures = [self.render(0, self.session.stores()[0], size, output)]
		except (ToolError, OSError, ValueError, KeyError) as e:
			self.pictures = [self._failed(e)]
		now = time.perf_counter()
		if now - self.sampled >= SAMPLE:
			# GPU が描き終わるまでを測る。待つと遅くなり得るため、表示を変えるときだけ行う
			renderer.ctx.finish()
			self.sampled = time.perf_counter()
			self.elapsed = (self.sampled - began) * 1000
		self.layer.show_state((self.pictures[0], self.session.view["map"], self._eye(), frozenset(self.closed_doors())))
		self.status.emit(self.describe())

	def reload(self):
		self.scenes = {}
		self._switch()
		# 比較の始まりと終わりで、1 枚の大きさが変わる
		self.scroll_to()
		self.redraw()

	def refresh_airs(self):
		"""環境だけを読み直す。最初の変更で下書きに移っても、パーツは読み直さない。"""
		for scene in self.scenes.values():
			scene.store = self.session.store if len(self.scenes) == 1 and not self.session.comparison else scene.store
			scene.forget_airs()
		self.redraw()

	def stop(self):
		"""動きを打ち切り、最後の状態にする。"""
		self.clock.stop()
		self.swing, self.travel = {}, None
		self.redraw()

	def playing(self):
		return not self.paused and not self.frozen and self.isVisible() and any(s.playing for s in self.scenes.values())

	def _play(self):
		"""動くものがある間だけ、時刻を進めて描き直す。"""
		if not self.playing():
			self.player.stop()
			self.last = None
			return
		now = time.monotonic()
		# 画面が長く止まった後に、動きが飛ばないようにする
		self.time += min(now - (self.last or now), 0.2)
		self.last = now
		self.redraw()

	def set_paused(self, on):
		self.paused = on
		self.redraw()

	@property
	def grid(self):
		return preview.MAPS[self.session.view["map"]].grid

	def where(self):
		"""(マス, 向き, 上下)。マップにない位置なら開始位置に戻す。"""
		cell, yaw, pitch = preview.camera_state(self.session.view)
		if tuple(cell) not in self.grid.cells:
			self.session.view["camera"].pop("cell", None)
			cell, yaw, pitch = preview.camera_state(self.session.view)
		return tuple(cell), yaw, pitch

	def facing(self):
		return round(self.where()[1] / 90) * 90

	def scene(self, store):
		name = self.session.view["set"]
		if name is None:
			raise ToolError("empty", "セットがありません。AI に作成を依頼してください")
		key, renderer = str(store.root), self.direct and self.screen.renderer or self.renderer
		# 載せたものは、ほかの描画の環境では使えない
		if key not in self.scenes or self.scenes[key].renderer is not renderer:
			self.scenes[key] = preview.Scene(store, name, renderer)
		return self.scenes[key]

	def render(self, index, store, size, output=None):
		scene = self.scene(store)
		scene.renderer.resize(size)
		image = scene.draw(self.session.view, self._openness(scene), self._eye(), self.time, self.part(), self.back, output)
		self.triangles = scene.triangles
		if index == len(self.session.stores()) - 1:
			self.noted.emit([text for _, text in scene.notes(self.session.view)])
		if self.playing() and not self.player.isActive():
			self.player.start()
		return image

	def describe(self):
		cell, yaw, _ = self.where()
		text = f"{preview.MAPS[self.session.view['map']].title}  {cell[0]},{cell[1]}  {'北東南西'[round(yaw / 90) % 4]}向き"
		if self.paused and any(s.playing for s in self.scenes.values()):
			text += "  |  アニメーションを停止中"
		notes = [w["message"] for s in self.scenes.values() for w in s.warnings]
		return "  |  ".join([text, f"三角形 {getattr(self, 'triangles', 0):,}", f"{self.elapsed:.0f} ms", *notes[:1]])

	def _eye(self):
		if self.travel:
			start, end, began = self.travel
			t = min(1.0, (time.monotonic() - began) / MOVE_TIME)
			t = t * t * (3 - 2 * t)
			return tuple(tuple(a + (b - a) * t for a, b in zip(x, y)) if isinstance(x, tuple) else x + (y - x) * t for x, y in zip(start, end))
		return self.where()

	def _openness(self, scene):
		out = {}
		for item in scene.doors or ():
			if item.door in self.swing:
				opening, began, cell = self.swing[item.door]
				side = scene.side(item, cell)
				t = min(1.0, (time.monotonic() - began) / (scene.opening(item.part, side < 0) or {"duration": 0.01})["duration"])
				out[item.door] = side * (t if opening else 1 - t)
		return out

	def _tick(self):
		now = time.monotonic()
		if self.travel and now - self.travel[2] >= MOVE_TIME:
			self.travel = None
		lengths = {i.door: (s.opening(i.part, s.side(i, self.swing[i.door][2]) < 0) or {"duration": 0.0})["duration"] for s in self.scenes.values() for i in s.doors or () if i.door in self.swing}
		self.swing = {d: v for d, v in self.swing.items() if now - v[1] < lengths.get(d, 0)}
		if not self.travel and not self.swing:
			self.clock.stop()
		self.redraw()

	def _go(self, cell, yaw, pitch):
		start = self._eye()
		camera = self.session.view["camera"]
		camera.update(cell=list(cell), yaw=round((yaw + 180) % 360 - 180, 2), pitch=round(pitch, 2))
		if not self.instant:
			# 近い方へ回る
			b = start[1] + (camera["yaw"] - start[1] + 180) % 360 - 180
			self.travel = (start, (tuple(cell), b, camera["pitch"]), time.monotonic())
			self.clock.start()
		self.session.changed("camera")

	#-----------------------------------------------------------
	# 試し置き

	def try_out(self, target, on=None):
		"""置物を 1 つ、視点の前に置く。見える場所がなければ、視点を動かす。target は「種類/名前」。"""
		self.stop()
		self.magnify(1.0)
		self.retreat(0.0)
		w, h = self.extent()
		value, stand, whole = self.scene(self.session.stores()[-1]).locate(preview.check_view({k: v for k, v in self.session.view.items() if v is not None and k != "trial"}, "表示設定"), target, w / h, on)
		self.session.set("trial", value)
		if stand:
			self._go(*stand)
		if not whole:
			self.session.notice.emit(NOT_WHOLE)

	def _spot(self, pos):
		"""画面の位置を、画像の全体の中央を 0、端を 1 とした位置にする。"""
		(w, h), (x, y) = self.extent(), self.offset()
		return np.array([(pos.x() % (self.pane()[0] + GAP) + x) / w * 2 - 1, 1 - (pos.y() + y) / h * 2])

	def _aim(self):
		"""試し置きを描いた場面と視点。なければ None。"""
		scene = self.scenes.get(str(self.session.stores()[-1].root))
		if scene is None or not scene.placed or not self.session.view.get("trial"):
			return None
		w, h = self.extent()
		return scene, scene.eye(self.session.view, w / h, self.back, self._eye())

	def _grab(self, pos):
		"""置物の上で押したら、動かし始める。"""
		aim = None if self.travel else self._aim()
		if aim and aim[0].holding(self.session.view, aim[1], self._spot(pos), np.divide(GRAB * 2, self.extent())):
			self.hold = list(self.session.view["trial"]["offset"]), [0.0, 0.0]

	def _slide(self, dx, dy):
		start, moved = self.hold
		moved[0] += dx
		moved[1] += dy
		aim, (w, h) = self._aim(), self.extent()
		if aim:
			self.setCursor(Qt.CursorShape.SizeAllCursor)
			view = self.session.view
			self.session.set("trial.offset", aim[0].dragged(view, aim[1], start, view["trial"]["offset"], np.array([moved[0] / w * 2, -moved[1] / h * 2])))

	#-----------------------------------------------------------
	# 拡大

	def extent(self):
		"""拡大した 1 枚の (幅, 高さ)。"""
		count = len(self.session.stores())
		return (self.canvas.width() - GAP * (count - 1)) / count * self.zoom, self.canvas.height() * self.zoom

	def room(self):
		"""スクロールできる (横, 縦) の長さ。"""
		return tuple(max(0.0, e - p) for e, p in zip(self.extent(), self.pane()))

	def offset(self):
		"""拡大した画像の左上から見た、表示する部分の位置。"""
		return tuple(c * e for c, e in zip(self.corner, self.extent()))

	def part(self):
		"""表示する部分の (左, 上, 幅, 高さ)。画像の全体を 1 とする。全体を表示していれば None。"""
		if self.zoom == 1:
			return None
		return *self.corner, *(p / e for p, e in zip(self.pane(), self.extent()))

	def scroll_to(self, x=None, y=None):
		"""表示する部分を動かす。画像の端で止める。"""
		at = (min(max(o if v is None else v, 0.0), r) for v, o, r in zip((x, y), self.offset(), self.room()))
		self.corner = tuple(a / max(1.0, e) for a, e in zip(at, self.extent()))
		self.redraw()
		self.scrolled.emit()

	def magnify(self, zoom, pos=QPointF(0, 0)):
		"""pos にあるものを動かさずに、倍率を変える。"""
		zoom = min(CLOSEST, max(1.0, zoom))
		if zoom == self.zoom:
			return
		# 比較中は、マウスのある側の左上から数える
		spot = pos.x() % (self.pane()[0] + GAP), pos.y()
		at = [o + p for o, p in zip(self.offset(), spot)]
		rate, self.zoom = zoom / self.zoom, zoom
		# スクロールバーの出し入れで表示範囲の大きさが変わるため、その後で位置を決める
		self.zoomed.emit()
		self.scroll_to(*(a * rate - p for a, p in zip(at, spot)))

	def retreat(self, back):
		"""カメラを、視線の反対へ back（m）だけ下げる。向きは変えない。"""
		back = min(FARTHEST, max(0.0, round(back, 3)))
		if back != self.back:
			self.back = back
			self.zoomed.emit()
			self.redraw()

	#-----------------------------------------------------------
	# 移動

	def walk(self, turn):
		"""歩く。見回していた視線は、正面に戻す。閉じた扉へ前進すると扉を開け、開ききるまでは進まない。"""
		if self.travel:
			return
		(c, r), yaw, pitch = self.where()
		facing = self.facing()
		side = SIDES[round((facing + turn) / 90) % 4]
		door, closed = edge_key(c, r, side), self.closed_doors()
		if turn == 0 and door in self.swing:
			return
		if turn == 0 and door in closed:
			self._swing({door: (c, r, side)}, True)
		elif self.grid.passable(c, r, side, closed):
			self._go((c + STEP[side][0], r + STEP[side][1]), facing, 0.0)
			self._shut()
			return
		elif door in closed:
			self.session.notice.emit("扉が閉じています。扉の方を向いて前進すると、開きます")
		if pitch or (yaw - facing) % 360:
			self._go((c, r), facing, 0.0)

	def turn(self, angle):
		if not self.travel:
			cell, _, pitch = self.where()
			self._go(cell, self.facing() + angle, pitch)

	def face(self):
		"""視線を正面に戻す。"""
		self._go(self.where()[0], self.facing(), 0.0)

	def doors(self):
		return {k for k, kind in self.grid.edges.items() if kind == "door"}

	def closed_doors(self):
		if self.session.view["layout"]["doorsOpen"]:
			return set()
		return self.doors() - set(preview.door_places(self.session.view["openDoors"]))

	def _swing(self, doors, opening):
		"""扉を開けるか閉じて、記録する。doors は、境界 → 開けたマスと方角。"""
		opened = {k: v for k, v in preview.door_places(self.session.view["openDoors"]).items() if k not in doors} | (doors if opening else {})
		self.session.view["openDoors"] = [",".join(map(str, v)) for v in sorted(opened.values())]
		if not self.instant and not self.session.view["layout"]["doorsOpen"]:
			self.swing.update((d, (opening, time.monotonic(), place[:2])) for d, place in doors.items())
			self.clock.start()
		self.session.changed("openDoors")

	def _shut(self):
		"""離れた扉を閉じる。今のマスに面する扉は、振り返って見られるよう、開いたままにする。"""
		cell = self.where()[0]
		near = {edge_key(*cell, s) for s in SIDES}
		away = {k: v for k, v in preview.door_places(self.session.view["openDoors"]).items() if k not in near}
		if away:
			self._swing(away, False)

	#-----------------------------------------------------------
	# 入力

	def keyPressEvent(self, event):
		key = event.key()
		if event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
			super().keyPressEvent(event)
		elif key in WALK:
			self.walk(WALK[key])
		elif key in TURN:
			self.turn(TURN[key])
		elif key == Qt.Key.Key_R:
			if not event.isAutoRepeat():
				self.face()
		else:
			super().keyPressEvent(event)

	def mousePressEvent(self, event):
		self.setFocus()
		# AI の作業が始まって、離したことが届かなかったボタンは忘れる
		if self.grip is None or not event.buttons() & self.grip[0]:
			self.grip, self.pressed, self.hold = (event.button(), event.position()), event.position(), None
			if event.button() == Qt.MouseButton.LeftButton:
				self._grab(event.position())

	def mouseReleaseEvent(self, event):
		if self.grip and event.button() == self.grip[0]:
			clicked, self.grip, self.pressed, self.hold = self.pressed is not None, None, None, None
			self.unsetCursor()
			if clicked and event.button() == Qt.MouseButton.MiddleButton:
				self.recover()

	def mouseMoveEvent(self, event):
		if self.grip is None or not event.buttons() & self.grip[0]:
			return
		if self.pressed is not None:
			if (event.position() - self.pressed).manhattanLength() < SLIP:
				return
			self.pressed = None
		super().mouseMoveEvent(event)

	def recover(self):
		"""拡大を 100% に、下げたカメラを元の位置に戻す。どちらもしていなければ、視線を正面に戻す。"""
		if self.zoom == 1 and not self.back:
			self.face()
		else:
			self.magnify(1.0)
			self.retreat(0.0)

	def wheelEvent(self, event):
		"""拡大、縮小する。100% より小さくする代わりに、カメラを後ろへ下げる。"""
		steps = event.angleDelta().y() / 120
		if self.back or self.zoom == 1 and steps < 0:
			self.retreat(self.back - steps * BACK_STEP)
		else:
			self.magnify(self.zoom * ZOOM_STEP ** steps, event.position())

	def drag(self, button, dx, dy):
		"""右ドラッグで見回す。拡大している間は、右と中のドラッグで見える所を動かすため、左ドラッグで見回す。試し置きの上で左ボタンを押したときは、それを動かす。"""
		if self.hold:
			self._slide(dx, dy)
			return
		if button != (Qt.MouseButton.LeftButton if self.zoom > 1 else Qt.MouseButton.RightButton):
			if button != Qt.MouseButton.LeftButton and any(self.room()):
				self.setCursor(Qt.CursorShape.ClosedHandCursor)
				x, y = self.offset()
				self.scroll_to(x - dx, y - dy)
			return
		if self.travel:
			return
		_, yaw, pitch = self.where()
		# 拡大していても、見えているものの動く速さを変えない
		camera, step = self.session.view["camera"], 0.25 / self.zoom
		camera["yaw"] = round((yaw + dx * step + 180) % 360 - 180, 3)
		camera["pitch"] = round(min(85.0, max(-85.0, pitch - dy * step)), 3)
		self.session.changed("camera")

	def overlay(self, painter):
		"""現在地と向きを示す小さな地図。"""
		grid = self.grid
		rows = [r for _, r in grid.cells]
		cols = [c for c, _ in grid.cells]
		size = min(18.0, 150 / (max(max(rows), max(cols)) + 1))
		left, top = self.width() - (max(cols) + 1) * size - 18, 18
		painter.setRenderHint(QPainter.RenderHint.Antialiasing)
		painter.fillRect(QRectF(left - 8, top - 8, (max(cols) + 1) * size + 16, (max(rows) + 1) * size + 16), QColor(0, 0, 0, 150))
		closed = self.closed_doors()
		for c, r in grid.cells:
			color = QColor(45, 48, 54) if (c, r) in grid.blocked else QColor(92, 96, 104)
			painter.fillRect(QRectF(left + c * size, top + r * size, size, size), color)
		for c, r in grid.cells:
			x, y = left + c * size, top + r * size
			lines = {"N": ((x, y), (x + size, y)), "S": ((x, y + size), (x + size, y + size)), "W": ((x, y), (x, y + size)), "E": ((x + size, y), (x + size, y + size))}
			for side, (a, b) in lines.items():
				kind = grid.edge(c, r, side)
				if kind in ("wall", "door", "arch"):
					color = {"wall": QColor(235, 235, 235), "arch": QColor(120, 170, 220), "door": QColor(230, 150, 70) if edge_key(c, r, side) in closed else QColor(120, 200, 120)}[kind]
					painter.setPen(QPen(color, 2))
					painter.drawLine(QPointF(*a), QPointF(*b))
		(c, r), yaw, _ = self._eye()
		center = QPointF(left + (c + 0.5) * size, top + (r + 0.5) * size)
		a = math.radians(yaw)
		points = [QPointF(center.x() + math.sin(a + o) * size * k, center.y() - math.cos(a + o) * size * k) for o, k in ((0, 0.42), (2.5, 0.36), (-2.5, 0.36))]
		painter.setPen(Qt.PenStyle.NoPen)
		painter.setBrush(QColor(255, 210, 90))
		painter.drawPolygon(QPolygonF(points))


class PartCanvas(Canvas):
	"""パーツを周りから見る表示。アニメーションの再生にも使う。

	左ドラッグで回し、右か中のドラッグで上下左右に動かす。ホイールで拡大し、ホイールのクリックで、すべて初めに戻す。
	"""

	def __init__(self, session, renderer):
		super().__init__(session, renderer)
		self.models = {}
		self.options = {"normal": True, "wire": False, "grid": True, "sharp": False, "exported": False, "mounts": True}
		self.animation, self.time = None, 0.0
		self.behavior, self.background = None, "dark"
		self.target = None
		self.pressed = None		# ホイールのボタンを押した位置。動かし始めたら None
		self.reset()

	def reset(self):
		self.yaw, self.pitch, self.zoom, self.shift = 30.0, None, 1.0, [0.0, 0.0]
		self.redraw()

	def show_target(self, target, animation=None):
		if target != self.target:
			self.reset()
		self.target, self.animation, self.time = target, animation, 0.0
		self.reload()

	def reload(self):
		self.models = {}
		self.redraw()

	def option(self, key, value):
		self.options[key] = value
		if key == "exported":
			self.models = {}
		self.redraw()

	def render(self, index, store, size):
		if self.target is None:
			raise ToolError("empty", "左の一覧からパーツを選んでください")
		key = str(store.root)
		if key not in self.models:
			if self.target.kind == "particles":
				self.models[key] = Effect(self.renderer, store, self.target)
			elif self.options["exported"]:
				self.models[key] = Model.from_output(self.renderer, self.session.store.root / "output" / self.target.set, self.target.name)
			else:
				self.models[key] = Model.from_store(self.renderer, store, self.target)
		model = self.models[key]
		if self.pitch is None:
			self.pitch = model.pitch
		self.renderer.resize(size)
		change = None
		if self.animation and store.exists(self.animation):
			action = self.animation.format.fill(store.load(self.animation))
			change = motion.pose({**action, "loop": False}, min(self.time, action["duration"]))
		elif self.target.kind == "parts" and (action := idle(store, self.target)):
			change = motion.pose(action, self.time)
		o = self.options
		if isinstance(model, Effect):
			# 比較中に、片方にしかない挙動を選んでも表示できるようにする
			names = [b["name"] for b in model.value["behaviors"]]
			model.behavior = self.behavior if self.behavior in names else names[0]
			return model.draw(self.yaw, self.pitch, self.zoom, self.shift, sharp=o["sharp"], grid=o["grid"], time=self.time, background=BACKGROUNDS[self.background])
		return model.draw(self.yaw, self.pitch, self.zoom, self.shift, o["normal"], o["sharp"], o["wire"], o["grid"], change, self.time)

	def overlay(self, painter):
		"""パーツの取り付け位置を、印と名前で示す。"""
		if not self.options["mounts"] or self.animation or self.target is None or self.target.kind != "parts":
			return
		w, h = self.pane()
		for i, (store, picture) in enumerate(zip(self.session.stores(), self.pictures)):
			model = self.models.get(str(store.root))
			if not isinstance(picture, QImage) or model is None or model.camera is None or not store.exists(self.target):
				continue
			matrix = model.camera.matrix(w / h)
			for mount in store.load(self.target).get("mounts", []):
				x, y, _, depth = matrix @ np.array([*mount.get("position", [0, 0, 0]), 1.0])
				if depth > 0:
					at = QPointF(i * (w + GAP) + (x / depth + 1) / 2 * w, (1 - y / depth) / 2 * h)
					self._pin(painter, at, mount.get("name") or mount["id"])

	def _pin(self, painter, at, text):
		painter.setRenderHint(QPainter.RenderHint.Antialiasing)
		painter.setBrush(Qt.BrushStyle.NoBrush)
		for width, color in ((4, QColor(0, 0, 0, 180)), (2, QColor(255, 210, 80))):
			painter.setPen(QPen(color, width))
			painter.drawEllipse(at, 6, 6)
			painter.drawLine(at - QPointF(10, 0), at + QPointF(10, 0))
			painter.drawLine(at - QPointF(0, 10), at + QPointF(0, 10))
		box = QRectF(painter.fontMetrics().boundingRect(text)).adjusted(-5, -3, 5, 3)
		box.moveTopLeft(at + QPointF(12, 6))
		painter.fillRect(box, QColor(0, 0, 0, 170))
		painter.setPen(QColor(255, 225, 140))
		painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)

	def describe(self):
		model = next(reversed(self.models.values()), None)
		if model is None or self.target is None:
			return ""
		w, h, d = model.high - model.low
		if isinstance(model, Effect):
			return f"幅 {w:.2f} × 高さ {h:.2f} × 奥行き {d:.2f} m  |  粒子 {model.count} 個  |  {self.elapsed:.0f} ms"
		return f"幅 {w:.2f} × 高さ {h:.2f} × 奥行き {d:.2f} m  |  三角形 {model.triangles:,}  |  {self.elapsed:.0f} ms"

	def mousePressEvent(self, event):
		super().mousePressEvent(event)
		self.pressed = event.position() if event.button() == Qt.MouseButton.MiddleButton else None

	def mouseMoveEvent(self, event):
		if self.pressed is not None:
			if (event.position() - self.pressed).manhattanLength() < SLIP:
				return
			self.pressed = None
		super().mouseMoveEvent(event)

	def mouseReleaseEvent(self, event):
		super().mouseReleaseEvent(event)
		if self.pressed is not None and event.button() == Qt.MouseButton.MiddleButton:
			self.reset()
		self.pressed = None

	def drag(self, button, dx, dy):
		if self.pitch is None:
			return
		if button == Qt.MouseButton.LeftButton:
			self.yaw = (self.yaw - dx * 0.5) % 360
			self.pitch = min(89.0, max(-89.0, self.pitch + dy * 0.5))
		elif button in (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton):
			model = next(iter(self.models.values()), None)
			if model is None:
				return
			scale = 2 * model.radius / self.height() / self.zoom
			self.shift[0] += dx * scale
			self.shift[1] -= dy * scale
		self.redraw()

	def wheelEvent(self, event):
		self.zoom = float(np.clip(self.zoom * 1.0015 ** event.angleDelta().y(), 0.3, 12))
		self.redraw()

	def mouseDoubleClickEvent(self, event):
		if event.button() == Qt.MouseButton.LeftButton:
			self.reset()
		else:
			# 続けて押しただけでも届く。右ドラッグをやり直したときに、位置を戻さない
			self.mousePressEvent(event)


class TextureCanvas(Canvas):
	"""テクスチャの表示。画素の形を確かめられるよう、拡大はぼかさない。"""

	def __init__(self, session, renderer):
		super().__init__(session, renderer)
		self.target, self.layer, self.variant, self.tile = None, "color", None, False
		self.reset()

	def reset(self):
		self.zoom, self.shift = 1.0, QPointF(0, 0)
		self.update()

	def show_target(self, target):
		if target != self.target:
			self.variant = None
			self.reset()
		self.target = target
		self.redraw()

	reload = Canvas.redraw

	def option(self, key, value):
		setattr(self, key, value)
		self.redraw()

	def variants(self):
		if self.target is None or not self.session.store.exists(self.target):
			return []
		return [v["name"] for v in self.target.format.fill(self.session.store.load(self.target))["variants"]]

	def render(self, index, store, size):
		if self.target is None:
			raise ToolError("empty", "左の一覧からテクスチャを選んでください")
		self.size_text = self.target.format.fill(store.load(self.target))
		count = 2 if self.tile else 1
		return images.view(store, self.target, self.layer, self.variant, (count, count), max(self.size_text["pixels"]) * count)

	def describe(self):
		value = getattr(self, "size_text", None)
		if value is None or self.target is None:
			return ""
		return f"{value['pixels'][0]}×{value['pixels'][1]} 画素  |  {value['size'][0]:g} × {value['size'][1]:g} m  |  {self.zoom * 100:.0f} %"

	def place(self, painter, picture, area):
		fit = min(area.width() / picture.width(), area.height() / picture.height()) * 0.96 * self.zoom
		w, h = picture.width() * fit, picture.height() * fit
		painter.save()
		painter.setClipRect(area)
		painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, fit < 1)
		painter.drawImage(QRectF(area.center().x() - w / 2 + self.shift.x(), area.center().y() - h / 2 + self.shift.y(), w, h), picture)
		painter.restore()

	def drag(self, button, dx, dy):
		self.shift += QPointF(dx, dy)
		self.update()

	def wheelEvent(self, event):
		new = float(np.clip(self.zoom * 1.0015 ** event.angleDelta().y(), 0.2, 40))
		self.shift *= new / self.zoom
		self.zoom = new
		self.update()
		self.status.emit(self.describe())

	def mouseDoubleClickEvent(self, event):
		self.reset()


def thumbnail(renderer, store, target, size=72):
	"""一覧に出す縮小画像。作れない場合は None。"""
	try:
		if target.kind == "textures":
			return to_qimage(images.view(store, target, "color", limit=size))
		if target.kind == "animations":
			target = Target(target.set, "parts", store.load(target)["target"])
		renderer.resize((size, size))
		if target.kind == "particles":
			return to_qimage(Effect(renderer, store, target).draw(30, 10, time=1.0, background=BACKGROUNDS["dark"]))
		model = Model.from_store(renderer, store, target)
		return to_qimage(model.draw(30, model.pitch))
	except (ToolError, OSError, ValueError, KeyError):
		return None
