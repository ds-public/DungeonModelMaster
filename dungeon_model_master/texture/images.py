"""生成した画像の保存、読み込み、古くなったかどうかの判定。

画像は assets/{セット}/generated/ に置く。
{名前}_color.png、{名前}_normal.png、{名前}_height.png と、作ったときの条件を書いた {名前}.generated.json がある。
"""

import contextlib
import io
import os

import numpy as np
from PIL import Image, ImageDraw

from ..assets import formats, jsonio
from ..assets.store import Target
from ..errors import ToolError
from . import edits, paint, source
from .noise import mix

LAYERS = ("color", "normal", "height")
# 高さは 16 ビットの画像に、-0.5～0.5 m を割り当てて保存する
HEIGHT_RANGE = 1.0
# 再利用のために残しておく画像の枚数
CACHE = 60


def folder(store, target):
	return store.assets / target.set / "generated"


def manifest_path(store, target):
	return folder(store, target) / f"{target.name}.generated.json"


def image_path(store, target, variant, layer):
	return folder(store, target) / f"{target.name}{'_' + variant if variant else ''}_{layer}.png"


def to_bytes(array):
	return np.round(np.clip(array, 0, 1) * 255).astype(np.uint8)


def encode(array, layer):
	if layer == "height":
		image = Image.fromarray(np.round(np.clip(array / HEIGHT_RANGE + 0.5, 0, 1) * 65535).astype(np.uint16))
	else:
		image = Image.fromarray(to_bytes(array if layer == "color" else array * 0.5 + 0.5))
	out = io.BytesIO()
	image.save(out, "PNG")
	return out.getvalue()


def picture(store, target, variant=None, layer="color"):
	"""生成した画像を、そのまま Pillow の画像で返す。描画に使うだけなら、load より速い。"""
	path = image_path(store, target, variant, layer)
	try:
		with Image.open(path) as image:
			image.load()
			return image
	except FileNotFoundError as e:
		raise ToolError("not_generated", "画像がまだ生成されていません。dmm generate で作ってください", str(target)) from e
	except (OSError, ValueError) as e:
		raise ToolError("image_invalid", f"画像を読めません: {path.name}", str(target)) from e


def load(store, target, variant=None, layer="color"):
	"""色は 0～1、法線は -1～1、高さはメートルで返す。切り抜いた絵の色は、4 つ目に不透明度を持つ。"""
	data = np.asarray(picture(store, target, variant, layer), float)
	if layer == "height":
		return (data / 65535 - 0.5) * HEIGHT_RANGE
	return data / 255 if layer == "color" else data / 255 * 2 - 1


def sources(store, target):
	"""(様式, テクスチャ) を、既定値を補って返す。"""
	texture = target.format.fill(store.load(target))
	style = Target(target.set, "styles", texture["style"])
	if not store.exists(style):
		raise ToolError("reference_missing", f"様式 {style} がありません", str(target))
	return style.format.fill(store.load(style)), texture


def _variants(texture):
	"""(名前, 指定) の一覧。最初は元の絵。"""
	return [(None, None)] + [(v["name"], {k: v[k] for k in ("colorSeed", "layoutSeed") if k in v}) for v in texture["variants"]]


def _input_hash(style, texture, variant, operations):
	"""絵に影響する項目だけから求める。説明や名前を変えても変わらない。"""
	skip = ("type", "formatVersion", "id", *formats.LABELS, "description", "style", "variants", "glow")
	value = {"style": {k: v for k, v in style.items() if k not in skip}, "texture": {k: v for k, v in texture.items() if k not in skip}, "variant": variant}
	return jsonio.digest({**value, "edits": operations} if operations else value)


def _operations(store, target, texture, name, edited):
	"""(手直しの内容, 操作の一覧)。edited は、保存する前の内容を試すための {絵柄違い: 内容}。"""
	value = edited[name] if edited and name in edited else edits.load(store, target, texture, name)
	return value, value["operations"] if value else []


def read_manifest(store, target):
	"""壊れている場合は、生成していないものとして扱う。"""
	try:
		value = jsonio.load(manifest_path(store, target))
		return {e["variant"]: e for e in value["images"]}
	except (ToolError, KeyError, TypeError):
		return {}


def files(store, target):
	"""このテクスチャの生成済みファイル。"""
	found = [image_path(store, target, v, layer) for v in read_manifest(store, target) for layer in LAYERS]
	return [p for p in [*found, manifest_path(store, target)] if p.is_file()]


