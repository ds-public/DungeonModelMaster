"""プレビューの表示範囲。拡大している間は、右と下にスクロールバーを出す。

手順の参考: DungeonFloorMaster dungeon_floor_master/gui/stage.py
コミット: c13a12866c569982e6ba43c658326624b6e9e94d
変更点: 縦横比の維持と、地図に重ねる小窓を除いた。
"""

import math

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QScrollBar, QWidget


class Stage(QWidget):
	def __init__(self, view):
		super().__init__()
		self.view = view
		self.setMinimumSize(view.minimumSize())
		view.setMinimumSize(1, 1)
		view.setParent(self)
		self.across, self.down = QScrollBar(Qt.Orientation.Horizontal, self), QScrollBar(Qt.Orientation.Vertical, self)
		self.across.valueChanged.connect(lambda v: view.scroll_to(x=v))
		self.down.valueChanged.connect(lambda v: view.scroll_to(y=v))
		view.zoomed.connect(self.arrange)
		view.scrolled.connect(self.load)
		self.arrange()

	def arrange(self):
		area, zoomed = self.rect(), self.view.zoom > 1
		if zoomed:
			w, h = self.down.sizeHint().width(), self.across.sizeHint().height()
			area = area.adjusted(0, 0, -w, -h)
			self.across.setGeometry(0, area.height(), area.width(), h)
			self.down.setGeometry(area.width(), 0, w, area.height())
		for bar in (self.across, self.down):
			bar.setVisible(zoomed)
		# 100% の大きさは、バーの有無で変えない。変えると、拡大した瞬間に絵がずれる
		self.view.canvas = self.size()
		self.view.setGeometry(area)
		self.view.scroll_to()

	def load(self):
		"""表示する部分をバーに写す。"""
		for bar, room, at, page in zip((self.across, self.down), self.view.room(), self.view.offset(), self.view.pane()):
			bar.blockSignals(True)
			bar.setRange(0, math.ceil(room))
			bar.setPageStep(round(page))
			bar.setSingleStep(max(1, round(page / 20)))
			bar.setValue(round(at))
			bar.blockSignals(False)

	def resizeEvent(self, event):
		super().resizeEvent(event)
		self.arrange()
