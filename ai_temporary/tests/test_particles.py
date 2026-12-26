"""パーティクルの計算、検査、描画、書き出し。"""

import json

import numpy as np
import pytest
from dungeon_kit import catalog, particle
from dungeon_kit.render import Camera, Finish, Lighting, Renderer
from PIL import Image

from dungeon_model_master import preview
from dungeon_model_master.assets import formats
from dungeon_model_master.assets.store import Target
from dungeon_model_master.shape import effects
from dungeon_model_master.texture import images

from test_dungeon import needs_gpu, shot
from test_lights import plate
from test_shape import ready  # noqa: F401

S = "stone_ruins"
FIRE = f"{S}/particles/torch_fire"


def emitter(**change):
	return formats.EMITTER.fill({"name": "Spark", "textures": ["a"], **change})


# 計算

def test_random_numbers():
	"""SpriteMaster の仕様の検算と同じ値になる。"""
	spark = particle._name("Spark")
	assert spark == 0xCB9DDE0A
	for words, value in (((12345, spark, 0, 0, 0), 0x9575ACE3), ((12345, spark, 0, 0, 1), 0x09369342), ((12345, spark, 0, 1, 0), 0x557E8462), ((12345, spark, 1, 0, 0), 0xC0799AF2), ((0, spark, 0, 0, 0), 0xDCF52322)):
		assert particle.mixed(*words)[0] == value


@pytest.mark.parametrize("drag", [0.0, 0.8])
def test_motion_matches_small_steps(drag):
	"""式で求めた位置が、細かく刻んで進めた結果と一致する。"""
	value = emitter(rate=1, lifetime=[3, 3], speed=[2, 2], gravity=[0.5, -1, 0], drag=drag)
	found = particle.simulate(value, 1, 0.0)
	i = int(np.argmin(abs(found["age"] - 2)))
	p, v, n = np.zeros(3), np.array([0, 2.0, 0]), 40000
	for _ in range(n):
		a = np.array([0.5, -1, 0]) - drag * v
		p, v = p + v * 2 / n, v + a * 2 / n
	assert np.allclose(found["position"][i], p, atol=1e-3) and np.allclose(found["velocity"][i], v, atol=1e-3)


def test_particles_are_steady_and_repeatable():
	value = emitter(rate=20, lifetime=[0.5, 1], speed=[1, 1], spread=30, shape={"kind": "sphere", "radius": 0.1})
	first = particle.simulate(value, 1, 0.0)
	# 始めから出そろっている
	assert 10 <= len(first["age"]) <= particle.count(value)
	assert (first["position"] == particle.simulate(value, 1, 0.0)["position"]).all()
	# 時刻が進んでも、同じ粒子は同じ道を進む
	later = particle.simulate(value, 1, 0.1)
	assert np.isclose(later["age"][:, None], first["age"] + 0.1).any(0).sum() >= len(first["age"]) - 4
	# 場所を変えると、動きも変わる。まとめて計算しても同じ値になる
	both = particle.simulate(value, 1, 0.3, [7, 9])
	for i, place in enumerate((7, 9)):
		assert np.allclose(both["position"][both["owner"] == i], particle.simulate(value, 1, 0.3, [place])["position"])
	assert (both["age"] < both["life"]).all()


def test_spread_and_shape():
	value = emitter(rate=400, lifetime=[1, 1], speed=[1, 1], spread=20, direction=[1, 0, 0])
	speed = particle.simulate(value, 3, 0.0)["velocity"]
	assert speed[:, 0].min() >= np.cos(np.radians(20)) - 1e-9 and np.allclose(np.linalg.norm(speed, axis=1), 1)
	box = particle.simulate(emitter(rate=400, shape={"kind": "box", "size": [2, 1, 4]}), 3, 0.0)["position"]
	assert (abs(box) <= (1, 0.5, 2)).all() and (np.ptp(box, axis=0) > (1.8, 0.9, 3.6)).all()


def test_flicker_is_smooth_and_bounded():
	light = {"name": "Fire", "flicker": {"amount": 0.3, "speed": 5}}
	values = np.array([particle.flicker(light, t, 4) for t in np.linspace(0, 20, 4001)])
	assert values.min() >= 0.7 and values.max() <= 1.3 and np.ptp(values) > 0.4 and abs(np.diff(values)).max() < 0.03
	assert particle.flicker({"name": "Fire"}, 3) == 1 and particle.flicker(light, 3, 1) != particle.flicker(light, 3, 2)


def test_bounds_hold_every_particle(store):
	for name in store.names(S, "particles"):
		value = effects.load(store, Target(S, "particles", name))
		low, high = effects.bounds(value)
		for action in value["behaviors"]:
			for e in action["emitters"]:
				p = particle.simulate(e, action["seed"], 12.3, np.arange(1000, 1060))["position"]
				assert (p >= low).all() and (p <= high).all()


