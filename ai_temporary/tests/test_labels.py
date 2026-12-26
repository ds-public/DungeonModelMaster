"""テクスチャ、パーツ、パーティクルの、表示用の名前とメモ。"""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from dungeon_kit import catalog  # noqa: E402
from dungeon_model_master import export, work  # noqa: E402
from dungeon_model_master.assets import formats, history, jsonio  # noqa: E402
from dungeon_model_master.assets.store import Target  # noqa: E402

from test_gui import S, app, gui  # noqa: E402, F401
from test_shape import gpu, ready  # noqa: E402, F401

screen = pytest.mark.skipif(not gpu(), reason="この環境では OpenGL 3.3 を使えない")
BARREL = f"{S}/parts/barrel"


@pytest.fixture(autouse=True)
def bare(root):
	"""見本に付けてある名前とメモを外し、付ける前の状態から試す。"""
	for path in (*root.glob("assets/*/textures/*.texture.json"), *root.glob("assets/*/parts/*.json"), *root.glob("assets/*/particles/*.json"), *root.glob("assets/*/animations/*.json")):
		value = {k: v for k, v in jsonio.load(path).items() if k not in formats.LABELS}
		for mount in value.get("mounts", ()):
			mount.pop("name", None)
			mount.pop("memo", None)
		path.write_bytes(jsonio.dumps(value).encode("utf-8"))


def listed(root, name, kind="parts"):
	value = jsonio.load(root / "output" / S / "parts.json")
	return next(i for i in value[kind] if i["id"] == name)


def labels(item):
	return {k: item[k] for k in formats.LABELS if k in item}


def test_commands(dmm, root):
	assert dmm("set", BARREL, "name=大きな樽", "memo=1 行目\n2 行目")[0] == 0
	entry = next(a for a in dmm("list", S)[1]["data"]["sets"][0]["assets"] if a["target"] == BARREL)
	assert labels(entry) == {"name": "大きな樽", "memo": "1 行目\n2 行目"} and entry["id"] == "barrel"
	assert dmm("set", f"{S}/particles/dust", "name=ほこり")[0] == 0
	for text in ("name=" + "あ" * 65, "name=a\nb", "memo=" + "あ" * 1001, "name=1"):
		assert dmm("set", BARREL, text)[0] != 0
	assert dmm("set", f"{S}/textures/wall_brick", "name=レンガ")[0] == 0
	assert dmm("set", f"{S}/animations/door_open", "name=x")[0] == 0
	# 以前の、ID を name に書いた形式も読める
	path = root / "assets" / S / "animations/door_open.anim.json"
	path.write_bytes(jsonio.dumps({"name" if k == "id" else k: v for k, v in jsonio.load(path).items() if k != "name"}).encode("utf-8"))
	assert dmm("set", f"{S}/animations/door_open", "memo=扉")[0] == 0
	value = jsonio.load(path)
	assert value["id"] == "door_open" and labels(value) == {"memo": "扉"}
	assert formats.PART.describe()["fields"]["name"]["maxLength"] == 64


def test_export(ready, root, store):  # noqa: F811
	assert ready("export", S)[0] == 0
	path = root / "output" / S / "parts.json"
	plain = path.read_bytes()
	assert not any(labels(i) for k in ("materials", "parts", "particles") for i in jsonio.load(path)[k])
	for target in (BARREL, f"{S}/parts/grass", f"{S}/particles/dust", f"{S}/textures/wall_stone"):
		ready("set", target, "name=名前", "memo=説明")
	# テクスチャの名前を変えても画像は古くならず、作り直さずに書き出せる。
	# 名前とメモだけを揃えた結果は、書き出し直した結果と同じになる
	assert export.relabel(store, S) and not export.relabel(store, S)
	quick = path.read_bytes()
	assert ready("export", S)[0] == 0 and path.read_bytes() == quick
	for name, kind in (("barrel", "parts"), ("grass", "parts"), ("dust", "particles"), ("wall_stone", "materials")):
		assert labels(listed(root, name, kind)) == {"name": "名前", "memo": "説明"}
	assert not any(labels(v) for v in listed(root, "wall_stone", "materials")["variants"])
	for target in (BARREL, f"{S}/parts/grass", f"{S}/particles/dust", f"{S}/textures/wall_stone"):
		ready("set", target, "name=", "memo=")
	assert export.relabel(store, S) and path.read_bytes() == plain


