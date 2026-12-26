"""確認用の画像の置き場所。.DungeonModelMaster/renders には新しい 100 枚だけを残す。"""

import contextlib
import time
from pathlib import Path

from .assets.places import STATE
from .errors import ToolError

KEEP = 100


def save(store, image, name, out=None):
	if out:
		path = Path(out).absolute()
		if path.suffix.lower() != ".png":
			raise ToolError("out_invalid", "出力先は .png のファイルで指定してください", str(out))
		if path.is_relative_to(store.assets):
			raise ToolError("out_invalid", "確認用の画像は assets の中には書けません", str(out))
		if not path.parent.is_dir():
			raise ToolError("out_invalid", "出力先のフォルダがありません", str(out))
		image.save(path)
		return path
	folder = store.root / STATE / "renders"
	folder.mkdir(parents=True, exist_ok=True)
	path = folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 10 ** 9:09d}-{name}.png"
	image.save(path)
	for old in sorted(folder.glob("*.png"))[:-KEEP]:
		with contextlib.suppress(OSError):
			old.unlink()
	return path
