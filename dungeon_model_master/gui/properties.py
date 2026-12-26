"""選んでいるパーツ、テクスチャ、アニメーション、パーティクルのプロパティ。

メッシュと絵を決める項目は表示だけとし、そのほかの項目を変えられるようにする。変えたものは、未保存の変更になる。
"""

import copy
import datetime

import numpy as np
from dungeon_kit import boards
from dungeon_kit import animation as motion
from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtWidgets import QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from ..assets import formats, placing
from ..assets.store import Target
from ..errors import ToolError
from ..shape import effects, parts
from ..trial import ON
from . import tips
from .panels import KIND_NAMES, ColorButton, LabelBar

PART_NAMES = {
	"wall": "壁", "doorWall": "扉付きの壁", "door": "扉", "pillar": "柱", "openingArch": "開口部の枠", "floor": "床", "ceiling": "天井", "object": "置物", "floorSide": "床の側面",
	"stairsUp": "上り階段", "stairsDown": "下り階段", "decal": "デカール",
}
AXES = ("X（右）", "Y（上）", "Z（奥行き）")
TRACKS = {"position": "位置", "rotation": "向き", "visible": "表示", "material": "テクスチャ", "color": "光の色", "power": "光の強さ"}
ALIGNS = {"center": "中央", "wall": "壁際", "corner": "部屋の隅", "pillar": "柱の位置"}
MOUNT_LIMIT = formats.PART.fields["mounts"].high


def _names(items):
	return "\n".join(items) or "なし"


def _whole(value):
	"""0.0 を 0 と書く。元の値に戻したとき、変更なしと分かるようにする。"""
	value = round(value, 3)
	return int(value) if value == int(value) else value


def measure(store, target):
	"""パーツの (幅、高さ、奥行き), 三角形の数。"""
	part = parts.load(store, target)
	if "shape" in part:
		mesh = parts.make(store, target)
		points, count = mesh.position, mesh.triangles
	else:
		meshes = [(i, parts.make(store, Target(target.set, "parts", i["part"]))) for i in part["assembly"]]
		points = np.concatenate([boards.reach(m.position, motion.node_matrix(i, {}), i) for i, m in meshes])
		count = sum(m.triangles for _, m in meshes)
	return points.max(0) - points.min(0), count


