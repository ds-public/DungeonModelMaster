"""穴、吹き抜け、階段。"""

import copy

import numpy as np
import pytest
from dungeon_kit import catalog
from dungeon_kit.dungeon import LEVELS, Assignment, Grid, Openings, arrange, viewpoint
from dungeon_kit.mesh import problems

from dungeon_model_master import preview
from dungeon_model_master.assets import formats
from dungeon_model_master.shape import build

from test_shape import ready  # noqa: F401

S = "stone_ruins"
SIZES = {"t": [5.0, 5.0]}
USE = Assignment([("wall", 1)], floor="floor", ceiling="ceiling", floor_side="side", upper_wall="upper", bridge="bridge", grate="grate", stairs_up="up", stairs_down="down")


def make(kind, **shape):
	full = formats.SHAPE.fill({"generator": kind, **shape})
	return build("x", {"kind": "object", "shape": full, "materials": {s: "t" for s in formats.SLOTS[kind]}}, SIZES)


def spots(items, part):
	return sorted(tuple(np.round(i.matrix[:3, 3], 6).tolist()) for i in items if i.part == part)


def scene_of(store):
	return preview.Scene(store, S, None)


def soup(store):
	"""「穴と階段」のマップの、すべての三角形。"""
	scene, view = scene_of(store), preview.check_view({"set": S, "map": "openings"}, "試験")
	place = preview.MAPS["openings"]
	cell, use = scene.assignment(view)
	out = []
	for item in arrange(place.grid, use, cell["size"], cell["height"], pillars="required", openings=place.openings):
		for mesh, m in scene._pieces(item.part):
			t = item.matrix @ m
			out.append((mesh.position @ t[:3, :3].T + t[:3, 3]).reshape(-1, 3, 3))
	return np.concatenate(out)


def cast(triangles, eye, rays):
	"""光線ごとに、最も近い面までの距離と、表を向いているか。"""
	a = triangles[:, 0] - eye
	e1, e2 = triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0]
	n = np.cross(e1, e2)
	top = (a * n).sum(1)
	near, front = np.full(len(rays), np.inf), np.zeros(len(rays), bool)
	for i in range(0, len(rays), 500):
		d = rays[i:i + 500]
		down = d @ n.T
		with np.errstate(divide="ignore", invalid="ignore"):
			t = top / down
			q = np.cross(d[:, None], a[None])
			u, v = -(q * e2).sum(2) / down, (q * e1).sum(2) / down
		hit = (np.abs(down) > 1e-12) & (t > 1e-6) & (u >= -1e-7) & (v >= -1e-7) & (u + v <= 1 + 1e-7)
		t = np.where(hit, t, np.inf)
		k = t.argmin(1)
		row = np.arange(len(d))
		near[i:i + 500] = t[row, k]
		front[i:i + 500] = down[row, k] < 0
	return near, front


@pytest.mark.parametrize("cell", [(1, 1), (3, 1), (0, 3), (1, 3), (2, 2), (4, 2), (2, 4)])
def test_no_gaps(store, cell):
	"""どの向きを見ても、隙間から面の裏側や外が見えない。"""
	triangles = soup(store)
	rng = np.random.default_rng([7, *cell])
	for yaw in (0, 90, 180, 270):
		eye = viewpoint(*cell, yaw)[0]
		rays = rng.normal(size=(1200, 3))
		rays /= np.linalg.norm(rays, axis=1, keepdims=True)
		near, front = cast(triangles, eye, rays)
		ends = eye + rays * np.where(np.isfinite(near), near, 0)[:, None]
		# 吹き抜けの上端から抜けるものだけは、闇か空が見えてよい
		out = ~np.isfinite(near)
		assert (rays[out, 1] > 0.7).all(), (yaw, rays[out][:3])
		assert front[~out].all(), (yaw, ends[~out & ~front][:5])


def test_side():
	mesh = make("side")
	low, high = mesh.bounds()
	assert problems(mesh) == [] and np.allclose(low, [-2.5, -5, 0]) and np.allclose(high, [2.5, 0, 0])
	assert make("side", lip=0).triangles == make("side", height=0.5, lip=5).triangles == 2


