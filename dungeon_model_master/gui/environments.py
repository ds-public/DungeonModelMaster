"""「環境」の画面。パーツセットの環境（光、フォグ、空、色味、画面の演出）の一覧と、選んだ環境の編集。

マップエディタ（DungeonFloorMaster）では、ここで作った環境を選んで使う。変更は、保存するまでファイルに書かない。
"""

from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtWidgets import (
	QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QInputDialog, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QWidget,
)

from ..assets import environments, formats
from ..assets.store import Target
from ..errors import ToolError
from . import tips
from .fields import Choice, Decimal, Whole
from .panels import TIMES, ColorButton, Form

ROLE = Qt.ItemDataRole.UserRole
DELAY = 150		# 続けて変えた値を、1 回の変更にまとめる時間（ミリ秒）
MOTIONS = {"leaf": "葉（揺れながら落ちる）", "snow": "雪（まっすぐ落ちる）", "spore": "胞子（漂って明滅する）"}
KINDS = {"custom": "カスタム（下の設定のまま）", "clock": "ゲームの時刻に従う", **TIMES}


def pictures(session, first, used=()):
	"""選べるテクスチャの (ID, 表示用の名前, マウスを重ねると出す ID と説明)。first の種類を先に並べる。使っているものは、見つからなくても並べる。"""
	name, store = session.view["set"], session.store
	if not name:
		return []
	names = store.names(name, "textures")
	order = dict.fromkeys([*used, *(n for n in store.load(Target(name)).get(first, ()) if n in names), *names])
	out = []
	for one in order:
		target = Target(name, "textures", one)
		try:
			value = store.load(target)
		except (ToolError, OSError):
			value = {}
		out.append((one, value.get("name") or one, "\n".join(filter(None, (f"ID: {one}", value.get("memo"))))))
	return out


class LayerDialog(QDialog):
	"""背景の絵の 1 枚の設定。"""

	LABELS = {"bottom": "下端の高さ", "top": "上端の高さ", "repeat": "1 周の繰り返し（0 は自動）", "turn": "回す角度", "color": "掛ける色", "haze": "霞の濃さ"}

	def __init__(self, parent, layer, names):
		super().__init__(parent)
		self.setWindowTitle("背景の絵")
		self.values = dict(layer)
		form, self.fields = QFormLayout(self), {}
		texture = Choice()
		for one, title, note in names:
			texture.addItem(title, one)
			texture.setItemData(texture.count() - 1, note, Qt.ItemDataRole.ToolTipRole)
		texture.setCurrentIndex(max(0, texture.findData(layer.get("texture"))))
		self.values["texture"] = texture.currentData()
		texture.activated.connect(lambda _: self._put("texture", texture.currentData()))
		self._add("texture", "絵", texture)
		for key, label in self.LABELS.items():
			field = formats.PICTURE.fields[key]
			if key == "color":
				w = ColorButton()
				w.set(layer.get(key, field.default))
				w.changed.connect(lambda v, w=w, key=key: (w.set(v), self._put(key, v)))
			else:
				whole = field.integer
				w = (Whole if whole else Decimal)(minimum=field.low, maximum=field.high)
				if not whole:
					w.setSingleStep(0.05 if key == "haze" else 1)
				w.setValue(layer.get(key, field.default))
				w.valueChanged.connect(lambda v, key=key: self._put(key, v if isinstance(v, int) else round(v, 2)))
			self._add(key, label, w)
		far = QCheckBox("高さを、地平からの角度（度）で決める", checked=layer.get("far", False))
		far.toggled.connect(lambda v: self._put("far", v))
		self._add("far", "遠景", far)
		self.buttons = QDialogButtonBox()
		for text, role, run in (("決定", QDialogButtonBox.ButtonRole.AcceptRole, self.accept), ("やめる", QDialogButtonBox.ButtonRole.RejectRole, self.reject)):
			self.buttons.addButton(text, role).clicked.connect(run)
		form.addRow(self.buttons)
		tips.describe(self, tips.DIALOG)

	def _add(self, key, label, widget):
		self.fields[key] = widget
		self.layout().addRow(label, widget)
		tips.put(widget, tips.LAYER[key])

	def _put(self, key, value):
		self.values[key] = value