def state(store, target, edited=None):
	"""画像ごとの状態。current、stale（内容が変わった）、missing のどれか。"""
	style, texture = sources(store, target)
	manifest, out = read_manifest(store, target), []
	for name, variant in _variants(texture):
		entry, digest = manifest.get(name), _input_hash(style, texture, variant, _operations(store, target, texture, name, edited)[1])
		exists = entry and all(image_path(store, target, name, layer).is_file() for layer in LAYERS)
		status = "missing" if not exists else "current" if entry.get("inputHash") == digest else "stale"
		out.append({"variant": name, "state": status, "generator": entry.get("generator") if exists else None})
	return out


def seam(array):
	"""端どうしの段差が、絵の中の隣り合う画素の差の最大に対して何倍か。(左右, 上下)"""
	a = array if array.ndim == 3 else array[..., None]
	result = []
	for axis in (1, 0):
		inner = np.abs(np.diff(a, axis=axis)).mean(axis=(1 - axis, 2))
		edge = np.abs(np.take(a, 0, axis) - np.take(a, -1, axis)).mean()
		result.append(float(edge / max(inner.max(), 1e-9)))
	return tuple(result)


def _cached(store, entry):
	return [store.cache / f"{entry['inputHash'][:32]}-{entry['generator']}-{layer}.png" for layer in LAYERS]


def _remember(store, entry, contents):
	"""比較と復元で描き直さずに済むよう、条件ごとに残す。失敗しても、生成には影響させない。"""
	with contextlib.suppress(ToolError, OSError):
		jsonio.commit({p: d for p, d in zip(_cached(store, entry), contents) if not p.is_file()})
		for old in sorted(store.cache.glob("*.png"), key=lambda p: p.stat().st_mtime)[:-CACHE * len(LAYERS)]:
			old.unlink()


def _recall(store, entry):
	"""同じ条件で作った画像。なければ None。"""
	try:
		found = [p.read_bytes() for p in _cached(store, entry)]
		for path, data in zip(_cached(store, entry), found):
			with Image.open(io.BytesIO(data)) as image:
				image.verify()
			os.utime(path)
		return found
	except (OSError, ValueError, SyntaxError):
		return None


def check_edits(store, target):
	"""石の並びが変わり、手直しの位置が合わなくなった絵柄違い。"""
	texture = sources(store, target)[1]
	return [name for name, variant in _variants(texture) if (value := edits.load(store, target, texture, name)) and value["baseHash"] != edits.base_hash(texture, variant)]


def edit(store, target, variant, change, dry_run=False):
	"""手直しの操作を変え、画像に反映する。change は操作の一覧を受け取り、新しい一覧を返す。"""
	style, texture = sources(store, target)
	found = dict(_variants(texture))
	if variant not in found:
		raise ToolError("not_found", f"絵柄違い {variant} はありません", str(target))
	if check_edits(store, target) or any(s["variant"] == variant and s["state"] != "current" for s in state(store, target)):
		# 古い絵を見て位置を決めると、意図しない場所を書き換えてしまう
		raise ToolError("not_generated", "画像が最新ではありません。先に dmm generate を実行し、画像を見て位置を決めてください", str(target))
	old = edits.load(store, target, texture, variant)
	operations = change(list(old["operations"]) if old else [])
	head = {"type": "dungeonTextureEdits", "formatVersion": 1, "texture": target.name, **({"variant": variant} if variant else {})}
	value = {**head, "baseHash": edits.base_hash(texture, found[variant]), "operations": operations} if operations else None
	if value:
		issues = edits.check(value, target, texture, variant, "手直し")
		if issues:
			raise ToolError("format_invalid", "手直しに誤りがあるため、保存しませんでした", str(target), issues)
	_, warnings = generate(store, target, dry_run=dry_run, edited={variant: value})
	width = texture["pixels"][0]
	margin = int(np.ceil(paint.edge_margin(texture["size"]) / texture["size"][0] * width))
	if texture["variants"] and any(x < margin or x >= width - margin for x in edits.touched(operations, width)):
		warnings.append({"code": "edge_edited", "target": str(target), "path": variant or "", "message": f"左右の端から {margin} 画素以内を変えると、ほかの絵柄違いと並べたときに継ぎ目が見えることがあります"})
	return len(old["operations"]) if old else 0, len(operations), warnings


