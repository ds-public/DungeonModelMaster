"""テクスチャの生成。小さな画像で、継ぎ目、再現性、法線の向き、絵柄違いを確かめる。"""

import json

import numpy as np
import pytest
from PIL import Image

from dungeon_model_master.assets import formats
from dungeon_model_master.assets.store import Target
from dungeon_model_master.texture import images, layout, ornament, paint

S = "stone_ruins"
WALL = f"{S}/textures/wall_stone"
PATTERNS = {
	"courses": {"kind": "courses"},
	"bricks": {"kind": "courses", "rowHeight": 0.31, "rowJitter": 0, "blockWidth": 0.66, "widthJitter": 0.1, "splitChance": 0},
	"wide": {"kind": "courses", "rowHeight": 1.0, "blockWidth": 2.4, "widthJitter": 0.3},
	"single": {"kind": "courses", "rowHeight": 2.5, "blockWidth": 5.0},
	"planks": {"kind": "planks"},
	"plain": {"kind": "plain"},
	"ornament": {"kind": "ornament", "items": [
		{"shape": "circle", "center": [0, 0], "radius": 1.0, "width": 0.1, "depth": -0.02},
		{"shape": "star", "center": [2.5, 2.5], "radius": 2.0, "fill": True},
		{"shape": "line", "points": [[4, 1], [6, 1]], "width": 0.1}]},
}
MOSS = {"amount": 0.3, "bottomBias": 1.5}


def recipe(pattern="courses", moss=None, crack=0.3, **more):
	style = {"type": "dungeonStyle", "formatVersion": 1, "name": "s", "palette": [{"color": "#906030"}, {"color": "#306090"}, {"color": "#609030"}], "wear": {"crackChance": crack}}
	if moss:
		style["moss"] = moss
	texture = {"type": "dungeonTexture", "formatVersion": 1, "id": "t", "style": "s", "pixels": [256, 256], "paintPixels": [256, 256], "pattern": PATTERNS[pattern], **more}
	return formats.STYLE.fill(style), formats.TEXTURE.fill(texture)


@pytest.fixture
def small(dmm):
	"""生成を速くするため、見本の画像を小さくする。"""
	for name in ("ceiling_stone", "floor_seal", "floor_stone", "iron_plain", "trim_stone", "wall_brick", "wall_stone", "wood_plank"):
		assert dmm("set", f"{S}/textures/{name}", "pixels=[128,128]", "paintPixels=[128,128]")[0] == 0
	return dmm


@pytest.mark.parametrize("pattern", PATTERNS)
def test_seamless_and_finite(pattern):
	color, height, normal = paint.render(*recipe(pattern, MOSS))
	assert color.shape == (256, 256, 3) and color.min() >= 0 and color.max() <= 1
	assert np.isfinite(height).all() and np.abs(np.linalg.norm(normal, axis=-1) - 1).max() < 1e-9
	assert max(*images.seam(color), *images.seam(height)) < 1.3


def test_seam_check_detects_gap():
	color, _, _ = paint.render(*recipe())
	assert images.seam(color[:, 10:])[0] > 1.3 or images.seam(color[20:])[1] > 1.3
	ramp = np.tile(np.linspace(0, 1, 64), (64, 1))
	assert images.seam(ramp)[0] > 10 and images.seam(ramp)[1] < 1.3


def test_rectangular():
	color, height, _ = paint.render(*recipe(size=[2.5, 5.0], pixels=[128, 256], paintPixels=[128, 256]))
	assert color.shape == (256, 128, 3)
	assert max(*images.seam(color), *images.seam(height)) < 1.3


def test_output_size_keeps_the_picture():
	"""出力の大きさだけを変えても、縮めただけの同じ絵になる。"""
	full = paint.render(*recipe(moss=MOSS))
	half = paint.render(*recipe(moss=MOSS, pixels=[128, 128]))
	assert half[0].shape == (128, 128, 3) and half[2].shape == (128, 128, 3)
	assert np.allclose(half[0][3, 5], full[0][6:8, 10:12].mean((0, 1)))
	assert max(*images.seam(half[0]), *images.seam(half[1])) < 1.3


def test_same_input_same_image():
	a, b = paint.render(*recipe(moss=MOSS)), paint.render(*recipe(moss=MOSS))
	assert all(np.array_equal(x, y) for x, y in zip(a, b))
	assert not np.array_equal(a[0], paint.render(*recipe(moss=MOSS, seed=2))[0])


