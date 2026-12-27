"""左の一覧と、右の設定。"""

import datetime
import math
import time

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
	QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu,
	QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QToolButton, QVBoxLayout, QWidget,
)

from .. import preview
from ..assets import formats, placing
from ..assets.store import Target, parse_target
from ..errors import ToolError
from . import theme, tips
from .fields import Choice, Decimal, Whole
from .qt_dialogs import ColorDialog
from .stage import Flow
from .thumbs import Thumbs

KIND_NAMES = {"parts": "パーツ", "textures": "テクスチャ", "animations": "アニメーション", "particles": "パーティクル"}
# パーツの種類のタブ → 含める種類。どの種類も、どれか 1 つに入れる
GROUPS = {
	"すべて": formats.PART_KINDS, "壁": ("wall", "doorWall", "door", "openingArch"), "床": ("floor", "floorSide", "decal"), "天井": ("ceiling",), "柱": ("pillar",),
	"階段": ("stairsUp", "stairsDown"), "置物": ("object",),
}
ENVIRONMENT = "環境"		# パーツの代わりに、環境の一覧と内容を出すタブ
TIMES = {"morning": "朝", "day": "昼", "evening": "夕", "night": "夜"}
LABELS = Qt.ItemDataRole.UserRole + 4		# 一覧の項目に持たせる、[表示用の名前, 説明]
UNSEEN = Qt.ItemDataRole.UserRole + 5		# 一覧の項目に「更新」の印が付いているか
SLOT_OF = {"wall": "walls", "doorWall": "doorWall", "door": "door", "pillar": "pillar", "openingArch": "openingArch", "floor": "floor", "ceiling": "ceiling", "object": "objects", "stairsUp": "stairsUp", "stairsDown": "stairsDown", "decal": "decal"}


def _labels(value):
	"""[表示用の名前, 説明]。"""
	return [value.get(k, "") for k in formats.LABELS]


# 縮小画像を 1 つ作った後に空ける時間（ミリ秒）と、控えを続けて読む時間（秒）
REST, SPAN = 50, 0.004


class GroupTabs(QWidget):
	"""パーツを種類で絞り込むタブと、環境のタブ。幅が足りなければ折り返す。"""

	changed = Signal()

	def __init__(self):
		super().__init__()
		self.group, self.buttons = QButtonGroup(self), {}
		line = Flow(self, 0)
		line.setContentsMargins(0, 0, 0, 0)
		for text in (*GROUPS, ENVIRONMENT):
			button = self.buttons[text] = QPushButton(text, checkable=True, focusPolicy=Qt.FocusPolicy.NoFocus)
			self.group.addButton(button)
			line.addWidget(button)
		self.buttons["すべて"].setChecked(True)
		theme.paint(self, "QPushButton {{ border: 1px solid palette(mid); padding: 4px 6px; background: palette(button); }} QPushButton:hover {{ background: palette(midlight); }} QPushButton:checked {{ background: palette(highlight); color: palette(highlighted-text); }}")
		self.group.buttonToggled.connect(lambda _, on: on and self.changed.emit())

	def current(self):
		return self.group.checkedButton().text()

	def kinds(self):
		return GROUPS.get(self.current(), ())