def test_scale_and_turn():
	action = {"seed": 1, "emitters": [emitter(rate=5, speed=[1, 1], position=[0, 1, 0])]}
	still, turned = np.eye(4), np.eye(4)
	turned[:3, :3] = np.array([[0, -1, 0], [1, 0, 0], [0, 0, 1]]) * 2.0
	a, b = particle.sprites(action, 0.0, [still, turned], [0, 0], {"a": 0}).reshape(2, -1, particle.COLUMNS)
	assert np.allclose(b[:, 0], -2 * a[:, 1], atol=1e-5) and np.allclose(b[:, 7], 2 * a[:, 7])


# 入力の検査

@pytest.mark.parametrize("items, code", [
	(["behaviors.0.emitters.0.lifetime=[2,1]"], "range"),
	(["behaviors.0.emitters.0.rate=900"], "crowd"),
	(["behaviors.0.emitters.0.direction=[0,0,0]"], "range"),
	(["behaviors.0.emitters.0.opacityOverLife=[[0.5,1],[0.2,0]]"], "order"),
	(["behaviors.0.emitters.1.name=Smoke"], "duplicate"),
	(['behaviors.0.emitters.0.textures=["wall_stone"]'], "alpha_missing"),
	(['behaviors.0.emitters.0.textures=["nothing"]'], "reference_missing"),
])
def test_bad_values(dmm, items, code):
	assert code in str(dmm("set", FIRE, *items))


def test_names_are_shared_with_parts(dmm):
	assert dmm("new", f"{S}/particles/barrel", "--from", FIRE)[1]["errors"][0]["code"] == "already_exists"
	assert dmm("rename", f"{S}/parts/barrel", "torch_fire")[1]["errors"][0]["code"] == "already_exists"


def test_editing(dmm, store):
	assert dmm("new", f"{S}/particles/other", "--from", FIRE)[0] == 0
	assert dmm("rename", f"{S}/textures/smoke_a", "haze")[0] == 0
	assert "haze" in effects.textures(store.load(Target(S, "particles", "other")))
	assert dmm("rename", FIRE, "blaze")[0] == 0 and store.load(Target(S))["preview"]["fire"] == "blaze"
	assert dmm("delete", f"{S}/particles/blaze")[0] == 1 and dmm("delete", f"{S}/particles/other")[0] == 0
	number = dmm("history", f"{S}/particles/other")[1]["data"]["entries"][0]["number"]
	assert dmm("restore", str(number), f"{S}/particles/other")[0] == 0 and store.exists(Target(S, "particles", "other"))
	assert dmm("show", f"{S}/particles/blaze")[1]["data"]["crowd"]["burn"] <= formats.CROWD
	assert dmm("validate")[0] == 0


def test_new_cutouts(ready, store):
	for name in ("smoke_a", "spark_ember", "glow_soft"):
		alpha = images.load(store, Target(S, "textures", name))[..., 3]
		assert alpha.max() > 0.4 and max(alpha[0].max(), alpha[-1].max(), alpha[:, 0].max(), alpha[:, -1].max()) < 0.02, name


# 書き出し

def test_export(ready, root, tmp_path_factory):
	assert ready("export", S)[0] == 0
	folder = root / "output" / S
	value = catalog.load(folder)
	found = {p["id"]: p for p in value["particles"]}
	assert set(found) == {"torch_fire", "mist", "dust"} and found["torch_fire"]["behaviors"][0]["lights"][0]["flicker"]["speed"] > 0
	assert next(p for p in value["parts"] if p["id"] == "torch")["mounts"][0]["id"] == "fire"
	assert {"smoke_a", "flame_a"} <= {m["id"] for m in value["materials"]}
	saved = json.loads((folder / found["mist"]["file"]).read_text(encoding="utf-8"))
	assert saved["behaviors"][0]["emitters"][0]["facing"] == "camera"
	# 一部だけの書き出しでも、ほかは残る
	code, out = ready("export", S, "--parts", "mist")
	assert code == 0 and out["data"]["written"] == [] and len(catalog.load(folder)["particles"]) == 3
	other = tmp_path_factory.mktemp("other")
	assert ready("export", S, "--to", str(other))[0] == 0
	assert "particles" not in catalog.load(other) and not list(other.rglob("*.particle.json"))
	value["particles"][0]["id"] = "barrel"
	with pytest.raises(catalog.CatalogError):
		catalog.check(value)


# 描画

