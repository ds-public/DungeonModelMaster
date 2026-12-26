"""アセットの作成、変更、改名、削除。CLI と GUI で共有する。"""

import copy
import shutil
import uuid

from ..errors import ToolError
from ..texture import edits, images
from . import environments, formats, history, jsonio, links, store as stores
from .places import STATE
from .store import Target


def fixed(target):
	"""変更コマンドで触れない項目。識別名は rename で変える。"""
	return "type", "formatVersion", target.key


TEMPLATES = {
	"sets": {"assets": {}},
	"styles": {"palette": [{"color": "#8F8A4C", "weight": 1}]},
	"textures": {"style": "default", "pattern": {"kind": "courses"}},
	"parts": {"kind": "wall", "shape": {"generator": "wall"}, "materials": {}},
	"animations": {"target": "door", "duration": 1.0, "tracks": [{"node": "Leaf", "property": "rotation", "keys": [{"time": 0, "value": [0, 0, 0]}]}]},
	"particles": {"behaviors": [{"name": "loop", "emitters": [{"name": "Main", "textures": ["default"]}]}]},
}


def differences(old, new, path=()):
	"""変わった項目を {path, before, after} で返す。"""
	if isinstance(old, dict) and isinstance(new, dict):
		out = []
		for k in dict.fromkeys([*old, *new]):
			if k not in old:
				out.append({"path": ".".join((*path, k)), "after": new[k]})
			elif k not in new:
				out.append({"path": ".".join((*path, k)), "before": old[k]})
			else:
				out += differences(old[k], new[k], (*path, k))
		return out
	if isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
		return [d for i, (a, b) in enumerate(zip(old, new)) for d in differences(a, b, (*path, str(i)))]
	if isinstance(old, list) and isinstance(new, list) and all(isinstance(v, dict) and "id" in v for v in (*old, *new)):
		# 識別名のあるものの一覧は、増えたものと減ったものだけを示す
		a, b = ({v["id"]: v for v in items} for items in (old, new))
		if len(a) == len(old) and len(b) == len(new) and [k for k in a if k in b] == [k for k in b if k in a]:
			return differences(a, b, path)
	# 1 と 1.0、true と 1 を取り違えないよう、書き出した形で比べる
	return [] if jsonio.dumps(old) == jsonio.dumps(new) else [{"path": ".".join(path), "before": old, "after": new}]


class Result:
	"""変更の内容。warnings は、保存はできるが書き出す前に直すべき点。"""

	def __init__(self, target, changes=(), files=(), warnings=()):
		self.target, self.changes, self.files, self.warnings = target, list(changes), list(files), list(warnings)

	def to_json(self):
		return {"target": str(self.target), "changes": self.changes, "files": self.files}