def generate(store, target, force=False, dry_run=False, keep_edits=False, edited=None):
	"""作り直しが必要な画像だけを生成する。結果は、画像ごとの内容。"""
	style, texture = sources(store, target)
	moved = [] if edited is not None else check_edits(store, target)
	if moved and not keep_edits:
		names = "、".join(n or "元の絵" for n in moved)
		raise ToolError("edits_base_changed", f"石の並びか画素数が変わり、手直しの位置が合いません（{names}）。同じ位置のまま使うなら --keep-edits を付け、不要なら dmm texture undo --all で取り消してください", str(target))
	status = {s["variant"]: s for s in state(store, target, edited)}
	manifest, changes, done, warnings = read_manifest(store, target), {}, [], []
	entries = []
	for name, value in (edited or {}).items():
		file = edits.path(store, target, name)
		if value or file.is_file():
			changes[file] = jsonio.dumps(value).encode("utf-8") if value else None
	for name, variant in _variants(texture):
		value, operations = _operations(store, target, texture, name, edited)
		if name in moved:
			changes[edits.path(store, target, name)] = jsonio.dumps({**value, "baseHash": edits.base_hash(texture, variant)}).encode("utf-8")
			warnings.append({"code": "edits_kept", "target": str(target), "path": name or "", "message": "手直しを同じ位置のまま使いました。画像で確認してください"})
		if not force and status[name]["state"] == "current":
			entries.append(manifest[name])
			continue
		entry = {"variant": name, "generator": paint.GENERATOR, "inputHash": _input_hash(style, texture, variant, operations)}
		entries.append(entry)
		done.append({"target": str(target), "variant": name, "reason": "force" if status[name]["state"] == "current" else status[name]["state"]})
		if dry_run:
			continue
		old = manifest.get(name)
		if old and status[name]["state"] == "stale":
			with contextlib.suppress(OSError, KeyError):
				_remember(store, old, [image_path(store, target, name, layer).read_bytes() for layer in LAYERS])
		ready = None if force else _recall(store, entry)
		if ready:
			changes.update({image_path(store, target, name, layer): data for layer, data in zip(LAYERS, ready)})
			continue
		picture = source.load(store, target, texture["pattern"]) if texture["pattern"]["kind"] == "image" else None
		color, height, normal = paint.render(style, texture, variant, operations, picture)
		if np.abs(height).max() > HEIGHT_RANGE / 2:
			raise ToolError("height_range", f"高さが {HEIGHT_RANGE / 2} m を超えています", str(target))
		contents = [encode(array, layer) for layer, array in zip(LAYERS, (color, normal, height))]
		changes.update({image_path(store, target, name, layer): data for layer, data in zip(LAYERS, contents)})
		_remember(store, entry, contents)
		# 下へ行くほど土を増やした絵は、横にだけ並べる
		sides = 1 if texture["pattern"].get("slope") else 2
		worst = 0 if color.shape[-1] == 4 else max(*seam(color)[:sides], *seam(height)[:sides])
		if worst > 1.3:
			warnings.append({"code": "seam", "target": str(target), "path": name or "", "message": f"端の段差が目立つ可能性があります（{worst:.1f} 倍）"})
	names = {name for name, _ in _variants(texture)}
	removed = [image_path(store, target, v, layer) for v in manifest if v not in names for layer in LAYERS]
	changes.update({p: None for p in removed if p.is_file()})
	if not dry_run and (changes or len(entries) != len(manifest)):
		value = {"type": "dungeonGenerated", "formatVersion": 1, "texture": target.name, "images": entries}
		changes[manifest_path(store, target)] = jsonio.dumps(value).encode("utf-8")
		jsonio.commit(changes)
	return done, warnings


