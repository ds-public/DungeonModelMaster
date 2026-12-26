"""左の一覧と、右の設定。"""

import datetime
import math

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
	QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QGroupBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu,
	QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSpinBox, QToolButton, QVBoxLayout, QWidget,
)

from .. import preview
from ..assets import formats
from ..assets.store import Target, parse_target
from ..errors import ToolError
from . import theme, tips
from .canvas import thumbnail
from .qt_dialogs import ColorDialog
from .session import LABELED
from .stage import Flow

KIND_NAMES = {"parts": "パーツ", "textures": "テクスチャ", "animations": "アニメーション", "particles": "パーティクル"}
# パーツの種類のタブ → 含める種類。どの種類も、どれか 1 つに入れる
GROUPS = {
	"すべて": formats.PART_KINDS, "壁": ("wall", "doorWall", "door", "openingArch"), "床": ("floor", "floorSide", "decal"), "天井": ("ceiling",), "柱": ("pillar",),
	"階段": ("stairsUp", "stairsDown"), "置物": ("object",),
}
TIMES = {"custom": "カスタム", "morning": "朝", "day": "昼", "evening": "夕", "night": "夜"}
LABELS = Qt.ItemDataRole.UserRole + 4		# 一覧の項目に持たせる、[表示用の名前, メモ]
UNSEEN = Qt.ItemDataRole.UserRole + 5		# 一覧の項目に「更新」の印が付いているか
SLOT_OF = {"wall": "walls", "doorWall": "doorWall", "door": "door", "pillar": "pillar", "openingArch": "openingArch", "floor": "floor", "ceiling": "ceiling", "object": "objects", "stairsUp": "stairsUp", "stairsDown": "stairsDown", "decal": "decal"}


def _labels(target, value):
	"""[表示用の名前, メモ]。名前とメモを持たない種類なら、どちらも空。"""
	return [value.get(k, "") if target.kind in LABELED else "" for k in formats.LABELS]


class GroupTabs(QWidget):
	"""パーツを種類で絞り込むタブ。幅が足りなければ折り返す。"""

	changed = Signal()

	def __init__(self):
		super().__init__()
		self.group, self.buttons = QButtonGroup(self), {}
		line = Flow(self, 0)
		line.setContentsMargins(0, 0, 0, 0)
		for text in GROUPS:
			button = self.buttons[text] = QPushButton(text, checkable=True, focusPolicy=Qt.FocusPolicy.NoFocus)
			self.group.addButton(button)
			line.addWidget(button)
		self.buttons["すべて"].setChecked(True)
		theme.paint(self, "QPushButton {{ border: 1px solid palette(mid); padding: 4px 6px; background: palette(button); }} QPushButton:hover {{ background: palette(midlight); }} QPushButton:checked {{ background: palette(highlight); color: palette(highlighted-text); }}")
		self.group.buttonToggled.connect(lambda _, on: on and self.changed.emit())

	def kinds(self):
		return GROUPS[self.group.checkedButton().text()]


