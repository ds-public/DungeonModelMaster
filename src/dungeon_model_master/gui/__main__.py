"""GUI の入口。"""

import argparse
import os
import sys
import traceback
from pathlib import Path

from PySide6.QtCore import QSettings, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from ..assets.store import Store
from ..errors import ToolError
from . import placement, theme
from .session import Session
from .tips import Tips
from .window import MainWindow

ICON = Path(__file__).with_name("dungeon_model_master.png")


def separate():
	"""タスクバーで Python と別のアプリとして扱わせ、窓のアイコンを表示させる。窓を作る前に呼ぶ。"""
	if sys.platform == "win32":
		import ctypes
		# 失敗しても Python のアイコンになるだけなので、結果は確かめない
		ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p("DungeonModelMaster.Gui"))


def prepare(app, name=theme.DEFAULT):
	"""アイコンと配色を設定する。"""
	app.setStyle(theme.Style())
	# ダイアログにも同じアイコンが付くよう、アプリ全体に設定する
	app.setWindowIcon(QIcon(str(ICON)))
	theme.apply(name)


def chosen(settings):
	"""覚えているバックアップの間隔（分）。書き換えられて読めない値は None で、既定になる。"""
	text = settings.value("backup", "", str)
	return int(text) if text.isdecimal() else None


def main(argv=None):
	parser = argparse.ArgumentParser(prog="dmm-gui")
	parser.add_argument("--root", default=os.environ.get("DMM_ROOT") or ".")
	args = parser.parse_args(argv)
	separate()
	app = QApplication(sys.argv[:1])
	# 配色と TIPS は、データの場所によらず、利用者ごとに覚える
	settings = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, "DungeonModelMaster", "DungeonModelMaster")
	prepare(app, settings.value("theme", theme.DEFAULT, str))
	Tips.enabled = settings.value("tips", True, bool)

	def report(kind, value, trace):
		"""コンソールのない起動でも、原因を残す。"""
		text = "".join(traceback.format_exception(kind, value, trace))
		log = Path(args.root) / ".dmm" / "gui.log"
		log.parent.mkdir(exist_ok=True)
		with open(log, "a", encoding="utf-8") as f:
			f.write(text + "\n")
		if sys.stderr:
			sys.stderr.write(text)
	sys.excepthook = report
	try:
		session = Session(Store(Path(args.root)))
		session.guard(chosen(settings))
		session.start()
		window = MainWindow(session)
	except Exception as e:
		report(type(e), e, e.__traceback__)
		QMessageBox.critical(None, "DungeonModelMaster", f"起動できません。\n{e.message if isinstance(e, ToolError) else e}\n\n詳細は .dmm/gui.log にあります。")
		return 1
	window.keep_theme = lambda name: settings.setValue("theme", name)
	window.keep_backup = lambda minutes: settings.setValue("backup", minutes)
	window.keep_tips = lambda on: settings.setValue("tips", on)
	placement.show(window, session.store)
	# 窓を描いてから尋ねる
	QTimer.singleShot(0, window.offer)
	return app.exec()


if __name__ == "__main__":
	sys.exit(main())
