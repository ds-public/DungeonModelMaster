"""形式の検証。正しい例と、誤りの例。"""

import copy
import json
import re
from pathlib import Path

import pytest
from dungeon_kit import model
from dungeon_kit.mesh import problems

from dungeon_model_master.assets import fields, formats, jsonio
from dungeon_model_master.assets.store import Target, check
from dungeon_model_master.errors import ToolError

DOCUMENTS = Path(__file__).resolve().parents[2] / "documents"
S = "stone_ruins"
WALL = Target(S, "parts", "wall_arch")
TEXTURE = Target(S, "textures", "wall_stone")
STYLE = Target(S, "styles", "stone_wall")
DOOR = Target(S, "animations", "door_open")


def change(value, path, new):
	value = copy.deepcopy(value)
	at = value
	for key in path[:-1]:
		at = at.setdefault(key, {}) if isinstance(at, dict) else at[key]
	at[path[-1]] = new
	return value


def test_sample_is_valid_and_filled(store):
	for target in store.targets(S):
		value = store.load(target)
		full = target.format.fill(value)
		# 補った結果も正しく、もう一度補っても変わらない
		assert check(target, full) == []
		assert target.format.fill(full) == full


def test_fill_keeps_source(store):
	value = store.load(WALL)
	before = copy.deepcopy(value)
	full = WALL.format.fill(value)
	assert value == before
	assert full["shape"]["niche"]["depth"] == 0.23 and full["shape"]["base"]["height"] == 0.4


def test_optional_parts_stay_absent(store):
	full = STYLE.format.fill(store.load(STYLE))
	assert "moss" not in full and "strokeAngle" not in full["paint"]


@pytest.mark.parametrize("target, path, new, code, where", [
	(STYLE, ("mortar",), "red", "color", "mortar"),
	(STYLE, ("palette",), [], "length", "palette"),
	(STYLE, ("paint", "stroke"), 2, "range", "paint.stroke"),
	(STYLE, ("paint", "stroke"), True, "type", "paint.stroke"),
	(STYLE, ("paint", "strok"), 0.1, "unknown", "paint.strok"),
	(STYLE, ("formatVersion",), 2, "choice", "formatVersion"),
	(STYLE, ("formatVersion",), True, "choice", "formatVersion"),
	(STYLE, ("type",), ["dungeonStyle"], "choice", "type"),
	(STYLE, ("name",), "other", "name_mismatch", "name"),
	(TEXTURE, ("pattern", "kind"), "bricks", "choice", "pattern.kind"),
	(TEXTURE, ("pattern", "kind"), ["courses"], "choice", "pattern.kind"),
	(TEXTURE, ("pattern",), {}, "required", "pattern.kind"),
	(TEXTURE, ("pattern", "rowHeight"), 6, "range", "pattern.rowHeight"),
	(TEXTURE, ("pattern", "corner"), [0.6, 0.2], "range", "pattern.corner"),
	(TEXTURE, ("pixels",), [1024, 512], "aspect", "pixels"),
	(TEXTURE, ("pixels",), [700, 700], "paint_pixels", "paintPixels"),
	(TEXTURE, ("pixels",), [2048, 2048], "paint_pixels", "paintPixels"),
	(TEXTURE, ("seed",), 1.5, "type", "seed"),
	(TEXTURE, ("variants",), [{"name": "b"}], "variant", "variants.0"),
	(TEXTURE, ("variants",), [{"name": "b", "colorSeed": 1}, {"name": "b", "colorSeed": 2}], "duplicate", "variants.1.name"),
	(WALL, ("kind",), "fence", "choice", "kind"),
	(WALL, ("shape", "niche", "depth"), 0.3, "range", "shape.niche.depth"),
	(WALL, ("shape", "niche", "halfWidth"), 2.4, "range", "shape.niche.halfWidth"),
	(WALL, ("shape", "niche", "rise"), 2.5, "range", "shape.niche.rise"),
	(WALL, ("materials", "wood"), "wood_plank", "slot", "materials.wood"),
	(WALL, ("materials", "wall"), "Wall", "name", "materials.wall"),
	(WALL, ("assembly",), [{"node": "A", "part": "barrel"}], "shape", ""),
	(WALL, ("animations",), ["door_open"], "animations", "animations"),
	(DOOR, ("tracks", 0, "keys", 1, "time"), 0, "order", "tracks.0.keys"),
	(DOOR, ("tracks", 0, "keys", 1, "time"), 1.3, "range", "tracks.0.keys"),
	(DOOR, ("tracks", 0, "keys", 1, "value"), [10, 80, 0], "axis", "tracks.0.keys"),
	(DOOR, ("tracks", 1, "node"), "LeafL", "duplicate", "tracks.1"),
	(DOOR, ("tracks", 0, "keys", 1, "ease"), "Bounce", "choice", "tracks.0.keys.1.ease"),
	(DOOR, ("events", 0, "time"), 5, "range", "events.0.time"),
])
def test_mistakes_are_reported(store, target, path, new, code, where):
	issues = check(target, change(store.load(target), path, new))
	assert (code, where) in [(i["code"], i["path"]) for i in issues]