class AssetList(QWidget):
	use = Signal(str)
	exclude = Signal(str)
	add = Signal()
	add_set = Signal()
	edit_set = Signal()
	delete_set = Signal()

	def __init__(self, session, renderer):
		super().__init__()
		self.session, self.renderer = session, renderer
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
		self.search = QLineEdit(placeholderText="名前、説明、メモで検索", clearButtonEnabled=True)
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
		tips.watch(self.sets.view())
		tips.put(self.search.findChild(QToolButton), tips.CLEAR)
		# 縮小画像は、操作を止めないよう 1 つずつ作る
		self.waiting, self.icons = [], {}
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
		order = list(KIND_NAMES)
		for target in sorted((t for t in store.targets(name) if t.kind in order), key=lambda t: order.index(t.kind)) if name else []:
			try:
				value, when = store.load(target), store.path(target).stat().st_mtime
			except (ToolError, OSError):
				value, when = {"description": "読み込めません"}, 0
			item = QListWidgetItem()
			item.setData(Qt.ItemDataRole.UserRole, str(target))
			item.setData(Qt.ItemDataRole.UserRole + 1, value.get("description", ""))
			item.setData(LABELS, _labels(target, value))
			item.setData(Qt.ItemDataRole.UserRole + 2, datetime.datetime.fromtimestamp(when).strftime("%m/%d %H:%M"))
			item.setData(Qt.ItemDataRole.UserRole + 3, value.get("kind", ""))
			item.setToolTip(value.get("description", ""))
			item.setSizeHint(QSize(0, 64))
			self.items.addItem(item)
			self._label(item)
			if str(target) in self.icons:
				item.setIcon(self.icons[str(target)])
			self.waiting.append(str(target))
			if str(target) == self.session.view["selected"]:
				self.items.setCurrentItem(item)
		self.items.blockSignals(False)
		self.guide.setText("" if self.items.count() else "このパーツセットは空です。AI にパーツの作成を頼むか、下の「パーツを追加…」で追加してください。空のままでは、書き出せません。" if name else "パーツセットがありません。上の「⋯」から追加するか、AI に作成を頼んでください。")
		self.guide.setVisible(not self.items.count())
		self.filter()
		self.painter.start()

	def _list_sets(self):
		"""表示用の名前で並べる。名前のないものは識別名で示し、同じ名前が複数あれば識別名を添える。"""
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
			self.sets.setItemData(self.sets.count() - 1, f"id: {name}" + (f"\n{memo}" if memo else ""), Qt.ItemDataRole.ToolTipRole)
		self.sets.setCurrentIndex(self.sets.findData(chosen))
		self.sets.setEnabled(bool(found))
		self.sets.setToolTip(tips.ASSETS["sets"] + (f"\n{self.sets.currentData(Qt.ItemDataRole.ToolTipRole)}" if chosen in found else ""))
		self.join.setEnabled(chosen in found)

	def _set_menu(self):
		menu = QMenu(self)
		menu.addAction("パーツセットを追加…", self.add_set.emit)
		for text, signal in (("名前とメモを変更…", self.edit_set), ("パーツセットを削除…", self.delete_set)):
			menu.addAction(text, signal.emit).setEnabled(self.session.view["set"] is not None)
		tips.describe_menu(menu, tips.SET_MENU)
		menu.popup(self.more.mapToGlobal(self.more.rect().bottomLeft()))

	def _label(self, item):
		target = parse_target(item.data(Qt.ItemDataRole.UserRole))
		new = self.session.unseen(target)
		item.setData(UNSEEN, new)
		title = item.data(LABELS)[0]
		item.setText(f"{target.name}{f'　{title}' if title else ''}{'   ● 更新' if new else ''}\n{KIND_NAMES[target.kind]}  {item.data(Qt.ItemDataRole.UserRole + 2)}")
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
		self.see.setVisible(any(item.data(UNSEEN) and not item.isHidden() for item in self._each()))

	def _relabel(self, name):
		"""名前、メモ、説明などを変えた項目だけを直す。並べ直すと、押そうとしている項目がずれるため。"""
		target = parse_target(name)
		value = self.session.store.load(target)
		for item in self._each():
			if item.data(Qt.ItemDataRole.UserRole) == name:
				item.setData(LABELS, _labels(target, value))
				item.setData(Qt.ItemDataRole.UserRole + 1, value.get("description", ""))
				item.setToolTip(value.get("description", ""))
				self._label(item)
		self.filter()

	def _each(self):
		return [self.items.item(i) for i in range(self.items.count())]

	def _paint(self):
		if not self.waiting:
			self.painter.stop()
			return
		name = self.waiting.pop(0)
		picture = thumbnail(self.renderer, self.session.store, parse_target(name))
		for item in self._each():
			if item.data(Qt.ItemDataRole.UserRole) == name and picture is not None:
				self.icons[name] = QIcon(QPixmap.fromImage(picture))
				item.setIcon(self.icons[name])

	def filter(self):
		kind, words = self.kind.currentData(), self.search.text().lower().split()
		# タブは、パーツだけを表示しているときに使う
		self.groups.setVisible(kind == "parts")
		kinds = self.groups.kinds() if kind == "parts" else None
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
			if kind in SLOT_OF:
				menu.addAction("迷宮で使う", lambda: self.use.emit(name))
				menu.addSeparator()
			menu.addAction("パーツセットから除外", lambda: self.exclude.emit(name))
			tips.describe_menu(menu, tips.ASSET_MENU)
			menu.popup(self.items.viewport().mapToGlobal(at))


