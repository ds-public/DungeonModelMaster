"""Unity 用のツールと、照合に使う正解データを、利用先のフォルダに置く。"""

import json
from pathlib import Path

import numpy as np
from dungeon_kit import animation as motion
from dungeon_kit.dungeon import arrange, viewpoint

from .. import preview
from ..assets import environments, jsonio
from ..assets.store import Target
from ..errors import ToolError
from ..shape import parts
from . import MOVES, check_destination, delivery, digest_of, place, read_list

SOURCE = Path(__file__).resolve().parents[2] / "unity"
# 原本のフォルダ → 利用先のフォルダ
FOLDERS = {"Editor": "Scripts/Editor", "Verification": "Scripts/Verification", "Shaders": "Shaders"}
LIST = "Verification/tools.json"
EXPECTED = "Verification/expected.json"
# 右手系から左手系へ移す行列。X を反転する
FLIP = np.diag([-1.0, 1, 1, 1])
# 確かめる場面: マップ → (名前, マス, 向き)
SHOTS = {"doors": [("gate", (2, 3), 0), ("room", (1, 2), 35), ("door", (2, 2), 0)], "corridor": [("corridor", (0, 6), 0), ("corner", (0, 1), -35)]}


def _quaternion(m):
	"""回転行列を (x, y, z, w) にする。"""
	w = np.sqrt(max(0.0, 1 + m[0, 0] + m[1, 1] + m[2, 2])) / 2
	x = np.sqrt(max(0.0, 1 + m[0, 0] - m[1, 1] - m[2, 2])) / 2
	y = np.sqrt(max(0.0, 1 - m[0, 0] + m[1, 1] - m[2, 2])) / 2
	z = np.sqrt(max(0.0, 1 - m[0, 0] - m[1, 1] + m[2, 2])) / 2
	if w > 1e-4:
		return np.array([np.copysign(x, m[2, 1] - m[1, 2]), np.copysign(y, m[0, 2] - m[2, 0]), np.copysign(z, m[1, 0] - m[0, 1]), w])
	# 半回転では w の符号を使えないため、最も大きい軸を基準に符号を決める
	axis = int(np.argmax((x, y, z)))
	signs = np.where(m[axis] + m[:, axis] < 0, -1.0, 1.0)
	signs[axis] = 1.0
	return np.array([*(np.array([x, y, z]) * signs), w])


def transform(matrix):
	"""本ツールの配置を、Unity の位置と回転にする。"""
	m = FLIP @ matrix @ FLIP
	return {"position": np.round(m[:3, 3], 6).tolist(), "rotation": np.round(_quaternion(m[:3, :3]), 7).tolist()}


def corners(mesh):
	"""Unity の座標での正解。三角形の角ごとに、位置、法線、UV、陰影、接線、従法線の 15 要素。"""
	flip = np.array([-1.0, 1, 1])
	tangent = mesh.tangents()[0]
	bitangent = np.cross(mesh.normal, tangent[:, :3]) * tangent[:, 3:]
	rows = np.hstack([mesh.position * flip, mesh.normal * flip, mesh.uv, mesh.shade[:, None], tangent[:, :3] * flip, bitangent * flip])
	return np.round(rows, 5).reshape(-1).tolist()


def poses(part, animation):
	"""いくつかの時刻での、部品の位置と回転。"""
	length = animation["duration"]
	# キーのちょうど上と、その間の両方を確かめる。Step の切り替わりの瞬間は、どちらの値にもなるため避ける
	times = sorted({0.0, length, *(round(length * r, 4) for r in (0.13, 0.25, 0.37, 0.5, 0.63, 0.75, 0.87))})
	jumps = {k["time"] for t in animation["tracks"] for k in t["keys"][1:] if k.get("ease") == "Step"}
	out = []
	for time in times:
		if any(abs(time - j) < 0.02 for j in jumps):
			continue
		change = motion.pose({**animation, "loop": False}, time)
		out += [{"time": time, "node": i["node"], **transform(motion.node_matrix(i, change.get(i["node"])))} for i in part["assembly"]]
	return out


def _layout(store, set_name, name, doors):
	view = preview.dressed(preview.check_view({"set": set_name, "map": name}, "照合"), environments.default())
	place, layout = preview.MAPS[name], view["layout"]
	scene = preview.Scene(store, set_name, None)
	cell, use = scene.assignment(view)
	items, count, shots = [], 0, []
	for item in arrange(place.grid, use, cell["size"], cell["height"], layout["seed"], layout["pillars"], layout["pillarRatio"], preview.has_ceiling(view), layout["tiers"], place.objects):
		part = item.part
		if item.door and doors:
			# 開閉するパーツを、順に 1 つずつ置く
			part = doors[count % len(doors)]
			count += 1
		value = scene.part(part)
		materials = list(scene.names(scene.meshes[part], item.pick, True).values()) if "shape" in value else []
		items.append({"part": part, **transform(item.matrix), "materials": materials})
	camera = view["camera"]
	for title, at, yaw in SHOTS[name]:
		eye, look, ahead, right = viewpoint(*at, yaw, 0, cell["size"], camera["height"], camera["back"])
		light = preview.lighting(view, look, ahead, right, eye)[0].position
		shots.append({"name": title, "eye": (FLIP[:3, :3] @ eye).tolist(), "ahead": (FLIP[:3, :3] @ look).tolist(), "light": (FLIP[:3, :3] @ light).tolist()})
	return {"name": "DungeonPreview" if name == "doors" else f"Dungeon{name.capitalize()}", "items": items, "cameras": shots}


def expected(store, set_name):
	"""書き出し済みのセットの、正解データ。"""
	value = {"type": "dungeonExpected", "formatVersion": 1, "set": set_name, "parts": [], "clips": [], "layouts": []}
	doors = []
	for name in store.names(set_name, "parts"):
		target = Target(set_name, "parts", name)
		part = target.format.fill(store.load(target))
		if "shape" in part:
			mesh = parts.make(store, target)
			value["parts"].append({"name": name, "triangles": mesh.triangles, "materials": mesh.materials, "corners": corners(mesh)})
			continue
		if part["kind"] == "door" and part["animations"]:
			doors.append(name)
		for animation in part["animations"]:
			action_target = Target(set_name, "animations", animation)
			action = action_target.format.fill(store.load(action_target))
			if any(t["property"] not in MOVES for t in action["tracks"]):
				continue
			value["clips"].append({"part": name, "name": action.get("action", animation), "duration": action["duration"], "loop": action["loop"], "events": len(action["events"]), "poses": poses(part, action)})
	value["layouts"] = [_layout(store, set_name, name, doors) for name in SHOTS]
	return value


def install(store, set_name, destination, dry_run=False):
	"""ツールと正解データを置く。置いたファイルの数を返す。"""
	folder = check_destination(store, destination)
	delivered = read_list(folder, str(destination))
	if delivered is None or delivered != delivery(store, set_name)[0]:
		raise ToolError("not_delivered", f"先に dmm export {set_name} --to でパーツを複製してください", str(destination))
	files = {f"{to}/{p.name}": p.read_bytes() for name, to in FOLDERS.items() for p in sorted((SOURCE / name).iterdir()) if p.is_file()}
	files[EXPECTED] = (json.dumps(expected(store, set_name), ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
	old = jsonio.load(folder / LIST)["files"] if (folder / LIST).is_file() else {}
	digests = {name: digest_of(data) for name, data in files.items()}
	return place(folder, digests, files.get, old, LIST, {"type": "dungeonTools", "formatVersion": 1, "files": digests}, dry_run)
