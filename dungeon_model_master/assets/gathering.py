"""ほかの場所にあるパーツなどを、参照しているものごとパーツセットに複製する（インポート）。

元のファイルは、{セット}/parts/{名前}.part.json のような並びの中か、参照先と同じフォルダにあるものとする。
"""

import re
from pathlib import Path

from ..errors import ToolError
from . import fields, formats, jsonio, links, store as stores
from .places import FORMER_SET, set_file
from .store import Target


def kind_of(path):
	"""ファイルの名前から決まる種類。対象外なら None。"""
	return next((k for k in formats.LISTED if path.name.endswith(formats.KINDS[k][2])), None)


def target_of(path, set_name):
	kind = kind_of(path)
	if kind is None:
		raise ToolError("file_kind", f"追加できるのは、{'、'.join('*' + formats.KINDS[k][2] for k in formats.LISTED)} です", path.name)
	target = Target(set_name, kind, path.name[:-len(formats.KINDS[kind][2])])
	stores.check_name(target.name, path.name)
	return target


def _companions(folder, target):
	"""テクスチャに付いてくる、元の画像と手直し。{名前を除いた後ろの部分: 内容}。"""
	if target.kind != "textures" or not folder.is_dir():
		return {}
	form = re.compile(re.escape(target.name) + r"((\.[a-z0-9_]+)?\.edits\.json|\.source\.(" + "|".join(formats.IMAGES) + "))")
	return {m[1]: p.read_bytes() for p in sorted(folder.iterdir()) if (m := form.fullmatch(p.name)) and p.is_file()}


class Plan:
	"""インポートする内容。items は複製するもの、shared は、すでにある同じもの、renamed は、名前が重なるため変える {対象: 新しい名前}。"""

	def __init__(self, store, set_name, files):
		files = [Path(f) for f in files]
		if not store.exists(Target(set_name)):
			raise ToolError("set_missing", f"セット {set_name} がありません", set_name)
		self.store, self.set = store, set_name
		self.targets = [target_of(f, set_name) for f in files]
		self.items, self.shared, self.renamed, self.clashes, self.warnings = {}, [], {}, [], []
		self.places = {}		# 対象 → 読んだファイル
		self._collect(files)
		self._compare()
		for folder in dict.fromkeys(f.parent.parent for t, f in zip(self.targets, files) if self._nested(t, f)):
			self._compare_cells(next((p for name in (set_file(folder.name), FORMER_SET) if (p := folder / name).is_file()), folder / FORMER_SET))

	@staticmethod
	def _nested(target, path):
		"""{セット}/parts/{名前}.part.json のような、種類ごとのフォルダにあるか。"""
		return path.parent.name == formats.KINDS[target.kind][1]

	def _find(self, target, user, path):
		"""path にある user が参照している、target のファイル。"""
		_, sub, suffix = formats.KINDS[target.kind]
		places = [path.parent.parent / sub, path.parent] if self._nested(user, path) else [path.parent]
		return next((p for place in places if (p := place / f"{target.name}{suffix}").is_file()), None)

	def _collect(self, files):
		"""参照をたどり、すべての内容を読む。"""
		waiting, missing = [(t, f, "") for t, f in zip(self.targets, files)], []
		while waiting:
			target, path, user = waiting.pop()
			if target in self.places:
				if path is not None and path.resolve() != self.places[target].resolve() and path.read_bytes() != self.places[target].read_bytes():
					raise ToolError("import_ambiguous", f"{path.name} が複数のフォルダにあり、内容が違います。フォルダごとに分けて追加してください", path.name)
				continue
			if target in self.shared:
				continue
			if path is None:
				# 元の場所になくても、追加先に同じ名前のものがあれば、それを使う
				if self.store.exists(target):
					self.shared.append(target)
				else:
					missing.append({"code": "reference_missing", "path": user, "message": f"{target.kind}/{target.name} が見つかりません"})
				continue
			value = stores.upgrade(target, jsonio.load(path, path.name))
			if issues := stores.check(target, value):
				raise ToolError("format_invalid", f"{path.name} に誤りがあります: {issues[0]['message']}", path.name, issues)
			self.items[target], self.places[target] = (value, _companions(path.parent, target)), path
			waiting += [(to, self._find(to, target, path), f"{target.kind}/{target.name}") for to, _, _ in links.outgoing(target, value)]
		if missing:
			raise ToolError("import_incomplete", "参照しているファイルが見つからないため、追加できません", "、".join(f.name for f in files), missing)
		self.shared = [t for t in self.shared if t not in self.items]

	def _same(self, target):
		value, companions = self.items[target]
		try:
			old = self.store.read(target)
		except ToolError:
			return False
		return jsonio.dumps(old) == jsonio.dumps(value) and _companions(self.store.path(target).parent, target) == companions

	def _taken(self, target):
		twin = links.stand_in(target)
		return self.store.exists(target) or bool(twin and self.store.exists(twin))

	def _compare(self):
		same = {t for t in self.items if self.store.exists(t) and self._same(t)}
		self.clashes = [t for t in self.items if t not in same and self._taken(t)]
		moved = set(self.clashes)
		while True:
			# 名前の変わるものを参照していれば内容も変わるので、すでにある同じものは使えない
			more = {t for t in same - moved if any(to in moved for to, _, _ in links.outgoing(t, self.items[t][0]))}
			if not more:
				break
			moved |= more
		used = {t.name for t in self.items}
		for target in sorted(moved, key=str):
			for number in range(2, 1000):
				name = f"{target.name[:59]}_{number}"
				if name not in used and fields.NAME.fullmatch(name) and not self._taken(Target(target.set, target.kind, name)):
					break
			else:
				raise ToolError("already_exists", "使える名前が見つかりません", str(target))
			used.add(name)
			self.renamed[target] = name
		for target in same - moved:
			del self.items[target]
			self.shared.append(target)

	def _compare_cells(self, path):
		if not path.is_file():
			return
		try:
			here, there = (formats.SET.fill(v)["cell"] for v in (self.store.read(Target(self.set)), stores.upgrade(Target(self.set), jsonio.load(path, path.name))))
		except (ToolError, AttributeError, KeyError, TypeError):
			return
		if here != there:
			self.warnings.append({"code": "cell_differs", "target": self.set, "message": f"元のセットと、1 マスの大きさか天井高が違います（元 {there['size']} m × {there['height']} m、追加先 {here['size']} m × {here['height']} m）"})

	def named(self, target):
		return Target(target.set, target.kind, self.renamed.get(target, target.name))

	def changes(self):
		"""書き込む内容 {場所: 内容}。名前を変えるものは、参照も合わせて直す。"""
		out = {}
		for target, (value, companions) in self.items.items():
			new = self.named(target)
			value = jsonio.parse(jsonio.dumps(value).encode("utf-8"), str(target))
			for to, path, _ in links.outgoing(target, value):
				if to in self.renamed:
					links.put(value, path, self.renamed[to])
			value[target.key] = new.name
			path = self.store.path(new)
			out[path] = jsonio.dumps(value).encode("utf-8")
			for rest, data in companions.items():
				if rest.endswith(".edits.json") and new != target:
					edits = jsonio.parse(data, target.name + rest)
					if isinstance(edits, dict):
						data = jsonio.dumps({**edits, "texture": new.name}).encode("utf-8")
				out[path.with_name(new.name + rest)] = data
		# すでにあるものが参照しているものも、除外されていれば戻す
		shared = {to for t in self.shared for to in links.needed(self.store, t)}
		return {**out, **self.store.enroll(self.set, [*map(self.named, self.items), *shared])}