def test_older_names(dmm, ready, root, store):  # noqa: F811
	"""識別名を name、表示用の名前を displayName に持つ以前のファイルも、今の項目名に直して読む。"""
	ready("set", BARREL, "name=樽", "memo=説明")
	picture = Target(S, "textures", "wall_stone")
	texture = store.load(picture)
	store.path(picture).write_bytes(jsonio.dumps({"name" if k == "id" else k: v for k, v in texture.items()}).encode("utf-8"))
	assert store.load(picture) == texture
	assert ready("export", S)[0] == 0
	listing, target = root / "output" / S / "parts.json", Target(S, "parts", "barrel")
	path, fresh = store.path(target), listing.read_bytes()
	now = store.load(target)

	def older(item):
		out = {("name" if k == "id" else "displayName" if k == "name" else k): v for k, v in item.items()}
		return {**out, **({"mounts": [{"name": m["id"], "position": m["position"]} for m in out["mounts"]]} if "mounts" in out else {})}
	path.write_bytes(jsonio.dumps(older(now)).encode("utf-8"))
	assert store.load(target) == now
	value = jsonio.load(listing)
	value.update({k: [older(i) for i in value[k]] for k in ("parts", "particles")})
	value["materials"] = [{**older(m), "variants": [older(v) for v in m["variants"]]} for m in value["materials"]]
	listing.write_bytes(jsonio.dumps(value).encode("utf-8"))
	assert catalog.load(listing.parent) == jsonio.parse(fresh, "")
	assert ready("export", S)[0] == 0 and listing.read_bytes() == fresh
	# 変更すると、今の項目名で書き直す
	assert dmm("set", BARREL, "memo=別の説明")[0] == 0
	assert jsonio.load(path) == {**now, "memo": "別の説明"}


def test_mounts(dmm, ready, root):  # noqa: F811
	"""取り付け位置は、識別名のほかに、表示用の名前と説明を持てる。空なら書き出さない。"""
	assert ready("export", S)[0] == 0
	before = listed(root, "barrel")["mounts"]
	assert before == [{"id": "top", "position": [0, 1.05, 0]}]
	ready("set", BARREL, "mounts.0.name=ふたの上", "mounts.0.memo=1 行目\n2 行目")
	assert ready("export", S)[0] == 0
	assert listed(root, "barrel")["mounts"] == [{**before[0], "name": "ふたの上", "memo": "1 行目\n2 行目"}]
	for text in ("id=", "name=" + "あ" * 65, "name=a\nb", "memo=" + "あ" * 1001):
		assert dmm("set", BARREL, f"mounts.0.{text}")[0] != 0
	# 識別名を name に持つ以前の書き出しも読め、書き出し直せる
	path = root / "output" / S / "parts.json"
	value = jsonio.load(path)
	next(i for i in value["parts"] if i["id"] == "barrel")["mounts"] = [{"name": "top", "position": [0, 1, 0]}]
	path.write_bytes(jsonio.dumps(value).encode("utf-8"))
	assert next(i for i in catalog.load(path.parent)["parts"] if i["id"] == "barrel")["mounts"] == [{"id": "top", "position": [0, 1, 0]}]
	assert ready("export", S)[0] == 0 and listed(root, "barrel")["mounts"][0]["name"] == "ふたの上"
	twice = '[{"id": "a"}, {"id": "a"}]'
	assert dmm("set", BARREL, f"mounts={twice}")[0] != 0


