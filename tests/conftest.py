import json
import shutil
from pathlib import Path

import pytest

from dungeon_model_master.assets.store import Store
from dungeon_model_master.cli.main import main

PROJECT = Path(__file__).resolve().parent.parent


@pytest.fixture
def root(tmp_path):
	"""見本のセットの複製。元のファイルには触れない。"""
	shutil.copytree(PROJECT / "assets" / "stone_ruins", tmp_path / "assets" / "stone_ruins", ignore=shutil.ignore_patterns("generated"))
	return tmp_path


@pytest.fixture
def store(root):
	return Store(root)


@pytest.fixture
def dmm(root, capsys):
	"""コマンドを実行し、(終了コード, JSON の結果) を返す。"""
	def run(*args):
		code = main(["--root", str(root), *args, "--json"])
		return code, json.loads(capsys.readouterr().out)
	return run


@pytest.fixture
def snapshot(root):
	"""assets の全ファイルの内容。"""
	return lambda: {p.relative_to(root).as_posix(): p.read_bytes() for p in (root / "assets").rglob("*") if p.is_file()}
