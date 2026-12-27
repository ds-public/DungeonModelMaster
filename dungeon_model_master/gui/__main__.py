"""GUI の入口。"""

import argparse
import os
import sys
import traceback
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from ..assets.store import Store
from ..errors import ToolError
from . import placement, start, theme
from ..assets.places import STATE, adopt
from .preferences import preferences
from .session import Session
from .tips import Tips
from .canvas import surface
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


def begin(given, minutes, first=None):
	"""開いたプロジェクトの Session。指定、画面で選んだもの（first）、自動で開くもの、選択画面の順に決める。やめたら None。

	指定したものを開けなければ、エラーとする。ほかは、理由を添えて選び直す。
	"""
	def enter(folder):
		store = Store(Path(folder))
		adopt(store.root)
		session = Session(store)
		session.guard(minutes)
		session.start()
		return session
	if given:
		return enter(given)
	folder, notice = first or start.last(), ""
	while folder or (folder := start.choose(notice=notice)):
		try:
			if problem := start.examine(folder).problem:
				raise ToolError("root_missing", problem)
			return enter(folder)
		except (ToolError, OSError) as e:
			folder, notice = None, f"プロジェクトを開けませんでした\n{folder}\n{getattr(e, 'message', e)}"
	return None


def main(argv=None):
	parser = argparse.ArgumentParser(prog="dmm-gui")
	parser.add_argument("folder", nargs="?", help="プロジェクトのフォルダ。dmm-gui.bat へドラッグしても渡せる")
	parser.add_argument("--root", help="プロジェクトのフォルダ。省略時は環境変数 DMM_ROOT、なければ画面で選ぶ")
	args = parser.parse_args(argv)
	separate()
	surface()
	app = QApplication(sys.argv[:1])
	# 配色と TIPS は、データの場所によらず、ツールのフォルダに覚える
	settings = preferences()
	prepare(app, settings.value("theme", theme.DEFAULT, str))
	Tips.enabled = settings.value("tips", True, bool)
	place = {}

	def report(kind, value, trace):
		"""コンソールのない起動でも、原因を残す。"""
		text = "".join(traceback.format_exception(kind, value, trace))
		if "root" in place:
			log = place["root"] / STATE / "gui.log"
			log.parent.mkdir(exist_ok=True)
			with open(log, "a", encoding="utf-8") as f:
				f.write(text + "\n")
		if sys.stderr:
			sys.stderr.write(text)
	sys.excepthook = report
	given, first = args.root or args.folder or os.environ.get("DMM_ROOT"), None
	while True:
		try:
			session = begin(given, chosen(settings), first)
			if session is None:
				return 0
			place["root"] = session.disk.root
			window = MainWindow(session)
		except Exception as e:
			report(type(e), e, e.__traceback__)
			QMessageBox.critical(None, "DungeonModelMaster", f"起動できません。\n{e.message if isinstance(e, ToolError) else e}" + ("\n\n詳細は .DungeonModelMaster/gui.log にあります。" if "root" in place else ""))
			return 1
		start.remember(session.disk.root)
		window.keep_theme = lambda name: settings.setValue("theme", name)
		window.keep_backup = lambda minutes: settings.setValue("backup", minutes)
		window.keep_tips = lambda on: settings.setValue("tips", on)
		placement.show(window, session.store)
		# 窓を描いてから尋ねる
		QTimer.singleShot(0, window, window.offer)
		code = app.exec()
		# 画面から別のプロジェクトを選んでいれば、開き直す
		given, first = None, window.next_root
		window.deleteLater()
		if not first:
			return code


if __name__ == "__main__":
	sys.exit(main())
