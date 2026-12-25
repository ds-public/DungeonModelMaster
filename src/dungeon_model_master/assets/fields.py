"""JSON の項目を宣言し、検証、既定値の補完、参照の列挙、説明の出力に共通で使う。"""

import math
import re

NAME = re.compile(r"[a-z][a-z0-9_]{0,63}")
NODE = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")
COLOR = re.compile(r"#[0-9A-Fa-f]{6}")
# Windows でファイル名に使えない名前
RESERVED = {"con", "prn", "aux", "nul"} | {f"{p}{i}" for p in ("com", "lpt") for i in range(1, 10)}

REQUIRED = object()
OMIT = object()


class Field:
	"""1 つの項目。default が REQUIRED なら必須、OMIT なら省略でき既定値もない。"""

	kind = "any"

	def __init__(self, default=REQUIRED, doc=""):
		self.default = default
		self.doc = doc

	def check(self, value, path, issues):
		raise NotImplementedError

	def fill(self, value):
		return value

	def walk(self, value, path):
		"""自分と、その中の項目を (項目, 値, 経路) の順に返す。"""
		yield self, value, path

	def describe(self):
		out = {"kind": self.kind}
		if self.default is REQUIRED:
			out["required"] = True
		elif self.default is not OMIT:
			out["default"] = self.default
		if self.doc:
			out["doc"] = self.doc
		return out


def problem(issues, code, path, message):
	issues.append({"code": code, "path": ".".join(str(p) for p in path), "message": message})


def is_number(value):
	return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


class Number(Field):
	kind = "number"

	def __init__(self, default=REQUIRED, low=None, high=None, doc="", integer=False):
		super().__init__(default, doc)
		self.low, self.high, self.integer = low, high, integer
		self.kind = "integer" if integer else "number"

	def check(self, value, path, issues):
		if not is_number(value) or (self.integer and not isinstance(value, int)):
			problem(issues, "type", path, "整数で指定してください" if self.integer else "数値で指定してください")
		elif (self.low is not None and value < self.low) or (self.high is not None and value > self.high):
			problem(issues, "range", path, f"{value} は範囲外です（{self.low}～{self.high}）")

	def describe(self):
		out = super().describe()
		out.update({k: v for k, v in (("min", self.low), ("max", self.high)) if v is not None})
		return out


class Text(Field):
	"""文字列。limit は最大の文字数、single なら改行を含められない。"""

	kind = "text"

	def __init__(self, default=REQUIRED, doc="", limit=None, single=False):
		super().__init__(default, doc)
		self.limit, self.single = limit, single

	def check(self, value, path, issues):
		if not isinstance(value, str):
			problem(issues, "type", path, "文字列で指定してください")
		elif self.limit is not None and len(value) > self.limit:
			problem(issues, "range", path, f"{self.limit} 文字以内で指定してください（現在 {len(value)} 文字）")
		elif self.single and len(value.splitlines()) > 1:
			problem(issues, "range", path, "改行を含めずに指定してください")

	def describe(self):
		out = super().describe()
		out.update({k: v for k, v in (("maxLength", self.limit), ("singleLine", self.single)) if v})
		return out


class Flag(Field):
	kind = "boolean"

	def check(self, value, path, issues):
		if not isinstance(value, bool):
			problem(issues, "type", path, "true か false で指定してください")


class Color(Field):
	kind = "color"

	def check(self, value, path, issues):
		if not isinstance(value, str) or not COLOR.fullmatch(value):
			problem(issues, "color", path, "色は #RRGGBB で指定してください")


class Cell(Field):
	"""手直しの 1 画素。色、高さ、null のどれか。"""

	kind = "cell"

	def check(self, value, path, issues):
		if value is None or is_number(value) or (isinstance(value, str) and COLOR.fullmatch(value)):
			return
		problem(issues, "type", path, "#RRGGBB、数値、null のどれかで指定してください")


class Choice(Field):
	kind = "choice"

	def __init__(self, options, default=REQUIRED, doc=""):
		super().__init__(default, doc)
		self.options = tuple(options)

	def check(self, value, path, issues):
		if value not in self.options or isinstance(value, bool) != isinstance(self.options[0], bool):
			problem(issues, "choice", path, f"使える値は {'、'.join(str(o) for o in self.options)} です")

	def describe(self):
		return {**super().describe(), "options": list(self.options)}


