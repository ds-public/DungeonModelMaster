"""プレビューの操作方法。

手順の参考: DungeonFloorMaster dungeon_floor_master/gui/dialogs.py の CONTROLS と ControlDialog
コミット: c13a12866c569982e6ba43c658326624b6e9e94d
変更点: 本ツールにある「歩く」「試し置き」「見る」だけを載せる。
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QGridLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from . import theme

# まとまりの名前 → (操作, 内容)。DungeonFloorMaster と同じ操作にする
CONTROLS = {
	"歩く": (
		("W、↑ ／ S、↓", "前進 ／ 後退"),
		("A、← ／ D、→", "左 ／ 右へ 90 度回る"),
		("Q ／ E", "向きを変えずに、左 ／ 右へ移動"),
		("閉じた扉の前で前進", "扉を開ける。もう一度前進すると通る。通った扉は、離れると閉じる"),
	),
	"試し置き": (
		("置いたものを左ドラッグ", "床、壁、天井の、付いている面に沿って動かす。拡大していても同じ"),
	),
	"見る": (
		("右ドラッグ", "見回す。拡大しているときは、左ドラッグで見回す"),
		("R", "視線を正面に戻す"),
		("ホイール", "マウスの位置を中心に拡大、縮小する。100% から下へ回すと、カメラを後ろへ下げる"),
		("ホイールのクリック", "拡大とカメラの位置を元に戻す。もう一度クリックすると、視線を正面に戻す"),
		("拡大中の右ドラッグ、中ドラッグ", "見える所を動かす"),
	),
}


class ControlDialog(QDialog):
	"""開いたままプレビューを操作できる。収まらないときは、縦にスクロールする。"""

	def __init__(self, parent):
		super().__init__(parent)
		self.setWindowTitle("プレビューの操作方法")
		self.resize(620, 400)
		page = QWidget()
		grid = QGridLayout(page)
		grid.setHorizontalSpacing(20)
		grid.setVerticalSpacing(8)
		grid.setColumnStretch(1, 1)
		for title, rows in CONTROLS.items():
			head = QLabel(title)
			theme.paint(head, "color: {notice}; font-weight: bold; padding-top: 8px;")
			grid.addWidget(head, grid.rowCount(), 0, 1, 2)
			for keys, text in rows:
				row = grid.rowCount()
				grid.addWidget(QLabel(keys), row, 0, Qt.AlignmentFlag.AlignTop)
				grid.addWidget(QLabel(text, wordWrap=True), row, 1, Qt.AlignmentFlag.AlignTop)
		grid.setRowStretch(grid.rowCount(), 1)
		self.area = QScrollArea(widgetResizable=True)
		self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
		self.area.setWidget(page)
		box = QVBoxLayout(self)
		box.addWidget(self.area)
