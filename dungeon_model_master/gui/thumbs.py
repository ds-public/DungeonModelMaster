"""一覧の縮小画像の控え。作るのに時間が掛かるため、内容が同じ間は使い回す。"""

import contextlib
import os

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QImage

from .. import __version__
from ..assets import jsonio, links
from ..errors import ToolError
from .canvas import thumbnail

# 縮小画像の見え方を変えたら増やす。以前の控えを使わなくなる
LOOK = 1
# 残しておく枚数
KEEP = 1000


class Thumbs:
	def __init__(self, session, renderer):
		self.session, self.renderer = session, renderer
		self.known = {}		# 調べた対象 → (内容の照合値, 参照先)

	def forget(self):
		"""内容が変わったかもしれないときに、調べ直させる。"""
		self.known = {}

	def key(self, target):
		"""target と、直接か間接に参照しているものの内容から決まる名前。読めないものがあれば None。"""
		store, found, waiting = self.session.store, {}, [target]
		try:
			while waiting:
				one = waiting.pop()
				if one not in found:
					if one not in self.known:
						self.known[one] = self.session.digest(one), [to for to, *_ in links.outgoing(one, store.load(one))]
					found[one], more = self.known[one]
					waiting += more
		except (ToolError, OSError, ValueError, KeyError):
			return None
		return jsonio.digest([__version__, LOOK, str(target), sorted((str(t), d) for t, d in found.items())])[:32]

	def _folder(self):
		# 未保存の変更がある間も、元のプロジェクトに置く
		return self.session.store.cache.with_name("thumbs")

	def load(self, key):
		"""控え。なければ None。"""
		path = self._folder() / f"{key}.png"
		image = QImage(str(path)) if key and path.is_file() else QImage()
		if image.isNull():
			return None
		with contextlib.suppress(OSError):
			os.utime(path)
		return image

	def make(self, target, key):
		"""作って控える。作れなければ None。控えを書けなくても、表示には影響させない。"""
		image = thumbnail(self.renderer, self.session.store, target)
		if image is not None and key:
			buffer = QBuffer()
			buffer.open(QIODevice.OpenModeFlag.WriteOnly)
			image.save(buffer, "PNG")
			with contextlib.suppress(ToolError, OSError):
				jsonio.commit({self._folder() / f"{key}.png": bytes(buffer.data())})
		return image

	def trim(self):
		"""長く使っていない控えを消す。"""
		with contextlib.suppress(OSError):
			for old in sorted(self._folder().glob("*.png"), key=lambda p: p.stat().st_mtime)[:-KEEP]:
				old.unlink()