class Name(Field):
	"""名前。ref を指定すると、同じセットの中の別のアセットへの参照を表す。"""

	kind = "name"

	def __init__(self, default=REQUIRED, ref=None, part_kind=None, node=False, doc=""):
		super().__init__(default, doc)
		self.ref, self.part_kind, self.node = ref, part_kind, node

	def check(self, value, path, issues):
		pattern = NODE if self.node else NAME
		if not isinstance(value, str) or not pattern.fullmatch(value):
			rule = "英字で始まる英数字とアンダースコア" if self.node else "英小文字で始まる英小文字、数字、アンダースコア"
			problem(issues, "name", path, f"名前は{rule}（64 文字以内）で指定してください")
		elif not self.node and value in RESERVED:
			problem(issues, "name", path, f"{value} は Windows でファイル名に使えません")

	def describe(self):
		out = super().describe()
		out.update({k: v for k, v in (("references", self.ref), ("partKind", self.part_kind)) if v})
		return out


class Sequence(Field):
	kind = "array"

	def __init__(self, item, low=0, high=None, default=REQUIRED, doc=""):
		super().__init__(default, doc)
		self.item, self.low, self.high = item, low, high

	def check(self, value, path, issues):
		if not isinstance(value, list):
			problem(issues, "type", path, "配列で指定してください")
			return
		if len(value) < self.low or (self.high is not None and len(value) > self.high):
			limit = f"{self.low} 個" if self.low == self.high else f"{self.low}～{self.high if self.high is not None else ''} 個"
			problem(issues, "length", path, f"要素数は {limit}で指定してください（現在 {len(value)} 個）")
		for i, v in enumerate(value):
			self.item.check(v, (*path, i), issues)

	def fill(self, value):
		return [self.item.fill(v) for v in value]

	def walk(self, value, path):
		yield self, value, path
		for i, v in enumerate(value):
			yield from self.item.walk(v, (*path, i))

	def describe(self):
		out = {**super().describe(), "item": self.item.describe(), "minItems": self.low}
		if self.high is not None:
			out["maxItems"] = self.high
		return out


class Mapping(Field):
	"""名前から値への対応。"""

	kind = "map"

	def __init__(self, item, default=REQUIRED, doc=""):
		super().__init__(default, doc)
		self.item = item

	def check(self, value, path, issues):
		if not isinstance(value, dict):
			problem(issues, "type", path, "オブジェクトで指定してください")
			return
		for k, v in value.items():
			Name().check(k, (*path, k), issues)
			self.item.check(v, (*path, k), issues)

	def walk(self, value, path):
		yield self, value, path
		for k, v in value.items():
			yield from self.item.walk(v, (*path, k))

	def describe(self):
		return {**super().describe(), "item": self.item.describe()}


class Record(Field):
	kind = "object"

	def __init__(self, fields, default=REQUIRED, doc=""):
		super().__init__(default, doc)
		self.fields = fields

	def check(self, value, path, issues):
		if not isinstance(value, dict):
			problem(issues, "type", path, "オブジェクトで指定してください")
			return
		for k in value:
			if k not in self.fields:
				problem(issues, "unknown", (*path, k), "知らない項目です")
		for k, field in self.fields.items():
			if k in value:
				field.check(value[k], (*path, k), issues)
			elif field.default is REQUIRED:
				problem(issues, "required", (*path, k), "必須の項目がありません")

	def fill(self, value):
		out = {}
		for k, field in self.fields.items():
			if k in value:
				out[k] = field.fill(value[k])
			elif field.default is not OMIT and field.default is not REQUIRED:
				out[k] = field.fill(field.default)
		return out

	def walk(self, value, path):
		yield self, value, path
		for k, v in value.items():
			if k in self.fields:
				yield from self.fields[k].walk(v, (*path, k))

	def describe(self):
		return {**super().describe(), "fields": {k: f.describe() for k, f in self.fields.items()}}


class Union(Field):
	"""key の値によって項目が変わるオブジェクト。"""

	kind = "union"

	def __init__(self, key, cases, default=REQUIRED, doc=""):
		super().__init__(default, doc)
		self.key = key
		self.cases = {name: Record({key: Choice([name]), **fields}) for name, fields in cases.items()}

	def select(self, value):
		return self.cases.get(value.get(self.key)) if isinstance(value.get(self.key), str) else None

	def check(self, value, path, issues):
		if not isinstance(value, dict):
			problem(issues, "type", path, "オブジェクトで指定してください")
		elif self.key not in value:
			problem(issues, "required", (*path, self.key), "必須の項目がありません")
		elif self.select(value) is None:
			problem(issues, "choice", (*path, self.key), f"使える値は {'、'.join(self.cases)} です")
		else:
			self.select(value).check(value, path, issues)

	def fill(self, value):
		return self.select(value).fill(value)

	def walk(self, value, path):
		yield self, value, path
		for item in list(self.select(value).walk(value, path))[1:]:
			yield item

	def describe(self):
		return {**super().describe(), "key": self.key, "cases": {
			name: {k: f.describe() for k, f in record.fields.items() if k != self.key} for name, record in self.cases.items()}}
