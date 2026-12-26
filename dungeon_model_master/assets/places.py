"""プロジェクトのフォルダの中の、置き場所の名前。"""

from ..errors import ToolError

# 作業状態、履歴、個人用の表示設定を置くフォルダと、以前の版での名前
STATE, FORMER = ".DungeonModelMaster", ".dmm"


def adopt(root):
	"""以前の版で作ったプロジェクトの作業用フォルダを、今の名前に変える。すでに今のフォルダがあれば、何もしない。"""
	old, new = root / FORMER, root / STATE
	if not old.is_dir() or new.exists():
		return
	try:
		old.rename(new)
	except OSError as e:
		raise ToolError("state_busy", f"以前の版の作業用フォルダ {FORMER} の名前を {STATE} に変えられません。このプロジェクトを開いている画面を閉じてから、やり直してください", str(root)) from e