class LabelBar(QWidget):
	"""選んでいるパーツかパーティクルの、表示用の名前とメモ。打つのを少し止めるか、ほかを操作すると、未保存の変更になる。"""

	def __init__(self, session):
		super().__init__()
		self.session, self.target, self.typed = session, None, False
		self.name = QLineEdit(maxLength=formats.NAME_LIMIT)
		self.memo = QPlainTextEdit(tabChangesFocus=True, placeholderText="マップエディタの一覧で、名前にマウスを重ねたときに出る文")
		self.memo.setFixedHeight(self.memo.fontMetrics().lineSpacing() * 3 + 14)
		self.timer = QTimer(self, singleShot=True, interval=500, timeout=self.commit)
		self.name.textEdited.connect(self._type)
		self.name.editingFinished.connect(self.commit)
		self.memo.textChanged.connect(self._type)
		self.memo.installEventFilter(self)
		rows = QFormLayout(self)
		rows.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
		rows.addRow("名前", self.name)
		rows.addRow("メモ", self.memo)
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
			self.session.failed.emit(f"メモは {formats.MEMO_LIMIT} 文字までです。超えた分を除きました")
			memo = memo[:formats.MEMO_LIMIT]
			self._show(self.name.text(), memo)
		self.session.relabel(self.target, name=self.name.text().strip(), memo=memo.strip())

	def load(self, target):
		self.commit()
		shown = target is not None and target.kind in LABELED and self.session.store.exists(target)
		self.setVisible(shown)
		same, self.target = target == self.target, target if shown else None
		if not shown:
			return
		value = target.format.fill(self.session.store.load(target))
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
	"""表示設定の項目と結び付いた入力欄。"""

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

	def _add(self, path, label, widget, load):
		self.rows.addRow(label, widget)
		self.loaders[path] = (widget, load)
		self._load(path)
		tips.put(widget, tips.VALUES[path])
		return widget

	def _load(self, path):
		widget, load = self.loaders[path]
		value = self.session.get(path)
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
		w.toggled.connect(lambda v: self.session.set(path, v))
		return self._add(path, label, w, w.setChecked)

	def number(self, path, label, low, high, step=0.1, digits=2, unit=""):
		w = QDoubleSpinBox(minimum=low, maximum=high, singleStep=step, decimals=digits, suffix=unit, keyboardTracking=False)
		w.valueChanged.connect(lambda v: self.session.set(path, round(v, digits)))
		return self._add(path, label, w, w.setValue)

	def integer(self, path, label, low, high):
		w = QSpinBox(minimum=low, maximum=high, keyboardTracking=False)
		w.valueChanged.connect(lambda v: self.session.set(path, v))
		return self._add(path, label, w, w.setValue)

	def choice(self, path, label, options):
		w = QComboBox()
		for key, text in options.items():
			w.addItem(text, key)
		w.currentIndexChanged.connect(lambda _: self.session.set(path, w.currentData()))
		return self._add(path, label, w, lambda v: w.setCurrentIndex(w.findData(v)))

	def color(self, path, label):
		w = ColorButton()
		w.changed.connect(lambda v: self.session.set(path, v))
		return self._add(path, label, w, w.set)

	def offset(self, path, labels):
		"""3 つの数の組を、それぞれの欄に分ける。"""
		boxes = []
		for i, label in enumerate(labels):
			w = QDoubleSpinBox(minimum=-5, maximum=5, singleStep=0.1, decimals=2, suffix=" m", keyboardTracking=False)
			w.valueChanged.connect(lambda v, i=i: self.session.set(path, [round(v, 2) if k == i else old for k, old in enumerate(self.session.get(path))]))
			self.rows.addRow(label, w)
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


