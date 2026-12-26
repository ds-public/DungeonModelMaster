"""Unity へ渡す内容。C# は、型だけを模した宣言でコンパイルし、変換の計算を実際に動かして照合する。"""

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from dungeon_kit import animation as motion
from dungeon_kit import catalog
from dungeon_kit.mesh import placement, rotation
from dungeon_model_master.assets import jsonio
from dungeon_model_master.export import unity

from test_shape import ready  # noqa: F401

S = "stone_ruins"
PROJECT = Path(__file__).resolve().parents[2]
CSPROJ = """<Project Sdk="Microsoft.NET.Sdk">
	<PropertyGroup><OutputType>Exe</OutputType><TargetFramework>net8.0</TargetFramework><LangVersion>9.0</LangVersion><EnableDefaultCompileItems>false</EnableDefaultCompileItems></PropertyGroup>
	<ItemGroup><Compile Include="Tools/**/*.cs" /><Compile Include="UnityStubs.cs" /></ItemGroup>
</Project>
"""


def matrix(q):
	x, y, z, w = q
	return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
		[2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def test_transform_matches_matrices():
	"""半回転を含むどの向きでも、X を反転した行列と同じ回転になる。"""
	flip = np.diag([-1.0, 1, 1])
	rng = np.random.default_rng(1)
	for angles in [*rng.uniform(-360, 360, (200, 3)), *np.array(np.meshgrid(*[[0, 90, 180, 270]] * 3)).reshape(3, -1).T]:
		out = unity.transform(placement((1, 2, 3), angles))
		assert out["position"] == [-1, 2, 3]
		assert np.allclose(matrix(out["rotation"]), flip @ rotation(angles) @ flip, atol=1e-5)


@pytest.fixture
def game(ready, tmp_path_factory):
	folder = tmp_path_factory.mktemp("game")
	assert ready("export", S, "--to", str(folder))[0] == 0
	return folder


def test_install(ready, root, game, tmp_path_factory):
	code, out = ready("unity", S, "--to", str(game), "--dry-run")
	assert code == 0 and out["data"]["placed"] > 5 and not (game / "Scripts").exists()
	assert ready("unity", S, "--to", str(game))[0] == 0
	assert ready("unity", S, "--to", str(game))[1]["data"]["placed"] == 0
	assert catalog.load(game)["set"] == S
	value = json.loads((game / unity.EXPECTED).read_text(encoding="utf-8"))
	assert {(c["part"], c["name"]) for c in value["clips"]} == {(p, a) for p in ("door_double", "gate") for a in ("open", "close")} | {("door_double", "open_back"), ("door_double", "close_back"), ("grass", "sway")}
	assert all(len(p["corners"]) == p["triangles"] * 3 * 15 for p in value["parts"])
	names = {m["id"] for s in catalog.load(game)["materials"] for m in (s, *s["variants"])}
	assert {m for layout in value["layouts"] for i in layout["items"] for m in i["materials"]} <= names
	assert {"door_double", "gate"} <= {i["part"] for i in value["layouts"][0]["items"]}
	# パーツを変えて、複製する前に置こうとした場合は断る
	ready("set", f"{S}/parts/wall_plain", "shape.height=4")
	ready("export", S)
	assert ready("unity", S, "--to", str(game))[1]["errors"][0]["code"] == "not_delivered"
	ready("export", S, "--to", str(game))
	# 利用先で変えたツールは上書きしない
	path = game / "Shaders" / "DungeonSurface.shader"
	path.write_text("edited", encoding="utf-8")
	assert ready("unity", S, "--to", str(game))[1]["errors"][0]["code"] == "destination_edited"
	assert path.read_text(encoding="utf-8") == "edited"
	assert ready("unity", S, "--to", str(tmp_path_factory.mktemp("empty")))[1]["errors"][0]["code"] == "not_delivered"


def test_source_format():
	"""C# とシェーダーの書式: タブ、LF、ファイル末尾の改行。"""
	for path in (PROJECT / "unity").rglob("*.*"):
		data = path.read_bytes()
		assert b"\r" not in data and data.endswith(b"\n") and not any(line.startswith(b"  ") for line in data.split(b"\n")), path
		assert data.count(b"{") == data.count(b"}") or path.suffix == ".cs", path


@pytest.fixture(scope="session")
def converter(tmp_path_factory):
	"""C# をコンパイルした実行ファイル。"""
	if shutil.which("dotnet") is None:
		pytest.skip(".NET SDK がない")
	folder = tmp_path_factory.mktemp("cs")
	shutil.copy(PROJECT / "ai_temporary/tests/unity" / "UnityStubs.cs", folder)
	shutil.copytree(PROJECT / "unity", folder / "Tools", ignore=shutil.ignore_patterns("*.shader", "*.asmdef"))
	(folder / "tools.csproj").write_text(CSPROJ, encoding="utf-8")
	run = subprocess.run(["dotnet", "build", "-v", "q", "-nologo", "-o", str(folder / "out")], cwd=folder, capture_output=True, text=True, encoding="utf-8", errors="replace")
	assert run.returncode == 0, run.stdout
	mine = [line for line in run.stdout.splitlines() if "warning" in line and "Tools" in line]
	assert mine == [], mine
	return folder / "out" / "tools.dll"


def check(converter, game, parts, actions, limit=0.2):
	# 0.364、0.728、0.91 は、弾む動きの着地の直後。0.37、0.75、0.87 は Verify Models でも調べる
	rates = [0, 0.04, 0.11, 0.23, 0.333, 0.364, 0.37, 0.47, 0.5, 0.61, 0.72, 0.728, 0.75, 0.83, 0.87, 0.91, 0.94, 1]
	run = subprocess.run(["dotnet", str(converter), str(game), *map(str, rates)], capture_output=True, text=True, encoding="utf-8")
	assert run.returncode == 0, run.stderr
	clips = json.loads(run.stdout)
	assert {(c["part"], c["name"]) for c in clips} == set(actions)
	# 名前が同じでも、パーツごとに別のファイルになる
	assert {c["file"] for c in clips} == {"door_open", "door_close", "door_open_back", "door_close_back", "gate_open", "gate_close", "grass_sway"}
	for clip in clips:
		action = actions[clip["part"], clip["name"]]
		assert clip["length"] == pytest.approx(action["duration"]) and clip["loop"] == action["loop"] and clip["events"] == len(action["events"])
		for sample in clip["samples"]:
			change = motion.pose({**action, "loop": False}, sample["time"])
			for item in parts[clip["part"]]["assembly"]:
				truth = unity.transform(motion.node_matrix(item, change.get(item["node"])))
				found = {k.split("/")[1]: v for k, v in sample["values"].items() if k.startswith(item["node"] + "/")}
				if "m_LocalPosition.x" in found:
					assert [found[f"m_LocalPosition.{a}"] for a in "xyz"] == pytest.approx(truth["position"], abs=2e-3)
				if "m_LocalRotation.x" in found:
					q = np.array([found[f"m_LocalRotation.{a}"] for a in "xyzw"], float)
					q /= np.linalg.norm(q)
					angle = np.degrees(2 * np.arccos(min(1, abs(q @ truth["rotation"]))))
					assert angle < limit, (clip["name"], sample["time"], angle)


def load(game):
	parts = {p["id"]: p for p in catalog.load(game)["parts"]}
	return parts, {(p["id"], a["name"]): jsonio.load(game / a["file"]) for p in parts.values() for a in p.get("animations", [])}


def test_clips_match(converter, game):
	check(converter, game, *load(game))


def test_every_ease_and_axis_matches(converter, game):
	"""全種類の Ease、Step、1 回転を超える回転、途中から始まる動きを確かめる。"""
	parts, actions = load(game)
	path = game / next(a["file"] for a in parts["door_double"]["animations"] if a["name"] == "open")
	action = actions["door_double", "open"]
	eases = list(motion.EASE)
	for item, axis in (("LeafL", 1), ("LeafL", 0), ("LeafR", 2)):
		keys = [{"time": 0.2, "value": [0, 0, 0]}]
		moves = [{"time": 0.2, "value": [0, 0, 0]}]
		for i, ease in enumerate(eases):
			angle = [0, 0, 0]
			angle[axis] = (-1) ** i * 60 * (i + 1)
			keys.append({"time": round(0.2 + 1.2 * (i + 1), 3), "value": angle, "ease": ease})
			moves.append({"time": round(0.2 + 1.2 * (i + 1), 3), "value": [0.1 * i, 0.5 * (-1) ** i, -0.2 * i], "ease": ease})
		action = {**action, "duration": 10.0, "loop": True, "tracks": [{"node": item, "property": "rotation", "keys": keys}, {"node": item, "property": "position", "keys": moves}]}
		path.write_text(json.dumps(action), encoding="utf-8")
		check(converter, game, parts, {**actions, ("door_double", "open"): action}, 0.3)