@screen
def test_edit_on_screen(gui, ready, root, snapshot):  # noqa: F811
	ready("export", S)
	ready("work", "end")
	s, bar, saved = gui.session, gui.properties.labels, snapshot()
	s.poll()
	s.select(f"{S}/animations/door_open")
	assert not bar.isHidden() and bar.id.text() == "door_open"
	bar.name.setText("開く")
	bar._type()
	bar.commit()
	door = next(i for i in gui.assets._each() if i.data(Qt.ItemDataRole.UserRole) == f"{S}/animations/door_open")
	assert door.text().startswith("開く\nアニメーション  ") and door.toolTip() == "ID: door_open"
	bar.name.setText("")
	bar._type()
	bar.commit()
	s.select(f"{S}/textures/wall_brick")
	assert not bar.isHidden() and bar.name.placeholderText() == bar.id.text() == "wall_brick"
	bar.name.setText("レンガ")
	bar._type()
	bar.commit()
	brick = next(i for i in gui.assets._each() if i.data(Qt.ItemDataRole.UserRole) == f"{S}/textures/wall_brick")
	assert "レンガ" in brick.text() and "更新" not in brick.text()
	bar.name.setText("")
	bar._type()
	bar.commit()
	s.select(BARREL)
	assert not bar.isHidden() and bar.name.text() == "" and bar.name.placeholderText() == "barrel"
	item = next(i for i in gui.assets._each() if i.data(Qt.ItemDataRole.UserRole) == BARREL)
	QTest.keyClicks(bar.name, "Taru")
	QTest.keyClick(bar.name, Qt.Key.Key_Return)
	# 一覧は並べ直さず、その項目だけを直す。「更新」の印は付けない
	assert s.dirty and item.text().startswith("Taru\nパーツ  ") and "更新" not in item.text() and snapshot() == saved
	bar.memo.setPlainText("a\nb")
	# 打っている途中でも、保存に含める
	assert gui.save() and not s.dirty
	assert labels(s.store.load(s.target())) == {"name": "Taru", "memo": "a\nb"} == labels(listed(root, "barrel"))
	assert history.load(s.store, history.numbers(s.store)[-1])["work"]["text"] == "GUI で名前と説明を変更"
	assert [i.toolTip() for i in gui.assets._each() if i.data(Qt.ItemDataRole.UserRole) == BARREL] == ["ID: barrel\na\nb"]
	assert bar.name.text() == "Taru" and bar.memo.toPlainText() == "a\nb"
	gui.assets.search.setText("taru")
	assert [i.data(Qt.ItemDataRole.UserRole) for i in gui.assets._each() if not i.isHidden()] == [BARREL]


@screen
def test_moves_and_discards(gui, ready, snapshot, monkeypatch):  # noqa: F811
	ready("work", "end")
	s, bar, saved = gui.session, gui.properties.labels, snapshot()
	s.select(BARREL)
	bar.memo.setPlainText("樽のメモ")
	# 打った直後に別のパーツを選んでも、元のパーツに付く
	s.select(f"{S}/parts/chest")
	assert bar.memo.toPlainText() == "" and list(s.pending) == [f"{BARREL}.part.json"]
	s.select(BARREL)
	assert bar.memo.toPlainText() == "樽のメモ"
	bar.memo.setPlainText("")
	bar.commit()
	assert not s.dirty and s.store is s.disk
	bar.memo.setPlainText("もう一度")
	monkeypatch.setattr(gui, "_choose", lambda *a, **k: 0)
	gui._drop()
	assert not s.dirty and bar.memo.toPlainText() == "" and snapshot() == saved
	bar.memo.setPlainText("長" * 1001)
	bar.session.failed.disconnect()
	bar.commit()
	assert len(bar.memo.toPlainText()) == 1000 and s.dirty
	assert work.read(s.disk)["state"] != "active"