class AssetList(QWidget):
	use = Signal(str)
	try_out = Signal(str)
	exclude = Signal(str)
	add = Signal()
	add_set = Signal()
	edit_set = Signal()
	delete_set = Signal()

	def __init__(self, session, renderer, environments):
		"""environments は、「環境」のタブで、一覧の代わりに出す画面。"""
		super().__init__()
		self.session, self.renderer, self.environments = session, renderer, scroll(environments)
		self.sets = QComboBox()
		self.sets.activated.connect(lambda i: session.choose_set(self.sets.itemData(i)))
		self.more = QPushButton("⋯")
		self.more.setFixedWidth(34)
		self.more.clicked.connect(self._set_menu)
		top = QHBoxLayout()
		top.addWidget(self.sets, 1)
		top.addWidget(self.more)
		self.guide = QLabel(wordWrap=True)
		theme.paint(self.guide, "color: {weak};")
		self.join = QPushButton("パーツを追加…", clicked=lambda: self.add.emit())
		self.kind = QComboBox()
		self.kind.addItem("すべて", "")
		for key, text in KIND_NAMES.items():
			self.kind.addItem(text, key)
		self.kind.currentIndexChanged.connect(self.filter)
		self.groups = GroupTabs()
		self.groups.changed.connect(self.filter)
		self.search = QLineEdit(placeholderText="ID、名前、説明で検索", clearButtonEnabled=True)
		self.search.textChanged.connect(self.filter)
		self.items = QListWidget(iconSize=QSize(56, 56), uniformItemSizes=True)
		self.items.currentItemChanged.connect(self._choose)
		self.items.itemClicked.connect(self._choose)
		self.items.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
		self.items.customContextMenuRequested.connect(self._menu)
		self.see = QPushButton("「更新」の印をすべて消す", clicked=self._see)
		box = QVBoxLayout(self)
		box.setContentsMargins(6, 6, 6, 6)
		box.addLayout(top)
		for w in (self.guide, self.kind, self.groups, self.search, self.items, self.see, self.join):
			box.addWidget(w)
		tips.describe(self, {**tips.SEE, **tips.GROUPS}, fields=tips.ASSETS)
		# 横には動かせないため、内容が切れる幅まで狭めさせない
		self.environments.setMinimumWidth(environments.minimumSizeHint().width() + self.environments.verticalScrollBar().sizeHint().width() + 2)
		# 説明は、環境の画面が自分で付ける
		box.addWidget(self.environments, 1)
		tips.watch(self.sets.view())
		tips.put(self.search.findChild(QToolButton), tips.CLEAR)
		# 縮小画像は、操作を止めないよう 1 つずつ作る。icons は、対象 → (控えの名前, 絵)
		self.waiting, self.icons, self.thumbs = [], {}, Thumbs(session, renderer)
		self.painter = QTimer(self, interval=0, timeout=self._paint)
		session.reloaded.connect(self.reload)
		session.selected.connect(self._mark)
		session.relabeled.connect(self._relabel)
		self.reload()

	def reload(self):
		name, store = self.session.view["set"], self.session.store
		self._list_sets()
		self.items.blockSignals(True)
		self.items.clear()
		self.waiting = []
		self.thumbs.forget()
		order = list(KIND_NAMES)
		for target in sorted((t for t in store.targets(name) if t.kind in order), key=lambda t: order.index(t.kind)) if name else []:
			try:
				value, when = store.load(target), store.path(target).stat().st_mtime
			except (ToolError, OSError):
				value, when = {"memo": "読み込めません"}, 0
			item = QListWidgetItem()
			item.setData(Qt.ItemDataRole.UserRole, str(target))
			item.setData(Qt.ItemDataRole.UserRole + 1, value.get("description", ""))
			item.setData(LABELS, _labels(value))
			item.setData(Qt.ItemDataRole.UserRole + 2, datetime.datetime.fromtimestamp(when).strftime("%m/%d %H:%M"))
			item.setData(Qt.ItemDataRole.UserRole + 3, value.get("kind", ""))
			item.setSizeHint(QSize(0, 64))
			self.items.addItem(item)
			self._label(item)
			if str(target) in self.icons:
				item.setIcon(self.icons[str(target)][1])
			self.waiting.append(str(target))
			if str(target) == self.session.view["selected"]:
				self.items.setCurrentItem(item)
		self.items.blockSignals(False)
		self.guide.setText("" if self.items.count() else "このパーツセットは空です。AI にパーツの作成を頼むか、下の「パーツを追加…」で追加してください。空のままでは、書き出せません。" if name else "パーツセットがありません。上の「⋯」から追加するか、AI に作成を頼んでください。")
		self.filter()
		self.painter.start(0)

	def _list_sets(self):
		"""表示用の名前で並べる。名前のないものは ID で示し、同じ名前が複数あれば ID を添える。"""
		store, chosen = self.session.store, self.session.view["set"]
		found = {}
		for name in store.sets():
			try:
				value = store.read(Target(name))
				found[name] = [str(value.get(k) or "") for k in formats.LABELS]
			except (ToolError, OSError, AttributeError):
				found[name] = ["", "読み込めません"]
		titles = [title or name for name, (title, _) in found.items()]
		self.sets.clear()
		for (name, (_, memo)), title in zip(found.items(), titles):
			self.sets.addItem(title if titles.count(title) == 1 else f"{title}（{name}）", name)
			self.sets.setItemData(self.sets.count() - 1, f"ID: {name}" + (f"\n{memo}" if memo else ""), Qt.ItemDataRole.ToolTipRole)
		self.sets.setCurrentIndex(self.sets.findData(chosen))
		self.sets.setEnabled(bool(found))
		self.sets.setToolTip(tips.ASSETS["sets"] + (f"\n{self.sets.currentData(Qt.ItemDataRole.ToolTipRole)}" if chosen in found else ""))
		self.join.setEnabled(chosen in found)

	def _set_menu(self):
		menu = QMenu(self)
		menu.addAction("パーツセットを追加…", self.add_set.emit)
		for text, signal in (("名前と説明を変更…", self.edit_set), ("パーツセットを削除…", self.delete_set)):
			menu.addAction(text, signal.emit).setEnabled(self.session.view["set"] is not None)
		tips.describe_menu(menu, tips.SET_MENU)
		menu.popup(self.more.mapToGlobal(self.more.rect().bottomLeft()))

	def _label(self, item):
		"""名前で示し、名前がなければ ID で示す。ID と説明は、マウスを止めたときに出す。"""
		target = parse_target(item.data(Qt.ItemDataRole.UserRole))
		new = self.session.unseen(target)
		item.setData(UNSEEN, new)
		title, memo = item.data(LABELS)
		item.setToolTip(f"ID: {target.name}" + (f"\n{memo}" if memo else ""))
		item.setText(f"{title or target.name}{'   ● 更新' if new else ''}\n{KIND_NAMES[target.kind]}  {item.data(Qt.ItemDataRole.UserRole + 2)}")
		# 印のないものは、配色の文字の色のままとする
		item.setData(Qt.ItemDataRole.ForegroundRole, QColor(theme.color("notice")) if new else None)

	def recolor(self):
		for item in self._each():
			self._label(item)
		self._show_see()

	def _see(self):
		"""一覧に見えている項目の印だけを消す。絞り込みで隠れた項目と、ほかのセットの印は残す。"""
		self.session.see([item.data(Qt.ItemDataRole.UserRole) for item in self._each() if item.data(UNSEEN) and not item.isHidden()])

	def _show_see(self):
		"""一覧に見えている項目に「更新」の印がなければ、印を消すボタンを隠す。"""
		self.see.setVisible(not self.items.isHidden() and any(item.data(UNSEEN) and not item.isHidden() for item in self._each()))

	def _relabel(self, name):
		"""名前や説明などを変えた項目だけを直す。並べ直すと、押そうとしている項目がずれるため。"""
		target = parse_target(name)
		value = self.session.store.load(target)
		for item in self._each():
			if item.data(Qt.ItemDataRole.UserRole) == name:
				item.setData(LABELS, _labels(value))
				item.setData(Qt.ItemDataRole.UserRole + 1, value.get("description", ""))
				self._label(item)
		self.filter()

	def _each(self):
		return [self.items.item(i) for i in range(self.items.count())]

	def _paint(self):
		"""控えのあるものは続けて出し、ないものは 1 つ作るたびに、プレビューを描く間を空ける。"""
		began, made = time.perf_counter(), False
		while self.waiting and not made and time.perf_counter() - began < SPAN:
			name = self.waiting.pop(0)
			target = parse_target(name)
			key = self.thumbs.key(target)
			if key and self.icons.get(name, ("",))[0] == key:
				continue
			picture = self.thumbs.load(key)
			if picture is None:
				picture, made = self.thumbs.make(target, key), True
			for item in self._each():
				if item.data(Qt.ItemDataRole.UserRole) == name and picture is not None:
					self.icons[name] = key, QIcon(QPixmap.fromImage(picture))
					item.setIcon(self.icons[name][1])
		if self.waiting:
			self.painter.start(REST if made else 0)
		else:
			self.painter.stop()
			self.thumbs.trim()

	def filter(self):
		kind, words = self.kind.currentData(), self.search.text().lower().split()
		# タブは、パーツだけを表示しているときに使う
		self.groups.setVisible(kind == "parts")
		kinds = self.groups.kinds() if kind == "parts" else None
		other = kind == "parts" and self.groups.current() == ENVIRONMENT
		self.environments.setVisible(other)
		for w in (self.search, self.items, self.join):
			w.setHidden(other)
		self.guide.setHidden(other or self.items.count() > 0)
		for item in self._each():
			target = parse_target(item.data(Qt.ItemDataRole.UserRole))
			text = " ".join((target.name, item.data(Qt.ItemDataRole.UserRole + 1), *item.data(LABELS))).lower()
			item.setHidden(bool(kind and target.kind != kind) or bool(kinds and item.data(Qt.ItemDataRole.UserRole + 3) not in kinds) or not all(w in text for w in words))
		self._show_see()

	def _choose(self, item, _=None):
		if item:
			self.session.select(item.data(Qt.ItemDataRole.UserRole))

	def _mark(self, name):
		for item in self._each():
			if item.data(Qt.ItemDataRole.UserRole) == name:
				self._label(item)
		self._show_see()

	def _menu(self, at):
		item = self.items.itemAt(at)
		if item:
			# 選んでいる間に一覧が作り直されても使えるよう、先に取り出す
			name, kind = item.data(Qt.ItemDataRole.UserRole), item.data(Qt.ItemDataRole.UserRole + 3)
			menu = QMenu(self)
			if kind in placing.KINDS or parse_target(name).kind == "particles":
				menu.addAction("試しに置く", lambda: self.try_out.emit(name))
			if kind in SLOT_OF:
				menu.addAction("迷宮で使う", lambda: self.use.emit(name))
			if menu.actions():
				menu.addSeparator()
			menu.addAction("パーツセットから除外", lambda: self.exclude.emit(name))
			tips.describe_menu(menu, tips.ASSET_MENU)
			menu.popup(self.items.viewport().mapToGlobal(at))


