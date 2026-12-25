"""時間帯、太陽の光、色味、背景の絵。"""

import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from dungeon_kit import air, catalog, daytime
from dungeon_kit.render import Camera, Layer, Lighting, Renderer, Sky, Tone
from test_dungeon import needs_gpu
from test_shape import ready  # noqa: F401

from dungeon_model_master.assets.store import Target
from dungeon_model_master.texture import images

S = "stone_ruins"


@pytest.fixture(scope="module")
def screen():
	r = Renderer((96, 54))
	yield r
	r.close()


def test_presets():
	"""時間帯の組と項目は、表示の設定にあるものだけを使う。"""
	assert tuple(daytime.PRESETS) == daytime.TIMES and set(daytime.CHOICES) == {"custom", "clock", *daytime.TIMES}
	for items in daytime.PRESETS.values():
		assert set(items) <= set(daytime.GROUPS)
		for time in daytime.TIMES:
			assert {g: set(v) for g, v in items.items()} == {g: set(v) for g, v in daytime.PRESETS[time].items()}


def test_settings_do_not_change_source():
	base = {g: {} for g in daytime.GROUPS}
	base["fog"], base["sky"] = {"start": 10, "end": 20, "reach": 1}, {"kind": "dark"}
	out = daytime.settings(base, "night", {"night": {"fog": {"reach": .5}}})
	assert (out["fog"]["start"], out["fog"]["end"], out["sky"]["kind"]) == (5, 10, "backdrop")
	assert base["fog"] == {"start": 10, "end": 20, "reach": 1} and base["sky"] == {"kind": "dark"}


def test_sun_direction():
	"""方角は北が 0 で右回り。北は -Z、東は +X。"""
	for yaw, want in ((0, (0, 0, -1)), (90, (1, 0, 0)), (180, (0, 0, 1))):
		assert np.allclose(air.sun({"on": True, "color": "#FFFFFF", "power": 1, "yaw": yaw, "pitch": 0})[0], want, atol=1e-6)
	assert air.sun({"on": False, "color": "#FFFFFF", "power": 1, "yaw": 0, "pitch": 0})[1] == (0, 0, 0)


def test_turns():
	"""自動では、90 度ごとに同じ絵になる数にする。"""
	layer = {"repeat": 0, "bottom": 0, "top": 10, "far": False}
	assert air.turns(layer, (20, 10), 27) % 4 == 0 and air.turns({**layer, "repeat": 6}, (20, 10), 27) == 6


@pytest.mark.parametrize("name", ["forest_line", "mountains"])
def test_backdrop_pictures(ready, store, name):
	"""左右がつながり、上は透けて、足元はふさがる。"""
	color = np.asarray(images.load(store, Target(S, "textures", name)), float)
	alpha, solid = color[..., 3], color[..., :3] * color[..., 3:]
	inside = np.abs(np.diff(solid, axis=1)).mean((0, 2))
	assert np.abs(solid[:, 0] - solid[:, -1]).mean() <= np.percentile(inside, 99) * 1.2
	assert alpha[0].max() < .02 and alpha[-1].min() > .98
	if name == "forest_line":
		# 幹の間から、空や地面の色が覗かない
		assert alpha[int(len(alpha) * .8):].min() > .95


def test_export(ready, root):
	assert ready("export", S)[0] == 0
	value = catalog.load(root / "output" / S)
	assert value["backdrops"] == ["forest_line", "mountains"]
	assert all(next(m for m in value["materials"] if m["id"] == n)["color"].startswith("Models/Backdrop/") for n in value["backdrops"])
	assert ready("delete", f"{S}/textures/forest_line")[0] == 1
	path = root / "output" / S / "parts.json"
	path.write_text(json.dumps({**value, "backdrops": ["nothing"]}), encoding="utf-8")
	with pytest.raises(catalog.CatalogError):
		catalog.load(Path(root / "output" / S))


@needs_gpu
def test_sky_and_tone(screen):
	"""背景の絵は、その向きの空に重なる。色味は画面全体に掛かり、既定では何も変えない。"""
	light = Lighting()
	eye = Camera(np.array((0, 2.5, 0.0)), np.array((0, 0, -1.0)), 60)
	red = screen.texture(Image.new("RGBA", (8, 8), (255, 0, 0, 255)), around=True)
	sky = Sky((0, 0, 1), (0, 0, 1), (0, 1, 0), (Layer(red, 0, 10),), 20.0, 0.0)
	paint = lambda *a, **k: np.asarray(screen.draw([], eye, light, *a, **k).convert("RGB"), int)
	image = paint(sky=sky)
	assert image[27, 48].tolist() == [255, 0, 0] and image[0, 48, 2] > 200 and image[-1, 48].tolist() == [0, 255, 0]
	assert np.array_equal(image, paint(sky=sky, tone=Tone()))
	gray = paint(sky=sky, tone=Tone(saturation=0))
	assert np.ptp(gray, axis=2).max() <= 1