class Editor:
	def __init__(self, store, dry_run=False):
		self.store, self.dry_run = store, dry_run

	def _label(self, path):
		# 画面の下書きでは、assets だけが別の場所にある
		assets = self.store.assets
		return path.relative_to(assets.parent if path.is_relative_to(assets) else self.store.root).as_posix()

	def _verify(self, target, value):
		issues = stores.check(target, value)
		if issues:
			raise ToolError("format_invalid", "形式の誤りがあるため、保存しませんでした", str(target), issues)

	def _commit(self, changes):
		if not self.dry_run:
			jsonio.commit(changes)
		return [self._label(p) for p in changes]

	def bring(self, target, value, old, files):
		"""取り込んだ画像と、それを使うテクスチャを保存する。files は {場所: 内容か None}。"""
		if old is None:
			if not self.store.exists(Target(target.set)):
				raise ToolError("set_missing", f"セット {target.set} がありません。先に dmm new {target.set} で作ってください", str(target))
			self._require_free(target)
			files = {**files, **self.store.enroll(target.set, [target])}
		self._verify(target, value)
		changes = differences(old, value) if old else [{"path": "", "after": value}]
		return Result(target, changes, self._commit({**files, self.store.path(target): jsonio.dumps(value).encode("utf-8")}))

	def _save(self, target, value, changes, extra=None):
		self._verify(target, value)
		warnings = [{**i, "target": str(target)} for i in links.check(self.store, target, value)]
		files = self._commit({**(extra or {}), self.store.path(target): jsonio.dumps(value).encode("utf-8")}) if changes else []
		return Result(target, changes, files, warnings)

	def _require_free(self, target):
		path = self.store.path(target)
		# セットのフォルダだけが残っている場合も、中身を巻き込まないよう止める
		if path.exists() or (target.kind == "sets" and path.parent.exists() and any(path.parent.iterdir())):
			hidden = target.kind != "sets" and not self.store.includes(target)
			raise ToolError("already_exists", "同じ名前のファイルが、パーツセットから除外されて残っています。使うなら dmm include で戻し、不要なら dmm delete で削除してください" if hidden else "同じ名前のものがすでにあります", str(target))
		twin = links.stand_in(target)
		if twin and self.store.exists(twin):
			raise ToolError("already_exists", f"{twin} と同じ名前は使えません", str(target))

	def new(self, target, source=None, content=None):
		if target.kind != "sets" and not self.store.exists(Target(target.set)):
			raise ToolError("set_missing", f"セット {target.set} がありません。先に dmm new {target.set} で作ってください", str(target))
		self._require_free(target)
		head = {"type": target.format.fields["type"].options[0], "formatVersion": formats.VERSION, target.key: target.label}
		if source is not None:
			if source.kind != target.kind or target.kind == "sets":
				raise ToolError("source_invalid", "複製は、同じ種類の間で行ってください", str(source))
			body = copy.deepcopy(self.store.load(source))
			# 複製元のアニメーションは複製元だけを対象とするため、引き継がない
			body.pop("animations", None)
		else:
			body = copy.deepcopy(TEMPLATES[target.kind] if content is None else content)
			for key in fixed(target):
				if body.get(key, head[key]) != head[key]:
					raise ToolError("content_mismatch", f"{key} が対象と一致していません", str(target))
		value = {**head, **{k: v for k, v in body.items() if k not in fixed(target)}}
		if target.kind == "sets":
			value.setdefault("assets", {})
			enrolled = {}
		else:
			enrolled = self.store.enroll(target.set, [target])
		# 取り込んだ元の画像も複製する
		pictures = self.store.source_paths(source) if source and target.kind == "textures" else []
		return self._save(target, value, [{"path": "", "after": value}], {**{self.store.source_path(target, p.suffix[1:]): p.read_bytes() for p in pictures}, **enrolled})

	def replace(self, target, value):
		old = self.store.read(target)
		if not isinstance(value, dict) or not isinstance(old, dict) or any(value.get(k) != old.get(k) for k in fixed(target)):
			raise ToolError("fixed_item", f"{'、'.join(fixed(target))} はこのコマンドで変えられません", str(target))
		return self._save(target, value, differences(old, value))

	def set(self, target, assignments, unset=()):
		"""assignments は (経路, 値) の一覧。経路は「palette.0.color」のように点で区切る。"""
		value = copy.deepcopy(self.store.read(target))
		for text, new in assignments:
			parent, key = self._locate(target, value, text, create=True)
			if isinstance(parent, list) and key == len(parent):
				parent.append(new)
			else:
				parent[key] = new
		for text in unset:
			parent, key = self._locate(target, value, text)
			if (key >= len(parent)) if isinstance(parent, list) else (key not in parent):
				raise ToolError("path_missing", f"項目 {text} はありません", str(target))
			del parent[key]
		return self.replace(target, value)

	def environments(self, target, action):
		"""セットの環境の一覧を変える。action は、一覧をその場で変える関数。"""
		if target.kind != "sets":
			raise ToolError("target_invalid", "セットを指定してください", str(target))
		value = copy.deepcopy(self.store.read(target))
		items = environments.listed(value)
		action(items)
		value["environments"] = items
		return self.replace(target, value)

	def _locate(self, target, value, text, create=False):
		"""経路の最後の項目を持つ値と、その中での名前か番号を返す。"""
		keys = text.split(".")
		for i, key in enumerate(keys):
			last = i == len(keys) - 1
			if isinstance(value, list):
				if not (key.isascii() and key.isdigit()) or int(key) > len(value) - (not last):
					raise ToolError("path_invalid", f"{text} の {key} は、配列の番号として使えません（現在 {len(value)} 個）", str(target))
				key = int(key)
			elif not isinstance(value, dict) or not key:
				raise ToolError("path_invalid", f"項目の指定が正しくありません: {text}", str(target))
			if last:
				return value, key
			if isinstance(value, dict) and key not in value:
				if not create:
					raise ToolError("path_missing", f"項目 {text} はありません", str(target))
				value[key] = {}
			value = value[key]

	def apply(self, target, patch):
		"""JSON Merge Patch（RFC 7396）。null は項目の削除を表す。"""
		if not isinstance(patch, dict):
			raise ToolError("patch_invalid", "変更はオブジェクトで指定してください", str(target))

		def merge(old, new):
			if not isinstance(new, dict):
				return copy.deepcopy(new)
			out = dict(old) if isinstance(old, dict) else {}
			for k, v in new.items():
				if v is None:
					out.pop(k, None)
				else:
					out[k] = merge(out.get(k), v)
			return out

		return self.replace(target, merge(self.store.read(target), patch))

	def _users(self, target, listing=False):
		users, broken = links.incoming(self.store, target, listing)
		if broken:
			raise ToolError("references_unknown", f"読めないファイルがあり、参照を確認できません: {'、'.join(map(str, broken))}", str(target))
		return users

	def rename(self, target, name):
		"""改名し、同じセットの中の参照もまとめて直す。"""
		if target.kind == "sets":
			raise ToolError("unsupported", "セットの改名には対応していません", str(target))
		stores.check_name(name, str(target))
		new = Target(target.set, target.kind, name)
		self._require_free(new)
		value = {**self.store.load(target), target.key: name}
		changes = {self.store.path(new): jsonio.dumps(value).encode("utf-8"), self.store.path(target): None}
		report = [{"path": target.key, "before": target.name, "after": name}]
		for other, content, paths in self._users(target, True):
			for path in paths:
				links.put(content, path, name)
				report.append({"path": f"{other}:{'.'.join(map(str, path))}", "before": target.name, "after": name})
			changes[self.store.path(other)] = jsonio.dumps(content).encode("utf-8")
		for path in self.store.edits_paths(target) if target.kind == "textures" else []:
			moved = path.with_name(name + path.name[len(target.name):])
			if moved.exists():
				raise ToolError("already_exists", "改名先の手直しファイルがすでにあります", self._label(moved))
			value = jsonio.load(path, path.name)
			if isinstance(value, dict):
				value["texture"] = name
			changes[moved] = jsonio.dumps(value).encode("utf-8")
			changes[path] = None
		if target.kind == "textures":
			changes.update(self._renamed_images(target, new))
			for path in self.store.source_paths(target):
				changes[path.with_name(name + path.name[len(target.name):])] = path.read_bytes()
				changes[path] = None
		return Result(new, report, self._commit(changes))

	def _renamed_images(self, target, new):
		"""生成済みの画像を、作り直さずに新しい名前へ移す。"""
		out = {}
		for path in images.files(self.store, target):
			data = path.read_bytes()
			if path == images.manifest_path(self.store, target):
				data = jsonio.dumps({**jsonio.load(path), "texture": new.name}).encode("utf-8")
			out[path.with_name(new.name + path.name[len(target.name):])] = data
			out[path] = None
		return out

	def delete(self, target, force=False):
		if not self.store.exists(target):
			raise ToolError("not_found", "見つかりません", str(target))
		if target.kind == "sets":
			return self._delete_set(target, force)
		users = [] if force else self._users(target)
		if users:
			issues = [{"code": "referenced", "path": f"{other}:{'.'.join(map(str, path))}", "message": "参照しています"} for other, _, paths in users for path in paths]
			raise ToolError("referenced", "ほかのアセットから参照されています。削除する場合は --force を付けてください", str(target), issues)
		paths = [self.store.path(target), *([*self.store.edits_paths(target), *images.files(self.store, target), *self.store.source_paths(target)] if target.kind == "textures" else [])]
		return Result(target, [], self._commit({**{p: None for p in paths}, **(self.store.enroll(target.set, drop=[target]) if target.kind in formats.LISTED and self.store.exists(Target(target.set)) else {})}))

	def include_all(self, targets):
		"""1 つのセットの、複数の対象をまとめて戻す。"""
		group = [t for one in targets for t in links.needed(self.store, one)]
		return self._relist(Target(targets[0].set), "include", [t for t in dict.fromkeys(group) if t.kind in formats.LISTED and not self.store.includes(t)], add=group)

	def include(self, target):
		"""フォルダにあるファイルを、セットが参照するようにする。参照しているものも合わせて戻す。セットを指定すると、フォルダにあるすべてを戻す。"""
		if not self.store.exists(target):
			raise ToolError("not_found", "見つかりません", str(target))
		if target.kind == "sets":
			group = [Target(target.set, k, n) for k in formats.LISTED for n in self.store.files(target.set, k)]
		elif target.kind in formats.LISTED:
			return self.include_all([target])
		else:
			raise ToolError("target_invalid", "テクスチャ、パーツ、アニメーション、パーティクルか、セットを指定してください", str(target))
		return self._relist(target, "include", [t for t in group if t.kind in formats.LISTED and not self.store.includes(t)], add=group)

	def exclude(self, target):
		"""ファイルを残したまま、セットが参照しないようにする。パーツなら、そのパーツを動かすアニメーションも外す。"""
		if target.kind not in formats.LISTED:
			raise ToolError("target_invalid", "テクスチャ、パーツ、アニメーション、パーティクルのどれかを指定してください", str(target))
		if not self.store.exists(target) and target.name in (self.store.listed(target.set) or {}).get(target.kind, ()):
			# ファイルが外で消されて、一覧だけに残っている
			return self._relist(target, "exclude", [target], drop=[target])
		if not self.store.includes(target):
			raise ToolError("not_found", "このパーツセットには含まれていません", str(target))
		group = links.family(self.store, target)
		users = {str(other): None for one in group for other, _, _ in self._users(one) if other not in group}
		if users:
			raise ToolError("referenced", "ほかで使っているため、除外できません", str(target), [{"code": "referenced", "path": name, "message": "使っています" if "/" in name else "初期の割り当てか、背景などで使っています"} for name in users])
		return self._relist(target, "exclude", group, drop=group)

	def _relist(self, target, word, group, **change):
		files = self.store.enroll(target.set, **change)
		self.staged = files		# 画面では、書かずに未保存の変更にする
		return Result(target, [{"path": str(t), "after": word} for t in group], self._commit(files) if files else [])

	def gather(self, plan):
		"""インポートする。plan は gathering.Plan。"""
		files = plan.changes()
		done = self._commit(files) if files else []
		names = [plan.named(t) for t in plan.items]
		warnings = list(plan.warnings)
		if not self.dry_run:
			warnings += [{**i, "target": str(t)} for t in names for i in links.check(self.store, t, self.store.load(t))]
		return Result(plan.named(plan.targets[0]), [{"path": str(t), "after": "import"} for t in names], done, warnings)

	def _delete_set(self, target, force):
		folder = self.store.path(target).parent
		output = self.store.root / "output" / target.set
		files = sorted(self._label(p) for p in folder.rglob("*") if p.is_file())
		if len(files) > 1 and not force:
			raise ToolError("not_empty", f"セットのフォルダに {len(files)} 個のファイルがあります。すべて消す場合は --force を付けてください", str(target))
		written = sorted(self._label(p) for p in output.rglob("*") if p.is_file())
		odd = strangers(self.store, target.set)
		if not self.dry_run:
			self._discard([p for p in (folder, output) if p.is_dir()])
		return Result(target, [], files + written, [{"code": "unknown_file", "target": str(target), "message": f"{name} は、このツールで作ったものではないため、履歴から戻せません"} for name in odd])

	def _discard(self, folders):
		"""フォルダごと消す。使用中のファイルがあれば、途中まで消さずに止まるよう、先に 1 か所へ移す。"""
		away = self.store.root / STATE / f"deleted-{uuid.uuid4().hex[:8]}"
		away.mkdir(parents=True)
		moved = []
		try:
			for i, folder in enumerate(folders):
				folder.rename(away / str(i))
				moved.append((away / str(i), folder))
		except OSError as e:
			for now, before in moved:
				now.rename(before)
			away.rmdir()
			raise ToolError("io_failed", f"フォルダを削除できません。中のファイルを開いているアプリを閉じてから、やり直してください: {e}", str(folder)) from e
		shutil.rmtree(away, ignore_errors=True)