def magnify(store, target, variant, rect, zoom, layer="color"):
	"""(画素値の行, 拡大画像)。画素値は手直しの rows と同じ書き方で、端を越えた分は反対側を読む。"""
	data = load(store, target, variant, layer)
	x, y, w, h = rect
	if x >= data.shape[1] or y >= data.shape[0] or w > data.shape[1] or h > data.shape[0]:
		raise ToolError("rect_invalid", f"範囲が画像 {data.shape[1]}×{data.shape[0]} に収まりません", str(target))
	part = data[np.ix_((np.arange(h) + y) % data.shape[0], (np.arange(w) + x) % data.shape[1])]
	if layer == "color":
		pixels = to_bytes(part[..., :3])
		rows = [["#%02X%02X%02X" % tuple(p) for p in row] for row in pixels.tolist()]
	else:
		rows = [[round(v, 5) for v in row] for row in part.tolist()]
		pixels = to_bytes(np.repeat(((part - part.min()) / max(np.ptp(part), 1e-9))[..., None], 3, -1))
	# 位置を読み取れるよう、8 画素ごとに座標と線を入れる
	left, top = 34, 16
	sheet = Image.new("RGB", (left + w * zoom, top + h * zoom), (24, 24, 24))
	sheet.paste(Image.fromarray(pixels).resize((w * zoom, h * zoom), Image.Resampling.NEAREST), (left, top))
	pen = ImageDraw.Draw(sheet)
	step = 8 * max(1, -(-32 // (8 * zoom)))
	for i in range(-x % step, w, step):
		pen.line([(left + i * zoom, top), (left + i * zoom, sheet.height)], fill=(230, 60, 60))
		pen.text((left + i * zoom + 2, 2), str((x + i) % data.shape[1]), fill=(255, 255, 255))
	for i in range(-y % step, h, step):
		pen.line([(left, top + i * zoom), (sheet.width, top + i * zoom)], fill=(230, 60, 60))
		pen.text((2, top + i * zoom), str((y + i) % data.shape[0]), fill=(255, 255, 255))
	return rows, sheet


def flatten(color):
	"""切り抜いた絵を、市松模様の上に重ねる。"""
	if color.shape[-1] == 3:
		return color
	y, x = np.indices(color.shape[:2]) * 16 // max(color.shape[:2])
	return mix(np.where((x + y) % 2, 0.32, 0.22)[..., None], color[..., :3], color[..., 3:])


def lit(color, normal, size):
	"""右上に点光源を置いた見え方。画面での確認用で、書き出す画像には使わない。"""
	rows, cols = color.shape[:2]
	x = (np.arange(cols) + 0.5) / cols * size[0]
	y = size[1] - (np.arange(rows)[:, None] + 0.5) / rows * size[1]
	reach = max(size)
	light = np.stack(np.broadcast_arrays(size[0] * 0.72 - x, size[1] * 0.75 - y, reach * 0.32), -1)
	distance = np.linalg.norm(light, axis=-1, keepdims=True)
	facing = np.clip((light / distance * normal).sum(-1, keepdims=True), 0, 1)
	strength = facing / (1 + (distance / (reach * 0.5)) ** 2)
	out = color ** 2.2 * (0.06 * np.array([0.8, 0.95, 1.1]) + 2.6 * strength * np.array([1.0, 0.86, 0.62]))
	return np.clip(mix(out, out / (1 + out), 0.5), 0, 1) ** (1 / 2.2)


def view(store, target, layer, variant=None, tile=(1, 1), limit=1024):
	"""確認用の画像（Pillow の Image）。tile は横と縦に並べる数。"""
	texture = target.format.fill(store.load(target))
	def tiled(a):
		return np.tile(a, (tile[1], tile[0]) + (1,) * (a.ndim - 2))
	if layer == "lit":
		# 並べた全体を 1 つの光源で照らす
		size = [texture["size"][0] * tile[0], texture["size"][1] * tile[1]]
		data = lit(flatten(tiled(load(store, target, variant, "color"))), tiled(load(store, target, variant, "normal")), size)
	else:
		data = tiled(load(store, target, variant, layer))
		if layer == "color":
			data = flatten(data)
		elif layer == "normal":
			data = data * 0.5 + 0.5
		elif layer == "height":
			data = (data - data.min()) / max(np.ptp(data), 1e-9)
	image = Image.fromarray(to_bytes(data)).convert("RGB")
	scale = limit / max(image.size)
	if scale != 1:
		# 縮小はなめらかに、拡大は画素の形を残す
		image = image.resize([max(1, round(v * scale)) for v in image.size], Image.Resampling.LANCZOS if scale < 1 else Image.Resampling.NEAREST)
	return image


def join(images, gap=8):
	"""横に並べて 1 枚にする。"""
	sheet = Image.new("RGB", (sum(i.width for i in images) + gap * (len(images) - 1), max(i.height for i in images)), (24, 24, 24))
	x = 0
	for image in images:
		sheet.paste(image, (x, 0))
		x += image.width + gap
	return sheet


def grid(pictures, columns, gap=8):
	"""同じ大きさの画像を、左上から格子状に並べる。"""
	w, h = pictures[0].size
	rows = -(-len(pictures) // columns)
	sheet = Image.new("RGB", (w * columns + gap * (columns - 1), h * rows + gap * (rows - 1)), (24, 24, 24))
	for i, picture in enumerate(pictures):
		sheet.paste(picture, ((i % columns) * (w + gap), (i // columns) * (h + gap)))
	return sheet