@pytest.mark.parametrize("pattern", ["courses", "bricks", "planks", "plain", "wide"])
@pytest.mark.parametrize("variant", [{"colorSeed": 50}, {"layoutSeed": 50}])
def test_variants_join(pattern, variant):
	"""左右の端が元の絵と同じで、どの順に並べても石が切れない。"""
	style, texture = recipe(pattern, MOSS)
	base, other = paint.render(style, texture), paint.render(style, texture, variant)
	for a, b in zip(base, other):
		assert np.abs(a[:, :2] - b[:, :2]).max() < 1e-6 and np.abs(a[:, -2:] - b[:, -2:]).max() < 1e-6
	assert np.abs(base[0][:, 100:156] - other[0][:, 100:156]).mean() > 0.01


def test_layout_variant_moves_joints():
	style, texture = recipe("bricks", crack=0)
	base = paint.render(style, texture)[1]
	same, moved = (paint.render(style, texture, {k: 50})[1] for k in ("colorSeed", "layoutSeed"))
	inner = slice(70, 186)
	assert np.corrcoef(base[:, inner].ravel(), same[:, inner].ravel())[0, 1] > np.corrcoef(base[:, inner].ravel(), moved[:, inner].ravel())[0, 1] + 0.1


@pytest.mark.parametrize("seed", range(20))
def test_blocks_fill_the_image(seed):
	"""石が重ならず、隙間なく並ぶ。並べ直した絵柄違いも同じ。"""
	p = formats.TEXTURE.fill(recipe()[1])["pattern"]
	for other in (None, seed + 100):
		blocks, origin = layout.build(p, (5.0, 5.0), seed, other, 0.2)
		assert sum((b.x1 - b.x0) * (b.y1 - b.y0) for b in blocks) == pytest.approx(25)
		assert all(b.x1 > b.x0 and b.y1 > b.y0 for b in blocks)
		x, y = np.random.default_rng(seed).uniform(0, 5, (2, 500))
		hits = sum((((x - b.x0) % 5.0) < b.x1 - b.x0) & (b.y0 <= y) & (y < b.y1) for b in blocks)
		assert (hits == 1).all()
		if other is not None:
			old, _ = layout.build(p, (5.0, 5.0), seed)
			assert (origin >= 0).any() and (origin < 0).any()
			assert all(old[o] == b for b, o in zip(blocks, origin) if o >= 0)
			assert all(o >= 0 for b, o in zip(blocks, origin) if layout.near_edge(b.x0, b.x1, 5.0, 0))


def test_normal_direction():
	"""+X は右下がりの面、+Y は上へ向く面で増える。"""
	y, x = np.mgrid[0:64, 0:64]
	bump = 0.1 * np.exp(-((x - 32) ** 2 + (y - 32) ** 2) / 100)
	n = paint.to_normal(bump, 0.05, 1.0)
	assert n[32, 40, 0] > 0.05 and n[32, 24, 0] < -0.05
	# 画像の上側（y が小さい側）の斜面は、上を向く
	assert n[24, 32, 1] > 0.05 and n[40, 32, 1] < -0.05
	assert paint.to_normal(bump, 0.05, 0.0)[..., 2].min() == 1


def test_moss_amount_and_absence():
	def green(moss):
		c = paint.render(*recipe(moss=moss, crack=0))[0]
		return c
	none, zero = green(None), green({"amount": 0})
	assert np.array_equal(none, zero)
	changed = [np.abs(green({"amount": a, "bottomBias": 0}) - none).max(-1).__gt__(0.1).mean() for a in (0.1, 0.5)]
	assert 0.02 < changed[0] < changed[1]


def test_moss_prefers_bottom():
	none = paint.render(*recipe(crack=0))[0]
	diff = np.abs(paint.render(*recipe(moss={"amount": 0.2, "bottomBias": 2}, crack=0))[0] - none).max(-1) > 0.1
	assert diff[150:230].mean() > diff[20:100].mean() * 2


def test_ornament_position():
	"""左下が原点で、y は上へ測る。負の depth は彫り込みになる。"""
	items = formats.TEXTURE.fill({**recipe()[1], "pattern": {"kind": "ornament", "items": [
		{"shape": "circle", "center": [1, 4], "radius": 0.3, "fill": True, "depth": 0.02},
		{"shape": "polygon", "center": [4, 1], "radius": 0.4, "sides": 4, "fill": True, "depth": -0.03}]}})["pattern"]["items"]
	up, down, _ = ornament.draw(items, (5, 5), (500, 500), 0.01, 0.02)
	assert up[100, 100] == pytest.approx(0.02) and down[400, 400] == pytest.approx(0.03)
	assert up[400, 100] == 0 and up[100, 150] == 0 and down[100, 100] == 0
	assert (up > 0.01).sum() * 1e-4 == pytest.approx(np.pi * 0.09, rel=0.05)


