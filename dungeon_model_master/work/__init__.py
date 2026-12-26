"""AI の作業状態。人間に見せるためのもので、ファイルを守るロックとは別に扱う。

状態は idle（作業なし）、requested（画面の答えを待っている）、active（作業中）、refused（画面で断られた）、
released（人間が強制解除した）のどれか。画面を開いている間は、画面が答えてから作業中になる。
"""

import datetime
import time
import uuid

from ..assets import jsonio, lock
from ..assets.places import STATE
from ..errors import ToolError
from . import working

STATES = ("idle", "requested", "active", "refused", "released")
WAIT = 90		# 画面の答えを待つ時間（秒）
IDLE = {"type": "dungeonWork", "formatVersion": 1, "state": "idle"}


def path(store):
	return store.root / STATE / "work.json"


def now():
	return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def read(store):
	"""壊れている場合は、作業していないものとして扱う。"""
	try:
		value = jsonio.load(path(store))
	except ToolError:
		return dict(IDLE)
	return value if isinstance(value, dict) and value.get("state") in STATES else dict(IDLE)


def _write(store, value):
	jsonio.commit({path(store): jsonio.dumps(value).encode("utf-8")})
	if value["state"] == "active":
		working.mark(store.root)
	elif value["state"] == "idle":
		working.unmark(store.root)
	return value


def _new(text, automatic, state="active"):
	at = now()
	return {**IDLE, "state": state, "id": uuid.uuid4().hex[:12], "text": text, "started": at, "updated": at, "automatic": automatic}


def begin(store, text, automatic=False, wait=WAIT):
	"""作業を始める。画面を開いていれば、未保存の変更の扱いを人間が決めるまで待つ。排他を取らずに呼ぶ。"""
	if read(store)["state"] != "active" and lock.screen(store.root):
		return _request(store, text, automatic, wait)
	with lock.exclusive(store.root):
		return _write(store, _new(text, automatic))


def enter(store, text):
	"""変更するコマンドの前に、排他を取らずに呼ぶ。作業を始めておらず、画面を開いていれば、画面の答えを待って始める。始めたら True。"""
	ensure(store)
	if read(store)["state"] == "active" or not lock.screen(store.root):
		return False
	value = _request(store, text, True, WAIT)
	# ほかのコマンドが始めた作業は、自分のものとして終えない
	return value["automatic"] and value["text"] == text


def pause():
	time.sleep(.1)


def expired(value):
	"""答えを待つコマンドが、途中で終わったまま残した要求か。"""
	return value.get("until", 0) < time.time()


def _request(store, text, automatic, wait):
	limit = time.time() + wait
	with lock.exclusive(store.root):
		value = read(store)
		# ほかのコマンドが先に尋ねていれば、その答えを待つ
		if value["state"] != "requested" or expired(value):
			value = _write(store, {**_new(text, automatic, "requested"), "until": limit + 2})
	number = value["id"]
	try:
		while True:
			value = read(store)
			if value["state"] == "active":
				return value
			if value["state"] != "requested" or value["id"] != number:
				raise ToolError("work_refused", value.get("reason") or "画面で、作業の開始が取り消されました。利用者に確かめてから、やり直してください")
			if not lock.screen(store.root):
				# 答える前に画面を閉じた
				answer(store, number, "active")
				continue
			if time.time() > limit:
				raise ToolError("work_waiting", f"画面に未保存の変更の確認を出しましたが、{wait:.0f} 秒待っても答えがありません。画面で答えるか保存するよう利用者に伝えてから、やり直してください")
			pause()
	except BaseException:
		answer(store, number, "idle")
		raise


def answer(store, number, state, **marks):
	"""まだ答えを待っている要求に答える。取り下げられていれば何もせず False を返す。"""
	with lock.exclusive(store.root):
		value = read(store)
		if value["state"] != "requested" or value.get("id") != number:
			return False
		value.pop("until", None)
		_write(store, {**IDLE, "updated": now()} if state == "idle" else {**value, "state": state, "started": now(), "updated": now(), **marks})
	return True


def note(store, text):
	value = read(store)
	if value["state"] != "active":
		raise ToolError("not_working", "作業中ではありません。先に dmm work begin を実行してください")
	return _write(store, {**value, "text": text, "updated": now()})


def end(store):
	"""終えた作業の内容を返す。作業中でなければ None。"""
	value = read(store)
	if value["state"] in ("idle", "requested"):
		return None
	_write(store, {**IDLE, "updated": now()})
	return value if value["state"] == "active" else None


def release(store):
	"""人間による強制解除。AI は begin からやり直すまで変更できない。"""
	value = read(store)
	if value["state"] == "active":
		_write(store, {**value, "state": "released", "updated": now()})


def ensure(store):
	"""AI が変更してよいかを確かめる。"""
	if read(store)["state"] == "released":
		raise ToolError("work_released", "人間が作業中の表示を強制解除したため、変更できません。利用者に伝えてから、dmm work begin でやり直してください")


def touch(store, text):
	"""変更の前に、排他を取って呼ぶ。作業を始めていなければ始め、更新時刻を記録する。"""
	ensure(store)
	value = read(store)
	return _write(store, _new(text, True)) if value["state"] != "active" else _write(store, {**value, "updated": now()})
