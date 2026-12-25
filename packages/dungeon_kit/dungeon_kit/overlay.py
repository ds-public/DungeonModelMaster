"""画面の最も手前に降らせる、葉、雪、胞子などの演出。壁やフォグによらず、描き終えた迷宮に重ねる。

位置は、画面の中央を原点、上を正とし、画面の高さの半分を 1 とする。落ちる動きと旋回による流れは、時刻と向きだけから求める。
前進と横移動による流れだけは、動いた量を足していく。画面の外へ出た粒は、むらができないよう、画面の中へ置き直して徐々に現す。
"""

import numpy as np

MOTIONS = ("leaf", "snow", "spore")
# 画面の中に 300 個を見せるとき、余白の分も合わせて動かせる数
LIMIT = 800
# 1 行の数。中心、大きさ、回転、絵の番号、色と不透明度、光る強さ
WIDTH = 11
# 置き直した粒が現れるまでの秒数と、明るさが変わりきるまでの秒数
FADE, ADAPT = 0.6, 0.5
# 周期ごとに位置を変えるときに足す割合。均等に散らばる値を使う
NEXT_X, NEXT_Y = 0.7548776662, 0.5698402910


def _wrap(value, half):
	return (value + half) % (2 * half) - half


class Overlay:
	"""粒の状態。1 つの画面に 1 つ持つ。"""

	def __init__(self, seed=1):
		self.random = np.random.default_rng(seed)
		self.base = np.random.default_rng(seed + 1).random((10, LIMIT))
		# 近さ。0 が奥、1 が手前。奥を多くする
		self.near = self.base[0] ** 1.4
		self.push, self.shown = np.zeros((2, LIMIT)), np.ones(LIMIT)
		self.time = self.place = self.light = None

	def _positions(self, value, time, half, heading, pitch):
		"""(x, y, 回転, 横の縮み, 不透明度)。"""
		_, rx, ry, rate, phase, turn, flip, life, _, _ = self.base
		near, (w, h) = self.near, half
		wind, t = value["wind"] * (0.25 + 0.45 * near) * time, time * value["speed"]
		# 1 回転でちょうど元に戻るよう、幅の整数倍だけ流す。手前は 2 倍とする
		x = self.push[0] + wind - 2 * w * np.where(near > 0.45, 2, 1) * heading / 360
		y = self.push[1] - pitch / 90 * (0.3 + 0.6 * near)
		swing = 2 * np.pi * phase
		squash, alpha = np.ones(LIMIT), np.ones(LIMIT)
		if value["motion"] == "spore":
			cycle = life + t / (5 + 5 * rate)
			count = np.floor(cycle)
			alpha = np.sin(np.pi * (cycle - count)) ** 2
			x = x + 2 * w * ((rx + count * NEXT_X) % 1) + 0.13 * np.sin(t * (0.35 + 0.3 * rate) + swing) + 0.05 * np.sin(t * (0.9 + 0.5 * turn) + 7 * swing)
			y = y + 2 * h * ((ry + count * NEXT_Y) % 1) + 0.1 * np.sin(t * (0.3 + 0.35 * turn) + 3 * swing) + 0.04 * t
			return _wrap(x, w), _wrap(y, h), swing + 0, squash, alpha
		leaf = value["motion"] == "leaf"
		fall = (0.24 + 0.36 * near if leaf else 0.2 + 0.42 * near) * (0.8 + 0.4 * rate)
		beat = t * ((1.3 if leaf else 0.7) + 0.7 * turn) + swing
		if leaf:
			# 左右に滑りながら、折り返しで少し浮く
			x = x + (0.07 + 0.13 * near) * np.sin(beat)
			y = y + (0.02 + 0.045 * near) * np.cos(2 * beat)
			angle = 0.75 * np.cos(beat) + 2 * np.pi * turn + np.where(turn > 0.5, 0.35, -0.35) * t
			squash = np.cos(t * (0.9 + 1.5 * flip) + 2 * np.pi * flip)
			squash = np.where(squash < 0, -1, 1) * np.maximum(np.abs(squash), 0.12)
		else:
			x = x + (0.015 + 0.04 * near) * np.sin(beat)
			angle = 2 * np.pi * turn + 0.4 * t * (flip - 0.5)
		cycle = ry + (fall * t - y) / (2 * h)
		count = np.floor(cycle)
		return _wrap(x + 2 * w * ((rx + count * NEXT_X) % 1), w), h - 2 * h * (cycle - count), angle, squash, alpha

	def _scatter(self, chosen, position, half):
		"""粒を、画面の中のどこかへ置き直す。"""
		if chosen.any():
			spots = self.random.uniform(-1, 1, (2, int(chosen.sum()))) * np.array(half)[:, None]
			self.push[:, chosen] += spots - position[:, chosen]
			self.shown[chosen] = 0

	def _walk(self, value, time, half, heading, pitch, ahead, side):
		"""ahead と side（m）だけ動いた分、粒を反対側へ流す。"""
		position = np.array(self._positions(value, time, half, heading, pitch)[:2])
		grow = np.exp((0.008 + 0.028 * self.near) * ahead)
		moved = position * grow
		moved[0] -= side * (0.02 + 0.06 * self.near)
		self.push += moved - position
		if ahead > 0:
			# 広がって外へ出たものを戻せば、散らばり方は変わらない
			self._scatter((np.abs(moved[0]) > half[0]) | (np.abs(moved[1]) > half[1]), moved, half)
		elif ahead < 0:
			# 後退では中央へ寄る。寄った分だけを選び、空いた縁へ移す。縁は画面の外のため、現す必要はない
			chosen = self.random.random(LIMIT) > grow ** 2
			spots = self.random.uniform(-1, 1, (2, LIMIT))
			edge = self.random.integers(2, size=LIMIT), np.arange(LIMIT)
			spots[edge] = np.sign(spots[edge]) * (1 - np.abs(spots[edge]) * (1 - grow))
			self.push[:, chosen] += (spots * np.array(half)[:, None] - moved)[:, chosen]

	def rows(self, value, time, aspect, heading=0.0, pitch=0.0, place=None, light=(1, 1, 1), level=1.0, pictures=1, step=None):
		"""描く行。value は演出の設定、place は歩いた位置（東、北。m）、light は周りの明るさ、level は全体の不透明度。

		step は前に描いてからの秒数で、明るさをなだらかに変えるのに使う。None なら、すぐに変える。
		"""
		large = value["size"][1]
		half = aspect + 1.5 * large, 1 + 1.5 * large
		passed = 0.0 if self.time is None else min(max(0.0, time - self.time), 0.2)
		self.time, walked = time, 0.0
		if place is not None and self.place is not None and place != self.place:
			east, north = np.subtract(place, self.place)
			# つながったフロアの端や、離れた場所へ移ったときは流さない
			if np.hypot(east, north) < 7.5:
				s, c = np.sin(np.radians(heading)), np.cos(np.radians(heading))
				ahead, side = east * s + north * c, east * c - north * s
				walked = abs(ahead) + abs(side)
				self._walk(value, time, half, heading, pitch, float(ahead), float(side))
		self.place = place
		self.shown = np.minimum(1, self.shown + max(passed, step or 0) / FADE + walked / 5)
		light = np.asarray(light, float)
		self.light = light if self.light is None or step is None else self.light + (light - self.light) * min(1.0, max(0.0, step) / ADAPT * 2)
		# density は画面の中に見える数。画面の外にある余白の分を足す
		count = min(LIMIT, round(value["density"] * half[0] * half[1] / aspect))
		x, y, angle, squash, alpha = self._positions(value, time, half, heading, pitch)
		size = 2 * (value["size"][0] + (large - value["size"][0]) * self.near)
		out = np.zeros((LIMIT, WIDTH), "f4")
		out[:, 0], out[:, 1], out[:, 2], out[:, 3], out[:, 4] = x, y, size * squash, size, angle
		out[:, 5] = np.floor(self.base[8] * pictures)
		tone = 0.88 + 0.24 * self.base[9]
		out[:, 6:9] = np.asarray(value["color"], float) * tone[:, None]
		# 裏返る途中は、光の当たり方が変わる
		out[:, 6:9] *= (0.82 + 0.28 * np.abs(squash))[:, None]
		out[:, 9] = alpha * self.shown * level * (0.75 + 0.25 * self.near)
		out[:, 10] = value["glow"]
		out = out[:count]
		return out[np.argsort(self.near[:count], kind="stable")]