@pytest.mark.parametrize("value", [None, [], "text", 3])
def test_top_level_must_be_object(value):
	assert check(STYLE, value)[0]["code"] == "type"


@pytest.mark.parametrize("name, ok", [("wall_2", True), ("a" * 64, True), ("a" * 65, False), ("2wall", False), ("Wall", False), ("wall-a", False), ("con", False), ("..", False), ("壁", False), ("wall\n", False)])
def test_names(name, ok):
	issues = []
	fields.Name().check(name, (), issues)
	assert (not issues) == ok


def test_every_default_is_valid():
	"""既定値そのものが、自分の範囲に収まっている。"""
	def visit(field):
		if field.default is not fields.REQUIRED and field.default is not fields.OMIT:
			issues = []
			field.check(field.default, (), issues)
			assert issues == [], (field.describe(), issues)
		for child in [*getattr(field, "fields", {}).values(), *getattr(field, "cases", {}).values(), *([field.item] if hasattr(field, "item") else [])]:
			visit(child)
	for form in (formats.SET, formats.EDITS, *(k[0] for k in formats.KINDS.values())):
		visit(form)


def test_slots_cover_all_generators():
	assert set(formats.SLOTS) | {"primitives"} == set(formats.SHAPE.cases)


def test_document_examples_are_valid():
	"""仕様書に載せた JSON の例が、実装と食い違っていない。"""
	checked = []
	for path in DOCUMENTS.glob("0[36]-*.md"):
		for block in re.findall(r"```json\n(.*?)```", path.read_text(encoding="utf-8"), re.S):
			value = json.loads(block)
			if value.get("type") == model.TYPE:
				assert problems(model.decode(block)) == []
				checked.append(value["type"])
				continue
			forms = {"dungeonSet": formats.SET, "dungeonStyle": formats.STYLE, "dungeonTexture": formats.TEXTURE, "dungeonPart": formats.PART, "dungeonAnimation": formats.ANIMATION, "dungeonTextureEdits": formats.EDITS}
			form = forms.get(value.get("type")) or (formats.SHAPE if "generator" in value else None)
			if form:
				issues = []
				form.check(value, (), issues)
				assert issues == [], (path.name, issues)
				checked.append(value.get("type", "shape"))
	assert len(checked) == 9


@pytest.mark.parametrize("data, reason", [
	(b'{"a": 1, "a": 2}', "重複"), (b'{"a": NaN}', "NaN"), (b'{"a": Infinity}', "Infinity"), (b"\xef\xbb\xbf{}", "BOM"), (b"\xff", "JSON"), (b"{", "JSON"), (b"[" * 100000, "JSON"),
])
def test_strict_json(data, reason):
	with pytest.raises(ToolError) as e:
		jsonio.parse(data, "x")
	assert e.value.code == "json_invalid" and reason in e.value.message


def test_overflowing_number_is_rejected(store):
	value = change(store.load(STYLE), ("paint", "stroke"), jsonio.parse("1e999", "x"))
	assert check(STYLE, value)[0]["code"] == "type"


def test_output_format():
	value = {"b": "壁", "a": [1, 2.5, None, True], "list": [{"x": 1}], "empty": {}, "long": ["あ" * 50] * 4}
	text = jsonio.dumps(value)
	assert json.loads(text) == value
	assert text.endswith("}\n") and "\r" not in text and "壁" in text
	assert '\t"a": [ 1, 2.5, null, true ],' in text
	assert jsonio.dumps(json.loads(text)) == text
