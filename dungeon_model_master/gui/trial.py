"""プレビューの右側の「試し置き」。試しに置いている間だけ出す。"""

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QFormLayout, QGroupBox, QHBoxLayout, QLabel, QPushButton

from ..assets import placing
from ..assets.store import parse_target
from ..errors import ToolError
from ..trial import ON
from . import theme, tips
from .fields import Choice, Decimal, Whole

AXES = ("右へ", "上へ", "手前へ")


def reflected(value, trial):
	"""試し置きの付ける相手、高さ、壁との間を書いた置き方と、置き方に含めずに残す移動。value はパーツかパーティクル。"""
	rule, (x, y, z) = placing.rule(value, trial["on"]), trial["offset"]
	if "height" in rule:
		height = round(min(20.0, max(0.0, rule["height"] + y)), 3)
		y, rule["height"] = round(y - (height - rule["height"]), 3), height
	if "gap" in rule:
		gap = round(min(2.0, max(0.0, rule["gap"] + z)), 3)
		z, rule["gap"] = round(z - (gap - rule["gap"]), 3), gap
	return placing.short(rule), [x, y, z]


class TrialBox(QGroupBox):
	place = Signal(str, object)		# 置き直すもの、付ける相手（None ならパーツの置き方）
	reflect = Signal()

	def __init__(self, session, parent):
		# 親がないまま表示すると、別の窓になる
		super().__init__("試し置き", parent)
		self.session = session
		self.title = QLabel(wordWrap=True, textFormat=Qt.TextFormat.PlainText)
		theme.paint(self.title, "font-weight: bold;")
		self.on = Choice()
		self.on.activated.connect(lambda _: self._chosen())
		self.offset = []
		rows = QFormLayout(self)
		rows.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
		rows.addRow(self.title)
		rows.addRow("付ける相手", self.on)
		for i, label in enumerate(AXES):
			w = Decimal(minimum=-20, maximum=20, singleStep=0.05, decimals=2, suffix=" m", keyboardTracking=False)
			w.valueChanged.connect(lambda v, i=i: self._moved(i, v))
			rows.addRow(label, w)
			self.offset.append(w)
		self.turn = Whole(minimum=-180, maximum=180, singleStep=5, suffix=" 度", wrapping=True, keyboardTracking=False)
		self.turn.valueChanged.connect(lambda v: self.session.set("trial.turn", v))
		rows.addRow("向き", self.turn)
		self.front = QPushButton("視点の前へ", clicked=lambda: self.place.emit(self.value["target"], self.value["on"]))
		self.away = QPushButton("片付ける", clicked=lambda: session.set("trial", None))
		self.write = QPushButton("置き方に反映", clicked=lambda: self.reflect.emit())
		line = QHBoxLayout()
		line.addWidget(self.front)
		line.addWidget(self.away)
		rows.addRow(line)
		rows.addRow(self.write)
		self.notes = QLabel(wordWrap=True, textFormat=Qt.TextFormat.PlainText)
		theme.paint(self.notes, "color: {notice};")
		rows.addRow(self.notes)
		self.notes.hide()
		tips.describe(self, tips.TRIAL, fields=tips.TRIAL_FIELDS)
		for w, text in zip(self.offset, tips.TRIAL_OFFSET):
			tips.put(w, text)
		session.viewChanged.connect(lambda path: self.load() if path.split(".")[0] in ("", "trial") else None)
		session.reloaded.connect(self.load)
		session.relabeled.connect(lambda _: self.load())
		session.comparisonChanged.connect(self.load)
		self.load()

	@property
	def value(self):
		return self.session.view.get("trial")

	def _chosen(self):
		"""付ける相手が変わったら、見える所に置き直す。"""
		if self.on.currentData() != self.value["on"]:
			self.place.emit(self.value["target"], self.on.currentData())

	def _moved(self, i, v):
		self.session.set("trial.offset", [round(v, 2) if k == i else old for k, old in enumerate(self.value["offset"])])

	def load(self):
		"""表示設定に合わせる。"""
		trial = self.value
		self.setVisible(trial is not None)
		if trial is None:
			return
		try:
			value = self.session.store.load(parse_target(f"{self.session.view['set']}/{trial['target']}"))
		except (ToolError, OSError) as e:
			self.title.setText(getattr(e, "message", None) or str(e))
			return
		self.title.setText(value.get("name") or value["id"])
		self.title.setToolTip(f"ID: {value['id']}")
		self.on.clear()
		for key, text in ON.items():
			if key != "prop" or "parent" in value.get("placement", {}):
				self.on.addItem(text, key)
		self.on.setCurrentIndex(self.on.findData(trial["on"]))
		for w, v in (*zip(self.offset, trial["offset"]), (self.turn, round(trial["turn"]))):
			w.blockSignals(True)
			w.setValue(v)
			w.blockSignals(False)
		try:
			same = "placement" in value and placing.rule({**value, "placement": reflected(value, trial)[0]}) == placing.rule(value)
		except KeyError:
			same = True		# 付ける置物が決まっていない
		self.write.setEnabled(not same and self.session.comparison is None)

	def tell(self, notes):
		"""置いた場所で気を付けることを示す。"""
		text = "\n".join(f"・{n}" for n in notes)
		if text != self.notes.text():
			self.notes.setText(text)
			# 描いている途中で、領域の大きさを変えない
			QTimer.singleShot(0, self, lambda: self.notes.setVisible(bool(self.notes.text())))
