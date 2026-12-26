"""メイン画面と、AI の作業中に操作を止める覆い。"""

import datetime
import time
from pathlib import Path

from dungeon_kit.render import Renderer
from PySide6.QtCore import QEvent, QObject, QSignalBlocker, Qt, QTimer, QUrl
from PySide6.QtGui import QActionGroup, QColor, QDesktopServices, QPainter
from PySide6.QtWidgets import QAbstractButton, QApplication, QCheckBox, QComboBox, QHBoxLayout, QLabel, QMainWindow, QMessageBox, QPushButton, QSlider, QSplitter, QStackedWidget, QTabWidget, QVBoxLayout, QWidget

from .. import preview
from ..assets import about, gathering
from ..assets.store import Target, parse_target
from ..errors import ToolError
from ..shape.parts import lively
from . import placement, sets, start, theme, tips
from .canvas import DungeonCanvas, PartCanvas, TextureCanvas
from .controls import ControlDialog
from .environments import EnvironmentPanel
from .help import AboutDialog, ROOT
from .panels import AssetList, HistoryDialog, MapPanel, PreviewDialog, TIMES, scroll
from .properties import PropertyPanel
from .qt_dialogs import FileDialog
from .session import BACKUPS
from .stage import Flow, Stage
from .tips import Tips
from .trial import TrialBox, reflected

STALE = 600
BLOCKED = {
	QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease, QEvent.Type.MouseButtonDblClick, QEvent.Type.MouseMove, QEvent.Type.Wheel, QEvent.Type.KeyPress, QEvent.Type.KeyRelease,
	QEvent.Type.ShortcutOverride, QEvent.Type.Shortcut, QEvent.Type.ContextMenu, QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop, QEvent.Type.InputMethod,
	QEvent.Type.TouchBegin, QEvent.Type.TouchUpdate, QEvent.Type.TouchEnd, QEvent.Type.TabletPress, QEvent.Type.TabletMove, QEvent.Type.TabletRelease,
}


class Guard(QObject):
	"""作業中は、許した部品のほかへの入力をすべて捨てる。"""

	def __init__(self, allowed):
		super().__init__()
		self.allowed, self.active = allowed, False

	def eventFilter(self, target, event):
		if not self.active or event.type() not in BLOCKED:
			return False
		# ショートカットは部品以外に届く。マウスとキーは、窓を経て部品に届いた時点で止める
		if event.type() == QEvent.Type.Shortcut:
			return True
		return isinstance(target, QWidget) and target not in self.allowed


class Overlay(QWidget):
	"""画面全体を暗くし、作業中であることを示す。"""

	def __init__(self, parent, release):
		super().__init__(parent)
		self.title = QLabel("作業中", alignment=Qt.AlignmentFlag.AlignCenter)
		self.title.setStyleSheet("font-size: 40px; font-weight: bold; color: white;")
		self.text = QLabel("", alignment=Qt.AlignmentFlag.AlignCenter, wordWrap=True)
		self.text.setStyleSheet("font-size: 18px; color: white;")
		self.elapsed = QLabel("", alignment=Qt.AlignmentFlag.AlignCenter, wordWrap=True)
		self.elapsed.setStyleSheet("font-size: 14px; color: #CCCCCC;")
		self.ask = QPushButton("強制解除", clicked=lambda: self._confirm(True))
		self.yes = QPushButton("解除する", clicked=release)
		self.no = QPushButton("やめる", clicked=lambda: self._confirm(False))
		line = QHBoxLayout()
		line.addStretch()
		for w in (self.ask, self.yes, self.no):
			w.setMinimumSize(120, 34)
			w.setFocusPolicy(Qt.FocusPolicy.NoFocus)
			line.addWidget(w)
		line.addStretch()
		box = QVBoxLayout(self)
		box.addStretch()
		for w in (self.title, self.text, self.elapsed):
			box.addWidget(w)
		box.addSpacing(24)
		box.addLayout(line)
		box.addStretch()
		self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
		self.work, self.confirming = None, False
		self.clock = QTimer(self, interval=500, timeout=self.refresh)
		self.hide()

	def paintEvent(self, event):
		QPainter(self).fillRect(self.rect(), QColor(0, 0, 0, 185))

	def start(self, work=None, text=""):
		"""work は AI の作業状態。GUI 自身の処理を待つときは text だけを渡す。"""
		if not self.isVisible():
			self.confirming = False
		self.work = work
		self.title.setText("作業中" if work else "お待ちください")
		self.text.setText(work["text"] if work else text)
		self.setGeometry(self.parentWidget().rect())
		self.show()
		self.raise_()
		self.setFocus()
		self.clock.start()
		self.refresh()

	def stop(self):
		self.clock.stop()
		self.hide()

	def _confirm(self, on):
		self.confirming = on
		self.refresh()

	def refresh(self):
		self.ask.setVisible(self.work is not None and not self.confirming)
		self.yes.setVisible(self.work is not None and self.confirming)
		self.no.setVisible(self.work is not None and self.confirming)
		if self.work is None:
			self.elapsed.setText("")
			return
		now = datetime.datetime.now().astimezone()
		def since(key):
			try:
				return max(0, int((now - datetime.datetime.fromisoformat(self.work[key])).total_seconds()))
			except (KeyError, ValueError, TypeError):
				return 0
		spent, quiet = since("started"), since("updated")
		text = f"経過 {spent // 60} 分 {spent % 60:02d} 秒"
		self.stale = quiet >= STALE
		if self.confirming:
			text = "AI の作業がまだ続いている場合、解除すると、AI は次の変更で止まります。\n解除しますか？"
		elif self.stale:
			text += f"\n最後の変更から {quiet // 60} 分が過ぎています。AI が止まっている場合は、強制解除してください。"
		self.elapsed.setText(text)
		self.elapsed.setStyleSheet(f"font-size: 14px; color: {'#FFC860' if self.stale or self.confirming else '#CCCCCC'};")
		self.ask.setStyleSheet("background: #C86414; color: white; font-weight: bold;" if self.stale else "")