@pytest.fixture
def screen():
	with Renderer((64, 64)) as r:
		flat = r.texture(Image.new("RGB", (4, 4), (128, 128, 255)), False)
		sheet = r.sheet([Image.new("RGBA", (4, 4), (255, 255, 255, 255))])

		def paint(emitters, wall=None, eye=(0, 0, 4.0), look=(0, 0, -1.0), fog=(1e5, 2e5), ambient=(0, 0, 0)):
			light = Lighting(position=np.array([0, 0, 5.0]), color=(0, 0, 0), range=1.0, ambient_up=(0,) * 3, ambient_down=(0,) * 3, fog=fog, fog_color=(0, 0, 0))
			items = []
			if wall:
				at = np.eye(4)
				at[2, 3] = wall[0]
				items = [(r.upload(plate()), at, {"m": (r.texture(Image.new("RGB", (4, 4), wall[1]), False), flat, Finish(glow=1.0))})]
			rows = particle.sprites({"seed": 1, "emitters": emitters}, 0.0, [np.eye(4)], [0], {"a": 0}, [ambient])
			return np.asarray(r.draw(items, Camera(np.array(eye), np.array(look, float), 40), light, (0, 0, 0), sprites=(sheet, rows)).convert("RGB"), int)
		yield paint


def still(**change):
	"""1 つだけ、止まって見える粒子。"""
	return emitter(**{"rate": 1, "lifetime": [1, 1], "size": [1, 1], "glow": 1.0, **change})


@needs_gpu
def test_faces_the_camera(screen):
	front = screen([still()])
	assert abs(screen([still()], eye=(4.0, 0, 0), look=(-1, 0, 0)) - front).max() <= 2 and front[32, 32].min() > 250 and front[2, 2].max() == 0
	down = {"eye": (0, 4.0, 0), "look": (0, -1, -1e-3)}
	assert screen([still()], **down)[32, 32].min() > 250
	# 縦の軸を保つものは、真上からは細く見える
	assert (screen([still(facing="upright")], **down)[:, 32].max(1) > 0).sum() <= 2


@needs_gpu
def test_blending(screen):
	green = (-1, (0, 128, 0))
	red = {"color": "#800000"}
	assert abs(screen([still(**red)], green)[32, 32] - (128, 0, 0)).max() <= 3
	assert abs(screen([still(**red, blend="add")], green)[32, 32] - (128, 128, 0)).max() <= 3
	# 壁の向こうは見えず、少しだけ食い込んだものは切れない
	assert screen([still(**red)], (1, (0, 128, 0)))[32, 32].tolist()[0] == 0
	assert screen([still(**red)], (0.1, (0, 128, 0)))[32, 32][0] > 100


@needs_gpu
def test_light_and_fog(screen):
	assert screen([still(glow=0)])[32, 32].max() == 0 and screen([still(glow=0)], ambient=(0, 0, 0.3))[32, 32][2] > 50
	assert screen([still(blend="add")], fog=(1, 5))[32, 32].max() < 150


@needs_gpu
def test_unlit_torch_gives_no_light(ready, store):
	view = preview.check_view({"set": S, "map": "decor", "light": {"on": False}}, "試験")
	with Renderer((64, 48)) as r:
		scene = preview.Scene(store, S, r)
		scene.draw(view)
		assert len(scene.lights) == 4 and scene.playing and len(scene.clouds) == 6
		mount = next(m for m in store.load(Target(S, "parts", "torch"))["mounts"] if m["id"] == "fire")["position"]
		stand = next(i for i, *_ in scene.static if i.part == "torch" and i.cells == ((3, 3),))
		fire = next(i for i, *_ in scene.clouds if i.part == "torch_fire" and i.cells == ((3, 3),))
		assert np.allclose(fire.matrix[:3, 3], (stand.matrix @ [*mount, 1])[:3])


@needs_gpu
def test_render_command(ready):
	code, out = ready("render", "particle", FIRE, "--with", "torch:fire", "--frames", "6", "--size", "64", "--background", "gray")
	assert code == 0 and out["data"]["size"] == [64 * 4 + 24, 64 * 2 + 8]
	assert ready("render", "particle", FIRE, "--behavior", "none")[1]["errors"][0]["code"] == "not_found"
	assert ready("render", "particle", FIRE, "--with", "torch:none")[1]["errors"][0]["code"] == "not_found"
	dark = ("--map", "decor", "--set-view", "light.on=false", "--cell", "3,3", "--yaw", "90")
	assert (shot(ready, *dark, "--time", "1")[0] == shot(ready, *dark, "--time", "1")[0]).all()
	assert ready("set", FIRE, "behaviors.0.emitters.2.rate=4")[0] == 0 and ready("diff", FIRE, "--size", "128")[1]["data"]["file"]
