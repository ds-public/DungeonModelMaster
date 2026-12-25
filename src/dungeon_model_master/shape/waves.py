"""地面や幹のでこぼこ。種から決まる、なめらかな波の重ね合わせ。値はおよそ -1～1。"""

import numpy as np


class Waves:
	def __init__(self, seed):
		self.seed = seed

	def _numbers(self, name, count):
		return np.random.default_rng([self.seed, name]).uniform(0, 1, count)

	def phase(self, name):
		return float(self._numbers(name, 1)[0] * 2 * np.pi)

	def sum(self, x, name):
		"""1 方向の波。x は長さ（m）。"""
		n = self._numbers(100 + name, 8).reshape(4, 2)
		return sum(np.sin(x * (0.9 + 0.8 * i + 0.5 * a) + b * 2 * np.pi) / (1 + 0.6 * i) for i, (a, b) in enumerate(n)) / 2.1

	def line(self, x):
		return self.sum(x, 0)

	def ring(self, angles, height):
		"""1 周で元に戻る波。"""
		n = self._numbers(200, 12).reshape(4, 3)
		return sum(np.sin((i + 2) * angles + a * 2 * np.pi + height * (1 + 2 * b)) / (1 + 0.5 * i) for i, (a, b, _) in enumerate(n)) / 2.2

	def field(self, x, z):
		n = self._numbers(300, 18).reshape(6, 3)
		return sum(np.sin((x * np.cos(a * 2 * np.pi) + z * np.sin(a * 2 * np.pi)) * (0.7 + 0.45 * i) + b * 2 * np.pi) / (1 + 0.4 * i) for i, (a, b, _) in enumerate(n)) / 2.6
