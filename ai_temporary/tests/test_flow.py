"""流れる絵と、既定の動き。"""

import json

import numpy as np
import pytest
from dungeon_kit import catalog
from dungeon_kit.render import Camera, Finish, Lighting, Renderer, flowing
from PIL import Image

from dungeon_model_master import preview
from dungeon_model_master.assets.store import Target
from dungeon_model_master.shape import parts
from dungeon_model_master.texture import images

from test_dungeon import needs_gpu
from test_lights import plate
from test_shape import ready  # noqa: F401

S = "stone_ruins"


def test_stream_has_no_seam(ready, store):
	"""上下と左右の端で、隣り合う画素の差が、内側の差を超えない。"""
	for name in ("stream_line", "stream_rise"):
		ready("set", f"{S}/textures/{name}", "pixels=[128,256]", "paintPixels=[128,256]")
		assert ready("generate", f"{S}/textures/{name}")[0] == 0
		alpha = images.load(store, Target(S, "textures", name))[..., 3]
		assert alpha.max() > .8 and alpha.min() < .05
		for a in (alpha, alpha.T):
			assert abs(a[0] - a[-1]).max() <= abs(np.diff(a, axis=0)).max() + .01, name


def test_speed_is_in_pictures():
	part = {"slots": {"a": "x", "b": "y"}, "flow": {"a": [0, 1.5]}}
	assert catalog.flow(part, {"x": [.5, 2.5], "y": [1, 1]}) == {"x": (0, .6)}
	assert catalog.flow({"slots": {"a": "x"}}, {}) == {}
	still = {"x": (1, 2, Finish("blend")), "y": (3, 4, Finish())}
	moved = flowing(still, {"x": (0, .6)})
	assert moved["x"][2].flow == (0, .6) and moved["y"] == still["y"] and still["x"][2].flow != (0, .6)


@needs_gpu
def test_picture_moves_up_and_repeats():
	"""絵は上へ動き、1 枚分動くと元の見え方に戻る。切り抜いた絵も、端で途切れない。"""
	rows = np.zeros((64, 64, 4), np.uint8)
	rows[..., 3] = 255
	rows[40:48, :, :3] = 255
	flat = Image.new("RGB", (4, 4), (128, 128, 255))
	eye = np.array([0, 0, 3.0])
	with Renderer((200, 200)) as r:
		mesh = r.upload(plate())
		def bright(time, look):
			picture = {"m": (r.texture(Image.fromarray(rows), tile=True), r.texture(flat), look)}
			image = r.draw([(mesh, np.eye(4), flowing(picture, {"m": (0, .25)}))], Camera(eye, np.array([0, 0, -1.0]), 45.0), Lighting(eye, (1, 1, 1), 20, np.array([0, 0, -1.0]), 0.0, (1, 1, 1), (1, 1, 1)), (0, 0, 0), time=time)
			line = np.asarray(image.convert("L"), float)[:, 100]
			return (line * np.arange(200)).sum() / line.sum(), line
		for look in (Finish(), Finish("blend", 1.0)):
			a, b, c = (bright(t, look) for t in (0, .8, 4))
			assert b[0] < a[0] - 5 and abs(a[1] - c[1]).max() <= 1


@pytest.mark.parametrize("target, change, code", [
	("parts/stream_strip", {"flow": {"none": [0, 1]}}, "slot"),
	("parts/floor_stream", {"flow": {"surface": [0, 1]}}, "slot"),
	("parts/door_double", {"idle": "door_open"}, "idle"),
	("parts/barrel", {"idle": "grass_sway"}, "idle"),
	("parts/grass", {"idle": "nothing"}, "reference_missing"),
])
def test_bad_values(dmm, tmp_path, target, change, code):
	file = tmp_path / "patch.json"
	file.write_text(json.dumps(change), encoding="utf-8")
	dmm("apply", f"{S}/{target}", "--file", str(file))
	found = [i for r in dmm("validate")[1]["data"]["results"] for i in r["issues"] if r["target"] == f"{S}/{target}"]
	assert code in [i["code"] for i in found], found


def test_same_picture_needs_the_same_speed(dmm, tmp_path):
	"""1 つのパーツの中で、同じ絵を違う速さでは流せない。"""
	file = tmp_path / "patch.json"
	file.write_text(json.dumps({"materials": {"wood": "stream_line", "iron": "stream_line"}, "flow": {"wood": [0, 1]}}), encoding="utf-8")
	assert "flow_mixed" in str(dmm("apply", f"{S}/parts/barrel", "--file", str(file)))
	file.write_text(json.dumps({"materials": {"wood": "stream_line", "iron": "stream_line"}, "flow": {"wood": [0, 1], "iron": [0, 1]}}), encoding="utf-8")
	assert "flow_mixed" not in str(dmm("apply", f"{S}/parts/barrel", "--file", str(file)))


def test_export(ready, root, tmp_path_factory):
	"""一覧には、動きを再生するときの名前で書く。Unity 用のツールへは、渡さない動きを指す既定も渡さない。"""
	other = tmp_path_factory.mktemp("game")
	assert ready("export", S, "--to", str(other))[0] == 0
	here, there = ({p["id"]: p for p in catalog.load(f)["parts"]} for f in (root / "output" / S, other))
	assert here["grass"]["idle"] == "sway" and here["floor_rune"]["idle"] == "cycle" and here["stream_strip"]["flow"] == {"surface": [0, 1.5]}
	assert there["grass"]["idle"] == "sway" and "idle" not in there["floor_rune"]
	assert "idle" not in here["torch"] and "flow" not in here["floor"]


@pytest.mark.parametrize("change", [{"idle": "none"}, {"flow": {"none": [0, 1]}}])
def test_bad_lists_are_refused(ready, root, change):
	assert ready("export", S)[0] == 0
	value = catalog.load(root / "output" / S)
	catalog.check(value)
	next(p for p in value["parts"] if p["id"] == "stream_strip").update(change)
	with pytest.raises(catalog.CatalogError):
		catalog.check(value)


def test_lively(store):
	assert [parts.lively(store, Target(S, "parts", n)) for n in ("stream_strip", "floor_stream", "grass", "floor", "door_double")] == [True, True, True, False, False]


@needs_gpu
def test_shown_moving(ready, store, tmp_path):
	"""単体の画像も迷宮の画像も、時刻で変わる。書き出したモデルも、同じように流れる。"""
	for name in ("floor_stream", "grass"):
		shots = []
		for t in (0, .7):
			path = tmp_path / f"{name}{t}.png"
			assert ready("render", "part", f"{S}/parts/{name}", "--size", "200", "--time", str(t), "--out", str(path))[0] == 0
			shots.append(path.read_bytes())
		assert shots[0] != shots[1], name
	assert ready("export", S)[0] == 0
	with Renderer((200, 200)) as r:
		for name in ("floor_stream", "pillar_stream"):
			a = parts.Model.from_store(r, store, Target(S, "parts", name))
			b = parts.Model.from_output(r, store.root / "output" / S, name)
			for t in (0, .7):
				assert np.abs(np.asarray(a.draw(30, 30, time=t), int) - np.asarray(b.draw(30, 30, time=t), int)).max() <= 2