class LabelBar(QWidget):
	"""選んでいるアセットの ID と、表示用の名前と説明。打つのを少し止めるか、ほかを操作すると、未保存の変更になる。"""

	def __init__(self, session):
		super().__init__()
		self.session, self.target, self.typed = session, None, False
		self.name = QLineEdit(maxLength=formats.NAME_LIMIT)
		self.memo = QPlainTextEdit(tabChangesFocus=True, placeholderText="一覧で、マウスを止めたときに出る文")
		self.memo.setFixedHeight(self.memo.fontMetrics().lineSpacing() * 3 + 14)
		self.timer = QTimer(self, singleShot=True, interval=500, timeout=self.commit)
		self.name.textEdited.connect(self._type)
		self.name.editingFinished.connect(self.commit)
		self.memo.textChanged.connect(self._type)
		self.memo.installEventFilter(self)
		rows = QFormLayout(self)
		rows.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
		self.id = QLabel(textFormat=Qt.TextFormat.PlainText, textInteractionFlags=Qt.TextInteractionFlag.TextSelectableByMouse)
		self.id.setMinimumWidth(1)		# 長くても、領域を広げない
		rows.addRow("ID", self.id)
		rows.addRow("名前", self.name)
		rows.addRow("説明", self.memo)
		tips.describe(self, fields=tips.LABELS)

	def _type(self):
		self.typed = True
		self.timer.start()

	def eventFilter(self, target, event):
		if event.type() == QEvent.Type.FocusOut:
			self.commit()
		return super().eventFilter(target, event)

	def commit(self):
		"""打った内容を、未保存の変更にする。"""
		self.timer.stop()
		if not self.typed or self.target is None:
			return
		if self.session.busy:
			self.timer.start()
			return
		self.typed = False
		memo = self.memo.toPlainText()
		if len(memo) > formats.MEMO_LIMIT:
			self.session.failed.emit(f"説明は {formats.MEMO_LIMIT} 文字までです。超えた分を除きました")
			memo = memo[:formats.MEMO_LIMIT]
			self._show(self.name.text(), memo)
		self.session.relabel(self.target, name=self.name.text().strip(), memo=memo.strip())

	def load(self, target):
		self.commit()
		shown = target is not None and self.session.store.exists(target)
		self.setVisible(shown)
		same, self.target = target == self.target, target if shown else None
		if not shown:
			return
		value = target.format.fill(self.session.store.load(target))
		self.id.setText(target.name)
		self.name.setPlaceholderText(target.name)
		# 同じ内容を入れ直すと、打っている位置が先頭に戻る
		if not same or [self.name.text().strip(), self.memo.toPlainText().strip()] != [value["name"], value["memo"]]:
			self._show(value["name"], value["memo"])

	def _show(self, name, memo):
		self.name.setText(name)
		self.memo.blockSignals(True)
		self.memo.setPlainText(memo)
		self.memo.blockSignals(False)


