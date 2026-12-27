"""一覧の縮小画像の控え。"""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtGui import QImage  # noqa: E402

from dungeon_model_master.assets.store import Target, parse_target  # noqa: E402
from dungeon_model_master.gui import thumbs as module, window as windows  # noqa: E402
from dungeon_model_master.gui.session import Session  # noqa: E402

from test_dungeon import needs_gpu  # noqa: E402
from test_gui import S, app, gui, wait  # noqa: E402, F401
from test_shape import ready  # noqa: E402, F401


@needs_gpu
def test_reuse(gui, ready, store, monkeypatch):  # noqa: F811
	"""内容が同じ間は控えを使い、変えたものと、それを使うものだけを作り直す。"""
	panel, folder = gui.assets, store.root / ".DungeonModelMaster/thumbs"
	wait(lambda: not panel.waiting, 60)
	names = [t for t in map(str, store.targets(S)) if t in panel.icons]
	kept = {p.name for p in folder.glob("*.png")}
	assert len(names) > 30 and 0 < len(kept) <= len(names) and not list(folder.glob("*.tmp"))
	made, real = [], module.thumbnail
	monkeypatch.setattr(module, "thumbnail", lambda renderer, store, target: made.append(str(target)) or real(renderer, store, target))
	# 読み直しても、開き直しても、作らない
	panel.reload()
	wait(lambda: not panel.waiting)
	assert made == []
	other = windows.MainWindow(Session(store))
	wait(lambda: not other.assets.waiting)
	assert made == [] and other.assets.icons.keys() == panel.icons.keys()
	assert all(other.assets.icons[n][1].pixmap(56, 56).toImage() == panel.icons[n][1].pixmap(56, 56).toImage() for n in names)
	other.close()
	# 絵を変えたら、それを使うものも作り直す
	one, before = f"{S}/parts/door_leaf", {n: k for n, (k, _) in panel.icons.items()}
	assert one in before and f"{S}/parts/door_double" in before
	value = store.load(parse_target(one))
	texture = next(iter(value["materials"].values()))
	assert ready("set", f"{S}/textures/{texture}", "seed=4321")[0] == 0 and ready("generate")[0] == 0
	ready("work", "end")
	gui.session.poll()
	wait(lambda: not panel.waiting, 60)
	assert {one, f"{S}/parts/door_double", f"{S}/textures/{texture}"} <= set(made) and len(set(made)) < len(names)
	assert all((panel.icons[n][0] != before[n]) == (n in made) for n in names)
	# 名前だけの変更では作り直さない。未保存の間も、同じ控えを使う
	made.clear()
	assert gui.session.relabel(parse_target(one), name="新しい名前") and gui.session.dirty
	panel.reload()
	wait(lambda: not panel.waiting)
	assert made == [] and panel.thumbs._folder() == folder


@needs_gpu
def test_broken_and_old(gui, monkeypatch):  # noqa: F811
	"""壊れた控えは作り直す。古いものから消す。書けなくても、絵は出す。"""
	panel, target = gui.assets, Target(S, "parts", "barrel")
	wait(lambda: not panel.waiting, 60)
	thumbs = panel.thumbs
	key = thumbs.key(target)
	path = thumbs._folder() / f"{key}.png"
	path.write_bytes(b"broken")
	assert thumbs.load(key) is None
	assert isinstance(thumbs.make(target, key), QImage) and thumbs.load(key) is not None
	assert thumbs.key(Target(S, "parts", "no_such_part")) is None and thumbs.load(None) is None
	for p in thumbs._folder().glob("*.png"):
		os.utime(p, (1, 1))
	thumbs.load(key)
	monkeypatch.setattr(module, "KEEP", 1)
	thumbs.trim()
	assert list(thumbs._folder().glob("*.png")) == [path]
	def refuse(*_):
		raise OSError("書けません")
	with monkeypatch.context() as patch:
		patch.setattr(module.jsonio, "commit", refuse)
		assert isinstance(thumbs.make(target, key), QImage)
