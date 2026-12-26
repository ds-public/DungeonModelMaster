"""取り込んだ画像。元の画像は、そのままの内容で textures/{名前}.source.{形式} に残す。"""

import io

import numpy as np
from PIL import Image

from ..assets import formats
from ..errors import ToolError
from .noise import mix, smoothstep

LIMIT = 4096
FORMATS = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}
# 継ぎ目をなくすために重ねる幅。絵の大きさに対する割合
OVERLAP = 0.1


def read(data, label):
	"""(形式, RGBA の画像)。"""
	try:
		with Image.open(io.BytesIO(data)) as image:
			kind = FORMATS.get(image.format)
			if kind is None:
				raise ToolError("image_invalid", f"{'、'.join(formats.IMAGES)} の画像を指定してください", label)
			if max(image.size) > LIMIT:
				raise ToolError("image_invalid", f"幅と高さは {LIMIT} 画素までです（{image.width}×{image.height}）", label)
			return kind, image.convert("RGBA")
	except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as e:
		raise ToolError("image_invalid", "画像を読めません", label) from e


def load(store, target, pattern):
	"""元の画像（RGBA）。"""
	wrong = store.source_problem(target, pattern)
	if wrong:
		raise ToolError(*wrong, str(target))
	path = store.source_path(target, pattern["format"])
	return read(path.read_bytes(), path.name)[1]


def _join(a, axis):
	"""端の 1 割を重ねて混ぜ、反対側の端とつなぐ。"""
	a = np.moveaxis(a, axis, 0)
	n = len(a)
	m = max(1, int(n * OVERLAP))
	t = smoothstep(0, 1, (np.arange(m) + 0.5) / m).reshape(-1, 1, 1)
	out = np.concatenate([mix(a[n - m:], a[:m], t), a[m:n - m]])
	return np.moveaxis(out, 0, axis)


def paint(picture, pattern, size):
	"""(色, 不透明度) を、size（幅, 高さ）の大きさで返す。"""
	a = np.asarray(picture, float) / 255
	# 透明な所の色が縁へにじまないよう、不透明度を掛けてから縮める
	a = np.concatenate([a[..., :3] * a[..., 3:], a[..., 3:]], -1)
	if pattern["seamless"] != "none":
		a = _join(a, 1)
		if pattern["seamless"] == "both":
			a = _join(a, 0)
	a = np.stack([np.asarray(Image.fromarray(a[..., k].astype(np.float32)).resize(size, Image.Resampling.LANCZOS), float) for k in range(4)], -1)
	alpha = np.clip(a[..., 3], 0, 1)
	color = a[..., :3] / np.maximum(alpha, 1 / 512)[..., None]
	# 透明な所を、周りの色で埋める
	weight, spread = alpha.copy(), a[..., :3].copy()
	for step in (1, 2, 4, 8, 16, 32):
		weight = sum(np.roll(weight, (i * step, j * step), (0, 1)) for i in (-1, 0, 1) for j in (-1, 0, 1)) / 9
		spread = sum(np.roll(spread, (i * step, j * step), (0, 1)) for i in (-1, 0, 1) for j in (-1, 0, 1)) / 9
	around = spread / np.maximum(weight, 1e-6)[..., None]
	return np.clip(mix(around, color, smoothstep(0.02, 0.4, alpha)[..., None]), 0, 1), alpha