def test_generate_only_what_changed(small, store):
	run = small
	code, out = run("generate", S, "--dry-run")
	assert code == 0 and len(out["data"]["generated"]) == 32 and not (store.assets / S / "generated").exists()
	code, out = run("generate")
	assert code == 0 and len(out["data"]["generated"]) == 32 and out["warnings"] == []
	assert run("generate")[1]["data"]["generated"] == []
	# 説明だけの変更では作り直さない
	run("set", f"{S}/styles/stone_wall", "description=x")
	assert run("generate")[1]["data"]["generated"] == []
	run("set", f"{S}/styles/stone_wall", "mortar=#000000")
	assert [(g["variant"], g["reason"]) for g in run("generate")[1]["data"]["generated"]] == [(None, "stale"), ("b", "stale"), ("c", "stale")]
	# 絵柄違いを減らすと、その画像だけを消す
	run("set", WALL, "--unset", "variants.0")
	assert run("show", WALL)[1]["data"]["images"] == [{"variant": v, "state": "current", "generator": paint.GENERATOR} for v in (None, "c")]
	assert run("generate")[1]["data"]["generated"] == []
	folder = store.assets / S / "generated"
	assert not (folder / "wall_stone_b_color.png").exists() and (folder / "wall_stone_c_color.png").exists()
	(folder / "wall_stone_normal.png").unlink()
	assert [g["reason"] for g in run("generate", WALL)[1]["data"]["generated"]] == ["missing"]
	assert len(run("generate", WALL, "--force")[1]["data"]["generated"]) == 2


def test_saved_files(small, store):
	small("generate", WALL)
	target = Target(S, "textures", "wall_stone")
	color, height, normal = paint.render(*images.sources(store, target))
	assert np.abs(images.load(store, target) - color).max() <= 0.5 / 255 + 1e-9
	assert np.abs(images.load(store, target, layer="height") - height).max() < 1e-5
	assert np.abs(images.load(store, target, layer="normal") - normal).max() <= 1 / 255 + 1e-9
	with Image.open(images.image_path(store, target, None, "color")) as image:
		assert image.mode == "RGB" and image.size == (128, 128)


def test_damaged_manifest_is_regenerated(small, store):
	small("generate", WALL)
	path = images.manifest_path(store, Target(S, "textures", "wall_stone"))
	for text in ("{", "[]", '{"images": [1]}'):
		path.write_text(text, encoding="utf-8")
		assert len(small("generate", WALL)[1]["data"]["generated"]) == 3
	json.loads(path.read_text(encoding="utf-8"))


def test_rename_and_delete_images(small, store):
	small("generate", WALL)
	folder = store.assets / S / "generated"
	assert small("rename", WALL, "wall_old")[0] == 0
	assert len(list(folder.iterdir())) == 10 and all(p.name.startswith("wall_old") for p in folder.iterdir())
	assert small("generate", f"{S}/textures/wall_old")[1]["data"]["generated"] == []
	assert small("delete", f"{S}/textures/wall_old", "--force")[0] == 0 and list(folder.iterdir()) == []


def test_render_command(small, store, tmp_path):
	assert small("render", "texture", WALL)[1]["errors"][0]["code"] == "not_generated"
	small("generate", WALL)
	code, out = small("render", "texture", WALL, "--layer", "all", "--tile", "2x1", "--size", "128", "--variant", "base", "--variant", "c")
	assert code == 0 and out["data"]["size"] == [128 * 8 + 8 * 7, 64]
	assert (store.root / ".DungeonModelMaster" / "renders") in __import__("pathlib").Path(out["data"]["file"]).parents
	assert small("render", "texture", WALL, "--out", str(tmp_path / "a.png"))[0] == 0 and (tmp_path / "a.png").is_file()
	small("set", WALL, "seed=99")
	assert small("render", "texture", WALL)[1]["warnings"][0]["code"] == "stale"
	for args, expected in ((("--variant", "zzz"), (1, "not_found")), (("--tile", "9x1"), (2, "arguments")), (("--size", "5"), (2, "arguments")),
		(("--out", str(store.assets / "x.png")), (1, "out_invalid")), (("--out", "x.jpg"), (1, "out_invalid"))):
		code, out = small("render", "texture", WALL, *args)
		assert (code, out["errors"][0]["code"]) == expected


def test_render_keeps_newest(store, monkeypatch):
	from dungeon_model_master import renders
	monkeypatch.setattr(renders, "KEEP", 3)
	made = [renders.save(store, Image.new("RGB", (2, 2)), "x") for _ in range(5)]
	assert sorted(made[0].parent.glob("*.png")) == sorted(made[2:])


def test_generate_errors(dmm):
	for target, code in ((f"{S}/parts/floor", "target_invalid"), (f"{S}/textures/none", "not_found")):
		status, out = dmm("generate", target)
		assert status == 1 and out["errors"][0]["code"] == code
	dmm("set", WALL, "style=none")
	assert dmm("generate", WALL)[1]["errors"][0]["code"] == "reference_missing"
	assert dmm("show", WALL)[0] == 0
