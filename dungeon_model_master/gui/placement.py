"""ウィンドウの位置と大きさ。画面の外に出さず、次の起動で復元する。"""

from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication

from ..assets import jsonio
from ..assets.places import STATE
from ..errors import ToolError

# 既定の大きさ（枠を含む実際の画素数）
DEFAULT = (1600, 900)


def path(store):
	return store.root / STATE / "window.json"


def fit(rect, area):
	"""rect を area に収める。大きすぎる場合は縮める。"""
	w, h = min(rect.width(), area.width()), min(rect.height(), area.height())
	x = min(max(rect.x(), area.x()), area.x() + area.width() - w)
	y = min(max(rect.y(), area.y()), area.y() + area.height() - h)
	return QRect(x, y, w, h)


def initial(area, ratio):
	"""既定の大きさで、画面の中央に置く。Qt の座標は拡大率で割った値になる。"""
	w, h = round(DEFAULT[0] / ratio), round(DEFAULT[1] / ratio)
	return fit(QRect(area.x() + (area.width() - w) // 2, area.y() + (area.height() - h) // 2, w, h), area)


def load(store):
	"""(枠を含む位置と大きさ, 最大化)。記録がないか壊れていれば None。"""
	try:
		value = jsonio.load(path(store))
		numbers = [value[k] for k in ("x", "y", "width", "height")]
		if all(type(n) is int and abs(n) < 100000 for n in numbers) and min(numbers[2:]) > 0:
			return QRect(*numbers), value.get("maximized") is True
	except (ToolError, KeyError, TypeError):
		pass
	return None


def save(store, rect, maximized):
	value = {"type": "dungeonWindow", "formatVersion": 1, "x": rect.x(), "y": rect.y(), "width": rect.width(), "height": rect.height(), "maximized": maximized}
	jsonio.commit({path(store): jsonio.dumps(value).encode("utf-8")})


def screen_of(rect):
	"""最も広く重なる画面。外した画面の位置が残っている場合は、主画面とする。"""
	def overlap(screen):
		part = screen.availableGeometry().intersected(rect)
		return max(0, part.width()) * max(0, part.height())
	best = max(QApplication.screens(), key=overlap)
	return best if overlap(best) else QApplication.primaryScreen()


def _margins(window):
	outer, inner = window.frameGeometry(), window.geometry()
	return inner.x() - outer.x(), inner.y() - outer.y(), outer.right() - inner.right(), outer.bottom() - inner.bottom()


def _apply(window, rect):
	left, top, right, bottom = _margins(window)
	window.setGeometry(rect.adjusted(left, top, -right, -bottom))


def show(window, store):
	"""記録した位置と大きさで表示する。"""
	found = load(store)
	if found:
		rect, maximized = found
		rect = fit(rect, screen_of(rect).availableGeometry())
	else:
		screen = QApplication.primaryScreen()
		rect, maximized = initial(screen.availableGeometry(), screen.devicePixelRatio()), False
	window.winId()
	_apply(window, rect)
	window.show()
	# 枠の太さは表示するまで確定しないことがある
	_apply(window, rect)
	window.frame = _margins(window)
	if maximized:
		window.showMaximized()


def remember(window, store):
	"""閉じるときに呼ぶ。最大化や最小化の間は、元の大きさを残す。"""
	if not hasattr(window, "frame"):
		return
	special = window.isMaximized() or window.isMinimized()
	# 最大化中は枠の太さが変わるため、表示したときのものを使う
	left, top, right, bottom = window.frame if special else _margins(window)
	inner = window.normalGeometry() if special else window.geometry()
	save(store, inner.adjusted(-left, -top, right, bottom), window.isMaximized())