class LightPanel(Form):
	def __init__(self, session):
		super().__init__(session)
		self.section("時間帯")
		self.choice("time", "時間帯", {**TIMES, "custom": "カスタム（下の設定のまま）"})
		self.section("光源")
		self.check("light.on", "点灯")
		self.choice("light.kind", "種類", {"point": "ポイント", "spot": "スポット"})
		self.color("light.color", "色")
		self.number("light.power", "明るさ", 0, 20)
		self.number("light.range", "届く距離", 0.5, 50, 0.5, 1, " m")
		self.number("light.angle", "スポットの角度", 5, 80, 1, 0, " 度")
		self.offset("light.offset", ("右へ", "上へ", "前へ"))
		self.section("環境光")
		self.color("ambient.color", "色")
		self.number("ambient.power", "明るさ", 0, 5, 0.02)
		self.section("太陽と月（天井のない場所）")
		self.check("sun.on", "使う")
		self.color("sun.color", "色")
		self.number("sun.power", "明るさ", 0, 20, 0.05)
		self.number("sun.yaw", "方角（北が 0、右回り）", -360, 360, 5, 0, " 度")
		self.number("sun.pitch", "高さ", 0, 90, 5, 0, " 度")
		self.section("フォグ")
		self.check("fog.on", "使う")
		self.color("fog.color", "色")
		self.number("fog.start", "始まる距離", 0, 200, 0.5, 1, " m")
		self.number("fog.end", "消える距離", 0.5, 500, 0.5, 1, " m")
		self.number("fog.reach", "見える距離の倍率", 0.1, 3, 0.05)
		self.section("天井のないマップの上側")
		self.choice("sky.kind", "見え方", {"dark": "闇に溶ける", "sky": "空を描く", "backdrop": "空と背景の絵"})
		self.number("sky.darkStart", "溶け始める高さ", 0, 50, 0.5, 1, " m")
		self.number("sky.darkEnd", "溶けきる高さ", 0.5, 100, 0.5, 1, " m")
		self.color("sky.top", "空の上の色")
		self.color("sky.horizon", "地平の色")
		self.number("sky.mist", "霞の濃さ", 0, 1, 0.05)
		self.color("sky.tint", "背景の絵に掛ける色")
		self.section("画面全体の色味")
		self.number("tone.saturation", "鮮やかさ", 0, 3, 0.05)
		self.number("tone.brightness", "明るさ", 0, 3, 0.05)
		self.number("tone.contrast", "明暗の差", 0, 3, 0.05)
		self.color("tone.tint", "掛ける色")
		self.section("テクスチャの表示")
		self.check("texture.sharp", "くっきり")
		self.check("texture.normal", "法線マップを使う")
		self.section("設定の保存")
		self.presets = QComboBox()
		self.rows.addRow("保存した設定", self.presets)
		line = QHBoxLayout()
		for text, run in (("呼び出す", self._apply), ("保存", self._save), ("削除", self._delete)):
			line.addWidget(QPushButton(text, clicked=lambda _=False, run=run: run()))
		self.rows.addRow(line)
		self.rows.addRow(QPushButton("既定値に戻す", clicked=lambda: session.apply_preset()))
		self.box.addStretch()
		tips.describe(self, tips.PRESETS, fields={"presets": tips.PRESET})
		self._list()

	def _list(self):
		self.presets.clear()
		self.presets.addItems(sorted(self.session.presets()))

	def _guard(self, action):
		try:
			action()
		except ToolError as e:
			self.session.failed.emit(e.message)
		self._list()

	def _apply(self):
		name = self.presets.currentText()
		if name:
			self._guard(lambda: self.session.apply_preset(name))
			self.presets.setCurrentText(name)

	def _save(self):
		name, good = QInputDialog.getText(self, "設定の保存", "名前", text=self.presets.currentText())
		if good and name.strip():
			self._guard(lambda: self.session.save_preset(name.strip()))
			self.presets.setCurrentText(name.strip())

	def _delete(self):
		name = self.presets.currentText()
		if name and QMessageBox.question(self, "設定の削除", f"「{name}」を削除しますか？") == QMessageBox.StandardButton.Yes:
			self._guard(lambda: self.session.delete_preset(name))


