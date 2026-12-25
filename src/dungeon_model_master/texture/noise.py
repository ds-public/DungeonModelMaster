"""継ぎ目のないノイズと、計算の小道具。長さの単位はメートル。"""

import zlib

import numpy as np


def smoothstep(a, b, x):
	t = np.clip((x - a) / (b - a), 0.0, 1.0)
	return t * t * (3.0 - 2.0 * t)


def mix(a, b, t):
	return a + (b - a) * t


def to_rgb(text):
	return np.array([int(text[i:i + 2], 16) for i in (1, 3, 5)]) / 255.0


def stream(seed, name):
	"""用途ごとに独立した乱数。ある処理を足しても、ほかの処理の結果は変わらない。"""
	return np.random.default_rng([seed, zlib.crc32(name.encode("utf-8"))])


class Noise:
	"""周波数領域でぼかした周期ノイズ。標準偏差を 1 に揃えて返す。

	other と blend を渡すと、blend が 0 の場所では元の種、1 の場所では other の種のノイズになる。
	"""

	def __init__(self, seed, shape, px, other=None, blend=None):
		self.seed, self.shape, self.px = seed, shape, px
		self.other, self.blend = other, blend
		self.fx = np.fft.rfftfreq(shape[1])[None, :]
		self.fy = np.fft.fftfreq(shape[0])[:, None]

	def _make(self, seed, name, length, width, angle):
		c, s = np.cos(angle), np.sin(angle)
		u = (self.fx * c + self.fy * s) * length / self.px
		v = (self.fy * c - self.fx * s) * width / self.px
		spectrum = np.fft.rfft2(stream(seed, name).standard_normal(self.shape))
		out = np.fft.irfft2(spectrum * np.exp(-2.0 * np.pi ** 2 * (u * u + v * v) * 0.16), self.shape)
		out -= out.mean()
		return out / max(out.std(), 1e-12)

	def __call__(self, name, length, width=None, angle=0.0):
		"""length と width に異なる値を渡すと、筆跡のような細長い模様になる。"""
		width = length if width is None else width
		out = self._make(self.seed, name, length, width, angle)
		if self.other is None:
			return out
		# 標準偏差を保つため、円弧に沿って混ぜる
		t = self.blend * np.pi / 2
		return out * np.cos(t) + self._make(self.other, name, length, width, angle) * np.sin(t)
