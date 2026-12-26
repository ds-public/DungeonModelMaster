"""プレビューを載せる黒い台と、折り返す操作列。

手順の参考: DungeonFloorMaster dungeon_floor_master/gui/stage.py
コミット: c13a12866c569982e6ba43c658326624b6e9e94d
変更点: 地図に重ねる小窓を除いた。比較中は、並べた 1 枚ごとに縦横比を保つ。
"""

import math

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtWidgets import QLayout, QScrollBar, QWidget

from .canvas import GAP


def inside(width, height, size):
	"""size の縦横比で、最も大きく収めた (幅, 高さ)。"""
	rate = min(width / size[0], height / size[1])
	return max(1, round(size[0] * rate)), max(1, round(size[1] * rate))


class Stage(QWidget):
	"""プレビューの表示範囲。縦横比を保つときは、余った所が黒く残る。拡大している間は、右と下にスクロールバーを出す。"""

	def __init__(self, view):
		super().__init__()
		self.view, self.size_kept = view, None
		self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
		self.setObjectName("stage")
		self.setStyleSheet("#stage { background: black; }")
		self.setMinimumSize(view.minimumSize())
		view.setMinimumSize(1, 1)
		view.setParent(self)
		self.across, self.down = QScrollBar(Qt.Orientation.Horizontal, self), QScrollBar(Qt.Orientation.Vertical, self)
		self.across.valueChanged.connect(lambda v: view.scroll_to(x=v))
		self.down.valueChanged.connect(lambda v: view.scroll_to(y=v))
		view.zoomed.connect(self.arrange)
		view.scrolled.connect(self.load)
		self.arrange()

	def keep(self, size):
		"""縦横比を保つ画面の大きさ。None なら全体に表示する。"""
		if size != self.size_kept:
			self.size_kept = size
			self.arrange()

	def _box(self):
		"""100% で表示する四角。"""
		if self.size_kept is None:
			return self.rect()
		count = len(self.view.session.stores())
		gaps = GAP * (count - 1)
		w, h = inside(max(1, (self.width() - gaps) / count), max(1, self.height()), self.size_kept)
		w = w * count + gaps
		return QRect((self.width() - w) // 2, (self.height() - h) // 2, w, h)

	def arrange(self):
		box, area, zoomed = self._box(), self.rect(), self.view.zoom > 1
		if zoomed:
			w, h = self.down.sizeHint().width(), self.across.sizeHint().height()
			area = area.adjusted(0, 0, -w, -h)
			self.across.setGeometry(0, area.height(), area.width(), h)
			self.down.setGeometry(area.width(), 0, w, area.height())
		for bar in (self.across, self.down):
			bar.setVisible(zoomed)
		# 100% の大きさは、バーの有無で変えない。変えると、拡大した瞬間に絵がずれる
		self.view.canvas = box.size()
		self.view.setGeometry(box & area)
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


class Flow(QLayout):
	"""左から並べ、幅が足りなければ折り返す。"""

	def __init__(self, parent=None, gap=8):
		super().__init__(parent)
		self.items, self.gap = [], gap

	def addItem(self, item):
		self.items.append(item)

	def count(self):
		return len(self.items)

	def itemAt(self, i):
		return self.items[i] if 0 <= i < len(self.items) else None

	def takeAt(self, i):
		return self.items.pop(i) if 0 <= i < len(self.items) else None

	def expandingDirections(self):
		return Qt.Orientation(0)

	def hasHeightForWidth(self):
		return True

	def heightForWidth(self, width):
		return self._place(QRect(0, 0, width, 0), False)

	def sizeHint(self):
		return self.minimumSize()

	def minimumSize(self):
		m, sizes = self.contentsMargins(), [i.minimumSize() for i in self.items]
		return QSize(max((s.width() for s in sizes), default=0) + m.left() + m.right(), max((s.height() for s in sizes), default=0) + m.top() + m.bottom())

	def setGeometry(self, rect):
		super().setGeometry(rect)
		self._place(rect, True)

	def _place(self, rect, really):
		"""並べて、必要な高さを返す。行の中では上下の中央に揃える。"""
		m = self.contentsMargins()
		area = rect.marginsRemoved(m)
		rows, x = [[]], 0
		for item in self.items:
			size = item.sizeHint().expandedTo(item.minimumSize())
			if rows[-1] and x + size.width() > area.width():
				rows.append([])
				x = 0
			rows[-1].append((item, x, size))
			x += size.width() + self.gap
		y = area.y()
		for row in rows:
			high = max((s.height() for _, _, s in row), default=0)
			if really:
				for item, x, size in row:
					item.setGeometry(QRect(QPoint(area.x() + x, y + (high - size.height()) // 2), size))
			y += high + 4
		return y - 4 - rect.y() + m.bottom()