class AssetView(QWidget):
	"""選択中のアセットの種類に合わせて、表示と操作を切り替える。"""

	def __init__(self, session, renderer):
		super().__init__()
		self.session = session
		self.part, self.texture = PartCanvas(session, renderer), TextureCanvas(session, renderer)
		self.stack = QStackedWidget()
		self.stack.addWidget(self.part)
		self.stack.addWidget(self.texture)
		self.part_bar, self.texture_bar, self.play_bar, self.particle_bar = QWidget(), QWidget(), QWidget(), QWidget()
		self.solid = []
		line = self._line(self.part_bar)
		for key, text in (("normal", "法線マップ"), ("grid", "格子"), ("wire", "線画"), ("sharp", "くっきり"), ("exported", "書き出したモデルを表示"), ("mounts", "取り付け位置")):
			box = QCheckBox(text, checked=self.part.options[key])
			box.toggled.connect(lambda v, key=key: self.part.option(key, v))
			line.addWidget(box)
			if key in ("normal", "wire", "exported"):
				self.solid.append(box)
		self.pins = box
		self.flow = QCheckBox("動かす", checked=True)
		line.addWidget(self.flow)
		line.addWidget(QPushButton("向きを戻す", clicked=self.part.reset))
		line.addStretch()
		line = self._line(self.texture_bar)
		self.layer = layer = QComboBox()
		for key, text in (("color", "色"), ("normal", "法線"), ("height", "高さ"), ("lit", "光を当てた見え方")):
			layer.addItem(text, key)
		layer.currentIndexChanged.connect(lambda _: self.texture.option("layer", layer.currentData()))
		self.variant = QComboBox()
		self.variant.activated.connect(lambda _: self.texture.option("variant", self.variant.currentData()))
		tile = QCheckBox("2×2 に並べる")
		tile.toggled.connect(lambda v: self.texture.option("tile", v))
		for w in (QLabel("表示"), layer, QLabel("絵柄"), self.variant, tile, QPushButton("大きさを戻す", clicked=self.texture.reset)):
			line.addWidget(w)
		line.addStretch()
		line = self._line(self.play_bar)
		self.play = QPushButton("再生", checkable=True)
		self.play.toggled.connect(self._play)
		self.time = QSlider(Qt.Orientation.Horizontal, minimum=0, maximum=1000)
		self.time.valueChanged.connect(self._seek)
		self.label = QLabel("0.00 秒")
		self.label.setMinimumWidth(110)
		for w, stretch in ((self.play, 0), (self.time, 1), (self.label, 0)):
			line.addWidget(w, stretch)
		self.clock = QTimer(self, interval=16, timeout=self._tick)
		line = self._line(self.particle_bar)
		self.behavior = QComboBox()
		self.behavior.activated.connect(lambda _: self._particle("behavior", self.behavior.currentData()))
		self.shade = shade = QComboBox()
		for key, text in (("dark", "暗い"), ("gray", "灰色"), ("light", "明るい")):
			shade.addItem(text, key)
		shade.currentIndexChanged.connect(lambda _: self._particle("background", shade.currentData()))
		for w in (QLabel("挙動"), self.behavior, QLabel("背景"), shade):
			line.addWidget(w)
		line.addStretch()
		# パーティクル、流れる絵、既定の動きは終わりがないため、表示している間は動かし続ける
		self.frozen, self.last = False, None
		self.stream = QTimer(self, interval=33, timeout=self._flow)
		box = QVBoxLayout(self)
		box.setContentsMargins(0, 0, 0, 0)
		box.setSpacing(0)
		for w in (self.part_bar, self.texture_bar, self.particle_bar):
			box.addWidget(w)
		box.addWidget(self.stack, 1)
		box.addWidget(self.play_bar)
		self.duration, self.loop, self.ticked = 1.0, False, None
		tips.describe(self, tips.VIEW, fields=tips.VIEW_FIELDS)
		session.selected.connect(lambda _: (self.load(), self._begin()))
		session.reloaded.connect(self.load)
		session.comparisonChanged.connect(self.load)
		session.amended.connect(lambda _: (self.load(), self._begin()))
		session.relabeled.connect(lambda _: self._pins())
		self.load()

	def _line(self, widget):
		line = QHBoxLayout(widget)
		line.setContentsMargins(8, 5, 8, 5)
		line.setSpacing(12)
		return line

	def load(self):
		target = self.session.target()
		kind = target.kind if target else "parts"
		self.texture_bar.setVisible(kind == "textures")
		self.part_bar.setVisible(kind != "textures")
		self.play_bar.setVisible(kind == "animations")
		self.particle_bar.setVisible(kind == "particles")
		for box in self.solid:
			box.setVisible(kind != "particles")
		self._pins()
		self.last = None
		moving = kind == "particles" or kind == "parts" and target is not None and self._lively(target)
		self.flow.setVisible(moving)
		self.stream.start() if moving else self.stream.stop()
		# 選んだままの読み直しでは、再生を続ける
		going = (self.part.time, self.play.isChecked()) if kind == "animations" and target == self.part.animation else (0.0, False)
		self.play.setChecked(False)
		self.stack.setCurrentWidget(self.texture if kind == "textures" else self.part)
		try:
			if kind == "textures":
				self.texture.show_target(target)
				names = self.texture.variants()
				if self.texture.variant not in names:
					self.texture.variant = None
				self.variant.clear()
				self.variant.addItem("元の絵", None)
				for name in names:
					self.variant.addItem(name, name)
				self.variant.setCurrentIndex(max(0, self.variant.findData(self.texture.variant)))
			elif kind == "animations":
				store = next((s for s in reversed(self.session.stores()) if s.exists(target)), self.session.store)
				action = target.format.fill(store.load(target))
				self.duration, self.loop = action["duration"], action["loop"]
				self.part.show_target(Target(target.set, "parts", action["target"]), target)
				self._show_time(min(going[0], self.duration))
				self.play.setChecked(going[1])
			elif kind == "particles":
				store = next((s for s in reversed(self.session.stores()) if s.exists(target)), self.session.store)
				names = [b["name"] for b in store.load(target)["behaviors"]]
				self.behavior.clear()
				for name in names:
					self.behavior.addItem(name, name)
				if self.part.behavior not in names:
					self.part.behavior = names[0]
				self.behavior.setCurrentIndex(names.index(self.part.behavior))
				self.part.show_target(target)
			else:
				self.part.show_target(target)
		except ToolError as e:
			self.session.failed.emit(e.message)

	def _pins(self):
		"""取り付け位置のあるパーツを選んでいる間だけ、印の切り替えを出す。"""
		target = self.session.target()
		stores = self.session.stores() if target and target.kind == "parts" else ()
		try:
			self.pins.setVisible(any(s.exists(target) and s.load(target).get("mounts") for s in stores))
		except ToolError:
			self.pins.hide()
		self.part.update()

	def _lively(self, target):
		"""比べている時点のどれかで、何も指定しなくても動くパーツか。"""
		try:
			return any(s.exists(target) and lively(s, target) for s in self.session.stores())
		except ToolError:
			return False

	def _particle(self, key, value):
		setattr(self.part, key, value)
		self.part.redraw()

	def _flow(self):
		now = time.monotonic()
		if self.flow.isChecked() and not self.frozen and self.part.isVisible():
			# 画面が長く止まった後に、動きが飛ばないようにする
			self.part.time += min(now - (self.last or now), 0.2)
			self.part.redraw()
		self.last = now

	def _seek(self, value):
		self._at(value / 1000 * self.duration)

	def _at(self, time):
		self.part.time = time
		self.label.setText(f"{time:.2f} / {self.duration:.2f} 秒")
		self.part.redraw()

	def _play(self, on):
		self.play.setText("停止" if on else "再生")
		self.ticked = None
		if on:
			if self.part.time >= self.duration:
				self._show_time(0.0)
			self.clock.start()
		else:
			self.clock.stop()

	def _show_time(self, time):
		"""時刻を変え、つまみも合わせる。つまみの目盛りで、時刻が丸められないようにする。"""
		with QSignalBlocker(self.time):
			self.time.setValue(round(time / self.duration * 1000))
		self._at(time)

	def _begin(self):
		"""選んだアニメーションを、始めから再生する。繰り返さないものは、1 回で止まる。"""
		target = self.session.target()
		if target and target.kind == "animations" and self.session.store.exists(target):
			self.play.setChecked(False)
			self._show_time(0.0)
			self.play.setChecked(True)

	def showEvent(self, event):
		super().showEvent(event)
		self._begin()

	def _tick(self):
		now, before = time.monotonic(), self.ticked
		self.ticked = now
		if before is None or self.frozen or not self.isVisible():
			return
		# 画面が長く止まった後に、動きが飛ばないようにする
		at = self.part.time + min(now - before, 0.2)
		if at >= self.duration and self.loop:
			at %= self.duration
		self._show_time(min(at, self.duration))
		if at >= self.duration:
			self.play.setChecked(False)

	def canvas(self):
		return self.stack.currentWidget()


