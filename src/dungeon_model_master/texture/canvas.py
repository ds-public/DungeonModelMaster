"""端のつながる絵へ、形を奥から順に重ねる道具。"""

import numpy as np

from .noise import mix, smoothstep


class Canvas:
	"""横に継ぎ目のない絵へ、形を奥から重ねる。tall なら上下もつなげる。位置は左下からのメートル。"""

	def __init__(self, color, size, tall=False):
		self.out, self.alpha = color, np.zeros(color.shape[:2])
		self.rows, self.cols = self.alpha.shape
		self.px, self.size, self.tall = size[0] / self.cols, size, tall

	def window(self, x0, x1, y0, y1):
		"""(行と列の番号, 各画素の x, y)。x は折り返さずに返す。"""
		cols = np.arange(int(np.floor(x0 / self.px)), int(np.ceil(x1 / self.px)) + 1)
		top, bottom = int((self.size[1] - y1) / self.px), int((self.size[1] - y0) / self.px) + 2
		rows = np.arange(top - 1, bottom) if self.tall else np.arange(max(0, top), min(self.rows, bottom))
		if not len(rows) or len(cols) > self.cols or len(rows) > self.rows:
			return None
		x, y = np.meshgrid((cols + 0.5) * self.px, self.size[1] - (rows + 0.5) * self.px)
		return np.ix_(rows % self.rows, cols % self.cols), x, y

	def lay(self, at, color, mask):
		self.out[at] = mix(self.out[at], color, mask[..., None])
		self.alpha[at] = np.maximum(self.alpha[at], mask)

	def leaf(self, x, y, length, width, angle, tone, curve=0.0):
		"""先のとがった葉。(x, y) は根元で、angle は上から右回り（ラジアン）。葉の片側を明るくする。"""
		s, c = np.sin(angle), np.cos(angle)
		ex, ey = x + s * length, y + c * length
		pad = width + abs(curve) * length
		found = self.window(min(x, ex) - pad, max(x, ex) + pad, min(y, ey) - pad, max(y, ey) + pad)
		if not found:
			return None
		at, px, py = found
		along = ((px - x) * s + (py - y) * c) / length
		t = np.clip(along, 0, 1)
		across = ((px - x) * c - (py - y) * s - curve * length * t * t) / np.maximum(width / 2 * np.sin(np.pi * (0.12 + 0.88 * t) ** 0.8), self.px * 0.6)
		mask = smoothstep(1.2, 0.75, np.abs(across)) * smoothstep(-0.02, 0.02, along) * smoothstep(1.02, 0.96, along)
		self.lay(at, tone * (mix(0.78, 1.1, t) * (1 + 0.12 * np.sign(across)))[..., None], mask)
		return at, mask
