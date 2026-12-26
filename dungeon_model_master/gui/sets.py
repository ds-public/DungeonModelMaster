"""パーツセットの追加、変更、削除と、パーツの追加で使うダイアログと文。"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit

from ..assets import editing, formats, gathering
from ..assets.store import Target, check_name
from ..errors import ToolError
from . import theme, tips

FILTER = f"パーツなど ({' '.join('*' + formats.KINDS[k][2] for k in formats.LISTED)})"


class SetDialog(QDialog):
	"""パーツセットの id、名前、メモ。name を渡すと、そのセットの名前とメモだけを変える。"""

	def __init__(self, parent, store, name=None):
		super().__init__(parent)
		self.store, self.fixed = store, name is not None
		self.setWindowTitle("パーツセットの名前とメモを変更" if self.fixed else "パーツセットを追加")
		self.resize(560, 0)
		value = store.read(Target(name)) if self.fixed else {}
		self.id = QLineEdit(name or "", maxLength=64, placeholderText="半角の英小文字、数字、アンダースコア（例: ice_cave）", readOnly=self.fixed)
		self.name = QLineEdit(value.get("name", ""), maxLength=formats.NAME_LIMIT, placeholderText="日本語も使えます。空なら id を表示します")
		self.memo = QPlainTextEdit(value.get("memo", ""), tabChangesFocus=True, placeholderText="省略できます。一覧で、マウスを重ねると表示します")
		self.memo.setFixedHeight(96)
		self.notice = QLabel(wordWrap=True, textFormat=Qt.TextFormat.PlainText)
		theme.paint(self.notice, "color: {bad};")
		form = QFormLayout(self)
		for text, w in (("id", self.id), ("名前", self.name), ("メモ", self.memo)):
			form.addRow(text, w)
		form.addRow(self.notice)
		buttons = QDialogButtonBox()
		self.accept_button = buttons.addButton("変更する" if self.fixed else "追加する", QDialogButtonBox.ButtonRole.AcceptRole)
		buttons.addButton("キャンセル", QDialogButtonBox.ButtonRole.RejectRole)
		buttons.accepted.connect(self.accept)
		buttons.rejected.connect(self.reject)
		form.addRow(buttons)
		tips.describe(self, tips.SET_BUTTONS, fields=tips.SET_FIELDS)
		for signal in (self.id.textChanged, self.name.textChanged, self.memo.textChanged):
			signal.connect(self.check)
		(self.name if self.fixed else self.id).setFocus()
		self.check()

	def problem(self):
		if not self.fixed:
			name = self.id.text().strip()
			if not name:
				return "id を入力してください"
			try:
				check_name(name, name)
			except ToolError as e:
				return e.message.replace("名前", "id", 1)
			for top in (self.store.assets, self.store.root / "output"):
				if (top / name).exists():
					return f"同じ名前のフォルダが、すでに {top.name} にあります"
		length = len(self.memo.toPlainText())
		return f"メモを {formats.MEMO_LIMIT} 文字以内にしてください（現在 {length} 文字）" if length > formats.MEMO_LIMIT else ""

	def check(self):
		text = self.problem()
		self.notice.setText(text)
		self.accept_button.setEnabled(not text)

	def values(self):
		"""(id, {名前とメモ})。"""
		return self.id.text().strip(), dict(name=self.name.text().strip(), memo=self.memo.toPlainText().strip())


def _some(lines, limit=8):
	return "\n".join(f"・{line}" for line in lines[:limit]) + (f"\nほか {len(lines) - limit} 個" if len(lines) > limit else "")


def deletion(store, name):
	"""削除の確認に出す文。(見出し, 説明)。"""
	title = store.read(Target(name)).get("name", "")
	folders = [(f, sum(p.is_file() for p in f.rglob("*"))) for f in (store.assets / name, store.root / "output" / name) if f.is_dir()]
	parts = [
		"次のフォルダを、中のファイルごと直ちに削除します。\n" + _some([f"{f.relative_to(store.root).as_posix()}（ファイル {count} 個）" for f, count in folders]),
		"DungeonFloorMaster のフロアや Unity のプロジェクトで使っている場合は、そこで表示できなくなります。使われているかどうかは、ここでは調べられません。",
		"assets の内容は、「履歴」から戻せます。output の内容は、戻した後に書き出し直してください。",
	]
	if odd := editing.strangers(store, name):
		parts.append("次のファイルは、このツールで作ったものではないため、履歴からも戻せません。必要なら、先に別の場所へ移してください。\n" + _some(odd))
	return f"パーツセット「{title or name}」（id: {name}）を削除しますか？", "\n\n".join(parts)


def sort_out(store, set_name, paths):
	"""選んだファイルを、(セットのフォルダにあるものの対象, ほかの場所のファイル) に分ける。"""
	inside, outside = [], []
	folder = (store.assets / set_name).resolve()
	for path in paths:
		target = gathering.target_of(path, set_name)
		if not path.resolve().is_relative_to(folder):
			outside.append(path)
		elif path.resolve() == store.path(target).resolve():
			inside.append(target)
		else:
			raise ToolError("file_place", f"{path.name} は、パーツセットのフォルダの中の、決まった場所にありません。{store.path(target).relative_to(store.root).as_posix()} に置いてください", path.name)
	return inside, outside


def conflict(plan):
	"""名前が重なるときの確認に出す文。"""
	return "同じ名前で、中身の違うものがあります。別の名前で追加しますか？", "今あるものは変えません。追加するもののうち、次のものの名前を変えます。\n" + _some([f"{t.name} → {n}" for t, n in plan.renamed.items()])


def refuse(parent, title, error):
	"""できなかった理由を示す。"""
	box = QMessageBox(QMessageBox.Icon.Warning, title, error.message, parent=parent)
	box.setTextFormat(Qt.TextFormat.PlainText)
	if error.issues:
		box.setInformativeText(_some(list(dict.fromkeys(f"{i['path']}: {i['message']}" if i.get("path") else i["message"] for i in error.issues))))
	box.addButton("閉じる", QMessageBox.ButtonRole.AcceptRole)
	box.exec()