class MainWindow(QMainWindow):
	def __init__(self, session):
		super().__init__()
		self.session, self.handing = session, None
		self.next_root = None		# 閉じた後に、入口が開くプロジェクト
		self.renderer = Renderer((64, 64))
		self.setWindowTitle("DungeonModelMaster")
		self.dungeon, self.asset = DungeonCanvas(session, self.renderer), AssetView(session, self.renderer)
		self.tabs = QTabWidget()
		self.tabs.addTab(self.asset, "アセット")
		self.tabs.addTab(self._dungeon_page(), "プレビュー")
		self.tabs.setCurrentIndex(0 if session.view["display"] == "asset" else 1)
		self.tabs.currentChanged.connect(self._tab)
		self.maps, self.lights, self.records = MapPanel(session), EnvironmentPanel(session), HistoryDialog(session, self)
		self.assets = AssetList(session, self.renderer, self.lights)
		self.controls = ControlDialog(self)
		self.assets.use.connect(self._use)
		self.assets.try_out.connect(self._try_out)
		self.trial = TrialBox(session, self.maps)
		self.maps.box.insertWidget(0, self.trial)
		self.trial.place.connect(self._place)
		self.trial.reflect.connect(self._reflect)
		self.dungeon.noted.connect(self.trial.tell)
		session.replaced.connect(self._replace)
		for signal, run, title in ((self.assets.add, self._add_parts, "パーツを追加"), (self.assets.exclude, session.exclude, "パーツセットから除外"),
				(self.assets.add_set, self._add_set, "パーツセットを追加"), (self.assets.edit_set, self._edit_set, "パーツセットの名前と説明を変更"), (self.assets.delete_set, self._delete_set, "パーツセットを削除")):
			signal.connect(lambda *given, run=run, title=title: self._try(title, run, *given))
		# 「アセット」ではプロパティ、「プレビュー」では外観設定を、同じ幅で出す
		self.settings, self.properties, self.side = scroll(self.maps), PropertyPanel(session), QStackedWidget()
		for w in (self.properties, self.settings):
			self.side.addWidget(w)
		self.banner = QWidget()
		self.banner.setStyleSheet("background: #2C4C70; color: white;")
		self.banner_text = QLabel("")
		line = QHBoxLayout(self.banner)
		line.setContentsMargins(10, 5, 10, 5)
		line.addWidget(self.banner_text, 1)
		line.addWidget(QPushButton("比較を終える", clicked=session.end_comparison))
		self.banner.hide()
		center = QWidget()
		box = QVBoxLayout(center)
		box.setContentsMargins(0, 0, 0, 0)
		box.addWidget(self.banner)
		box.addWidget(self.tabs, 1)
		self.split = QSplitter()
		for w in (self.assets, center, self.side):
			self.split.addWidget(w)
		self.split.setStretchFactor(1, 1)
		self.split.setSizes([310, 960, 330])
		for i in (0, 2):
			self.split.setCollapsible(i, True)
		self.split.setCollapsible(1, False)
		self.setCentralWidget(self.split)
		self.tabs.setCornerWidget(self._corner())
		self._show_settings()
		self.info, self.news, self.told = QLabel(""), QLabel(""), ""
		theme.paint(self.news, "color: {notice};")
		self.statusBar().addWidget(self.info, 1)
		self.statusBar().addPermanentWidget(self.news)
		# 押しても、迷宮のキー操作の入力先を変えない
		self.tips_box = QCheckBox("TIPS", checked=Tips.enabled, focusPolicy=Qt.FocusPolicy.NoFocus)
		self.tips_box.clicked.connect(self.set_tips)
		self.statusBar().addPermanentWidget(self.tips_box)
		self._menus()
		self.calm = QTimer(self, singleShot=True, interval=15000, timeout=self.news.clear)
		self.overlay = Overlay(self, session.release)
		self.guard = Guard({self.overlay.ask, self.overlay.yes, self.overlay.no})
		QApplication.instance().installEventFilter(self.guard)
		for canvas in (self.dungeon, self.asset.part, self.asset.texture):
			canvas.status.connect(lambda text, canvas=canvas: self._status(canvas, text))
		session.reloaded.connect(self._show_status)
		session.selected.connect(lambda _: self._show_status())
		session.relabeled.connect(lambda _: self._show_status())
		session.viewChanged.connect(self._changed)
		session.reloaded.connect(self.dungeon.reload)
		session.amended.connect(lambda _: self.dungeon.reload())
		session.aired.connect(lambda: (self.dungeon.refresh_airs(), self._show_view()))
		session.relabeled.connect(lambda _: self._show_view())
		session.reloaded.connect(self._show_view)
		session.comparisonChanged.connect(self._comparison)
		session.workChanged.connect(lambda _: self._cover())
		session.asked.connect(self._asked)
		session.saved.connect(self._mark)
		session.busyChanged.connect(lambda _: self._cover())
		session.failed.connect(lambda text: self._tell(f"エラー: {text}"))
		session.notice.connect(self._tell)
		self._describe()
		self._mark()
		self._cover()

	def _mark(self):
		"""未保存の変更の有無を示す。"""
		dirty, root = self.session.dirty, self.session.disk.root
		try:
			name = about.name(root)
		except ToolError:
			name = root.name		# 管理ファイルが壊れていても、確認はできる
		self.setWindowTitle(name + ("（未保存の変更あり）" if dirty else "") + " - DungeonModelMaster")
		self.keep.setEnabled(dirty)
		self.drop.setEnabled(dirty)

	def open_project(self):
		"""一覧から選ぶか、新しく作る。今の画面を閉じられたら、入口が、選んだものを開く。"""
		root = self.session.disk.root
		folder = start.choose(self, opened=root)
		# 開いているプロジェクトの名前も、一覧で変えられる
		self._mark()
		if folder and Path(folder) != root:
			self.next_root = folder
			if not self.close():
				self.next_root = None

	def _drop(self):
		self.properties.commit()
		self.lights.commit()
		if self._choose("未保存の変更", "保存していない変更を破棄しますか？", "最後に保存した内容に戻します。", "破棄") == 0:
			self.session.discard()

	def _menus(self):
		menu = self.menuBar().addMenu("ファイル")
		menu.addAction("プロジェクトを開く…", self.open_project)
		menu.addSeparator()
		self.keep = menu.addAction("プロジェクトを保存", self.save)
		self.keep.setShortcut("Ctrl+S")
		self.drop = menu.addAction("未保存の変更を破棄…", self._drop)
		menu.addSeparator()
		sub, group = menu.addMenu("バックアップ間隔"), QActionGroup(self)
		self.backup_actions = {}
		for minutes in BACKUPS:
			action = self.backup_actions[minutes] = sub.addAction(f"{minutes} 分" if minutes else "無し", lambda minutes=minutes: self.set_backup(minutes))
			action.setCheckable(True)
			action.setChecked(minutes == self.session.minutes)
			group.addAction(action)
		menu = self.menuBar().addMenu("表示")
		self.theme_actions, group = {}, QActionGroup(self)
		for name, text in (("light", "ライトモード"), ("dark", "ダークモード")):
			action = self.theme_actions[name] = menu.addAction(text, lambda name=name: self.set_theme(name))
			action.setCheckable(True)
			action.setChecked(name == theme.current())
			group.addAction(action)
		menu.addSeparator()
		self.tips_action = menu.addAction("TIPS を表示", lambda: self.set_tips(self.tips_action.isChecked()))
		self.tips_action.setCheckable(True)
		self.tips_action.setChecked(Tips.enabled)
		menu = self.menuBar().addMenu("ヘルプ")
		menu.addAction("このソフトウェアについて", lambda: AboutDialog(self).exec())
		menu.addSeparator()
		menu.addAction("マニュアル", lambda: self._page("Manual")).setShortcut("F1")
		menu.addAction("リリースノート", lambda: self._page("ReleaseNote"))
		menu.addSeparator()
		menu.addAction("プレビューの操作方法…", self.show_controls)

	def _page(self, folder):
		"""説明書を、既定のブラウザで開く。"""
		page = ROOT / folder / "index.html"
		if not (page.is_file() and QDesktopServices.openUrl(QUrl.fromLocalFile(str(page)))):
			self._tell(f"開けません: {page}")

	def _describe(self):
		"""部品とメニューに説明を付ける。左右の領域の中身は、それぞれが付ける。"""
		tips.describe(self, tips.WINDOW)
		tips.put(self.tips_box, tips.SWITCH)
		for w, text in ((self.closeness, tips.CLOSENESS), (self.whole, tips.WHOLE), (self.air, tips.AIR), (self.clock, tips.CLOCK), (self.distance, tips.DISTANCE)):
			tips.put(w, text)
		tips.describe_tabs(self.tabs.tabBar(), tips.TABS)
		for i in range(1, self.split.count()):
			tips.put(self.split.handle(i), tips.BORDER)
		bar = self.menuBar()
		for action in bar.actions():
			action.setToolTip(tips.MENUS[action.text()])
			tips.describe_menu(action.menu(), tips.MENUS)
		bar.hovered.connect(lambda action: Tips.shared().hover_bar(bar, action))
		tips.watch(bar)

	def set_theme(self, name):
		theme.apply(name)
		self.theme_actions[name].setChecked(True)
		self.assets.recolor()
		self.keep_theme(name)

	def keep_theme(self, name):
		"""次の起動でも同じ配色にする。入口で差し替える。"""

	def set_backup(self, minutes):
		"""バックアップの間隔（分）を変える。0 なら、残さず、開いた直後にも尋ねない。"""
		self.session.guard(minutes)
		self.backup_actions[self.session.minutes].setChecked(True)
		self.keep_backup(self.session.minutes)

	def keep_backup(self, minutes):
		"""次の起動でも同じ間隔にする。入口で差し替える。"""

	def set_tips(self, on):
		"""メニューとチェックボックスのどちらから切り替えても、両方を揃える。"""
		Tips.set_enabled(on)
		self.tips_action.setChecked(on)
		self.tips_box.setChecked(on)
		self.keep_tips(on)

	def keep_tips(self, on):
		"""次の起動でも同じ設定にする。入口で差し替える。"""

	def _dungeon_page(self):
		page = QWidget()
		box = QVBoxLayout(page)
		box.setContentsMargins(0, 0, 0, 0)
		box.setSpacing(0)
		bar = QWidget()
		line = Flow(bar)
		line.setContentsMargins(8, 4, 8, 4)
		self.closeness = QLabel("倍率 1000%")
		# 桁が増えても、右の部品を動かさない
		self.closeness.setMinimumWidth(self.closeness.sizeHint().width())
		self.dungeon.zoomed.connect(self._closeness)
		self._closeness()
		self.whole = QCheckBox("全体表示")
		self.whole.toggled.connect(lambda on: self.session.set("screen.whole", on))
		self.air = QComboBox(sizeAdjustPolicy=QComboBox.SizeAdjustPolicy.AdjustToContents)
		self.air.activated.connect(lambda _: (self.lights.commit(), self.session.choose_air(self.air.currentData())))
		self.clock = QComboBox()
		for key, text in TIMES.items():
			self.clock.addItem(text, key)
		self.clock.activated.connect(lambda _: self.session.set("time", self.clock.currentData()))
		self.auto = QCheckBox("表示距離をフォグに合わせる")
		self.auto.toggled.connect(lambda on: self.session.set("distance", None if on else self.distance.value()))
		self.distance, self.meters = QSlider(Qt.Orientation.Horizontal, minimum=preview.NEAR, maximum=preview.FAR), QLabel("制限なし")
		self.distance.setMinimumWidth(110)
		self.distance.valueChanged.connect(lambda v: self.session.set("distance", v))
		self.meters.setMinimumWidth(self.meters.sizeHint().width())
		reach = QWidget()
		row = QHBoxLayout(reach)
		row.setContentsMargins(0, 0, 0, 0)
		row.addWidget(self.distance)
		row.addWidget(self.meters)
		instant = QCheckBox("瞬時に動く")
		instant.toggled.connect(lambda v: setattr(self.dungeon, "instant", v))
		for w in (self.closeness, self.whole, QPushButton("設定…", clicked=lambda: PreviewDialog(self.session, self).exec()), self.air, self.clock, self.auto, reach, instant):
			line.addWidget(w)
		for w in (*bar.findChildren(QAbstractButton), self.air, self.clock, self.distance):
			# 押した後も、歩くキーが効くようにする
			w.setFocusPolicy(Qt.FocusPolicy.NoFocus)
		box.addWidget(bar)
		self.stage = Stage(self.dungeon)
		box.addWidget(self.stage, 1)
		line = QHBoxLayout()
		line.setContentsMargins(8, 4, 8, 4)
		self.halt = QCheckBox("アニメーション停止")
		self.halt.toggled.connect(self.dungeon.set_paused)
		for w in (self.halt, QPushButton("プレビューの操作方法", clicked=self.show_controls)):
			w.setFocusPolicy(Qt.FocusPolicy.NoFocus)
			line.addWidget(w)
		line.addStretch(1)
		box.addLayout(line)
		self._show_view()
		return page

	def _show_view(self):
		"""プレビューの上の欄を、表示設定に合わせる。"""
		view = self.session.dressed()
		screen, distance, fog = view["screen"], view.get("distance"), preview.fog_reach(view)
		value = distance or fog or preview.FAR
		blockers = [QSignalBlocker(w) for w in (self.whole, self.air, self.clock, self.auto, self.distance)]
		self.whole.setChecked(screen["whole"])
		items = self.session.airs()
		index = self.session.air_index(items)
		self.air.clear()
		for item in items:
			self.air.addItem(item.get("name") or item["id"], item["id"])
		self.air.setCurrentIndex(index)
		self.clock.setCurrentIndex(self.clock.findData(view["time"]))
		self.clock.setEnabled(items[index].get("time") == "clock")
		self.auto.setChecked(distance is None)
		self.distance.setValue(round(value))
		del blockers
		self.distance.setEnabled(distance is not None)
		self.meters.setText(f"{round(value)} m" if distance or fog else "制限なし")
		self.stage.keep(None if screen["whole"] else screen["size"])

	def _closeness(self):
		view = self.dungeon
		self.closeness.setText(f"後退 {view.back:.1f} m" if view.back else f"倍率 {round(view.zoom * 100)}%")

	def show_controls(self):
		"""操作方法を開く。すでに開いていれば、手前に出す。"""
		self.controls.show()
		self.controls.raise_()

	def _corner(self):
		"""履歴を開くボタンと、左右の領域を隠す切り替え。"""
		corner = QWidget()
		line = QHBoxLayout(corner)
		line.setContentsMargins(0, 0, 6, 0)
		# 押しても、迷宮のキー操作の入力先を変えない
		line.addWidget(QPushButton("履歴", clicked=self.records.open_beside, focusPolicy=Qt.FocusPolicy.NoFocus))
		self.list_box, self.settings_box = QCheckBox("一覧", checked=True), QCheckBox("右側", checked=True)
		self.list_box.toggled.connect(self.assets.setVisible)
		self.settings_box.toggled.connect(self._show_settings)
		for box in (self.list_box, self.settings_box):
			line.addWidget(box)
		return corner

	def _show_settings(self, _=None):
		"""右の領域に、アセット表示ではプロパティ、プレビュー表示では外観設定を出す。"""
		self.side.setCurrentIndex(self.tabs.currentIndex())
		self.side.setVisible(self.settings_box.isChecked())

	def _tab(self, index):
		self.session.set("display", "asset" if index == 0 else "dungeon")
		self._show_settings()
		if index == 1:
			self.dungeon.setFocus()

	def _use(self, text):
		self.maps.assign(text)
		self.tabs.setCurrentIndex(1)

	def _try_out(self, text):
		"""一覧の「試しに置く」。"""
		target = parse_target(text)
		self.properties.commit()
		self.tabs.setCurrentIndex(1)
		self._place(f"{target.kind}/{target.name}", None)

	def _place(self, target, on):
		"""試しに置く。置けなければ、理由を示して、置いてあるものをそのままにする。"""
		try:
			self.dungeon.try_out(target, on)
		except (ToolError, OSError) as e:
			self.session.failed.emit(getattr(e, "message", None) or str(e))
			self.trial.load()

	def _replace(self, on=None):
		"""置き方かフロアのタイプが変わったので、見える所に置き直す。"""
		trial = self.session.view.get("trial")
		if trial:
			try:
				self.dungeon.try_out(trial["target"], on)
			except (ToolError, OSError) as e:
				self.session.set("trial", None)
				self.session.failed.emit(f"試し置きを片付けました: {getattr(e, 'message', None) or e}")

	def _reflect(self):
		"""試し置きの付ける相手、高さ、壁との間を、パーツの置き方にする。"""
		self.properties.commit()
		trial = self.session.view["trial"]
		target = parse_target(f"{self.session.view['set']}/{trial['target']}")
		value = self.session.store.read(target)
		value["placement"], rest = reflected(value, trial)
		if self.session.amend(target, value):
			self.session.set("trial.offset", rest)
			self.trial.load()
			self.properties.load()
			self.session.notice.emit(f"{value.get('name') or target.name} の「置き方」に反映しました。まだ保存していません")

	def _try(self, title, run, *given):
		"""パーツセットの操作を行う。できなければ、理由を画面の中央に示す。"""
		self.properties.commit()
		self.lights.commit()
		try:
			run(*given)
		except (ToolError, OSError) as e:
			self._refuse(title, e if isinstance(e, ToolError) else ToolError("io_failed", f"ファイルを扱えません: {e}"))

	def _refuse(self, title, error):
		sets.refuse(self, title, error)

	def _add_set(self):
		dialog = sets.SetDialog(self, self.session.disk)
		if dialog.exec() and self.settle():
			self.session.add_set(*dialog.values())

	def _edit_set(self):
		name = self.session.view["set"]
		dialog = sets.SetDialog(self, self.session.store, name)
		if dialog.exec():
			self.session.relabel(Target(name), **dialog.values()[1])

	def _delete_set(self):
		name = self.session.view["set"]
		if self.settle() and self._choose("パーツセットを削除", *sets.deletion(self.session.disk, name), "削除する", careful=True) == 0:
			self.session.delete_set(name)

	def _add_parts(self):
		"""パーツセットのフォルダから選ぶ。中のものは参照に戻し、ほかの場所のものは複製する。"""
		name, disk = self.session.view["set"], self.session.disk
		found, _ = FileDialog.getOpenFileNames(self, "パーツを追加", str(disk.assets / name), sets.FILTER)
		if not found:
			return
		inside, outside = sets.sort_out(disk, name, [Path(p) for p in found])
		if inside and outside:
			raise ToolError("mixed_places", "パーツセットのフォルダの中と外のファイルは、分けて追加してください")
		if inside:
			self.session.include(inside)
		elif self.settle():
			plan = gathering.Plan(disk, name, outside)
			if plan.clashes and self._choose("パーツを追加", *sets.conflict(plan), "別の名前で追加") != 0:
				return
			if plan.warnings and self._choose("パーツを追加", plan.warnings[0]["message"], "大きさは変えずに追加します。", "追加する") != 0:
				return
			self.session.gather(plan)

	def _changed(self, path):
		if path.split(".")[0] in ("", "screen", "time", "distance", "environment"):
			self._show_view()
		if path != "display":
			if path in ("", "map"):
				self.dungeon.stop()
			self.dungeon.redraw()
		if path == "map" and self.session.view.get("trial"):
			self._replace(self.session.view["trial"]["on"])

	def _comparison(self):
		value = self.session.comparison
		self.banner.setVisible(value is not None)
		if value:
			self.banner_text.setText(f"比較中: {value.label}")
		# 並べる枚数で、縦横比を保つ四角が変わる
		self.stage.arrange()
		self.dungeon.reload()

	def _status(self, canvas, text):
		if canvas.isVisible():
			self.told = text
			self._show_status()

	def _show_status(self):
		self.info.setText("  |  ".join(t for t in (self.session.set_title(), self.session.selected_title(), self.told) if t))

	def _tell(self, text):
		self.news.setText(text)
		self.calm.start()

	def _cover(self):
		"""AI の作業中と、GUI 自身の処理中は、入力を止める。"""
		if self.handing and self.session.work["state"] != "requested":
			# AI が待つのをやめた
			self.handing.done(0)
		work, busy = self.session.work, self.session.busy
		if work["state"] == "active" or busy:
			if not self.guard.active:
				self._close_popups()
				# 覆いより手前に、説明を残さない
				Tips.shared().hide()
			if work["state"] == "active":
				# 別の窓は覆いで暗くできないため、閉じる
				self.records.close()
				self.controls.close()
			self.guard.active = self.dungeon.frozen = self.asset.frozen = True
			self.dungeon.stop()
			self.overlay.start(work if work["state"] == "active" else None, busy)
		else:
			self.guard.active = self.dungeon.frozen = self.asset.frozen = False
			self.dungeon.redraw()
			self.overlay.stop()
			self.dungeon.setFocus()

	def _asked(self):
		"""AI が作業を始めようとしている。未保存の変更があれば、扱いを尋ねる。"""
		session = self.session
		self.properties.commit()
		self.lights.commit()
		if not session.dirty:
			# 開いているメニューと確認画面は、作業中の表示を出すときに閉じる
			session.answer(True)
			return
		if QApplication.activeModalWidget() or QApplication.activePopupWidget() or QApplication.mouseButtons() != Qt.MouseButton.NoButton:
			# 操作の途中なら、終わってから次の確認で尋ねる
			return
		box = QMessageBox(QMessageBox.Icon.Question, "AI の作業の開始", "AI が作業を始めようとしていますが、保存していない変更があります。\n保存しますか？", parent=self)
		box.setInformativeText(f"AI の作業: {session.work.get('text', '')}\n\n「保存せずに始める」を選ぶと、保存していない変更は画面から消え、AI は最後に保存した内容から作業します。")
		box.setTextFormat(Qt.TextFormat.PlainText)
		keep = box.addButton("保存して始める", QMessageBox.ButtonRole.AcceptRole)
		drop = box.addButton("保存せずに始める", QMessageBox.ButtonRole.DestructiveRole)
		box.setEscapeButton(box.addButton("始めさせない", QMessageBox.ButtonRole.RejectRole))
		box.setDefaultButton(keep)
		box.setWindowModality(Qt.WindowModality.ApplicationModal)
		box.finished.connect(lambda _: self._handed(box.clickedButton(), keep, drop))
		self.handing = box
		self._show_box(box)
		QApplication.alert(self)

	def _show_box(self, box):
		"""答えを待つ間も AI の様子を調べられるよう、開いたまま戻る。"""
		box.open()

	def _handed(self, clicked, keep, drop):
		self.handing.deleteLater()
		self.handing = None
		if self.session.work["state"] != "requested":
			self._tell("AI が待つのをやめたため、作業は始まっていません")
		elif clicked is keep:
			self.session.answer(self.save())
		else:
			self.session.answer(clicked is drop, clicked is drop)

	def save(self):
		"""保存する。外でも変わっていれば、どちらを残すかを尋ねる。保存できたら True。"""
		session = self.session
		self.properties.commit()
		self.lights.commit()
		if not session.dirty:
			return True
		if session.save():
			self._tell("保存しました")
			return True
		if session.error.code != "file_changed":
			return False
		choice = self._choose("保存", f"画面で変えたファイルが、画面の外でも変わっています。\n{session.error.target or ''}", "どちらを残しますか？", "画面の内容で上書き", "外の内容を読み直す")
		if choice == 0 and session.save(True):
			self._tell("画面の内容で上書きしました")
			return True
		if choice == 1:
			session.discard()
		return False

	def _choose(self, title, text, more, *names, cancel="キャンセル", careful=False):
		"""選んだボタンの番号を返す。やめたら None。careful なら、Enter ではやめるほうを選ぶ。"""
		box = QMessageBox(QMessageBox.Icon.Question, title, text, parent=self)
		box.setInformativeText(more)
		roles = (QMessageBox.ButtonRole.AcceptRole, QMessageBox.ButtonRole.DestructiveRole)
		buttons = [box.addButton(n, r) for n, r in zip(names, roles)]
		stop = box.addButton(cancel, QMessageBox.ButtonRole.RejectRole)
		box.setEscapeButton(stop)
		box.setDefaultButton(stop if careful else buttons[0])
		box.setTextFormat(Qt.TextFormat.PlainText)
		box.exec()
		return next((i for i, b in enumerate(buttons) if b is box.clickedButton()), None)

	def settle(self):
		"""未保存の変更があれば、保存、破棄、キャンセルを尋ねる。続けてよければ True。"""
		self.properties.commit()
		self.lights.commit()
		if not self.session.dirty:
			return True
		choice = self._choose("未保存の変更", "変更があります。保存しますか？", "破棄すると、最後に保存した後の変更は失われます。", "保存", "破棄")
		if choice == 0:
			return self.save()
		if choice == 1:
			self.session.discard()
		return choice == 1

	def offer(self):
		"""最後に保存した後のバックアップがあれば、読み込むかを尋ねる。画面を開いた直後に呼ぶ。間隔が「無し」なら尋ねない。"""
		found = None if self.session.work["state"] == "active" or not self.session.minutes else self.session.found_backup()
		if not found:
			return
		more = f"バックアップの日時: {found[0]:%Y/%m/%d %H:%M}\n最後に保存した日時: {found[1]:%Y/%m/%d %H:%M}\n\n読み込んでも、保存するまでファイルは変わりません。"
		if self._choose("バックアップ", "保存していない変更のバックアップがあります。読み込みますか？", more, "読み込む", cancel="読み込まない") == 0:
			self.session.load_backup()

	def _close_popups(self):
		"""開いているメニューと確認画面を、何も選ばずに閉じる。"""
		for find in (QApplication.activePopupWidget, QApplication.activeModalWidget):
			for _ in range(10):
				widget = find()
				if widget is None:
					break
				widget.close()

	def resizeEvent(self, event):
		super().resizeEvent(event)
		if hasattr(self, "overlay"):
			self.overlay.setGeometry(self.rect())

	def closeEvent(self, event):
		if self.session.busy and self.session.presence or not self.settle():
			# 用意の途中で閉じると、変更の有無を確かめられない
			event.ignore()
			return
		self.records.close()
		self.controls.close()
		QApplication.instance().removeEventFilter(self.guard)
		try:
			placement.remember(self, self.session.store)
		except ToolError as e:
			# 大きさを残せなくても、閉じられるようにする
			self.session.failed.emit(e.message)
		self.session.close()
		super().closeEvent(event)
