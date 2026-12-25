"""変更前後の値の差と、並べた画像。

過去の状態を一時フォルダに再現し、今と同じ処理で描く。制作データと生成済みの画像には触れない。
"""

import shutil
import tempfile
from pathlib import Path

import numpy as np
from dungeon_kit.render import Renderer
from PIL import Image, ImageDraw

from . import preview
from .assets import history, jsonio, links
from .assets.editing import differences
from .errors import ToolError
from .shape import effects, parts
from .texture import images


def related(store, target):
	"""対象と、その見た目に影響するアセット。"""
	found, todo = {}, [target]
	while todo:
		item = todo.pop()
		if item in found or not store.exists(item):
			continue
		found[item] = store.load(item)
		# アニメーションは対象のパーツを指し返すため、たどらない
		if item.kind != "animations":
			todo += [t for t, _, _ in links.outgoing(item, found[item])]
	return list(found)


def _values(old, new):
	"""1 つのファイルの差。手直しの画素は長いため、操作の数だけを返す。"""
	old, new = (jsonio.parse(v, "履歴") if v else {} for v in (old, new))
	if "operations" in old or "operations" in new:
		counts = [len(v.get("operations", [])) for v in (old, new)]
		return [{"path": "operations", "before": counts[0], "after": counts[1]}]
	return differences(old, new)


def recreate(store, root, files, name):
	"""状態を再現し、生成済みの画像を写して、足りない分だけを作れるようにする。"""
	other = history.place(files, root)
	other.cache = store.cache
	generated = store.assets / name / "generated"
	if generated.is_dir() and (other.assets / name).is_dir():
		shutil.copytree(generated, other.assets / name / "generated")
	return other


def _picture(store, target, variant, size, layer):
	"""対象の種類に合った画像。なければ None。"""
	if not store.exists(target) or target.kind == "animations":
		return None
	if target.kind == "styles":
		users = [t for t, _, _ in links.incoming(store, target)[0] if t.kind == "textures"]
		if not users:
			return None
		target = users[0]
	scope = related(store, target)
	for item in scope:
		if item.kind == "textures":
			images.generate(store, item, keep_edits=True)
	if target.kind == "textures":
		if variant not in [s["variant"] for s in images.state(store, target)]:
			return None
		return images.view(store, target, layer, variant, limit=size)
	if target.kind == "parts":
		return parts.picture(store, target, size=size)
	if target.kind == "particles":
		return effects.picture(store, target, size=size)
	view = preview.check_view({}, "比較")
	with Renderer((size, size * 9 // 16)) as renderer:
		return preview.Scene(store, target.set, renderer).draw(view)


def _label(image, text, size):
	out = Image.new("RGB", (size, (image.height if image else size) + 20), (24, 24, 24))
	if image:
		out.paste(image, (0, 20))
	ImageDraw.Draw(out).text((6, 4), text, fill=(255, 255, 255))
	return out


def _changed(store, old, target, variant):
	"""変わった画素の数と範囲。大きさが違う場合は None。"""
	try:
		a, b = (np.concatenate([images.to_bytes(images.load(s, target, variant)), images.to_bytes(images.load(s, target, variant, "height")[..., None] + 0.5)], -1) for s in (old, store))
	except ToolError:
		return None
	if a.shape != b.shape:
		return None
	hit = (a != b).any(-1)
	ys, xs = np.nonzero(hit)
	if not len(xs):
		return {"pixels": 0, "rect": None}
	return {"pixels": int(hit.sum()), "rect": [int(xs.min()), int(ys.min()), int(np.ptp(xs)) + 1, int(np.ptp(ys)) + 1]}


def compare(store, target, number=None, variant=None, size=768, layer="color"):
	"""履歴の番号の直前と、今の状態を比べる。"""
	now = history.scan(store)
	scope = related(store, target) or [target]
	if number is None:
		last = next(history.entries(store, lambda name: any(history.belongs(name, t) for t in (scope if target.kind != "sets" else [target]))), None)
		if last is None:
			raise ToolError("no_history", "この対象を変更した履歴がありません", str(target))
		number = last["number"]
	before = history.before(store, number)
	with tempfile.TemporaryDirectory(prefix="dmm-") as root:
		old = recreate(store, Path(root) / "old", before, target.set) if before else None
		new = recreate(store, Path(root) / "new", now, target.set)
		if not (new.exists(target) or old and old.exists(target)):
			raise ToolError("not_found", "見つかりません", str(target))
		scope = {*scope, *(related(old, target) if old else [])}
		changes = []
		for name in sorted({*before, *now}):
			if before.get(name) != now.get(name) and any(history.belongs(name, t) for t in scope):
				changes.append({"file": name, "changes": _values(before.get(name), now.get(name))})
		pictures = [_picture(s, target, variant, size, layer) if s else None for s in (old, new)]
		changed = _changed(new, old, target, variant) if target.kind == "textures" and all(pictures) else None
		rows = [images.join([_label(p, t, size) for p, t in zip(pictures, (f"before #{number}", "now"))])] if any(pictures) else []
		if changed and changed["rect"] and layer == "color":
			close = _close_up(old, new, target, variant, changed["rect"], size)
			rows += [close] if close else []
	sheet = None
	if rows:
		sheet = Image.new("RGB", (max(r.width for r in rows), sum(r.height for r in rows)), (24, 24, 24))
		y = 0
		for row in rows:
			sheet.paste(row, (0, y))
			y += row.height
	return number, changes, changed, sheet


def _close_up(old, new, target, variant, rect, size):
	"""変わった範囲が狭いときに、周囲も含めて拡大する。"""
	width, height = target.format.fill(new.load(target))["pixels"]
	x, y, w, h = rect
	side = min(max(w, h) + 16, width, height)
	if side * 3 > min(width, height) or size < side * 2:
		return None
	area = (max(0, min(x + w // 2 - side // 2, width - side)), max(0, min(y + h // 2 - side // 2, height - side)), side, side)
	return images.join([_label(images.magnify(s, target, variant, area, (size - 40) // side)[1], "", size) for s in (old, new)])