@pytest.mark.parametrize("kind", ["stairsUp", "stairsDown"])
@pytest.mark.parametrize("steps,height", [(2, 5), (16, 5), (9, 3.9)])
def test_stairs_connect_the_floors(kind, steps, height):
	"""入口の床から、ちょうど 1 ブロック上か下の踊り場まで、同じ高さの段で続く。"""
	mesh = make(kind, steps=steps, height=height, opening={"spring": 1.0, "rise": 1.0})
	assert problems(mesh) == []
	p, n = mesh.position.reshape(-1, 3, 3), mesh.normal.reshape(-1, 3, 3)
	flat = (n[:, :, 1] > 0.999).all(1) & (np.ptp(p[:, :, 0], 1) > 4.99)
	sign = 1 if kind == "stairsUp" else -1
	heights = np.unique(np.round(p[flat][:, 0, 1] * sign, 4))
	assert np.allclose([h for h in heights if h > 0], np.arange(1, steps + 1) * height / steps, atol=1e-4)
	landing = p[flat & np.isclose(p[:, 0, 1], sign * height)]
	assert landing[:, :, 2].max() == pytest.approx(2.5)
	low, high = mesh.bounds()
	assert np.allclose((low[[0, 2]], high[[0, 2]]), ((-2.5, -2.5), (2.5, 2.5)))


def test_stairs_limits(dmm):
	for change in ("shape.landing=5", "shape.rail.width=2.5", "shape.opening.halfWidth=2.4", "shape.opening.spring=4"):
		code, out = dmm("set", f"{S}/parts/stairs_down", change)
		assert code != 0 and out["errors"][0]["message"] and not isinstance(out["errors"][0].get("code"), type(None)), change


def test_arrange_openings():
	grid = Grid.parse(["....", "...."], blocked=((1, 0),))
	openings = Openings(pits=((1, 0),), bridges={(2, 0): "E"}, shafts=((1, 1),), grates=((2, 1),), stairs_up={(3, 0): "N"}, stairs_down={(3, 1): "S"})
	items = arrange(grid, USE, pillars="required", openings=openings)
	assert len(spots(items, "up")) == len(spots(items, "down")) == len(spots(items, "bridge")) == len(spots(items, "grate")) == 1
	floors = spots(items, "floor")
	# 穴と橋の底は、闇に溶けきる深さでふさぐ
	assert [f for f in floors if f[1]] == [(5, -15, 0), (10, -15, 0)] and len(floors) == 5 + 2
	assert len(spots(items, "ceiling")) == 8 - 3
	# つながった穴は 1 つに見せ、周りの 6 面にだけ、下へ 3 段の側面を出す
	sides = spots(items, "side")
	assert len(sides) == 6 * LEVELS and {s[1] for s in sides} == {0, -5, -10} and not [s for s in sides if s[0] == 7.5]
	upper = spots(items, "upper")
	assert len(upper) == 6 * LEVELS and {s[1] for s in upper} == {5, 10, 15}
	# 階段のモデルの +Z が、進む向きになる
	for part, ahead in (("up", (0, -1)), ("down", (0, 1))):
		m = next(i.matrix for i in items if i.part == part)
		assert np.allclose(m[[0, 2], 2], ahead)
	assert not grid.passable(0, 0, "E") and grid.passable(1, 0, "E")


def test_part_rules(dmm):
	for target, change in (("wall_plain", "side=floor_side"), ("floor", "side=wall_plain"), ("floor", "openAbove=true"), ("floor_side", "side=floor_side")):
		code, out = dmm("set", f"{S}/parts/{target}", change)
		assert [i for i in dmm("validate", S)[1]["errors"] + out["errors"] + out["warnings"]], (target, change)
		dmm("restore", str(out["data"].get("history", 0)), f"{S}/parts/{target}") if code == 0 else None


def test_list_has_side_and_open_above(ready, root):  # noqa: F811
	assert ready("export", S, "--parts", "floor", "bridge", "ceiling_grate", "stairs_up")[0] == 0
	value = catalog.load(root / "output" / S)
	found = {p["id"]: p for p in value["parts"]}
	assert found["floor"]["side"] == "floor_side" and found["floor_side"]["kind"] == "floorSide"
	assert "side" not in found["bridge"] and found["ceiling_grate"]["openAbove"] is True and "openAbove" not in found["bridge"]
	assert found["stairs_up"]["mesh"].startswith("Models/Object/")
	bad = copy.deepcopy(value)
	bad["parts"] = [p for p in bad["parts"] if p["id"] != "floor_side"]
	with pytest.raises(catalog.CatalogError):
		catalog.check({**bad, "files": {}})
