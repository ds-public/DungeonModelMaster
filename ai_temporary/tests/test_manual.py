"""説明書、更新履歴、ライセンスが、配った状態のまま使えること。"""

import html
import re
from pathlib import Path

import pytest

from dungeon_model_master import __version__
from dungeon_model_master.cli.main import build_parser

ROOT = Path(__file__).resolve().parents[2]
PAGES = [*ROOT.glob("Manual/*.html"), ROOT / "ReleaseNote/index.html"]


@pytest.mark.parametrize("page", PAGES, ids=lambda p: f"{p.parent.name}/{p.stem}")
def test_links(page):
	text = page.read_text(encoding="utf-8")
	for link in re.findall(r'(?:href|src)="([^"]+)"', text):
		path, _, mark = link.partition("#")
		if not link.startswith("https:"):
			target = page.parent / path if path else page
			assert target.is_file(), link
			assert not mark or f'id="{mark}"' in target.read_text(encoding="utf-8"), link


def test_commands_exist():
	"""説明書に書いた手順を、コマンドの引数として読める。"""
	parser, lines = build_parser()[0], []
	for page in PAGES:
		for block in re.findall(r"<pre><code>(.*?)</code></pre>", page.read_text(encoding="utf-8"), re.S):
			lines += [line for line in html.unescape(block).splitlines() if line.startswith(".\\dmm.bat ")]
	assert len(lines) > 10
	for line in lines:
		words = [a or b for a, b in re.findall(r'"([^"]*)"|(\S+)', line)]
		parser.parse_args(words[1:])


def test_version():
	"""更新履歴の最も新しい版と、パッケージの版が一致する。"""
	assert re.findall(r"<h2>Version ([^<]+)</h2>", (ROOT / "ReleaseNote/index.html").read_text(encoding="utf-8"))[0] == __version__
	assert f'version = "{__version__}"' in (ROOT / "pyproject.toml").read_text(encoding="utf-8")