class PropertyPanel(QScrollArea):
	def __init__(self, session):
		super().__init__(widgetResizable=True, horizontalScrollBarPolicy=Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
		self.session, self.target, self.value = session, None, None
		self.waiting = {}		# 打っている途中の欄 → 内容を取り込む処理
		self.labels = LabelBar(session)
		self.timer = QTimer(self, singleShot=True, interval=500, timeout=self.commit)
		page = QWidget()
		self.box = QVBoxLayout(page)
		self.box.setContentsMargins(8, 8, 8, 8)
		self.guide = QLabel("左の一覧から選ぶと、プロパティを表示します。", wordWrap=True)
		self.title = QGroupBox("名前と説明")
		self.title.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
		line = QVBoxLayout(self.title)
		line.setContentsMargins(0, 0, 0, 0)
		line.addWidget(self.labels)
		self.body, self.rows = None, None
		for w in (self.guide, self.title):
			self.box.addWidget(w)
		self.box.addStretch()
		self.setWidget(page)
		session.selected.connect(lambda _: self.load())
		session.reloaded.connect(self.load)
		session.comparisonChanged.connect(self.load)
		self.load()

	# ---- 読み込みと取り込み ----

	def load(self):
		"""選んでいるものを表示する。入力中の欄は、内容が変わっていなければ作り直さない。"""
		self.commit()
		target = self.session.target()
		if target is not None and (target.kind not in KIND_NAMES or not self.session.store.exists(target)):
			target = None
		try:
			value = self.session.store.read(target) if target else None
			self.labels.load(target)
		except (ToolError, OSError) as e:
			self.session.failed.emit(getattr(e, "message", None) or str(e))
			target = value = None
			self.labels.load(None)
		self.title.setVisible(not self.labels.isHidden())
		# 比較中は、変えた結果が画面に出ないため、変えられないようにする
		self.widget().setEnabled(self.session.comparison is None)
		focus = self.focusWidget()
		typing = self.body is not None and focus is not None and focus.hasFocus() and self.body.isAncestorOf(focus)
		if typing and (target, value) == (self.target, self.value):
			return
		same = target == self.target
		self.target, self.value = target, value
		self._rebuild(same)

	def commit(self):
		"""打った内容を、未保存の変更にする。"""
		self.labels.commit()
		self.timer.stop()
		if self.waiting and self.session.busy:
			self.timer.start()
			return
		waiting, self.waiting = self.waiting, {}
		for run in waiting.values():
			run()

	def _later(self, widget, run):
		self.waiting[widget] = run
		self.timer.start()

	def _now(self, widget):
		if widget in self.waiting:
			self.commit()

	def _change(self, edit, quiet=False, again=False):
		"""edit(値) で値を書き換え、未保存の変更にする。変えられなければ、元の表示に戻す。again なら、欄を作り直す。"""
		if self.target is None:
			return
		try:
			value = copy.deepcopy(self.session.store.read(self.target))
			edit(value)
		except (ToolError, OSError, LookupError) as e:
			self.session.failed.emit(getattr(e, "message", None) or str(e))
			return
		good = self.session.amend(self.target, value, quiet)
		if good:
			self.value = value
		if again or not good:
			# 押したボタンや入力中の欄の処理が終わってから、作り直す
			QTimer.singleShot(0, self, self._restore)

	def _restore(self):
		self.value = None
		self.load()

	def eventFilter(self, target, event):
		if event.type() == QEvent.Type.Wheel and not target.hasFocus():
			# 右の領域を動かすつもりのホイールで、値が変わらないようにする
			event.ignore()
			return True
		if event.type() == QEvent.Type.FocusOut:
			self._now(target)
		return super().eventFilter(target, event)

	# ---- 欄の部品 ----

	def _rebuild(self, same):
		at = self.verticalScrollBar().value() if same else 0
		if self.body is not None:
			self.body.hide()
			self.body.deleteLater()
		self.body = None
		self.guide.setVisible(self.target is None)
		if self.target is not None:
			self.body = QWidget()
			line = QVBoxLayout(self.body)
			line.setContentsMargins(0, 0, 0, 0)
			try:
				value = self.target.format.fill(self.value)
				self._common(value)
				{"parts": self._part, "textures": self._texture, "animations": self._animation, "particles": self._particle}[self.target.kind](value)
			except (ToolError, OSError, ValueError, LookupError, TypeError) as e:
				self._section("表示できない項目")
				self.rows.addRow(QLabel(getattr(e, "message", None) or str(e), wordWrap=True, textFormat=Qt.TextFormat.PlainText))
			self.box.insertWidget(2, self.body)
		# 並べ終わるまで、動かせる範囲が決まらない
		QTimer.singleShot(0, self, lambda: self.verticalScrollBar().setValue(at))

	def _section(self, title):
		group = QGroupBox(title)
		self.rows = QFormLayout(group)
		self.rows.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
		self.body.layout().addWidget(group)

	def _fact(self, label, text):
		"""変えられない項目。文字は選んで写せる。"""
		w = QLabel(text, textFormat=Qt.TextFormat.PlainText, textInteractionFlags=Qt.TextInteractionFlag.TextSelectableByMouse)
		# 長い名前があっても、領域を広げない。続きは、境目を動かすと見える
		w.setMinimumWidth(1)
		w.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
		self.rows.addRow(label, w)
		return w

	def _field(self, label, widget, tip):
		widget.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
		widget.installEventFilter(self)
		tips.put(widget, tip)
		self.rows.addRow(label, widget)
		return widget

	def _number(self, label, value, low, high, tip, run, step=0.1, digits=2, unit=""):
		w = QDoubleSpinBox(minimum=low, maximum=high, decimals=digits, singleStep=step, suffix=unit, keyboardTracking=False)
		w.setValue(value)
		w.valueChanged.connect(lambda v: run(_whole(v)))
		return self._field(label, w, tip)

	def _flag(self, label, value, tip, run):
		w = QCheckBox(checked=value)
		w.toggled.connect(run)
		return self._field(label, w, tip)

	def _line(self, label, value, limit, tip, run, hint=""):
		w = QLineEdit(value, maxLength=limit, placeholderText=hint)
		w.textEdited.connect(lambda _: self._later(w, lambda: run(w.text().strip())))
		w.editingFinished.connect(lambda: self._now(w))
		return self._field(label, w, tip)

	def _text(self, label, value, limit, tip, run):
		w = QPlainTextEdit(value, tabChangesFocus=True)
		w.setFixedHeight(w.fontMetrics().lineSpacing() * 3 + 14)

		def take():
			text = w.toPlainText()
			if limit and len(text) > limit:
				self.session.failed.emit(f"{limit} 文字までです。超えた分を除きました")
				w.blockSignals(True)
				w.setPlainText(text[:limit])
				w.blockSignals(False)
			run(text[:limit].strip() if limit else text.strip())
		w.textChanged.connect(lambda: self._later(w, take))
		return self._field(label, w, tip)

	def _color(self, label, value, tip, run):
		w = ColorButton()
		w.set(value)
		w.changed.connect(lambda v: (w.set(v), run(v)))
		return self._field(label, w, tip)

	def _position(self, value, tip, locate, quiet=False):
		"""locate(値) は、position を持つ項目を返す。"""
		def run(i, v):
			def edit(whole):
				record = locate(whole)
				record["position"] = [v if k == i else old for k, old in enumerate(record.get("position", [0, 0, 0]))]
			self._change(edit, quiet)
		for i, axis in enumerate(AXES):
			self._number(axis, value[i], -100, 100, tip, lambda v, i=i: run(i, v), 0.01, 3, " m")

	def _button(self, text, tip, run):
		w = QPushButton(text, clicked=lambda _=False: (self.commit(), run()))
		tips.put(w, tip)
		self.rows.addRow(w)
		return w

	def _put(self, key, value, quiet=False, locate=lambda whole: whole):
		"""1 つの項目を変える。空か None なら、項目を取り除く。"""
		def edit(whole):
			record = locate(whole)
			if value in ("", None):
				record.pop(key, None)
			else:
				record[key] = value
		self._change(edit, quiet)

	# ---- 種類ごとの項目 ----

	def _common(self, value):
		self._section("基本")
		path = self.session.store.path(self.target)
		self._fact("種類", KIND_NAMES[self.target.kind] + (f"（{PART_NAMES[value['kind']]}）" if self.target.kind == "parts" else ""))
		self._fact("ファイル", path.name)
		self._fact("更新日時", datetime.datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y/%m/%d %H:%M"))
		self._text("制作用の説明", value["description"], None, tips.PROPERTIES["description"], lambda v: self._put("description", v, True))

	def _part(self, value):
		store, target = self.session.store, self.target
		self._section("モデル（変更できません）")
		(w, h, d), count = measure(store, target)
		self._fact("大きさ", f"幅 {w:.2f} × 高さ {h:.2f} × 奥行き {d:.2f} m")
		self._fact("三角形", f"{count:,}")
		if "assembly" in value:
			self._fact("部品", _names(f"{i['node']}: {i['part']}" for i in value["assembly"]))
		else:
			self._fact("テクスチャ", _names(f"{slot}: {name}" for slot, name in value["materials"].items()))
		if value["animations"]:
			self._fact("アニメーション", _names(value["animations"]))
		if "side" in value:
			self._fact("床の側面", value["side"])
		loops = [a for a in value["animations"] if store.load(Target(target.set, "animations", a)).get("loop")]
		if loops or value["flow"] or value["kind"] in ("wall", "doorWall", "ceiling"):
			self._section("設定")
		if loops:
			w = QComboBox()
			w.addItem("なし", None)
			for name in loops:
				w.addItem(name, name)
			w.setCurrentIndex(max(0, w.findData(value.get("idle"))))
			w.activated.connect(lambda _: self._put("idle", w.currentData()))
			self._field("既定の動き", w, tips.PROPERTIES["idle"])
		if value["kind"] in ("wall", "doorWall"):
			self._number("表面までの距離", value.get("surface", value.get("shape", {}).get("inset", 0)), 0, 2, tips.PROPERTIES["surface"], lambda v: self._put("surface", v), 0.01, 3, " m")
		if value["kind"] == "ceiling":
			self._flag("上が見える", value.get("openAbove", False), tips.PROPERTIES["openAbove"], lambda on: self._put("openAbove", on or None))
		for slot, speed in value["flow"].items():
			for i, axis in enumerate(("右", "上")):
				def run(v, slot=slot, i=i):
					self._change(lambda whole: whole["flow"][slot].__setitem__(i, v))
				self._number(f"流れる速さ {slot}（{axis}）", speed[i], -20, 20, tips.PROPERTIES["flow"], run, 0.1, 2, " m/秒")
		if value["kind"] in placing.KINDS:
			self._placement(value)
		self._mounts(value["mounts"])
		self._lights(value["lights"], lambda whole: whole["lights"])

	def _choice(self, label, items, chosen, tip, run):
		"""items は、値 → 表示する文字。"""
		w = QComboBox(sizeAdjustPolicy=QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon, minimumContentsLength=8)
		for key, text in items.items():
			w.addItem(text, key)
		w.setCurrentIndex(max(0, w.findData(chosen)))
		w.activated.connect(lambda _: run(w.currentData()) if w.currentData() != chosen else None)
		return self._field(label, w, tip)

	def _parents(self):
		"""取り付け位置を持つ、ほかの置物。(名前, 取り付け位置) → 表示する文字。"""
		store, target, out = self.session.store, self.target, {}
		for name in store.names(target.set, "parts"):
			try:
				value = store.load(Target(target.set, "parts", name))
			except ToolError:
				continue
			if value["kind"] == "object" and (target.kind, target.name) != ("parts", name):
				out.update({f"{name}/{m['id']}": f"{value.get('name') or name}: {m.get('name') or m['id']}" for m in value.get("mounts", [])})
		return out

	def _placement(self, value):
		"""どこへどう置くものか。付ける相手に関係する欄だけを出す。"""
		self._section("置き方")
		own, parents = value.get("placement"), self._parents()
		rule = placing.rule(value)

		def write(change):
			# 使わない項目を除き、付ける相手に合わせて整える
			self._change(lambda whole: whole.update(placement=placing.short(placing.rule({**whole, "placement": {**rule, **change}}))), again=True)

		def turn(on):
			if on is None:
				self._change(lambda whole: whole.pop("placement", None), again=True)
			elif on == "prop":
				part, mount = next(iter(parents)).split("/")
				write({"on": on, "parent": {"part": part, "mount": mount}})
			else:
				write({"on": on, "align": placing.rule(value, on).get("align", "center")})
		usual = ON[rule["on"]] + (f"の{ALIGNS[rule['align']]}" if "align" in rule else "")
		choices = {None: f"未設定（{usual}とみなす）" if own is None else "未設定", **{k: t for k, t in ON.items() if k != "prop" or parents or own and own["on"] == "prop"}}
		self._choice("付ける相手", choices, own and own["on"], tips.PLACEMENT["on"], turn)
		if own is None:
			return
		if "align" in rule:
			self._choice("寄せ方", ALIGNS, rule["align"], tips.PLACEMENT["align"], lambda v: write({"align": v}))
		if "height" in rule:
			self._number("高さ", rule["height"], 0, 20, tips.PLACEMENT["height"], lambda v: write({"height": v}), 0.1, 3, " m")
		if "gap" in rule:
			self._number("壁との間", rule["gap"], 0, 2, tips.PLACEMENT["gap"], lambda v: write({"gap": v}), 0.01, 3, " m")
		if "parent" in rule:
			now = "{part}/{mount}".format(**rule["parent"])
			self._choice("付ける置物", {**({} if now in parents else {now: f"{now}（ありません）"}), **parents}, now, tips.PLACEMENT["parent"],
				lambda v: write({"parent": dict(zip(("part", "mount"), v.split("/")))}))

	def _mounts(self, mounts):
		for i, mount in enumerate(mounts):
			self._section(f"取り付け位置 {i + 1}")
			at = lambda whole, i=i: whole["mounts"][i]
			self._line("ID", mount["id"], 64, tips.PROPERTIES["mount.id"], lambda v, at=at: self._change(lambda whole: at(whole).update(id=v), True))
			self._line("名前", mount["name"], formats.NAME_LIMIT, tips.PROPERTIES["mount.name"], lambda v, at=at: self._put("name", v, True, at), mount["id"])
			self._text("説明", mount["memo"], formats.MEMO_LIMIT, tips.PROPERTIES["mount.memo"], lambda v, at=at: self._put("memo", v, True, at))
			self._position(mount["position"], tips.PROPERTIES["mount.position"], at, True)
			self._button("この取り付け位置を削除", tips.PROPERTIES["mount.delete"], lambda i=i: self._remove_mount(i))
		if not mounts:
			self._section("取り付け位置")
		add = self._button("取り付け位置を追加", tips.PROPERTIES["mount.add"], self._add_mount)
		add.setEnabled(len(mounts) < MOUNT_LIMIT)

	def _add_mount(self):
		def edit(whole):
			mounts = whole.setdefault("mounts", [])
			used = {m["id"] for m in mounts}
			name = next(n for n in ("point", *(f"point_{k}" for k in range(2, 99))) if n not in used)
			mounts.append({"id": name, "position": [0, 0, 0]})
		self._change(edit, True, True)

	def _remove_mount(self, i):
		def edit(whole):
			del whole["mounts"][i]
			if not whole["mounts"]:
				del whole["mounts"]
		self._change(edit, True, True)

	def _lights(self, lights, locate, title="光源"):
		for i, light in enumerate(lights):
			self._section(f"{title} {light['name']}")
			at = lambda whole, i=i: locate(whole)[i]
			self._color("色", light["color"], tips.PROPERTIES["light.color"], lambda v, at=at: self._put("color", v, locate=at))
			self._number("明るさ", light["power"], 0, 20, tips.PROPERTIES["light.power"], lambda v, at=at: self._put("power", v, locate=at))
			self._number("届く距離", light["range"], 0.5, 40, tips.PROPERTIES["light.range"], lambda v, at=at: self._put("range", v, locate=at), 0.5, 2, " m")
			self._position(light["position"], tips.PROPERTIES["light.position"], at)

	def _texture(self, value):
		self._section("絵（変更できません）")
		self._fact("画素", "{} × {}".format(*value["pixels"]))
		self._fact("大きさ", "{:g} × {:g} m".format(*value["size"]))
		self._fact("画風", value["style"])
		self._fact("模様", value["pattern"]["kind"])
		if "alpha" in value:
			self._fact("透過", value["alpha"]["mode"])
		self._fact("絵柄違い", _names(v["name"] for v in value["variants"]))
		self._section("設定")
		self._number("光る明るさ", value["glow"], 0, 20, tips.PROPERTIES["glow"], lambda v: self._put("glow", v or None))

	def _animation(self, value):
		store, target = self.session.store, self.target
		self._section("動き（変更できません）")
		self._fact("対象のパーツ", value["target"])
		self._fact("再生する名前", value.get("action", target.name))
		self._fact("長さ", f"{value['duration']:g} 秒")
		self._fact("動かすもの", _names(f"{t['node']}: {TRACKS[t['property']]}" for t in value["tracks"]))
		if value["events"]:
			self._fact("イベント", _names(f"{e['time']:g} 秒: {e['name']}" for e in value["events"]))
		self._section("設定")

		def loop(on):
			def edit(whole):
				if on:
					whole["loop"] = True
				else:
					# 「開始をずらす」は、繰り返すときだけ指定できる
					whole.pop("loop", None)
					whole.pop("stagger", None)
			self._change(edit, again=True)
		part = Target(target.set, "parts", value["target"])
		held = store.exists(part) and store.load(part).get("idle") == target.name
		box = self._flag("繰り返す", value["loop"], (tips.PROPERTIES["loop"], "対象のパーツの「既定の動き」に使っている"), loop)
		box.setEnabled(not (held and value["loop"]))
		box = self._flag("開始をずらす", value["stagger"], (tips.PROPERTIES["stagger"], "「繰り返す」を選ぶと使える"), lambda on: self._put("stagger", on or None))
		box.setEnabled(value["loop"])

	def _particle(self, value):
		self._placement(value)
		self._section("粒子（変更できません）")
		self._fact("テクスチャ", _names(effects.textures(value)))
		for behavior in value["behaviors"]:
			self._fact(f"挙動 {behavior['name']}", _names(f"{e['name']}: 毎秒 {e['rate']:g} 個" if e.get("rate") else e["name"] for e in behavior["emitters"]))
		for k, behavior in enumerate(value["behaviors"]):
			self._lights(behavior["lights"], lambda whole, k=k: whole["behaviors"][k]["lights"], f"光源 {behavior['name']}:")