class LayerList(QWidget):
	"""背景の絵の一覧。奥から順に並べる。"""

	def __init__(self, session, changed):
		super().__init__()
		self.session, self.changed, self.layers = session, changed, []
		self.items = QListWidget()
		self.items.setFixedHeight(84)
		self.items.itemDoubleClicked.connect(lambda _: self.edit())
		box = QFormLayout(self)
		box.setContentsMargins(0, 0, 0, 0)
		box.addRow(self.items)
		self.buttons = {}
		for pair in ((("絵を追加", self.add), ("絵の設定…", self.edit)), (("奥へ", self.back), ("絵を外す", self.remove))):
			line = QHBoxLayout()
			for text, run in pair:
				self.buttons[text] = QPushButton(text, clicked=lambda _=False, run=run: run())
				line.addWidget(self.buttons[text])
			box.addRow(line)
		tips.describe(self, tips.LAYERS, fields={"items": tips.LAYER_LIST})

	def show_layers(self, layers):
		row, self.layers = self.items.currentRow(), list(layers)
		found = {one: (title, note) for one, title, note in pictures(self.session, "backdrops", [v["texture"] for v in layers])} if layers else {}
		self.items.clear()
		for layer in map(formats.PICTURE.fill, self.layers):
			title, note = found[layer["texture"]]
			item = QListWidgetItem(f"{title}　{layer['bottom']}～{layer['top']} {'度' if layer['far'] else 'm'}")
			item.setToolTip(note)
			self.items.addItem(item)
		self.items.setCurrentRow(min(max(0, row), len(self.layers) - 1))

	def _ask(self, layer):
		names = pictures(self.session, "backdrops", [layer["texture"]] if layer else ())
		if not names:
			self.session.notice.emit("背景に使えるテクスチャが、パーツセットにありません")
			return None
		dialog = LayerDialog(self, layer, names)
		return dialog.values if dialog.exec() else None

	def add(self):
		if len(self.layers) >= formats.AIR["sky"].fields["layers"].high:
			self.session.notice.emit("背景の絵は 4 枚までです")
		elif found := self._ask({}):
			self.changed([*self.layers, found])

	def edit(self):
		row = self.items.currentRow()
		if row >= 0 and (found := self._ask(self.layers[row])):
			self.changed([*self.layers[:row], found, *self.layers[row + 1:]])

	def back(self):
		row = self.items.currentRow()
		if row > 0:
			layers = list(self.layers)
			layers[row - 1:row + 1] = layers[row], layers[row - 1]
			self.items.setCurrentRow(row - 1)
			self.changed(layers)

	def remove(self):
		row = self.items.currentRow()
		if row >= 0:
			self.changed(self.layers[:row] + self.layers[row + 1:])