class MapPanel(Form):
	"""マップ、並べ方、パーツの割り当て。"""

	NAMES = {"doorWall": "扉付き壁", "door": "扉", "pillar": "柱", "openingArch": "通路のアーチ", "floor": "床", "ceiling": "天井",
		"upperWall": "吹き抜けの上の壁", "bridge": "橋", "grate": "上が見える天井", "stairsUp": "上り階段", "stairsDown": "下り階段",
		"torch": "壁の灯り", "grass": "草", "runeFloor": "動く床", "decal": "デカール", "fire": "灯りの炎", "mist": "霧", "dust": "ほこり"}
	# 枠の名前と違う種類のパーツを使うもの
	KINDS = {"upperWall": "wall", "bridge": "floor", "grate": "ceiling", "torch": "object", "grass": "object", "runeFloor": "floor", "fire": "particle", "mist": "particle", "dust": "particle"}

	def __init__(self, session):
		super().__init__(session)
		self.section("マップ")
		self.maps = QComboBox()
		for key, place in preview.MAPS.items():
			self.maps.addItem(place.title, key)
		self.maps.currentIndexChanged.connect(lambda _: session.choose_map(self.maps.currentData()))
		self._add("map", "マップ", self.maps, lambda v: self.maps.setCurrentIndex(self.maps.findData(v)))
		self.choice("layout.ceiling", "天井", {"auto": "マップに合わせる", "on": "あり", "off": "なし"})
		self.integer("layout.tiers", "天井なしの段数", 1, 4)
		self.check("layout.doorsOpen", "すべての扉を開く")
		self.section("割り当て")
		self.walls, self.objects = QListWidget(), QListWidget()
		self.rows.addRow("壁（使うものと割合）", None)
		self.rows.addRow(self.walls)
		self.combos = {}
		for key, label in self.NAMES.items():
			# 長い名前は省いて示し、領域の幅に収める
			w = self.combos[key] = QComboBox(sizeAdjustPolicy=QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon, minimumContentsLength=8)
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
		"""セットのパーツに合わせて、選択肢を作り直す。表示用の名前で示し、同じ名前を見分けられるよう、説明に識別名とメモを出す。"""
		name, store = self.session.view["set"], self.session.store
		kinds, base = {}, {}
		self.titles, self.notes = {}, {}		# 識別名 → 表示用の名前、説明に出す文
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
		title, memo = _labels(target, value)
		self.titles[target.kind, target.name] = title or target.name
		self.notes[target.kind, target.name] = f"id: {target.name}" + (f"\n{memo}" if memo else "")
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
			row, check, rate = QWidget(), QCheckBox(self.titles["parts", part], checked=part in weights), QDoubleSpinBox(minimum=0.1, maximum=100, decimals=1, value=weights.get(part, 1), keyboardTracking=False)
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
		self.wide, self.tall = (QSpinBox(minimum=low, maximum=high, suffix=" px") for _ in range(2))
		self.angle = QDoubleSpinBox(minimum=20, maximum=110, decimals=1, suffix=" 度")
		self.ratio = QLabel("")
		form = QFormLayout(self)
		for text, w in (("幅", self.wide), ("高さ", self.tall), ("縦横比", self.ratio), ("カメラの縦の画角", self.angle)):
			form.addRow(text, w)
		note = QLabel("幅と高さは、「全体表示」を外したときの縦横比に使います。画角は、どちらの表示にも効き、「外観設定」の「視野」と同じものです。", wordWrap=True)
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
