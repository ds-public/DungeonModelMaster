"""画像の取り込み、カメラを向く板と風の揺れ、植物の絵と形、森のセット。"""

import json
from pathlib import Path

import numpy as np
import pytest
from dungeon_kit import boards
from dungeon_kit.render import PLAIN, Camera, Finish, Layer, Lighting, Renderer, Sky
from PIL import Image

from dungeon_model_master.assets import editing, history
from dungeon_model_master.assets.store import Store, Target
from dungeon_model_master.shape import parts
from dungeon_model_master.texture import images

from test_dungeon import needs_gpu
from test_lights import plate
from test_shape import make, open_edges, ready, volume  # noqa: F401

S = "stone_ruins"
T = f"{S}/textures/leafy"
SAMPLE = Path(__file__).resolve().parents[2] / "Samples" / "DungeonModel"


def picture(path, size=(120, 80), kind="PNG", color=(40, 160, 60), clear=True):
	"""左が透明で、右へ明るくなる絵。"""
	a = np.zeros((size[1], size[0], 4), np.uint8)
	a[..., :3] = color
	a[..., 0] = np.linspace(0, 200, size[0]).astype(np.uint8)
	a[..., 3] = 255
	if clear:
		a[:, :size[0] // 3, 3] = 0
	image = Image.fromarray(a)
	(image if kind != "JPEG" else image.convert("RGB")).save(path, kind)
	return path


def loaded(store, name="leafy"):
	return images.load(store, Target(S, "textures", name))


def sources(root):
	return sorted(p.name for p in (root / "assets" / S / "textures").glob("*.source.*"))


#-----------------------------------------------------------
# 画像の取り込み

def test_import(dmm, store, root, tmp_path):
	"""元の画像を残し、透明な所を切り抜き、縦横比を保つ。"""
	file = picture(tmp_path / "a.png")
	code, out = dmm("texture", "import", T, "--file", str(file), "--size", "3")
	assert code == 0, out
	value = store.load(Target(S, "textures", "leafy"))
	assert value["pixels"] == [120, 80] and np.allclose(value["size"], [3, 2]) and value["alpha"] == {"shape": "image", "mode": "clip"}
	assert (root / "assets" / S / "textures/leafy.source.png").read_bytes() == file.read_bytes()
	made = loaded(store)
	assert made[40, 10, 3] < .05 and made[40, 100, 3] > .95
	assert abs(made[40, 100, 1] - 160 / 255) < .03
	assert dmm("validate")[0] == 0


def test_import_replaces(dmm, store, root, tmp_path):
	"""差し替えると、設定を保って絵と元の画像だけが変わる。取り消しと復元もできる。"""
	assert dmm("texture", "import", T, "--file", str(picture(tmp_path / "a.png")), "--size", "3", "--seamless", "x")[0] == 0
	assert dmm("set", T, "adjust.brightness=1.2")[0] == 0
	first = (root / "assets" / S / "textures/leafy.source.png").read_bytes()
	assert dmm("texture", "import", T, "--file", str(picture(tmp_path / "b.jpg", (64, 64), "JPEG")))[0] == 0
	value = store.load(Target(S, "textures", "leafy"))
	assert sources(root) == ["leafy.source.jpg"] and value["size"] == [3, 3] and "alpha" not in value
	assert value["pattern"]["seamless"] == "x" and value["adjust"]["brightness"] == 1.2
	last = history.numbers(store)[-1]
	assert dmm("restore", str(last))[0] == 0
	assert sources(root) == ["leafy.source.png"] and (root / "assets" / S / "textures/leafy.source.png").read_bytes() == first
	assert dmm("validate")[0] == 0


def test_import_follows_name(dmm, store, root, tmp_path):
	"""複製、改名、削除で、元の画像も一緒に扱う。"""
	assert dmm("texture", "import", T, "--file", str(picture(tmp_path / "a.png")))[0] == 0
	assert dmm("new", f"{S}/textures/other", "--from", T)[0] == 0
	assert dmm("rename", T, "leafy_b")[0] == 0
	assert sources(root) == ["leafy_b.source.png", "other.source.png"]
	assert dmm("generate", f"{S}/textures/leafy_b")[0] == 0
	assert dmm("delete", f"{S}/textures/other")[0] == 0
	assert sources(root) == ["leafy_b.source.png"] and dmm("validate")[0] == 0


def test_import_rejects(dmm, store, root, tmp_path, snapshot):
	"""画像でないもの、大きすぎるもの、扱わない形式は、何も変えずに断る。"""
	(tmp_path / "x.png").write_bytes(b"not a picture")
	Image.new("RGB", (4100, 8)).save(tmp_path / "wide.png")
	Image.new("RGB", (32, 32)).save(tmp_path / "x.bmp")
	before = snapshot()
	for name in ("x.png", "wide.png", "x.bmp", "none.png"):
		assert dmm("texture", "import", T, "--file", str(tmp_path / name))[0] != 0, name
	assert dmm("texture", "import", T, "--file", str(picture(tmp_path / "a.png")), "--dry-run")[0] == 0
	assert snapshot() == before


def test_source_is_checked(dmm, root, tmp_path):
	"""元の画像が消えたり、書き換わったりしたら、検査で分かる。"""
	assert dmm("texture", "import", T, "--file", str(picture(tmp_path / "a.png")))[0] == 0
	path = root / "assets" / S / "textures/leafy.source.png"
	picture(path, (50, 50))
	assert dmm("validate")[0] != 0
	path.unlink()
	assert dmm("validate")[0] != 0


def test_seamless_and_adjust(dmm, store, tmp_path):
	"""端どうしの差がなくなる。色の調整と、画素の手直しを重ねられる。"""
	file = str(picture(tmp_path / "a.png", (128, 128), clear=False))
	assert dmm("texture", "import", T, "--file", file, "--seamless", "none")[0] == 0
	jump = abs(loaded(store)[:, 0, 0] - loaded(store)[:, -1, 0]).max()
	assert dmm("texture", "import", T, "--file", file, "--seamless", "x")[0] == 0
	plain = loaded(store)
	assert jump > .6 and abs(plain[:, 0, 0] - plain[:, -1, 0]).max() < .1
	assert dmm("set", T, "adjust.saturation=0")[0] == 0 and dmm("generate", T)[0] == 0
	grey = loaded(store)
	assert np.ptp(grey[..., :3], axis=-1).max() < .03
	(tmp_path / "e.json").write_text(json.dumps([{"op": "setPixels", "layer": "color", "x": 5, "y": 5, "rows": [["#FF0000"]]}]), encoding="utf-8")
	code, out = dmm("texture", "set-pixels", T, "--file", str(tmp_path / "e.json"))
	assert code == 0, out
	assert dmm("generate", T)[0] == 0
	assert loaded(store)[5, 5, 0] > .95 and loaded(store)[5, 5, 1] < .05


#-----------------------------------------------------------
# カメラを向く板

def shot(renderer, eye, item, position=(0, 0, 0), time=0.0):
	"""1 m 四方の白い板を、eye から原点へ向けて写す。"""
	mesh = plate()
	white, flat = Image.new("RGBA", (4, 4), (255, 255, 255, 255)), Image.new("RGB", (4, 4), (128, 128, 255))
	textures = {m: (renderer.texture(white), renderer.texture(flat), Finish()) for m in mesh.materials}
	matrix = np.eye(4)
	matrix[:3, 3] = position
	row = boards.row(matrix, item, boards.tall(mesh.position))
	eye = np.array(eye, float)
	light = Lighting(np.array([0, 9.0, 9.0]), ambient_up=(1, 1, 1), ambient_down=(1, 1, 1))
	return np.asarray(renderer.draw([], Camera(eye, -eye / np.linalg.norm(eye), 45.0), light, (0, 0, 0), time=time, fields=[(renderer.plant(mesh), row[None], textures, PLAIN)]).convert("L"), int) > 20


@needs_gpu
def test_board_faces_camera():
	"""固定の板は真横から見えず、カメラを向く板は、どこから見ても同じ大きさに見える。"""
	renderer = Renderer((160, 160))
	try:
		front = shot(renderer, (0, 0, 4), {}).sum()
		assert front > 500 and shot(renderer, (4, 0, 0), {}).sum() < front * .1
		for eye in ((4, 0, 0), (0, 0, -4), (2.83, 0, 2.83)):
			assert abs(shot(renderer, eye, {"facing": "upright"}).sum() - front) < front * .08, eye
		# 真上に近い所から見ると、縦の軸を保つ板はつぶれ、上下にも向く板はつぶれない
		above = (0, 3.9, .8)
		assert shot(renderer, above, {"facing": "upright"}).sum() < front * .5 < front * .9 < shot(renderer, above, {"facing": "camera"}).sum()
	finally:
		renderer.close()


@needs_gpu
def test_sway_moves():
	"""揺れは 2 つの波を重ねるため、周期の 10 倍で元に戻る。"""
	renderer = Renderer((160, 160))
	try:
		item = {"facing": "upright", "sway": {"amount": .3, "cycle": 4}}
		a, b, c = (shot(renderer, (0, 0, 4), item, (.4, 0, .3), t) for t in (0, 1, 40))
		assert (a != b).sum() > 40 and (a != c).sum() < 20
	finally:
		renderer.close()


def test_reach_covers():
	"""範囲は、どの向きの板も含む。"""
	points = np.array([[-1, 0, 0], [1, 0, 0], [1, 2, 0], [-1, 2, 0.0]])
	matrix = np.eye(4)
	matrix[:3, 3] = 3, 0, 1
	box = boards.reach(points, matrix, {"facing": "upright"})
	assert np.allclose(box.min(0), (2, 0, 0)) and np.allclose(box.max(0), (4, 2, 2))
	wide = boards.reach(points, matrix, {"facing": "upright", "sway": {"amount": .5, "cycle": 2}})
	assert np.allclose(wide.max(0), (4.5, 2, 2.5))
	assert not boards.special(None) and not boards.special({"node": "a"}) and boards.special({"facing": "camera"})


#-----------------------------------------------------------
# 形

def test_cards_fit():
	"""fit は、絵 1 枚を板の全体に合わせる。"""
	full, part = (make("cards", "object", width=1, height=.5, count=1, fit=fit) for fit in (True, False))
	assert np.allclose(full.uv.max(0) - full.uv.min(0), 1)
	assert np.allclose(np.ptp(part.uv, axis=0), (.2, .1))


def test_ground_shapes():
	"""幹は閉じた筒で外を向き、盛り上がりと土手は上を向く。"""
	trunk = make("trunk", "object")
	assert trunk.position[:, 1].min() <= 0 and trunk.triangles < 500
	side = trunk.position.reshape(-1, 3, 3)
	outward = np.cross(side[:, 1] - side[:, 0], side[:, 2] - side[:, 0])
	middle = side.mean(1)
	assert ((outward[:, [0, 2]] * middle[:, [0, 2]]).sum(1) > -1e-6).mean() > .95
	for name in ("mound", "bank"):
		face = make(name, "object").position.reshape(-1, 3, 3)
		assert (np.cross(face[:, 1] - face[:, 0], face[:, 2] - face[:, 0])[:, 1] > -1e-6).mean() > .8, name


#-----------------------------------------------------------
# 森のセット

def test_forest_is_valid():
	results = editing.validate(Store(SAMPLE), None)
	forest = [r for r in results if r["target"].startswith("forest")]
	assert len(forest) > 60 and not [r for r in forest if r["issues"]]


def test_forest_boards_are_whole():
	"""板の縦横比が、貼る絵と大きく違わない。"""
	store = Store(SAMPLE)
	names = [n for n in store.names("forest", "parts") if n.startswith("board_")]
	assert len(names) >= 8
	for name in names:
		target = Target("forest", "parts", name)
		part = target.format.fill(store.load(target))
		texture = store.load(Target("forest", "textures", part["materials"]["surface"]))
		shape = part["shape"]
		assert shape["fit"], name
		ratio = shape["width"] / shape["height"] / (texture["size"][0] / texture["size"][1])
		assert .6 < ratio < 1.6, (name, ratio)


@needs_gpu
def test_far_picture_reaches_near_foot():
	"""遠景は、手前の絵の足元まで下端の色で続く。足元より下と、手前の絵がないときは、延ばさない。"""
	hole, red = Image.new("RGBA", (16, 16), (0, 0, 255, 0)), Image.new("RGB", (16, 16), (255, 0, 0))
	with Renderer((100, 100)) as r:
		def column(low):
			far = Layer(r.texture(red, around=True), 5, 20, 4, 0, (1, 1, 1), 0, True)
			near = [] if low is None else [Layer(r.texture(hole, around=True), low, 10, 4, 0, (1, 1, 1), 0, False)]
			sky = Sky((0, 1, 0), (0, 1, 0), (0, 1, 0), (far, *near), 20.0, 0.0)
			image = r.draw([], Camera(np.array([0, 1.6, 0]), np.array([0, 0, -1.0]), 60.0), Lighting(), (0, 0, 0), sky=sky)
			return np.asarray(image.convert("RGB"), int)[:, 50, 0] > 128
		# 視線の高さは 50 行目。足元の 0 m は、20 m 先で地平の 4.6 度下にある
		assert column(0)[40:55].all() and not column(0)[60:].any()
		assert not column(None)[45:].any()