class ColorButton(QPushButton):
	changed = Signal(str)

	def __init__(self):
		super().__init__()
		self.setFixedHeight(24)
		self.clicked.connect(self._pick)
		self.value = "#000000"

	def set(self, value):
		self.value = value
		dark = QColor(value).lightness() < 128
		self.setText(value)
		self.setStyleSheet(f"background: {value}; color: {'white' if dark else 'black'}; border: 1px solid #666;")

	def _pick(self):
		color = ColorDialog.getColor(QColor(self.value), self, "色")
		if color.isValid():
			self.changed.emit(color.name().upper())


class Form(QWidget):
	"""表示設定の項目と結び付いた入力欄。派生側で value と put を替えると、ほかの設定にも使える。"""

	def __init__(self, session):
		super().__init__()
		self.session, self.loaders = session, {}
		self.box = QVBoxLayout(self)
		self.box.setContentsMargins(8, 8, 8, 8)
		self.rows = None
		session.viewChanged.connect(self.refresh)

	def section(self, title):
		group = QGroupBox(title)
		self.rows = QFormLayout(group)
		self.rows.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
		self.box.addWidget(group)
		return group

	def value(self, path):
		return self.session.get(path)

	def put(self, path, value):
		self.session.set(path, value)

	def _row(self, path, label, widget):
		self.rows.addRow(label, widget)

	def _add(self, path, label, widget, load):
		self._row(path, label, widget)
		self.loaders[path] = (widget, load)
		self._load(path)
		tips.put(widget, tips.VALUES[path])
		return widget

	def _load(self, path):
		widget, load = self.loaders[path]
		value = self.value(path)
		if value is not None:
			widget.blockSignals(True)
			load(value)
			widget.blockSignals(False)

	def refresh(self, changed=""):
		for path in self.loaders:
			if not changed or path.startswith(changed) or changed.startswith(path) or path.split(".")[0] == changed.split(".")[0]:
				self._load(path)

	def check(self, path, label):
		w = QCheckBox()
		w.toggled.connect(lambda v: self.put(path, v))
		return self._add(path, label, w, w.setChecked)

	def number(self, path, label, low, high, step=0.1, digits=2, unit=""):
		w = Decimal(minimum=low, maximum=high, singleStep=step, decimals=digits, suffix=unit, keyboardTracking=False)
		w.valueChanged.connect(lambda v: self.put(path, round(v, digits)))
		return self._add(path, label, w, w.setValue)

	def integer(self, path, label, low, high):
		w = Whole(minimum=low, maximum=high, keyboardTracking=False)
		w.valueChanged.connect(lambda v: self.put(path, v))
		return self._add(path, label, w, w.setValue)

	def choice(self, path, label, options):
		w = Choice()
		for key, text in options.items():
			w.addItem(text, key)
		w.currentIndexChanged.connect(lambda _: self.put(path, w.currentData()))
		return self._add(path, label, w, lambda v: w.setCurrentIndex(w.findData(v)))

	def color(self, path, label):
		w = ColorButton()
		w.changed.connect(lambda v: self.put(path, v))
		return self._add(path, label, w, w.set)

	def offset(self, path, labels):
		"""3 つの数の組を、それぞれの欄に分ける。"""
		boxes = []
		for i, label in enumerate(labels):
			w = Decimal(minimum=-5, maximum=5, singleStep=0.1, decimals=2, suffix=" m", keyboardTracking=False)
			w.valueChanged.connect(lambda v, i=i: self.put(path, [round(v, 2) if k == i else old for k, old in enumerate(self.value(path))]))
			self._row(path, label, w)
			tips.put(w, tips.VALUES[path][i])
			boxes.append(w)

		def load(value):
			for w, v in zip(boxes, value):
				w.blockSignals(True)
				w.setValue(v)
				w.blockSignals(False)
		self.loaders[path] = (boxes[0], load)
		self._load(path)


