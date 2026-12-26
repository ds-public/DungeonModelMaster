"""GUI の状態。表示設定、選択、ファイルの変化の検知、AI の作業状態、比較を受け持つ。

制作データの変更（履歴からの復元）は、保存を選ぶまでファイルに書かない。disk がファイル、store が画面に出す内容で、
未保存の変更がある間だけ、store は一時フォルダに置いた下書きになる。
"""

import threading
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

from .. import backup, changes, compare, opened, preview, work
from ..assets import environments, formats, history, jsonio, links, lock, placing
from ..assets.places import STATE
from ..assets.editing import Editor
from ..assets.store import Target, check, parse_target, upgrade
from ..errors import ToolError
from ..texture import images
from ..system_folder import temporary

POLL = 400
SAVE_DELAY = 500
BACKUPS, BACKUP = (0, 5, 10, 30, 60), 10		# 未保存の変更のバックアップを残す間隔（分）の選択肢と、既定。0 は残さない


class Comparison:
	"""変更前と変更後の状態を、一時フォルダに再現したもの。"""

	def __init__(self, store, first, last, name, label):
		self.label = label
		self.folder = temporary()
		try:
			states = history.before(store, first), history.contents(store, history.load(store, last)["files"])
			self.stores = [compare.recreate(store, Path(self.folder.name) / side, files, name) for side, files in zip(("before", "after"), states)]
			for other in self.stores:
				for target in other.targets(name) if other.exists(Target(name)) else []:
					if target.kind == "textures":
						images.generate(other, target, keep_edits=True)
		except BaseException:
			self.close()
			raise

	def close(self):
		self.folder.cleanup()


