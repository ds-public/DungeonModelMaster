"""画像ファイルの取り込み。CLI と GUI で共有する。"""

import hashlib

import numpy as np

from ..assets import editing, formats
from ..errors import ToolError
from . import source


def _fit(width, height):
	"""出力の画素数。大きな画像は、長い辺を 1024 画素に縮める。"""
	scale = min(1.0, 1024 / max(width, height))
	return [max(16, round(width * scale)), max(16, round(height * scale))]


def bring(store, target, data, size=None, pixels=None, seamless=None, mode=None, style=None, dry_run=False, label="画像"):
	"""画像を取り込み、テクスチャを作るか、差し替える。size は絵の幅（m）か、幅と高さ。mode は clip、blend、opaque。"""
	editor = editing.Editor(store, dry_run)
	kind, picture = source.read(data, label)
	old = store.load(target) if store.exists(target) else None
	pixels = list(pixels or _fit(*picture.size))
	if size is None:
		size = old["size"][:1] if old and "size" in old else [5.0]
	size = [float(v) for v in size]
	if len(size) == 1:
		size.append(round(size[0] * pixels[1] / pixels[0], 4))
	# 端数で縦横比の検査に掛からないよう、画素数から高さを決め直す
	if abs(size[0] / size[1] - pixels[0] / pixels[1]) < 1e-3 * pixels[0] / pixels[1]:
		size[1] = size[0] * pixels[1] / pixels[0]
	before = old["pattern"] if old and old["pattern"]["kind"] == "image" else {}
	pattern = {"kind": "image", "format": kind, "hash": hashlib.sha256(data).hexdigest(), "seamless": seamless or before.get("seamless", "none")}
	clear = np.asarray(picture)[..., 3].min() < 250
	if mode is None:
		mode = "opaque" if not clear else (old or {}).get("alpha", {}).get("mode", "clip")
	styles = store.names(target.set, "styles")
	if not old and not style and not styles:
		raise ToolError("reference_missing", f"セット {target.set} に様式がありません。先に作ってください", str(target))
	value = {**(old or {"type": "dungeonTexture", "formatVersion": formats.VERSION, "id": target.name, "style": style or styles[0]}), "size": size, "pixels": pixels, "paintPixels": pixels, "pattern": pattern}
	if style:
		value["style"] = style
	value.pop("variants", None)
	value.pop("alpha", None)
	if mode != "opaque":
		value["alpha"] = {"shape": "image", "mode": mode}
	files = {store.source_path(target, kind): data, **{p: None for p in store.source_paths(target) if p.suffix[1:] != kind}}
	return editor.bring(target, value, old, files)