def strangers(store, set_name):
	"""セットのフォルダにある、このツールで作ったものではないファイル。削除すると、履歴からも戻せない。"""
	folder, output = store.assets / set_name, store.root / "output" / set_name
	known = {p for pattern in (*history.SOURCES, "generated/*") for p in folder.glob(pattern)}
	try:
		listing = jsonio.load(output / "parts.json")
		known |= {output / "parts.json", *(output / name for name in listing["files"])}
	except (ToolError, KeyError, TypeError):
		pass
	return sorted(p.relative_to(store.root).as_posix() for top in (folder, output) for p in top.rglob("*") if p.is_file() and p not in known)


def validate(store, target=None):
	"""対象（省略時は全セット）の誤りを、アセットごとに返す。"""
	if target is None:
		scope = [t for s in store.sets() for t in store.targets(s)]
	elif not store.exists(target):
		raise ToolError("not_found", "見つかりません", str(target))
	else:
		scope = store.targets(target.set) if target.kind == "sets" else [target]
	results, loaded = [], {}
	for item in scope:
		try:
			value = loaded[item] = store.load(item)
			issues = links.check(store, item, value, loaded)
		except ToolError as e:
			issues = e.issues or [{"code": e.code, "path": "", "message": e.message}]
		for path in store.edits_paths(item) if item.kind == "textures" else []:
			issues = issues + _check_edits(item, path, loaded.get(item))
		results.append({"target": str(item), "issues": issues})
	return results


def _check_edits(target, path, texture):
	try:
		value = jsonio.load(path, path.name)
	except ToolError as e:
		return [{"code": e.code, "path": path.name, "message": e.message}]
	variant = path.name[len(target.name):-len(".edits.json")].lstrip(".") or None
	full = target.format.fill(texture) if texture else None
	issues = edits.check(value, target, full, variant, path.name)
	if full and not issues:
		layout = next((v for v in full["variants"] if v["name"] == variant), None)
		if value["baseHash"] != edits.base_hash(full, layout):
			issues.append({"code": "edits_base_changed", "path": f"{path.name}.baseHash", "message": "石の並びか画素数が変わり、手直しの位置が合いません"})
	return issues