class Session(QObject):
	viewChanged = Signal(str)		# 変わった項目。空文字はすべて
	replaced = Signal()		# 試し置きのものの、置き方の付ける相手か寄せ方が変わった
	selected = Signal(str)
	reloaded = Signal()
	workChanged = Signal(dict)
	asked = Signal()				# AI が作業を始めようとして、答えを待っている
	saved = Signal()				# 未保存の変更の有無が変わった
	relabeled = Signal(str)			# 名前、説明、プロパティのどれかを変えた対象
	amended = Signal(str)			# 表示を描き直す必要のある、プロパティを変えた対象
	aired = Signal()				# 環境の内容か並びを変えた
	comparisonChanged = Signal()
	busyChanged = Signal(str)		# 空文字は待機の終わり
	failed = Signal(str)
	notice = Signal(str)
	_finished = Signal(object, object, object)

	def __init__(self, store, parent=None):
		super().__init__(parent)
		self.store = self.disk = store
		# 未保存の変更 {assets からの相対パス: 内容（None は削除）}、変える前の内容、説明、下書きの置き場所
		self.pending, self.base, self.text, self.folder = {}, {}, "", None
		self.presence = self.kept = self.error = None
		self.view = self._load_view()
		if self.view.get("set") not in store.sets():
			self.view["set"] = next(iter(store.sets()), None)
		self._drop_missing()
		self.tried = self._trial_value()		# 試し置きのものの、最後に見た内容
		self.comparison, self.busy = None, ""
		self.work = work.read(store)
		self.signature, self.retry = self._sign(), 0
		self.seen = self._load_seen()
		self.edited = set()		# 確認済みで、画面でプロパティを変えて、まだ保存していないもの
		self.saver = QTimer(self, singleShot=True, interval=SAVE_DELAY, timeout=self.remember)
		self.poller = QTimer(self, interval=POLL, timeout=self.poll)
		self.guarder, self.minutes = QTimer(self, interval=BACKUP * 60000, timeout=self.backup), BACKUP
		self._finished.connect(self._finish)

	def start(self):
		"""AI の動きを調べ始める。同じプロジェクトを別の画面で開いていたら、ToolError になる。"""
		if self.presence is None:
			self.presence = lock.Presence(self.disk.root)
			self._note(opened.note)
		self.poller.start()
		self.guard(self.minutes)
		self.remember()

	def guard(self, minutes):
		"""バックアップの間隔（分）を変える。0 なら、残さない。選べない値は、既定とみなす。"""
		self.minutes = minutes if minutes in BACKUPS else BACKUP
		self.guarder.setInterval(self.minutes * 60000)
		if self.presence is None or not self.minutes:
			self.guarder.stop()
		else:
			self.guarder.start()

	def close(self):
		self.poller.stop()
		self.guarder.stop()
		self.remember()
		self.end_comparison()
		if self.folder:
			self.folder.cleanup()
			self.folder = None
		if self.presence:
			self.presence.close()
			self.presence = None
			self._note(opened.forget)

	def _note(self, action):
		"""開いているプロジェクトの記録を直す。残せなくても、画面は使える。"""
		try:
			action(self.disk.root)
		except (ToolError, OSError) as e:
			self.failed.emit(f"開いているプロジェクトを記録できません: {getattr(e, 'message', e)}")

	# ---- 未保存の変更 ----

	@property
	def dirty(self):
		return bool(self.pending)

	def _stage(self, files, text, message):
		"""files を画面の内容にする。ファイルには書かない。"""
		def build():
			folder = temporary()
			try:
				now = history.scan(self.disk)
				store = changes.draft(self.disk, files, folder.name) if files != now else self.disk
				# 画像を作り直すときに、手直しのファイルも変わることがある
				return folder, store, now, changes.differences(now, history.scan(store))
			except BaseException:
				folder.cleanup()
				raise

		def done(value):
			folder, store, now, pending = value
			self._drop_draft()
			if pending:
				self.store, self.folder, self.pending, self.text = store, folder, pending, text
				self.base = {p: self.base[p] if p in self.base else now.get(p) for p in pending}
			else:
				folder.cleanup()
				self.base = {}
			self.signature = self._sign()
			self.reload()
			self.saved.emit()
			if message:
				self.notice.emit(message(pending))
		self._run("前の状態を用意しています", build, done)

	def _drop_draft(self):
		if self.folder:
			self.folder.cleanup()
		self.store, self.folder, self.pending, self.text = self.disk, None, {}, ""

	def set_title(self):
		"""開いているセットの表示用の名前。なければ ID。セットを開いていなければ、空。"""
		name = self.view["set"]
		try:
			return self.store.load(Target(name)).get("name") or name if name else ""
		except (ToolError, OSError):
			return name

	def selected_title(self):
		"""一覧で選んでいるものの表示用の名前。なければ ID。選んでいなければ、空。"""
		text = self.view["selected"]
		if not text:
			return ""
		target = parse_target(text)
		try:
			return self.store.load(target).get("name") or target.name
		except (ToolError, OSError):
			return target.name

	def relabel(self, target, **labels):
		"""表示用の名前と説明を変える。空なら項目を取り除く。変えられたら True。"""
		if self.busy:
			return False
		try:
			value = {k: v for k, v in {**self.store.read(target), **labels}.items() if v or k not in labels}
			if value == self.store.read(target):
				return True
		except (ToolError, OSError) as e:
			self.failed.emit(getattr(e, "message", None) or str(e))
			return False
		if not self._edit(target, value, changes.RELABEL):
			return False
		if target.kind == "sets":
			self.reloaded.emit()
		else:
			self.relabeled.emit(str(target))
		self.saved.emit()
		return True

	def amend(self, target, value, quiet=False):
		"""プロパティを変える。quiet は、モデルや光の見え方が変わらない変更。変えられたら True。"""
		if self.busy:
			return False
		try:
			if value == self.store.read(target):
				return True
			found = links.check(self.store, target, value)
			if found:
				raise ToolError("reference_invalid", found[0]["message"], str(target), found)
			known = not self.unseen(target)
		except (ToolError, OSError, LookupError) as e:
			self.failed.emit(getattr(e, "message", None) or str(e))
			return False
		if not self._edit(target, value, changes.PROPERTY):
			return False
		if known:
			self.edited.add(str(target))
		self.relabeled.emit(str(target))
		if not quiet:
			self.amended.emit(str(target))
		self._follow()
		self.saved.emit()
		return True

	def _trial_value(self):
		trial = self.view.get("trial")
		try:
			return self.store.load(parse_target(f"{self.view['set']}/{trial['target']}")) if trial else None
		except (ToolError, OSError):
			return None

	def _follow(self):
		"""試し置きのものの置き方が、付ける相手か寄せ方から変わっていれば、置き直すよう知らせる。画面で試しに変えた付ける相手は、保つ。"""
		old, self.tried = self.tried, self._trial_value()
		if not old or not self.tried or (old["type"], old["id"]) != (self.tried["type"], self.tried["id"]) or placing.rule(old) == placing.rule(self.tried):
			return
		on, new = self.view["trial"]["on"], placing.rule(self.tried)
		if new["on"] != on or new.get("align") != placing.rule(old, on).get("align"):
			self.replaced.emit()

	def _edit(self, target, value, text):
		"""1 つのファイルだけを、未保存の変更として変える。絵と形が変わらない変更に使い、画像は確かめ直さない。変えられたら True。"""
		path = self.store.path(target).relative_to(self.store.assets).as_posix()
		try:
			issues = check(target, value)
			if issues:
				raise ToolError("format_invalid", issues[0]["message"], str(target), issues)
			now = history.scan(self.disk)
			if self.store is self.disk:
				folder = temporary()
				try:
					self.store, self.folder = changes.draft(self.disk, now, folder.name, False), folder
				except BaseException:
					folder.cleanup()
					raise
			data = jsonio.dumps(value).encode("utf-8")
			jsonio.commit({self.store.path(target): data})
		except (ToolError, OSError) as e:
			self.failed.emit(getattr(e, "message", None) or str(e))
			return False
		if path in now and upgrade(target, jsonio.parse(now[path], path)) == value:
			self.pending.pop(path, None)
			self.base.pop(path, None)
		else:
			self.pending[path] = data
			self.base.setdefault(path, now.get(path))
		if not self.pending:
			# 元の内容に戻したので、変更はなくなった
			self._drop_draft()
			self.base = {}
			self._drop_backup()
		else:
			self.text = self._joined(text)
		return True

	def _joined(self, text):
		return self.text if text in self.text else f"{self.text}、{text}" if self.text else text

	# ---- パーツセット ----

	def _ready(self):
		if self.busy or self.work["state"] == "active":
			raise ToolError("working", "ほかの処理が終わってから、やり直してください" if self.busy else "AI が作業中のため、変更できません")

	def exclude(self, text):
		"""セットの参照から外す。ファイルは残し、保存するまで {id}.set.json も変えない。"""
		self._ready()
		editor = Editor(self.store, True)
		result = editor.exclude(parse_target(text))
		target = Target(result.target.set)
		if self._edit(target, jsonio.parse(editor.staged[self.store.path(target)], str(target)), changes.RELIST):
			self.reload()
			self.saved.emit()
			more = len(result.changes) - 1
			self.notice.emit(f"{result.target.name} を除外しました{f'（動き {more} 個も）' if more else ''}。まだ保存していません")

	def include(self, targets):
		"""フォルダにあるものを、セットに戻す。除外している間に古くなった画像は、作り直す。"""
		self._ready()
		editor = Editor(self.store, True)
		result = editor.include_all(targets)
		names = [str(t) for t in targets]
		if not result.changes:
			self.reveal(names)
			self.notice.emit("すでにパーツセットに含まれています")
			return
		files = {**history.scan(self.store), **{p.relative_to(self.store.assets).as_posix(): data for p, data in editor.staged.items()}}

		def told(pending):
			self.reveal([c["path"] for c in result.changes], names[0])
			return "パーツセットに戻しました。まだ保存していません" if pending else "パーツセットに戻しました。保存した内容と同じです"
		self._stage(files, self._joined(changes.RELIST), told)

	def reveal(self, names, first=None):
		"""加えたものを、確認済みとして一覧で選ぶ。"""
		self.seen.update({n: self.digest(parse_target(n)) for n in names})
		self.view["selected"] = first or names[0]
		self.reloaded.emit()
		self.select(self.view["selected"])

	def gather(self, plan):
		"""ほかの場所のパーツなどを、直ちに複製して加える。"""
		self._ready()
		name = "、".join(plan.named(t).name for t in plan.targets)

		def action():
			result = Editor(self.disk).gather(plan)
			changes.refresh(self.disk, [plan.set])
			return result

		def done(result):
			self._settled()
			first = str(plan.named(plan.targets[0]))
			self.reveal([*(c["path"] for c in result.changes), first], first)
			wrong = f"。確認が必要な点: {result.warnings[0]['message']}" if result.warnings else ""
			self.notice.emit(f"{name} を追加しました（複製 {len(result.changes)} 個）{wrong}")
		self._run("パーツを追加しています", lambda: changes.by_human(self.disk, f"{name} を追加"[:200], action), done)

	def add_set(self, name, labels):
		self._ready()
		changes.by_human(self.disk, f"パーツセット {name} を追加", lambda: Editor(self.disk).new(Target(name), content={k: v for k, v in labels.items() if v}))
		self._settled()
		self.choose_set(name)
		self.notice.emit(f"パーツセット {name} を追加しました")

	def delete_set(self, name):
		"""assets と output のフォルダを、直ちに消す。"""
		self._ready()

		def done(_):
			self._settled()
			self.notice.emit(f"パーツセット {name} を削除しました")
		self._run("パーツセットを削除しています", lambda: changes.by_human(self.disk, f"パーツセット {name} を削除", lambda: Editor(self.disk).delete(Target(name), True)), done)

	def _settled(self):
		"""画面からの直ちに行う変更の後で、読み直す。"""
		self.signature = self._sign()
		self.reload()

	def save(self, force=False):
		"""未保存の変更をファイルに書く。書けたら True。外でも変わっていれば、force でない限り書かない。"""
		self.error = None
		if not self.dirty:
			return True
		try:
			failed = changes.save_by_human(self.disk, self.pending, self.base, self.text, force)
		except (ToolError, OSError) as e:
			self.error = e if isinstance(e, ToolError) else ToolError("io_failed", f"保存できません: {e}")
			self.failed.emit(self.error.message)
			return False
		self._clean(True)
		if failed:
			self.failed.emit(f"保存しましたが、書き出し済みの一覧（output/{'、'.join(failed)}/parts.json）を更新できません。書き出し直してください")
		return True

	def discard(self):
		"""未保存の変更を捨てて、ファイルの内容に戻す。"""
		self._clean()

	def _clean(self, always=False):
		changed = self.dirty
		self._drop_draft()
		if always and self.edited:
			self.seen.update({n: self.digest(parse_target(n)) for n in self.edited})
			self._save_seen()
		self.edited = set()
		self.base = {}
		self._drop_backup(always)
		if changed:
			self.signature = self._sign()
			self.reload()
			self.saved.emit()

	def answer(self, allow, discard=False):
		"""AI の作業の開始に答える。作業を始めさせるときは、直ちに操作を止める。"""
		number = self.work.get("id")
		if not allow:
			work.answer(self.disk, number, "refused", reason="画面で、作業の開始が取り消されました。利用者に確かめてから、やり直してください")
		elif work.answer(self.disk, number, "active", unsaved="discarded" if discard else "none") and discard:
			self.discard()
		self.poll()

	# ---- バックアップ ----

	def backup(self):
		"""未保存の変更を残す。前のバックアップは上書きする。"""
		if self.busy:
			return
		if not self.dirty:
			self._drop_backup()
		elif self.pending != self.kept:
			try:
				backup.write(self.disk, self.pending, self.text)
				self.kept = dict(self.pending)
			except (ToolError, OSError) as e:
				self.failed.emit(f"バックアップを残せません: {getattr(e, 'message', e)}")

	def _drop_backup(self, always=False):
		"""要らなくなったバックアップを消す。always でなければ、この画面で残したか読み込んだものだけを消す。"""
		if always or self.kept is not None:
			self.kept = None
			try:
				backup.drop(self.disk)
			except OSError:
				# 残っても、保存した日時のほうが新しければ使わない
				pass

	def found_backup(self):
		"""最後に保存した後のバックアップがあれば、(その日時, 最後に保存した日時)。"""
		found = None if self.dirty else backup.newer(self.disk)
		return found and found[:2]

	def load_backup(self):
		"""バックアップを、未保存の変更として読み込む。"""
		_, _, pending, text = backup.newer(self.disk)
		files = {p: d for p, d in {**history.scan(self.disk), **pending}.items() if d is not None}
		self.kept = pending
		self._stage(files, text, lambda _: "バックアップを読み込みました。残すときは、保存してください")

	# ---- 表示設定 ----

	def _load_view(self):
		try:
			value = preview.current_view(self.store)
			# 試しに重ねる値は、コマンドだけで使う
			return preview.check_view({k: v for k, v in value.items() if k not in formats.AIR}, "view.json")
		except ToolError:
			return preview.check_view({}, "既定値")

	def _drop_missing(self):
		"""なくなったパーツへの割り当てを外す。"""
		name, use = self.view["set"], self.view["use"]
		if name is None:
			return
		names = {*self.store.names(name, "parts"), *self.store.names(name, "particles")}
		for key in list(use):
			if key == "walls":
				use[key] = [w for w in use[key] if w["part"] in names]
			elif key == "objects":
				use[key] = [p for p in use[key] if p in names]
			elif use[key] not in names:
				del use[key]
		if not use.get("walls", True):
			del use["walls"]
		if self.view.get("trial") and not self._exists(f"{name}/{self.view['trial']['target']}"):
			del self.view["trial"]
		if self.view["selected"] and not self._exists(self.view["selected"]):
			self.view["selected"] = ""

	def _exists(self, text):
		try:
			return self.store.includes(parse_target(text))
		except ToolError:
			return False

	def get(self, path):
		value = self.view
		for key in path.split("."):
			value = value.get(key) if isinstance(value, dict) else None
		return value

	def set(self, path, value):
		"""value が None なら項目を取り除く。"""
		if self.get(path) == value:
			return
		*parents, last = path.split(".")
		at = self.view
		for key in parents:
			at = at.setdefault(key, {})
		if value is None:
			at.pop(last, None)
		else:
			at[last] = value
		self.changed(path)

	def changed(self, path):
		if path == "trial":
			self.tried = self._trial_value()
		self.viewChanged.emit(path)
		self.saver.start()

	def remember(self):
		value = {k: v for k, v in self.view.items() if v is not None}
		try:
			jsonio.commit({preview.view_path(self.store): jsonio.dumps(value).encode("utf-8")})
		except ToolError as e:
			self.failed.emit(e.message)

	def choose_map(self, name):
		self.view["map"], self.view["openDoors"] = name, []
		for key in ("cell", "yaw", "pitch"):
			self.view["camera"].pop(key, None)
		self.changed("map")

	def choose_set(self, name):
		if name == self.view["set"] or name not in self.store.sets():
			return
		self.end_comparison()
		self.view.update(set=name, selected="", use={})
		self.view.pop("environment", None)
		self.view.pop("trial", None)
		self.reloaded.emit()
		self.changed("")

	def select(self, text):
		"""一覧での選択。見たものとして記録する。"""
		self.view["selected"] = text
		if text:
			self.seen[text] = self.digest(parse_target(text))
			self._save_seen()
		self.selected.emit(text)
		self.saver.start()

	def target(self):
		return parse_target(self.view["selected"]) if self.view["selected"] else None

	# ---- 環境 ----

	def airs(self):
		"""開いているセットの環境の、書いてあるとおりの一覧。セットがないか、読めなければ、既定の 1 つ。"""
		try:
			return environments.listed(self.store.load(Target(self.view["set"])) if self.view["set"] else {})
		except (ToolError, OSError):
			return environments.listed({})

	def air_index(self, items=None):
		"""選んでいる環境の番号。"""
		items = items or self.airs()
		return items.index(environments.pick(items, self.view.get("environment")))

	def dressed(self):
		"""選んでいる環境を重ねた表示設定。"""
		items = self.airs()
		return preview.dressed(self.view, environments.full(items[self.air_index(items)]))

	def choose_air(self, id):
		self.set("environment", id)

	def change_airs(self, action, choose=None):
		"""環境の一覧を、未保存の変更として変える。action は、一覧をその場で変える関数。変えられたら True。

		choose は、変えた後に選ぶ環境の番号を返す関数。省くと、同じ番号のままとする。
		"""
		if self.busy or not self.view["set"]:
			return False
		target = Target(self.view["set"])
		try:
			value = self.store.read(target)
			items = environments.listed(value)
			index = self.air_index(items)
			action(items)
			index = min(choose(items) if choose else index, len(items) - 1)
			if items == environments.listed(value):
				return True
			new = {**value, "environments": items}
			found = links.check(self.store, target, new) if not check(target, new) else []
			if found:
				raise ToolError("reference_invalid", found[0]["message"], str(target), found)
		except (ToolError, OSError) as e:
			self.failed.emit(getattr(e, "message", None) or str(e))
			return False
		if not self._edit(target, new, changes.ENVIRONMENT):
			return False
		self.end_comparison()
		self.view["environment"] = items[index]["id"]
		self.saver.start()
		self.aired.emit()
		self.saved.emit()
		return True

	# ---- 見たかどうか ----

	def digest(self, target):
		"""内容が変わったかを知るための値。テクスチャは、生成した画像の条件も含める。"""
		paths = [self.store.path(target)]
		pictures = [images.manifest_path(self.store, target)] if target.kind == "textures" else []
		read = lambda p: p.read_text(encoding="utf-8") if p.is_file() else ""
		if target.kind != "sets":
			# 名前と説明を変えただけでは、「更新」の印を付けない。ID の項目名が name だったときの記録とも合うようにする
			try:
				value = self.store.read(target)
				if isinstance(value, dict):
					return jsonio.digest([jsonio.dumps({"name" if k == "id" else k: v for k, v in value.items() if k not in formats.LABELS}), *map(read, pictures)])
			except (ToolError, OSError):
				pass
		try:
			return jsonio.digest([read(p) for p in (*paths, *pictures)])
		except OSError:
			return ""

	def _seen_path(self):
		return self.store.root / STATE / "seen.json"

	def _load_seen(self):
		try:
			value = jsonio.load(self._seen_path())
			if isinstance(value, dict):
				return value
		except ToolError:
			pass
		# 初めて開いたときは、すべて見たものとする
		seen = {str(t): self.digest(t) for s in self.store.sets() for t in self.store.targets(s)}
		self.seen = seen
		self._save_seen()
		return seen

	def _save_seen(self):
		try:
			jsonio.commit({self._seen_path(): jsonio.dumps(self.seen).encode("utf-8")})
		except ToolError as e:
			self.failed.emit(e.message)

	def unseen(self, target):
		return str(target) not in self.edited and self.seen.get(str(target)) != self.digest(target)

	def see(self, names):
		"""渡したものを、確認済みとして記録する。"""
		self.seen.update({name: self.digest(parse_target(name)) for name in names})
		self._save_seen()
		self.reloaded.emit()

	# ---- 変化の検知 ----

	def _sign(self):
		found = []
		for name in self.disk.sets():
			for pattern in (*history.SOURCES, "generated/*.generated.json"):
				for path in (self.disk.assets / name).glob(pattern):
					try:
						stat = path.stat()
					except OSError:
						continue
					found.append((str(path), stat.st_mtime_ns, stat.st_size))
		return sorted(found)

	def poll(self):
		if self.busy:
			return
		now = work.read(self.store)
		if now["state"] == "requested" and work.expired(now):
			work.answer(self.disk, now["id"], "idle")
			now = work.read(self.store)
		before, self.work = self.work, now
		signature = self._sign()
		if signature != self.signature:
			self.signature = signature
			if self.dirty:
				# 画面で変えていないファイルだけを、新しい内容にする
				files = {p: d for p, d in {**history.scan(self.disk), **self.pending}.items() if d is not None}
				self._stage(files, self.text, None)
			else:
				self.reload()
		elif self.retry:
			self.retry -= 1
			self.reloaded.emit()
		if now != before:
			self.workChanged.emit(now)
			if before["state"] == "active" and now["state"] == "idle":
				self._tell(before)
		if now["state"] == "requested" and not self.busy:
			self.asked.emit()

	def reload(self):
		self.end_comparison()
		if self.view["set"] not in self.store.sets():
			self.view.update(set=next(iter(self.store.sets()), None), selected="", use={})
		self._drop_missing()
		self.reloaded.emit()
		self._follow()

	def again(self):
		"""書き込みの途中に読んだ場合に備え、少し後に読み直す。"""
		if not self.retry:
			self.retry = 3

	def _tell(self, done):
		names = []
		for entry in history.entries(self.store):
			if (entry["work"] or {}).get("id") != done.get("id"):
				break
			names += [Path(c["path"]).name.split(".")[0] for c in entry["changes"]]
		names = list(dict.fromkeys(names))
		text = "、".join(names[:8]) + (f" ほか {len(names) - 8} 個" if len(names) > 8 else "")
		self.notice.emit(f"AI の作業が終わりました。変更: {text}" if names else "AI の作業が終わりました")

	def release(self):
		work.release(self.store)
		self.poll()

	# ---- 履歴 ----

	def works(self, limit=100):
		"""履歴を作業ごとにまとめ、新しい順に返す。"""
		out = []
		for entry in history.entries(self.store):
			mark = (entry["work"] or {}).get("id")
			if out and mark and out[-1]["id"] == mark:
				out[-1]["first"] = entry["number"]
				out[-1]["entries"].append(entry)
				continue
			if len(out) == limit:
				break
			out.append({"id": mark, "first": entry["number"], "last": entry["number"], "entries": [entry]})
		return out

	def compare(self, item, text):
		name = self.view["set"]
		self.end_comparison()
		self._run("変更前の状態を用意しています", lambda: Comparison(self.store, item["first"], item["last"], name, text), self._show)

	def _show(self, value):
		self.comparison = value
		self.comparisonChanged.emit()

	def end_comparison(self):
		if self.comparison:
			self.comparison.close()
			self.comparison = None
			self.comparisonChanged.emit()

	def restore(self, item):
		sets = sorted({c["path"].split("/")[0] for e in item["entries"] for c in e["changes"]})
		try:
			if work.read(self.disk)["state"] == "active":
				raise ToolError("working", "AI が作業中のため、戻せません")
			old, now = history.before(self.disk, item["first"]), history.scan(self.store)
		except ToolError as e:
			self.failed.emit(e.message)
			return
		def inside(name):
			return name.split("/")[0] in sets
		files = {p: d for p, d in now.items() if not inside(p)} | {p: d for p, d in old.items() if inside(p)}
		self._stage(files, f"履歴 {item['first']} の前に戻す", lambda pending: f"{len(pending)} 個のファイルを戻しました。まだ保存していません" if pending else "保存した内容と同じ状態に戻しました")

	def stores(self):
		"""表示に使う状態。比較中は (変更前, 変更後)。"""
		return self.comparison.stores if self.comparison else [self.store]

	def _run(self, text, action, done):
		"""時間の掛かる処理を別スレッドで行い、その間の操作を止める。"""
		if self.busy:
			return
		self.busy = text
		self.busyChanged.emit(text)

		def body():
			try:
				self._finished.emit(done, action(), None)
			except Exception as e:
				self._finished.emit(done, None, e)
		self.thread = threading.Thread(target=body, daemon=True)
		self.thread.start()

	def _finish(self, done, value, error):
		self.busy = ""
		self.busyChanged.emit("")
		if error is None:
			done(value)
		else:
			self.failed.emit(getattr(error, "message", None) or str(error) or type(error).__name__)