def scroll(widget):
	area = QScrollArea(widgetResizable=True, horizontalScrollBarPolicy=Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
	area.setWidget(widget)
	return area


class MapPanel(Form):
	"""マップ、並べ方、パーツの割り当て。"""

	NAMES = {"doorWall": "扉付き壁", "door": "扉", "pillar": "柱", "openingArch": "通路のアーチ", "floor": "床", "ceiling": "天井",
		"upperWall": "吹き抜けの上の壁", "bridge": "橋", "grate": "上が見える天井", "stairsUp": "上り階段", "stairsDown": "下り階段",
		"torch": "壁の灯り", "grass": "草", "runeFloor": "動く床", "decal": "デカール", "fire": "灯りの炎", "mist": "霧", "dust": "ほこり"}
	# 枠の名前と違う種類のパーツを使うもの
	KINDS = {"upperWall": "wall", "bridge": "floor", "grate": "ceiling", "torch": "object", "grass": "object", "runeFloor": "floor", "fire": "particle", "mist": "particle", "dust": "particle"}

	def __init__(self, session):
		super().__init__(session)
		self.section("フロア")
		self.maps = Choice()
		for key, place in preview.MAPS.items():
			self.maps.addItem(place.title, key)
		self.maps.currentIndexChanged.connect(lambda _: session.choose_map(self.maps.currentData()))
		self._add("map", "タイプ", self.maps, lambda v: self.maps.setCurrentIndex(self.maps.findData(v)))
		self.choice("layout.ceiling", "天井", {"auto": "フロアに合わせる", "on": "あり", "off": "なし"})
		self.integer("layout.tiers", "天井なしの段数", 1, 4)
		self.check("layout.doorsOpen", "すべての扉を開く")
		self.section("割り当て")
		self.walls, self.objects = QListWidget(), QListWidget()
		self.rows.addRow("壁（使うものと割合）", None)
		self.rows.addRow(self.walls)
		self.combos = {}
		for key, label in self.NAMES.items():
			# 長い名前は省いて示し、領域の幅に収める
			w = self.combos[key] = Choice(sizeAdjustPolicy=Choice.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon, minimumContentsLength=8)
			w.activated.connect(lambda _, key=key, w=w: session.set(f"use.{key}", w.currentData()))
			self.rows.addRow(label, w)
			tips.put(w, tips.USE.format(label))
			tips.watch(w.view())
		self.rows.addRow("オブジェクト（使うもの）", None)
		self.rows.addRow(self.objects)
		self.objects.itemChanged.connect(self._objects)
		self.rows.addRow(QPushButton("セットの初期割り当てに戻す", clicked=lambda: session.set("use", {})))
		self.section("並べ方")
		self.choice("layout.pillars", "柱", {"required": "必要な角だけ", "mixed": "不規則に混ぜる", "all": "すべての角"})
		self.number("layout.pillarRatio", "混ぜる割合", 0, 1, 0.05)
		self.integer("layout.seed", "並びの番号", 0, 2 ** 31 - 1)
		self.check("layout.variants", "絵柄違いを混ぜる")
		self.section("視点")
		self.number("camera.height", "高さ", 0.2, 10, 0.1, 2, " m")
		self.number("camera.back", "後ろへ下げる", 0, 2.2, 0.1, 2, " m")
		self.number("camera.fov", "視野", 20, 110, 1, 1, " 度")
		self.box.addStretch()
		tips.describe(self, tips.USE_RESET, fields={"walls": tips.WALLS, "objects": tips.OBJECTS})
		session.reloaded.connect(self.fill)
		session.viewChanged.connect(lambda p: self.fill() if not p or p.startswith("use") else None)
		session.relabeled.connect(lambda _: self.fill())
		self.fill()

	def fill(self):
		"""セットのパーツに合わせて、選択肢を作り直す。表示用の名前で示し、同じ名前を見分けられるよう、説明に ID と説明を出す。"""
		name, store = self.session.view["set"], self.session.store
		kinds, base = {}, {}
		self.titles, self.notes = {}, {}		# ID → 表示用の名前、説明に出す文
		try:
			if name:
				for part in store.names(name, "parts"):
					kinds.setdefault(self._note(Target(name, "parts", part))["kind"], []).append(part)
				kinds["particle"] = store.names(name, "particles")
				for one in kinds["particle"]:
					self._note(Target(name, "particles", one))
				target = parse_target(name)
				base = target.format.fill(store.load(target))["preview"]
		except (ToolError, OSError) as e:
			self.session.failed.emit(getattr(e, "message", str(e)))
			return
		use = self.session.view["use"]
		for key, w in self.combos.items():
			w.clear()
			first = self._key(key, base.get(key))
			w.addItem(f"初期値（{self.titles.get(first, base.get(key, 'なし'))}）", None)
			w.setItemData(0, self.notes.get(first), Qt.ItemDataRole.ToolTipRole)
			for part in kinds.get(self.KINDS.get(key, key), []):
				one = self._key(key, part)
				w.addItem(self.titles[one], part)
				w.setItemData(w.count() - 1, self.notes[one], Qt.ItemDataRole.ToolTipRole)
			w.setCurrentIndex(max(0, w.findData(use.get(key))))
			self._tell(w, tips.USE.format(self.NAMES[key]), w.currentData(Qt.ItemDataRole.ToolTipRole))
		self._fill_walls(kinds.get("wall", []), use.get("walls", base.get("walls", [])))
		self.objects.blockSignals(True)
		self.objects.clear()
		chosen = use.get("objects", base.get("objects", []))
		for part in kinds.get("object", []):
			item = QListWidgetItem(self.titles["parts", part])
			item.setData(Qt.ItemDataRole.UserRole, part)
			item.setToolTip(self.notes["parts", part])
			item.setCheckState(Qt.CheckState.Checked if part in chosen else Qt.CheckState.Unchecked)
			self.objects.addItem(item)
		self.objects.blockSignals(False)
		for w in (self.walls, self.objects):
			w.setFixedHeight(min(190, 8 + sum(w.sizeHintForRow(i) for i in range(w.count()))))

	def _note(self, target):
		"""名前と説明の文を控え、内容を返す。"""
		value = self.session.store.load(target)
		title, memo = _labels(value)
		self.titles[target.kind, target.name] = title or target.name
		self.notes[target.kind, target.name] = f"ID: {target.name}" + (f"\n{memo}" if memo else "")
		return value

	def _key(self, slot, name):
		return "particles" if self.KINDS.get(slot) == "particle" else "parts", name

	def _tell(self, widget, text, note):
		widget.setToolTip(f"{text}\n{note}" if note else text)

	def _fill_walls(self, names, chosen):
		weights = {w["part"]: w.get("weight", 1) for w in chosen}
		self.walls.clear()
		self.rates = {}
		for part in names:
			row, check, rate = QWidget(), QCheckBox(self.titles["parts", part], checked=part in weights), Decimal(minimum=0.1, maximum=100, decimals=1, value=weights.get(part, 1), keyboardTracking=False)
			rate.setFixedWidth(70)
			tips.put(check, tips.WALL)
			self._tell(check, tips.WALL, self.notes["parts", part])
			tips.put(rate, tips.RATE)
			line = QHBoxLayout(row)
			line.setContentsMargins(4, 1, 4, 1)
			line.addWidget(check, 1)
			line.addWidget(rate)
			item = QListWidgetItem()
			item.setSizeHint(QSize(0, 30))
			self.walls.addItem(item)
			self.walls.setItemWidget(item, row)
			self.rates[part] = (check, rate)
			check.toggled.connect(lambda _: QTimer.singleShot(0, self._walls))
			rate.valueChanged.connect(lambda _: QTimer.singleShot(0, self._walls))

	def _walls(self):
		value = [{"part": p, "weight": round(r.value(), 1)} for p, (c, r) in self.rates.items() if c.isChecked()]
		# 壁がないと迷宮にならないため、最後の 1 つは外させない
		if value:
			self.session.set("use.walls", value)
		else:
			self.fill()

	def _objects(self, _):
		items = [self.objects.item(i) for i in range(self.objects.count())]
		value = [i.data(Qt.ItemDataRole.UserRole) for i in items if i.checkState() == Qt.CheckState.Checked]
		QTimer.singleShot(0, lambda: self.session.set("use.objects", value))

	def assign(self, text):
		"""一覧の「迷宮で使う」。"""
		target = parse_target(text)
		part = self.session.store.load(target)
		slot = "grate" if part.get("openAbove") else SLOT_OF.get(part["kind"])
		if slot is None:
			self.session.failed.emit("穴の側面は、床のパーツの side で指定します")
			return
		value = {"walls": [{"part": target.name, "weight": 1}], "objects": [target.name]}.get(slot, target.name)
		self.session.set(f"use.{slot}", value)
		view = self.session.view
		if preview.shows(view["map"], view, slot):
			return
		found = next((key for key in preview.MAPS if preview.shows(key, view, slot)), None)
		if found:
			self.session.choose_map(found)
			self.session.notice.emit(f"置く場所のあるタイプ「{preview.MAPS[found].title}」に切り替えました")
		else:
			self.session.notice.emit("天井を「なし」にしているため、表示されません")


class HistoryPanel(QWidget):
	def __init__(self, session):
		super().__init__()
		self.session = session
		self.items = QListWidget(wordWrap=True)
		self.items.currentRowChanged.connect(self._enable)
		self.compare = QPushButton("変更前と比べる", clicked=self._compare)
		self.restore = QPushButton("この作業の前に戻す", clicked=self._restore)
		for button in (self.compare, self.restore):
			# 一覧で Enter を押しただけで動かないようにする
			button.setAutoDefault(False)
		note = QLabel("戻した内容は、保存するとファイルに書かれます。保存した後も履歴に残り、同じ方法で取り消せます。", wordWrap=True)
		box = QVBoxLayout(self)
		for w in (self.items, self.compare, self.restore, note):
			box.addWidget(w)
		tips.describe(self, tips.HISTORY, fields={"items": tips.HISTORY_LIST})
		session.reloaded.connect(self.reload)
		session.workChanged.connect(lambda _: self.reload())
		session.saved.connect(self.reload)
		self.reload()

	def reload(self):
		row = self.items.currentRow()
		try:
			# 先頭の None は、まだ保存していない変更
			self.works = [*([None] if self.session.dirty else []), *self.session.works()]
		except ToolError as e:
			self.works = []
			self.session.failed.emit(e.message)
		self.items.clear()
		for work in self.works:
			self.items.addItem(self.describe(work))
		self.items.setCurrentRow(min(row, self.items.count() - 1))
		self._enable()

	def describe(self, work):
		if work is None:
			return f"未保存  {self.session.text}\n変わるファイル {len(self.session.pending)} 個"
		entry = work["entries"][0]
		title = entry["work"]["text"] if entry["work"] else "ツールの外での変更"
		names = list(dict.fromkeys(c["path"].split("/")[-1].split(".")[0] for e in work["entries"] for c in e["changes"]))
		files = "、".join(names[:5]) + (f" ほか {len(names) - 5} 個" if len(names) > 5 else "")
		return f"{entry['time'][5:16].replace('T', ' ').replace('-', '/')}  {title}\n{files}"

	def _enable(self, _=None):
		row = self.items.currentRow()
		self.restore.setEnabled(row >= 0)
		self.compare.setEnabled(row >= 0 and self.works[row] is not None)

	def _compare(self):
		work = self.works[self.items.currentRow()]
		self.session.compare(work, self.describe(work).split("\n")[0])

	def _restore(self):
		work = self.works[self.items.currentRow()]
		if work is None:
			if QMessageBox.question(self, "未保存の変更の破棄", "保存していない変更を破棄しますか？") == QMessageBox.StandardButton.Yes:
				self.session.discard()
			return
		later = self.items.currentRow()
		text = f"「{self.describe(work).splitlines()[0]}」の前の状態に戻しますか？"
		if later:
			text += f"\n\nその後に行った {later} 件の作業も取り消されます。"
		if QMessageBox.question(self, "前の状態に戻す", text) == QMessageBox.StandardButton.Yes:
			self.session.restore(work)


class HistoryDialog(QDialog):
	"""履歴の一覧。比較を見ながら選び直せるよう、開いたままメイン画面を操作できる。"""

	def __init__(self, session, parent):
		super().__init__(parent)
		self.setWindowTitle("履歴")
		self.resize(440, 560)
		self.panel = HistoryPanel(session)
		close = QPushButton("閉じる", clicked=self.close)
		close.setAutoDefault(False)
		line = QHBoxLayout()
		line.setContentsMargins(9, 0, 9, 9)
		line.addStretch(1)
		line.addWidget(close)
		box = QVBoxLayout(self)
		box.setContentsMargins(0, 0, 0, 0)
		box.addWidget(self.panel, 1)
		box.addLayout(line)
		tips.describe(self, tips.HISTORY_DIALOG)

	def open_beside(self):
		"""すでに開いていれば、手前に出す。"""
		self.show()
		self.raise_()
		self.activateWindow()


class PreviewDialog(QDialog):
	"""プレビューの縦横比と、カメラの縦の画角。

	手順の参考: DungeonFloorMaster dungeon_floor_master/gui/dialogs.py の PreviewDialog
	コミット: c13a12866c569982e6ba43c658326624b6e9e94d
	変更点: 値は、プロジェクトの設定ではなく、画面の表示設定に残す。
	"""

	def __init__(self, session, parent):
		super().__init__(parent)
		self.session = session
		self.setWindowTitle("プレビューの設定")
		low, high = preview.SIZES
		self.wide, self.tall = (Whole(minimum=low, maximum=high, suffix=" px") for _ in range(2))
		self.angle = Decimal(minimum=20, maximum=110, decimals=1, suffix=" 度")
		self.ratio = QLabel("")
		form = QFormLayout(self)
		for text, w in (("幅", self.wide), ("高さ", self.tall), ("縦横比", self.ratio), ("カメラの縦の画角", self.angle)):
			form.addRow(text, w)
		note = QLabel("幅と高さは、「全体表示」を外したときの縦横比に使います。画角は、どちらの表示にも効き、プレビューの右側の「視野」と同じものです。", wordWrap=True)
		theme.paint(note, "color: {weak};")
		form.addRow(note)
		box = QDialogButtonBox()
		for text, role, run in (("決定", QDialogButtonBox.ButtonRole.AcceptRole, self.accept), ("やめる", QDialogButtonBox.ButtonRole.RejectRole, self.reject), ("既定の値", QDialogButtonBox.ButtonRole.ResetRole, self._reset)):
			box.addButton(text, role).clicked.connect(run)
		form.addRow(box)
		tips.describe(self, tips.PREVIEW, fields=tips.PREVIEW_FIELDS)
		for w in (self.wide, self.tall):
			w.valueChanged.connect(self._ratio)
		self._show(session.view)
		self._ratio()

	def _show(self, view):
		self.wide.setValue(view["screen"]["size"][0])
		self.tall.setValue(view["screen"]["size"][1])
		self.angle.setValue(view["camera"]["fov"])

	def _reset(self):
		self._show(preview.VIEW.fill({}))

	def _ratio(self):
		w, h = self.wide.value(), self.tall.value()
		part = math.gcd(w, h)
		self.ratio.setText(f"{w // part}:{h // part}（{w / h:.3f}）")

	def accept(self):
		self.session.set("screen.size", [self.wide.value(), self.tall.value()])
		self.session.set("camera.fov", round(self.angle.value(), 1))
		super().accept()
