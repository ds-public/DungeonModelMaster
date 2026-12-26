"""画面の手前に降らせる絵と、その描画。"""

import json

import numpy as np
import pytest
from dungeon_kit import catalog
from dungeon_kit.overlay import WIDTH
from dungeon_kit.render import Camera, Lighting, Renderer, Tone
from PIL import Image

from test_dungeon import needs_gpu
from test_forest import SAMPLE, S, T, loaded
from test_shape import ready  # noqa: F401


def recipe(form):
	return {"description": "a", "style": "forest", "size": [0.1, 0.1], "pixels": [64, 64], "paintPixels": [64, 64], "pattern": {"kind": "plain"}, "relief": {"height": 0}, "alpha": {"shape": "leaf", "form": form, "tone": "#7E9A3C", "tip": "#E0F0A0"}}


@pytest.mark.parametrize("form", ["leaf", "petal"])
def test_picture(dmm, store, tmp_path, form):
	"""端に届かない 1 枚の葉になり、先ほど明るい。"""
	path = tmp_path / "a.json"
	path.write_text(json.dumps(recipe(form)), encoding="utf-8")
	code, out = dmm("new", T, "--file", str(path))
	assert code == 0, out
	code, out = dmm("generate", T)
	assert code == 0, out
	a = loaded(store)
	solid = a[..., 3] > .5
	assert .15 < solid.mean() < .7
	assert not solid[:, 0].any() and not solid[:, -1].any() and not solid[0].any()
	rows = np.flatnonzero(solid.any(1))
	cut = len(rows) // 3
	assert a[rows[:cut]][solid[rows[:cut]]][:, :3].mean() > a[rows[-cut:]][solid[rows[-cut:]]][:, :3].mean()


def test_export(ready, root):  # noqa: F811
	"""パーツで使っていない絵も、overlays に並べれば書き出す。指定がなければ、項目を加えない。"""
	assert ready("set", S, "--unset", "overlays")[0] == 0
	assert ready("export", S)[0] == 0
	assert "overlays" not in catalog.load(root / "output" / S)
	assert ready("set", S, 'overlays=["forest_line"]', "backdrops=[]")[0] == 0
	assert ready("export", S)[0] == 0
	value = catalog.load(root / "output" / S)
	assert value["overlays"] == ["forest_line"] and "backdrops" not in value
	assert ready("delete", f"{S}/textures/forest_line")[0] == 1
	with pytest.raises(catalog.CatalogError):
		catalog.check({**value, "overlays": ["none"]})


def test_forest_set():
	"""見本の forest に、動かし方ごとの絵がある。"""
	value = json.loads((SAMPLE / "assets/forest/forest.set.json").read_text(encoding="utf-8"))
	assert {"leaf_green", "petal", "snow", "spore"} <= set(value["overlays"])


@needs_gpu
def test_drawn_last():
	"""フォグや距離によらず手前に描き、色味は掛かる。光る絵は、暗くても絵の色のまま見える。"""
	row = np.zeros((1, WIDTH), "f4")
	row[0, 2:4], row[0, 6:10] = 1, 1
	with_ = Renderer((90, 60))
	try:
		sheet = with_.sheet([Image.new("RGBA", (8, 8), (200, 100, 50, 255))])
		camera, light = Camera(np.zeros(3), np.array([0, 0, -1.0])), Lighting(np.zeros(3), fog=(0.0, 0.1), fog_color=(1, 0, 0))
		def shot(around=(1, 1, 1), glow=0.0, **options):
			row[0, 10] = glow
			return np.asarray(with_.draw([], camera, light, (0, 0, 0), overlay=(sheet, row, around), **options)).astype(int)
		a = shot()
		assert np.abs(a[30, 45] - (200, 100, 50)).max() <= 1 and a[2, 2].max() == 0
		# 高さの半分の大きさで、縦横比が保たれる
		assert abs((a[30, :, 0] > 100).sum() - 30) <= 1 and abs((a[:, 45, 0] > 100).sum() - 30) <= 1
		assert np.abs(shot((.5, .5, .5))[30, 45] - (100, 50, 25)).max() <= 1
		assert np.abs(shot((0, 0, 0), 1.0)[30, 45] - (200, 100, 50)).max() <= 1
		assert np.abs(shot(tone=Tone(brightness=.5))[30, 45] - (100, 50, 25)).max() <= 2
	finally:
		with_.close()