class EnvironmentPanel(Form):
	"""「変える設定」で時間帯を選ぶと、同じ入力欄で、その時間帯だけの値を変えられる。

	texture で始まる項目だけは、パーツセットではなく、この PC の表示設定とする。
	"""

	def __init__(self, session):
		super().__init__(session)
		self.waiting, self.backs, self.item = {}, {}, None
		self.timer = QTimer(self, singleShot=True, interval=DELAY, timeout=self.commit)
		self.layers = LayerList(session, lambda v: (self.put("sky.layers", v), self.commit()))
		self._header()
		self._groups()
		self._screen()
		self.section("テクスチャの表示（この PC での見え方だけ）")
		self.check("texture.sharp", "くっきり")
		self.check("texture.normal", "法線マップを使う")
		self.box.addStretch()
		tips.describe(self, tips.ENVIRONMENTS, fields=tips.ENVIRONMENT_FIELDS)
		for path, buttons in self.backs.items():
			for button in buttons:
				tips.put(button, tips.RESTORE)
		session.aired.connect(self.load)
		session.reloaded.connect(self.load)
		session.relabeled.connect(lambda _: self.load())
		self.load()

	# ---- 欄を並べる ----

	def section(self, title):
		"""左の狭い領域に収まるよう、長いラベルは、欄の上に置く。"""
		group = super().section(title)
		self.rows.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
		return group

	def _header(self):
		self.section("環境の一覧")
		self.chooser = Choice(sizeAdjustPolicy=Choice.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon, minimumContentsLength=8)
		self.chooser.activated.connect(lambda _: self._choose())
		self.rows.addRow(self.chooser)
		self.buttons = {}
		for group in ((("追加…", self.add), ("複製…", self.copy), ("削除", self.remove)), (("前へ", lambda: self.shift(-1)), ("後へ", lambda: self.shift(1)), ("既定値に戻す", self.clear))):
			line = QHBoxLayout()
			for text, run in group:
				self.buttons[text] = QPushButton(text, clicked=lambda _=False, run=run: run())
				self.buttons[text].setMinimumWidth(40)
				line.addWidget(self.buttons[text])
			self.rows.addRow(line)
		self.name, self.id = QLineEdit(maxLength=formats.NAME_LIMIT), QLineEdit(maxLength=64)
		self.memo = QPlainTextEdit()
		self.memo.setFixedHeight(52)
		self.memo.setTabChangesFocus(True)
		for key, label, w in (("id", "ID", self.id), ("name", "名前", self.name)):
			self.rows.addRow(label, w)
			w.editingFinished.connect(lambda key=key, w=w: self._text(key, w.text().strip()))
		self.rows.addRow("説明", self.memo)
		self.memo.textChanged.connect(lambda: self._text("memo", self.memo.toPlainText()))
		self.section("時間帯")
		self.time, self.part = Choice(), Choice()
		for key, text in KINDS.items():
			self.time.addItem(text, key)
		self.time.activated.connect(lambda _: (self._wait("time", self.time.currentData()), self.commit()))
		self.rows.addRow("時間帯", self.time)
		self.part.addItem("全時間帯の元", "")
		for key, text in TIMES.items():
			self.part.addItem(f"{text}だけ", key)
		self.part.activated.connect(lambda _: self._turn())
		self.rows.addRow("変える設定", self.part)

	def _groups(self):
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
		self.section("天井のない場所の上側")
		self.choice("sky.kind", "見え方", {"dark": "闇に溶ける", "sky": "空を描く", "backdrop": "空と背景の絵"})
		self.number("sky.darkStart", "溶け始める高さ", 0, 50, 0.5, 1, " m")
		self.number("sky.darkEnd", "溶けきる高さ", 0.5, 100, 0.5, 1, " m")
		self.color("sky.top", "空の上の色")
		self.color("sky.horizon", "地平の色")
		self.number("sky.mist", "霞の濃さ", 0, 1, 0.05)
		self.color("sky.tint", "背景の絵に掛ける色")
		self.rows.addRow("背景の絵（奥から順）", self._back("sky.layers", None))
		self.rows.addRow(self.layers)
		self.loaders["sky.layers"] = (self.layers, self.layers.show_layers)
		self.section("画面全体の色味")
		self.number("tone.saturation", "鮮やかさ", 0, 3, 0.05)
		self.number("tone.brightness", "明るさ", 0, 3, 0.05)
		self.number("tone.contrast", "明暗の差", 0, 3, 0.05)
		self.color("tone.tint", "掛ける色")

	def _screen(self):
		"""画面の演出。時間帯によらない。"""
		self.fall = self.section("画面の演出（最も手前に降らせる）")
		self.fall.setCheckable(True)
		self.fall.toggled.connect(self._fall)
		self.falling = QListWidget()
		self.falling.setFixedHeight(112)
		self.falling.itemChanged.connect(lambda _: self._pick())
		self.rows.addRow(self.falling)
		self.choice("screen.motion", "動かし方", MOTIONS)
		self.integer("screen.density", "見える数", 1, 300)
		self.sizes = []
		for i, label in enumerate(("奥の大きさ", "手前の大きさ")):
			w = Decimal(minimum=0.001, maximum=0.5, singleStep=0.005, decimals=3, keyboardTracking=False)
			w.valueChanged.connect(lambda v, i=i: self._size(i, round(v, 3)))
			self._row("screen.size", label, w)
			tips.put(w, tips.VALUES["screen.size"][i])
			self.sizes.append(w)
		self.loaders["screen.size"] = (self.sizes[0], self._show_sizes)
		self.number("screen.speed", "速さ", 0, 5)
		self.number("screen.wind", "横へ流す（負で左）", -3, 3)
		self.color("screen.color", "掛ける色")
		self.number("screen.glow", "光らせる強さ", 0, 5)

	def _back(self, path, widget):
		"""値の欄と、既定値に戻すボタン。"""
		out = QWidget()
		line = QHBoxLayout(out)
		line.setContentsMargins(0, 0, 0, 0)
		button = QPushButton("戻す", clicked=lambda: (self._wait(self._path(path), None), self.commit()))
		button.setMaximumWidth(44)
		if widget is None:
			line.addStretch(1)
		else:
			line.addWidget(widget, 1)
		line.addWidget(button)
		self.backs.setdefault(path, []).append(button)
		return out

	def _row(self, path, label, widget):
		self.rows.addRow(label, widget if path.startswith("texture.") else self._back(path, widget))

	# ---- 値を見せる ----

	def value(self, path):
		if path.startswith("texture."):
			return super().value(path)
		if self.item is None:
			return None
		at = self.shown
		for key in path.split("."):
			at = at.get(key) if isinstance(at, dict) else None
		return at

	def refresh(self, changed=""):
		"""表示設定が変わったとき。"""
		if changed in ("", "environment"):
			self.load()
		elif changed.startswith("texture"):
			super().refresh(changed)

	def load(self):
		"""選んでいる環境を欄に写す。入力の途中なら、先に反映する。"""
		if self.waiting:
			self.commit()
			return
		items = self.session.airs()
		index = self.session.air_index(items)
		self.item, value = items[index], environments.full(items[index])
		blockers = [QSignalBlocker(w) for w in (self.chooser, self.name, self.id, self.memo, self.time, self.fall, self.falling)]
		self.chooser.clear()
		for item in items:
			self.chooser.addItem(item.get("name") or item["id"], item["id"])
			self.chooser.setItemData(self.chooser.count() - 1, "\n".join(filter(None, (f"ID: {item['id']}", item.get("memo")))), Qt.ItemDataRole.ToolTipRole)
		self.chooser.setCurrentIndex(index)
		for key, w in (("name", self.name), ("id", self.id)):
			w.setText(value[key])
		if self.memo.toPlainText() != value["memo"]:
			self.memo.setPlainText(value["memo"])
		self.time.setCurrentIndex(self.time.findData(value["time"]))
		time = self.part.currentData()
		self.shown = value
		if time:
			# その時間帯に、実際に使う値を見せる
			self.shown = {**value, **environments.shown({**value, "time": time})}
			self.shown["fog"] = {**self.shown["fog"], **self._reach(value, time)}
		self.shown = {**self.shown, "screen": value.get("screen") or {"texture": [], "motion": "leaf", **formats.MOTIONS["leaf"]}}
		self._show_fall("screen" in value)
		del blockers
		Form.refresh(self)
		own = self.item.get("times", {}).get(time, {}) if time else self.item
		for path, buttons in self.backs.items():
			group, key = path.split(".")
			for button in buttons:
				button.setEnabled(key in (self.item if group == "screen" else own).get(group, {}))
		self.backs["screen.motion"][0].hide()		# 動かし方は、必ず要る
		for text, on in (("削除", len(items) > 1), ("前へ", index > 0), ("後へ", index < len(items) - 1), ("追加…", len(items) < environments.LIMIT), ("複製…", len(items) < environments.LIMIT)):
			self.buttons[text].setEnabled(on)
		self.setEnabled(bool(self.session.view["set"]))

	def _reach(self, value, time):
		"""倍率を掛ける前の、フォグの距離。"""
		out = dict(value["fog"])
		for source in (environments.daytime.PRESETS[time], value["times"].get(time, {})):
			out.update(source.get("fog", {}))
		return out

	def _show_sizes(self, value):
		for w, v in zip(self.sizes, value):
			w.blockSignals(True)
			w.setValue(v)
			w.blockSignals(False)

	def _show_fall(self, on):
		used = self.shown["screen"]["texture"]
		self.fall.setChecked(on)
		self.falling.clear()
		for one, title, note in pictures(self.session, "overlays", used):
			item = QListWidgetItem(title)
			item.setData(ROLE, one)
			item.setToolTip(note)
			item.setCheckState(Qt.CheckState.Checked if one in used else Qt.CheckState.Unchecked)
			self.falling.addItem(item)

	# ---- 値を変える ----

	def _path(self, path):
		"""変える時間帯に合わせた経路。"""
		time = self.part.currentData()
		return f"times.{time}.{path}" if time and path.split(".")[0] in formats.AIR else path

	def _wait(self, path, value):
		self.waiting[path] = value
		self.timer.start()

	def put(self, path, value):
		if path.startswith("texture."):
			super().put(path, value)
			return
		self._wait(self._path(path), value)
		# 始まりと終わりの順が逆にならないよう、もう片方を動かす
		for group, low, high in (("fog", "start", "end"), ("sky", "darkStart", "darkEnd")):
			if path in (f"{group}.{low}", f"{group}.{high}"):
				first = path.endswith(low)
				other = f"{group}.{high if first else low}"
				now = self.waiting.get(self._path(other), self.value(other))
				if (value >= now) if first else (value <= now):
					self._wait(self._path(other), max(value + 0.5 if first else value - 0.5, 0.0))

	def _text(self, key, value):
		if self.item is not None and value != self.item.get(key, ""):
			self._wait(key, value if value or key == "id" else None)

	def _size(self, i, value):
		"""奥より手前を小さくしない。"""
		pair = list(self.waiting.get("screen.size", self.value("screen.size")))
		pair[i] = value
		self._wait("screen.size", [min(pair[0], value), pair[1]] if i else [pair[0], max(value, pair[1])])

	def _pick(self):
		found = [self.falling.item(i).data(ROLE) for i in range(self.falling.count()) if self.falling.item(i).checkState() == Qt.CheckState.Checked]
		if len(found) > formats.SCREEN["texture"].high:
			self.session.notice.emit("降らせる絵は 8 種類までです")
			QTimer.singleShot(0, self.load)
		else:
			# 絵がなくなったら、演出もなくす
			self._wait(*(("screen.texture", found) if found else ("screen", None)))

	def _fall(self, on):
		self.commit()
		names = pictures(self.session, "overlays") if on else []
		if on and not names:
			self.session.notice.emit("降らせるテクスチャが、パーツセットにありません")
			self.load()
			return
		for path, value in ({"screen.texture": [names[0][0]], "screen.motion": "leaf"} if on else {"screen": None}).items():
			self._wait(path, value)
		self.commit()

	def commit(self):
		"""待っている変更を反映する。"""
		self.timer.stop()
		given, self.waiting = self.waiting, {}
		if given and self.item is not None:
			id = self.item["id"]
			if not self.session.change_airs(lambda items: environments.put(items[environments.find(items, id)], given)):
				self.load()

	def _choose(self):
		id = self.chooser.currentData()
		self.commit()
		self.session.choose_air(id)
		self.load()

	def _turn(self):
		"""変える時間帯を選び直す。プレビューも、その時間帯にする。"""
		self.commit()
		if self.part.currentData():
			self.session.set("time", self.part.currentData())
		self.load()

	def _named(self, title, text):
		self.commit()
		name, good = QInputDialog.getText(self, title, "名前", text=text)
		return name.strip()[:formats.NAME_LIMIT] if good else ""

	def add(self):
		if name := self._named("環境の追加", ""):
			self._append({}, name)

	def copy(self):
		source = {k: v for k, v in self.item.items() if k not in environments.TEXTS}
		if name := self._named("環境の複製", f"{self.item.get('name') or self.item['id']}の写し"):
			self._append(source, name)

	def _append(self, source, name):
		"""ID は仮に付け、後から変えられるようにする。"""
		self.session.change_airs(lambda items: environments.add(items, {"id": environments.free(items, f"environment_{len(items) + 1}"), "name": name, **source}), lambda items: len(items) - 1)

	def remove(self):
		self.commit()
		index, title = self.session.air_index(), self.item.get("name") or self.item["id"]
		if QMessageBox.question(self, "環境の削除", f"「{title}」を削除しますか？\nこの環境を使っている作成済みのマップでは、環境が見つからなくなります。") == QMessageBox.StandardButton.Yes:
			self.session.change_airs(lambda items: environments.remove(items, index))

	def shift(self, step):
		self.commit()
		index = self.session.air_index()
		self.session.change_airs(lambda items: environments.move(items, index, index + step), lambda items: index + step)

	def clear(self):
		"""名前などを残して、値をすべて既定に戻す。"""
		self.commit()
		index = self.session.air_index()

		def action(items):
			items[index] = {k: v for k, v in items[index].items() if k in environments.TEXTS}
		self.session.change_airs(action)
