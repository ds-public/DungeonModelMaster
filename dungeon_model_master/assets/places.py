"""プロジェクトのフォルダの中の、置き場所の名前。"""

import re

from ..errors import ToolError

# 作業状態、履歴、個人用の表示設定を置くフォルダと、以前の版での名前
STATE, FORMER = ".DungeonModelMaster", ".dmm"

# パーツセットの設定のファイル名の終わりと、以前の版での名前
SET, FORMER_SET = ".set.json", "set.json"


def set_file(name):
	"""パーツセットの設定のファイル名。どのセットのものかが、ファイルだけで分かるようにする。"""
	return name + SET


def renewed(path):
	"""assets からの相対パスを、今のファイル名に直す。以前の履歴とバックアップを読むときに使う。"""
	found = re.fullmatch(r"([^/]+)/set\.json", path)
	return f"{found[1]}/{set_file(found[1])}" if found else path


def former_sets(root):
	"""名前を変えていない、以前の版の set.json。"""
	return [p for p in sorted((root / "assets").glob(f"*/{FORMER_SET}")) if not p.with_name(set_file(p.parent.name)).exists()]


def adopt(root):
	"""以前の版で作ったプロジェクトを、今のフォルダとファイルの名前に変える。"""
	_adopt_state(root)
	_adopt_sets(root)


def _adopt_sets(root):
	found = former_sets(root)
	if not found:
		return
	from .lock import screen
	if screen(root):
		raise ToolError("state_busy", "以前の版のパーツセットの set.json の名前を変えられません。このプロジェクトを開いている画面を閉じてから、やり直してください", str(root))
	for path in found:
		try:
			path.rename(path.with_name(set_file(path.parent.name)))
		except OSError as e:
			raise ToolError("write_failed", f"set.json の名前を変えられません: {e}", str(path)) from e


def _adopt_state(root):
	"""以前の版で作ったプロジェクトの作業用フォルダを、今の名前に変える。すでに今のフォルダがあれば、何もしない。"""
	old, new = root / FORMER, root / STATE
	if not old.is_dir() or new.exists():
		return
	try:
		old.rename(new)
	except OSError as e:
		raise ToolError("state_busy", f"以前の版の作業用フォルダ {FORMER} の名前を {STATE} に変えられません。このプロジェクトを開いている画面を閉じてから、やり直してください", str(root)) from e
