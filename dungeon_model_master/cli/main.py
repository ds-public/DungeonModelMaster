"""コマンドの入口。終了コードは 0 成功、1 失敗、2 引数の誤り、3 検証の不合格、4 作業状態による拒否。"""

import argparse
import json
import os
import sys
from pathlib import Path

from dungeon_kit import animation as motion
from dungeon_kit import particle
from dungeon_kit.render import Renderer

from .. import __version__, changes, compare, export, opened, preview, renders, trial, work
from ..assets import about, editing, environments, formats, gathering, history, jsonio, links, lock
from ..assets.places import adopt
from ..assets.store import Store, parse_target, slots
from ..errors import ToolError
from ..export import unity
from ..shape import effects, parts
from ..texture import edits, images, importing


class Arguments(argparse.ArgumentParser):
	def error(self, message):
		raise ToolError("arguments", f"引数が正しくありません: {message}")


def build_parser():
	parser = Arguments(prog="dmm", description="迷宮パーツのモデルとテクスチャを作成する", epilog="全コマンドで --json を使える")
	parser.add_argument("--root", help="プロジェクトのフォルダ。省略時は環境変数 DMM_ROOT、なければ現在のフォルダ")
	sub = parser.add_subparsers(dest="command", required=True, parser_class=Arguments)
	commands = {}

	def add(name, run, text, writes=False):
		p = sub.add_parser(name, help=text, description=text)
		p.set_defaults(run=run, writes=writes)
		commands[name] = text
		if writes:
			p.add_argument("--dry-run", action="store_true", help="保存せず、変わる内容だけを返す")
		return p

	p = add("capabilities", run_capabilities, "使えるコマンド、項目の範囲と既定値")
	p.add_argument("format", nargs="?", choices=["sets", *formats.KINDS, "edits"], help="1 つの形式だけを返す")
	p = add("project", run_project, "プロジェクトの名前と説明。指定した項目だけを変え、履歴には残さない")
	p.add_argument("--name")
	p.add_argument("--memo", help="空の文字で消す")
	add("current", run_current, "人間が画面で開いているプロジェクトと、選んでいるパーツセット")
	p = add("list", run_list, "アセットの一覧")
	p.add_argument("set", nargs="?")
	p = add("show", run_show, "内容、既定値を補った値、参照")
	p.add_argument("target")
	p = add("validate", run_validate, "形式と参照の検査")
	p.add_argument("target", nargs="?")
	p = add("new", run_new, "新規作成、または複製", True)
	p.add_argument("target")
	group = p.add_mutually_exclusive_group()
	group.add_argument("--from", dest="source", help="複製する対象")
	group.add_argument("--file", help="内容を書いた JSON。- で標準入力")
	p = add("import", run_import, "ほかの場所のパーツなどを、参照しているものごと複製して、セットに追加", True)
	p.add_argument("files", nargs="+", metavar="file", help="*.part.json、*.texture.json、*.anim.json、*.particle.json のどれか")
	p.add_argument("--set", required=True, help="追加先のセット")
	p.add_argument("--rename", action="store_true", help="同じ名前で中身の違うものがあれば、別の名前にして追加する。省くと、追加せずに止める")
	p = add("include", run_include, "フォルダにあるファイルを、セットが参照するようにする", True)
	p.add_argument("target", help="セットだけを指定すると、フォルダにあるすべてを対象にする")
	p = add("exclude", run_exclude, "ファイルを残したまま、セットが参照しないようにする", True)
	p.add_argument("target")
	p = add("set", run_set, "項目の変更", True)
	p.add_argument("target")
	p.add_argument("items", nargs="*", metavar="項目=値")
	p.add_argument("--unset", action="append", default=[], metavar="項目", help="項目を取り除き、既定値に戻す")
	p = add("apply", run_apply, "複数の項目をまとめて変更", True)
	p.add_argument("target")
	p.add_argument("--file", required=True, help="JSON Merge Patch。- で標準入力")
	p = add("environment", None, "パーツセットの環境（光、フォグ、空、色味、画面の演出）の一覧と変更")
	kinds = p.add_subparsers(dest="what", required=True, parser_class=Arguments)

	def add_environment(name, run, text, writes=True):
		p = kinds.add_parser(name, help=text, description=text)
		p.set_defaults(run=run, writes=writes)
		p.add_argument("set")
		if writes:
			p.add_argument("--dry-run", action="store_true", help="保存せず、変わる内容だけを返す")
		return p

	add_environment("list", run_environment_list, "既定値を補った一覧", False)
	p = add_environment("add", run_environment_add, "環境を加える")
	p.add_argument("id", nargs="?", help="ID。--file のときは省く")
	p.add_argument("items", nargs="*", metavar="項目=値", help="例: name=広間 fog.end=20 times.night.fog.end=12")
	p.add_argument("--from", dest="source", metavar="id", help="複製する環境")
	p.add_argument("--file", help="環境の配列を書いた JSON。- で標準入力。まとめて加える")
	p = add_environment("set", run_environment_set, "環境の項目を変える")
	p.add_argument("id")
	p.add_argument("items", nargs="*", metavar="項目=値")
	p.add_argument("--unset", action="append", default=[], metavar="項目", help="項目を取り除き、既定値に戻す。screen で、画面の演出をなくす")
	p = add_environment("move", run_environment_move, "並びを変える。先頭が、選ばないときに使うもの")
	p.add_argument("id")
	p.add_argument("number", type=number(0, 15), help="先頭を 0 とする位置")
	p = add_environment("remove", run_environment_remove, "環境を消す")
	p.add_argument("id")
	p = add("rename", run_rename, "改名し、参照も直す", True)
	p.add_argument("target")
	p.add_argument("name")
	p = add("delete", run_delete, "削除", True)
	p.add_argument("target")
	p.add_argument("--force", action="store_true", help="参照されていても削除する")
	p = add("generate", run_generate, "テクスチャの生成。変更の影響を受けるものだけを作り直す", True)
	p.add_argument("target", nargs="?", help="テクスチャかセット。省略時はすべて")
	p.add_argument("--force", action="store_true", help="変更がなくても作り直す")
	p.add_argument("--keep-edits", action="store_true", help="石の並びが変わっても、手直しを同じ位置のまま使う")
	p = add("texture", None, "画像の取り込み、画素値の読み取り、ドット単位の手直し")
	kinds = p.add_subparsers(dest="what", required=True, parser_class=Arguments)

	def add_texture(name, run, text, writes=True):
		p = kinds.add_parser(name, help=text, description=text)
		p.set_defaults(run=run, writes=writes)
		p.add_argument("target")
		p.add_argument("--variant", metavar="名前", help="絵柄違い。省略時は元の絵")
		if writes:
			p.add_argument("--dry-run", action="store_true", help="保存せず、変わる内容だけを返す")
		return p

	p = add_texture("read", run_texture_read, "画素値と、拡大した画像", False)
	p.add_argument("--rect", type=integers(4), required=True, metavar="x,y,幅,高さ")
	p.add_argument("--layer", choices=["color", "height"], default="color")
	p.add_argument("--zoom", type=number(1, 64), default=8)
	p.add_argument("--out", help="出力先の .png。省略時は .DungeonModelMaster/renders")
	p = add_texture("set-pixels", run_texture_set, "画素を書き換える")
	p.add_argument("--file", required=True, help="{layer, x, y, rows} か、その配列を書いた JSON。- で標準入力")
	p = add_texture("copy-rect", run_texture_copy, "範囲を別の場所へ複製する")
	p.add_argument("--from", dest="source", type=integers(4), required=True, metavar="x,y,幅,高さ")
	p.add_argument("--to", type=integers(2), required=True, metavar="x,y")
	p.add_argument("--feather", type=number(0, 256), default=0, metavar="画素", help="縁を元の絵になじませる幅")
	p.add_argument("--layers", type=lambda t: t.split(","), default=["color", "height"], metavar="color,height")
	p = add_texture("undo", run_texture_undo, "最後の手直しを取り消す")
	group = p.add_mutually_exclusive_group()
	group.add_argument("--count", type=number(1, 100000), default=1, help="取り消す数")
	group.add_argument("--all", action="store_true", help="すべて取り消す")
	p = kinds.add_parser("import", help="画像ファイルを取り込み、テクスチャを作るか、差し替える", description="画像ファイル（png、jpg、webp）を取り込む。元の画像も残す。すでにあるテクスチャを指定すると、名前と参照を保ったまま、絵だけを差し替える")
	p.set_defaults(run=run_texture_import, writes=True)
	p.add_argument("target")
	p.add_argument("--file", required=True, metavar="画像")
	p.add_argument("--size", type=lambda t: [float(v) for v in t.split(",")], metavar="幅[,高さ]", help="絵の大きさ（m）。高さを省くと、画像の縦横比から決める。省略時は、今のテクスチャの幅か 5 m")
	p.add_argument("--pixels", type=integers(2), metavar="幅,高さ", help="出力する画素数。省略時は、長い辺を 1024 画素までに収める")
	p.add_argument("--seamless", choices=["none", "x", "both"], help="端どうしを重ねて混ぜ、継ぎ目をなくす")
	p.add_argument("--mode", choices=["clip", "blend", "opaque"], help="透明な所の扱い。省略時は、透明な画素があれば今の設定か clip、なければ opaque")
	p.add_argument("--style", metavar="名前", help="様式。新しく作るときに記録する。省略時は、セットの先頭のもの")
	p.add_argument("--dry-run", action="store_true", help="保存せず、変わる内容だけを返す")
	p = add("history", run_history, "変更の履歴")
	p.add_argument("target", nargs="?")
	p.add_argument("--limit", type=number(1, 100000), default=20, help="新しい方からの件数")
	p = add("diff", run_diff, "変更前後の値の差と、並べた画像")
	p.add_argument("target")
	p.add_argument("--with", dest="number", type=number(1, 999999), metavar="番号", help="この履歴の変更を行う前と比べる。省略時は、対象の見た目に影響した最後の変更")
	p.add_argument("--variant", metavar="名前", help="テクスチャの絵柄違い")
	p.add_argument("--layer", choices=["color", "normal", "height", "lit"], default="color")
	p.add_argument("--size", type=number(128, 2048), default=768, metavar="画素")
	p.add_argument("--out", help="出力先の .png。省略時は .DungeonModelMaster/renders")
	p = add("restore", run_restore, "履歴の変更を行う前の状態に戻す。戻す操作も履歴に残る", True)
	p.add_argument("number", type=number(1, 999999))
	p.add_argument("target", nargs="?", help="1 つのアセットだけを戻す。省略時は、その変更が触れたセットの全体")
	p = add("work", None, "GUI に表示する作業状態")
	kinds = p.add_subparsers(dest="what", required=True, parser_class=Arguments)
	for name, run, text in (("begin", run_work_begin, "作業を始める"), ("note", run_work_note, "表示する内容を更新する"), ("end", run_work_end, "作業を終える")):
		p = kinds.add_parser(name, help=text, description=text)
		p.set_defaults(run=run, writes="work")
		if name != "end":
			p.add_argument("text", help="GUI に表示する内容")
	p = add("export", run_export, "検証してから output に書き出し、読み戻して照合する", True)
	p.add_argument("set")
	p.add_argument("--parts", nargs="+", metavar="名前", help="一部のパーツやパーティクルだけを書き出す")
	p.add_argument("--to", metavar="フォルダ", help="書き出した後、モデルを FBX にして、利用先のフォルダへ複製する")
	p = add("unity", run_unity, "Unity 用の取り込みツール、シェーダー、照合データを利用先に置く", True)
	p.add_argument("set")
	p.add_argument("--to", metavar="フォルダ", required=True, help="dmm export --to で複製したフォルダ")
	p = add("render", None, "確認用の画像を作る")
	kinds = p.add_subparsers(dest="what", required=True, parser_class=Arguments)

	def add_render(name, run, text):
		p = kinds.add_parser(name, help=text, description=text)
		p.set_defaults(run=run)
		p.add_argument("target")
		p.add_argument("--size", type=number(16, 4096), default=1024, metavar="画素", help="1 枚の長い辺の画素数")
		p.add_argument("--out", help="出力先の .png。省略時は .DungeonModelMaster/renders")
		return p

	p = add_render("texture", run_render_texture, "テクスチャの画像")
	p.add_argument("--layer", choices=["color", "normal", "height", "lit", "all"], default="color", help="lit は点光源を当てた見え方")
	p.add_argument("--variant", action="append", metavar="名前", help="絵柄違い。base は元の絵。複数指定すると横に並べる")
	p.add_argument("--tile", type=tiles, default=(1, 1), metavar="横x縦", help="並べて継ぎ目を確認する。例: 2x2")
	p = add_render("part", run_render_part, "パーツ単体の画像")
	p.add_argument("--angles", type=number(1, 8), default=1, help="周囲から見た枚数。片面だけの壁は、表側を左右 60 度まで振って見る")
	p.add_argument("--yaw", type=float, default=30.0, help="最初の向き（度）。0 は正面")
	p.add_argument("--pitch", type=float, default=15.0, help="見下ろす角度（度）。負の値は見上げる")
	p.add_argument("--no-normal", action="store_true", help="法線マップを使わない")
	p.add_argument("--animation", metavar="名前", help="この名前（open、burn など）のアニメーションの、--time の姿勢で描く。省略時はパーツの既定の動き")
	p.add_argument("--time", type=float, default=0.0, metavar="秒", help="アニメーションと、流れる絵の時刻")
	p.add_argument("--sharp", action="store_true", help="テクスチャの画素をくっきり表示する")
	p = add_render("particle", run_render_particle, "パーティクルの画像。時刻を変えて並べられる")
	p.add_argument("--behavior", metavar="名前", help="挙動。省略時は先頭")
	p.add_argument("--time", type=float, default=1.0, metavar="秒", help="最初の 1 枚の時刻")
	p.add_argument("--frames", type=number(1, 32), default=1, metavar="枚数", help="時刻を変えて並べる枚数")
	p.add_argument("--step", type=float, default=0.1, metavar="秒", help="並べるときの間隔")
	p.add_argument("--with", dest="on", metavar="パーツ[:取り付け位置]", help="パーツに付けた状態で描く。例: torch:fire")
	p.add_argument("--background", choices=[*effects.BACKGROUNDS], default="dark", help="背景の明るさ")
	p.add_argument("--yaw", type=float, default=30.0, help="向き（度）。0 は正面")
	p.add_argument("--pitch", type=float, default=10.0, help="見下ろす角度（度）。負の値は見上げる")
	p = kinds.add_parser("dungeon", help="パーツを並べた迷宮の画像", description="パーツを並べた迷宮の画像")
	p.set_defaults(run=run_render_dungeon)
	p.add_argument("set", nargs="?", help="省略時は、人間が見ているセットか、1 つだけあるセット")
	p.add_argument("--view", metavar="current|JSON", help="current は人間が GUI で見ている状態。JSON ファイルでも指定できる")
	p.add_argument("--map", choices=[*preview.MAPS, "all"], help="all は全部のマップを並べる")
	p.add_argument("--time", type=float, default=0.0, metavar="秒", help="灯りや草など、再生し続けるアニメーションの時刻")
	p.add_argument("--cell", type=cell, metavar="列,行")
	p.add_argument("--yaw", type=float, help="0 が北で、右回り（度）")
	p.add_argument("--pitch", type=float, help="上向きが正（度）")
	p.add_argument("--place", metavar="種類/名前", help="置物、デカール、パーティクルを 1 つ、視点の前に試しに置く。例: parts/torch。見える場所がなければ、視点を動かす")
	p.add_argument("--set-view", action="append", default=[], metavar="項目=値", help="表示設定の項目。例: fog.end=20")
	p.add_argument("--size", type=screen, default=(1280, 720), metavar="横x縦")
	p.add_argument("--out", help="出力先の .png。省略時は .DungeonModelMaster/renders")
	p = add("view", run_view, "人間が今見ているパーツ、視点、表示設定")
	return parser, commands


def cell(text):
	try:
		c, r = (int(v) for v in text.split(","))
	except ValueError as e:
		raise argparse.ArgumentTypeError("2,4 のように、列と行を指定してください") from e
	return c, r


def screen(text):
	parts = text.lower().split("x")
	if len(parts) != 2 or not all(p.isascii() and p.isdigit() and 64 <= int(p) <= 4096 for p in parts):
		raise argparse.ArgumentTypeError("1280x720 のように、64～4096 で指定してください")
	return tuple(map(int, parts))


def integers(count):
	def check(text):
		parts = text.split(",")
		if len(parts) != count or not all(p.isascii() and p.isdigit() and int(p) <= 4096 for p in parts):
			raise argparse.ArgumentTypeError(f"0～4096 の整数 {count} 個を、コンマで区切って指定してください")
		return [int(p) for p in parts]
	return check


def tiles(text):
	parts = text.lower().split("x")
	if len(parts) != 2 or not all(p.isascii() and p.isdigit() and 1 <= int(p) <= 8 for p in parts):
		raise argparse.ArgumentTypeError("2x2 のように、1～8 の数で指定してください")
	return tuple(map(int, parts))


def number(low, high):
	def check(text):
		if not (text.isascii() and text.isdigit() and low <= int(text) <= high):
			raise argparse.ArgumentTypeError(f"{low}～{high} の整数で指定してください")
		return int(text)
	return check


def read_input(path):
	return jsonio.parse(sys.stdin.buffer.read(), "標準入力") if path == "-" else jsonio.load(Path(path))


def edited(result, args):
	data = {**result.to_json(), "dryRun": args.dry_run}
	state = "変更はありません" if not result.files else "変わる内容（未保存）" if args.dry_run else "保存しました"
	lines = [f"{result.target}: {state}"]
	for c in result.changes:
		if c["path"]:
			before, after = (json.dumps(c[k], ensure_ascii=False) if k in c else "（なし）" for k in ("before", "after"))
			lines.append(f"  {c['path']}: {before} → {after}")
	return 0, data, lines, result.warnings


def run_capabilities(args, store):
	data = {"version": __version__, "commands": build_parser()[1], **formats.describe()}
	if args.format:
		data["formats"] = {args.format: data["formats"][args.format]}
	return 0, data, [json.dumps(data, ensure_ascii=False, indent=2)], []


def run_project(args, store):
	values = {k: getattr(args, k) for k in ("name", "memo") if getattr(args, k) is not None}
	if "name" in values and (found := about.name_problem(values["name"])):
		raise ToolError("format_invalid", found)
	if values:
		with lock.exclusive(store.root):
			about.write(store.root, **values)
	found = about.read(store.root)
	data = {"name": about.name(store.root), "memo": found.get("memo", ""), "savedAt": found.get("savedAt"), "folder": str(store.root)}
	return 0, data, [data["name"], *data["memo"].splitlines(), data["folder"]], []


def run_list(args, store):
	if args.set is not None:
		target = parse_target(args.set)
		if target.kind != "sets" or not store.exists(target):
			raise ToolError("not_found", "セットが見つかりません", args.set)
	sets, lines, warnings = [], [], []
	for name in [args.set] if args.set else store.sets():
		entry = {"id": name, "name": "", "memo": "", "assets": [], "unlisted": [str(t) for t in store.unlisted(name)]}
		for target in store.targets(name):
			try:
				value = store.load(target)
			except ToolError as e:
				warnings.append({"code": e.code, "target": str(target), "message": e.message})
				value = {}
			text = value.get("description", "")
			if target.kind == "sets":
				entry.update({k: value.get(k, "") for k in formats.LABELS})
				lines.append(f"{name}  {entry['memo']}" + (f"  [{value['name']}]" if value.get("name") else ""))
				continue
			item = {"target": str(target), "kind": target.kind, "id": target.name, "description": text, **{k: value[k] for k in formats.LABELS if value.get(k)}}
			if target.kind == "parts" and value:
				item["partKind"] = value["kind"]
			entry["assets"].append(item)
			lines.append(f"  {target.kind}/{target.name}  {text}" + (f"  [{value['name']}]" if value.get("name") else ""))
		lines += [f"  {t.kind}/{t.name}  （除外中。ファイルだけがある）" for t in store.unlisted(name)]
		sets.append(entry)
	return 0, {"sets": sets}, lines or ["セットはありません"], warnings


def run_show(args, store):
	target = parse_target(args.target)
	value = store.load(target)
	users, broken = links.incoming(store, target)
	data = {
		"target": str(target), "file": str(store.path(target)), "content": value, "resolved": target.format.fill(value),
		"references": [str(t) for t in dict.fromkeys(t for t, _, _ in links.outgoing(target, value))],
		"referencedBy": [str(t) for t, _, _ in users],
	}
	if target.kind == "parts":
		data["slots"] = slots(value)
	if target.kind == "particles":
		data["crowd"] = {b["name"]: sum(map(particle.count, b["emitters"])) for b in data["resolved"]["behaviors"]}
	if target.kind == "textures" and data["references"] and not links.check(store, target, value):
		data["images"] = images.state(store, target)
	warnings = [{**i, "target": str(target)} for i in links.check(store, target, value)]
	warnings += [{"code": "format_invalid", "target": str(t), "message": "読めないため、参照を調べられません"} for t in broken]
	return 0, data, [jsonio.dumps(data["resolved"]).rstrip()], warnings


def run_validate(args, store):
	results = editing.validate(store, parse_target(args.target) if args.target else None)
	for r in results:
		target = parse_target(r["target"])
		if target.kind == "parts" and not r["issues"]:
			r["issues"] = parts.check(store, target)
	hints = [h for r in results if not r["issues"] and (t := parse_target(r["target"])).kind in ("parts", "particles") for h in trial.hints(store, t, store.load(t))]
	bad = [r for r in results if r["issues"]]
	lines = [f"{r['target']}: {i['path']}: {i['message']}" for r in bad for i in r["issues"]]
	lines.append(f"{len(results)} 件を検査し、{len(bad)} 件に誤りがあります" if bad else f"{len(results)} 件を検査し、誤りはありません")
	return 3 if bad else 0, {"checked": len(results), "results": bad}, lines, hints


def run_new(args, store):
	content = read_input(args.file) if args.file else None
	if args.file and not isinstance(content, dict):
		raise ToolError("content_invalid", "内容はオブジェクトで指定してください", args.target)
	source = parse_target(args.source) if args.source else None
	return edited(editing.Editor(store, args.dry_run).new(parse_target(args.target), source, content), args)


def run_import(args, store):
	plan = gathering.Plan(store, args.set, args.files)
	if plan.clashes and not args.rename:
		raise ToolError("import_conflict", "同じ名前で中身の違うものがあるため、追加しませんでした。別の名前で追加するなら --rename を付けてください", args.set, [{"code": "import_conflict", "path": str(t), "message": "すでにあります"} for t in plan.clashes])
	result = editing.Editor(store, args.dry_run).gather(plan)
	if not args.dry_run:
		changes.refresh(store, [args.set])
	code, data, lines, warnings = edited(result, args)
	data.update(imported=[c["path"] for c in result.changes], shared=[str(t) for t in plan.shared], renamed={str(t): n for t, n in plan.renamed.items()})
	return code, data, [lines[0], *(f"  追加: {c['path']}" for c in result.changes), *(f"  すでにあるものを使用: {t}" for t in plan.shared)], warnings


def relisted(result, args, text):
	return 0, {**result.to_json(), "dryRun": args.dry_run}, [f"{text}{'する対象' if args.dry_run else 'しました'}: {c['path']}" for c in result.changes] or ["参照の一覧を作りました" if result.files else "変更はありません"], []


def run_include(args, store):
	return relisted(editing.Editor(store, args.dry_run).include(parse_target(args.target)), args, "追加")


def run_exclude(args, store):
	return relisted(editing.Editor(store, args.dry_run).exclude(parse_target(args.target)), args, "除外")


def assignments(texts):
	"""「項目=値」を (項目, 値) にする。"""
	items = []
	for text in texts:
		path, mark, raw = text.partition("=")
		if not mark:
			raise ToolError("arguments", f"項目=値 の形で指定してください: {text}")
		# JSON として読めない値は文字列とみなし、引用符なしで書けるようにする
		try:
			value = jsonio.parse(raw, path)
		except ToolError:
			if raw[:1] in ("[", "{", '"'):
				raise
			value = raw
		items.append((path, value))
	return items


def run_set(args, store):
	items = assignments(args.items)
	if not items and not args.unset:
		raise ToolError("arguments", "変更する項目を指定してください")
	return edited(editing.Editor(store, args.dry_run).set(parse_target(args.target), items, args.unset), args)


def run_environment_list(args, store):
	target = parse_target(args.set)
	if target.kind != "sets" or not store.exists(target):
		raise ToolError("not_found", "セットが見つかりません", args.set)
	items = environments.filled(store.load(target))
	return 0, {"set": target.set, "environments": items}, [f"{i}: {e['id']}{'  ' + e['name'] if e['name'] else ''}  time={e['time']}{'  screen=' + e['screen']['motion'] if 'screen' in e else ''}" for i, e in enumerate(items)], []


def _environments(args, store, action):
	return edited(editing.Editor(store, args.dry_run).environments(parse_target(args.set), action), args)


def run_environment_add(args, store):
	if (args.id is None) == (args.file is None) or args.file and (args.source or args.items):
		raise ToolError("arguments", "id と --file のどちらか 1 つを指定してください。--file は、ほかの指定と一緒に使えません")
	given = read_input(args.file) if args.file else None
	if args.file and not (isinstance(given, list) and all(isinstance(v, dict) for v in given)):
		raise ToolError("arguments", "環境の配列を書いてください", args.file)

	def action(items):
		for item in given or ():
			environments.add(items, item)
		if given is None:
			base = {k: v for k, v in items[environments.find(items, args.source)].items() if k not in ("name", "memo")} if args.source else {}
			environments.add(items, {**base, "id": args.id})
			environments.put(items[-1], dict(assignments(args.items)))
	return _environments(args, store, action)


def run_environment_set(args, store):
	given = {**dict(assignments(args.items)), **dict.fromkeys(args.unset)}
	if not given:
		raise ToolError("arguments", "変更する項目を指定してください")
	return _environments(args, store, lambda items: environments.put(items[environments.find(items, args.id)], given))


def run_environment_move(args, store):
	return _environments(args, store, lambda items: environments.move(items, environments.find(items, args.id), args.number))


def run_environment_remove(args, store):
	return _environments(args, store, lambda items: environments.remove(items, environments.find(items, args.id)))


def run_apply(args, store):
	return edited(editing.Editor(store, args.dry_run).apply(parse_target(args.target), read_input(args.file)), args)


def run_rename(args, store):
	return edited(editing.Editor(store, args.dry_run).rename(parse_target(args.target), args.name), args)


def run_delete(args, store):
	result = editing.Editor(store, args.dry_run).delete(parse_target(args.target), args.force)
	label = "削除する対象: " if args.dry_run else "削除しました: "
	return 0, {**result.to_json(), "dryRun": args.dry_run}, [label + f for f in result.files], result.warnings


def textures(store, target):
	"""対象に含まれるテクスチャ。"""
	if target is not None and not store.exists(target):
		raise ToolError("not_found", "見つかりません", str(target))
	if target is not None and target.kind == "textures":
		return [target]
	if target is not None and target.kind != "sets":
		raise ToolError("target_invalid", "テクスチャかセットを指定してください", str(target))
	return [t for s in ([target.set] if target else store.sets()) for t in store.targets(s) if t.kind == "textures"]


def run_generate(args, store):
	done, warnings, lines = [], [], []
	scope = textures(store, parse_target(args.target) if args.target else None)
	if not args.keep_edits:
		# 途中まで作り直してから止まらないよう、先にすべて確かめる
		moved = [{"code": "edits_base_changed", "path": str(t), "message": "手直しの位置が合いません"} for t in scope if images.check_edits(store, t)]
		if len(scope) > 1 and moved:
			raise ToolError("edits_base_changed", "石の並びか画素数が変わり、手直しの位置が合わないものがあります。同じ位置のまま使うなら --keep-edits を付け、不要なら dmm texture undo --all で取り消してください", issues=moved)
	for target in scope:
		made, notes = images.generate(store, target, args.force, args.dry_run, args.keep_edits)
		done += made
		warnings += notes
	for d in done:
		lines.append(f"{'生成する対象' if args.dry_run else '生成しました'}: {d['target']}{' ' + d['variant'] if d['variant'] else ''}")
	return 0, {"generated": done, "dryRun": args.dry_run}, lines or ["作り直すものはありません"], warnings


def texture_target(text):
	target = parse_target(text)
	if target.kind != "textures":
		raise ToolError("target_invalid", "テクスチャを指定してください", text)
	return target


def run_texture_import(args, store):
	target = texture_target(args.target)
	if args.size is not None and not 1 <= len(args.size) <= 2:
		raise ToolError("arguments", "--size は、幅か、幅と高さで指定してください", str(target))
	try:
		data = Path(args.file).read_bytes()
	except OSError as e:
		raise ToolError("file_unreadable", f"ファイルを読めません: {args.file}", str(target)) from e
	result = importing.bring(store, target, data, args.size, args.pixels, args.seamless, args.mode, args.style, args.dry_run, args.file)
	code, out, lines, warnings = edited(result, args)
	if not args.dry_run:
		warnings += images.generate(store, target)[1]
	return code, out, lines, warnings


def run_texture_read(args, store):
	target = texture_target(args.target)
	status = {s["variant"]: s["state"] for s in images.state(store, target)}
	if args.variant not in status:
		raise ToolError("not_found", f"絵柄違い {args.variant} はありません", str(target))
	x, y, w, h = args.rect
	if not w or not h or w * args.zoom > 4096 or h * args.zoom > 4096:
		raise ToolError("rect_invalid", "幅と高さは 1 以上とし、拡大後の画像が 4096 画素に収まるようにしてください", str(target))
	rows, image = images.magnify(store, target, args.variant, args.rect, args.zoom, args.layer)
	path = renders.save(store, image, f"{target.name}-zoom", args.out)
	data, warnings, lines = {"target": str(target), "variant": args.variant, "layer": args.layer, "x": x, "y": y, "file": str(path)}, [], [str(path)]
	if status[args.variant] != "current":
		warnings.append({"code": "stale", "target": str(target), "message": "設定が変わっています。dmm generate で作り直してください"})
	if w * h <= 4096:
		data["rows"] = rows
		lines += [" ".join(map(str, r)) for r in rows]
	else:
		warnings.append({"code": "rows_omitted", "target": str(target), "message": "範囲が 4096 画素を超えるため、画素値を省きました"})
	return 0, data, lines, warnings


def edit_texture(args, store, change):
	target = texture_target(args.target)
	before, after, warnings = images.edit(store, target, args.variant, change, args.dry_run)
	data = {"target": str(target), "variant": args.variant, "operations": after, "dryRun": args.dry_run}
	return 0, data, [f"{target}: 手直し {before} → {after} 個{'（未保存）' if args.dry_run else ''}"], warnings


def run_texture_set(args, store):
	value = read_input(args.file)
	items = value if isinstance(value, list) else [value]
	if not items or not all(isinstance(i, dict) for i in items):
		raise ToolError("content_invalid", "{layer, x, y, rows} か、その配列で指定してください", args.target)
	return edit_texture(args, store, lambda old: old + [{"op": "setPixels", **i} for i in items])


def run_texture_copy(args, store):
	op = {"op": "copyRect", "layers": args.layers, "from": args.source, "to": args.to, "feather": args.feather}
	return edit_texture(args, store, lambda old: [*old, op])


def run_texture_undo(args, store):
	target = texture_target(args.target)
	if args.all:
		# 位置が合わなくなった手直しも取り消せるよう、画像の状態を問わない
		names = [args.variant] if args.variant else [None, *(v["name"] for v in target.format.fill(store.load(target))["variants"])]
		paths = [p for p in (edits.path(store, target, n) for n in names) if p.is_file()]
		if not paths:
			raise ToolError("no_edits", "手直しはありません", str(target))
		if not args.dry_run:
			jsonio.commit({p: None for p in paths})
			warnings = images.generate(store, target)[1]
		else:
			warnings = []
		return 0, {"target": str(target), "removed": [p.name for p in paths], "operations": 0, "dryRun": args.dry_run}, [f"{target}: すべての手直しを取り消{'す対象' if args.dry_run else 'しました'}: {'、'.join(p.name for p in paths)}"], warnings

	def change(old):
		if len(old) < args.count:
			raise ToolError("no_edits", f"取り消せる手直しは {len(old)} 個です", str(target))
		return old[:-args.count]

	return edit_texture(args, store, change)


def run_history(args, store):
	target = parse_target(args.target) if args.target else None
	found = []
	for entry in history.entries(store, lambda name: target is None or history.belongs(name, target)):
		found.append({**{k: entry[k] for k in ("number", "time", "command", "work")}, "files": [{"path": c["path"], "change": "new" if not c["before"] else "delete" if not c["after"] else "edit"} for c in entry["changes"]]})
		if len(found) == args.limit:
			break
	marks = {"new": "+", "delete": "-", "edit": "*"}
	lines = [f"{e['number']:>4}  {e['time'][:16].replace('T', ' ')}  {(e['work'] or {}).get('text', '')}  {e['command'] or 'dmm の外での変更'}\n      " + " ".join(marks[f["change"]] + f["path"] for f in e["files"][:6]) + (f" ほか {len(e['files']) - 6} 個" if len(e["files"]) > 6 else "") for e in found]
	return 0, {"entries": found}, lines or ["履歴はありません"], []


def run_diff(args, store):
	target = parse_target(args.target)
	if args.variant and target.kind != "textures":
		raise ToolError("arguments", "--variant はテクスチャだけに使えます")
	number, files, changed, image = compare.compare(store, target, args.number, args.variant, args.size, args.layer)
	data = {"target": str(target), "with": number, "changes": files, "changedPixels": changed}
	lines = [f"履歴 {number} の変更前と比較"]
	for item in files:
		lines.append(item["file"])
		for c in item["changes"]:
			before, after = (json.dumps(c[k], ensure_ascii=False) if k in c else "（なし）" for k in ("before", "after"))
			lines.append(f"  {c['path']}: {before} → {after}")
	if image:
		path = renders.save(store, image, f"{target.label}-diff", args.out)
		data["file"] = str(path)
		lines.append(str(path))
	return 0, data, lines, []


def run_restore(args, store):
	target = parse_target(args.target) if args.target else None
	names = history.restore(store, args.number, target, args.dry_run)
	results = [] if args.dry_run else [r for s in {n.split("/")[0] for n in names} if store.exists(parse_target(s)) for r in editing.validate(store, parse_target(s)) if r["issues"]]
	warnings = [{**i, "target": r["target"]} for r in results for i in r["issues"]]
	if not warnings and not args.dry_run:
		scope = [t for s in {n.split("/")[0] for n in names} if store.exists(parse_target(s)) for t in textures(store, parse_target(s))]
		warnings += [{"code": "generate_needed", "target": str(t), "message": "画像が古くなりました。dmm generate で作り直してください"} for t in scope if any(i["state"] != "current" for i in images.state(store, t))]
	label = "戻す対象" if args.dry_run else "戻しました"
	return 0, {"number": args.number, "files": names, "dryRun": args.dry_run}, [f"{label}: {n}" for n in names] or ["今の状態と同じです"], warnings


def run_work_begin(args, store):
	value = work.begin(store, args.text)
	return 0, {"work": value}, [f"作業を始めました: {args.text}"], []


def run_work_note(args, store):
	return 0, {"work": work.note(store, args.text)}, [f"表示を更新しました: {args.text}"], []


def run_work_end(args, store):
	value = work.end(store)
	files = sorted({c["path"] for e in history.entries(store) if value and (e["work"] or {}).get("id") == value["id"] for c in e["changes"]})
	return 0, {"work": value, "changed": files}, [f"作業を終えました（変更 {len(files)} 件）" if value else "作業中ではありません"], []


def run_render_texture(args, store):
	target = texture_target(args.target)
	status = {s["variant"]: s["state"] for s in images.state(store, target)}
	sheet, warnings = [], []
	for name in args.variant or ["base"]:
		variant = None if name == "base" else name
		if variant not in status:
			raise ToolError("not_found", f"絵柄違い {name} はありません", str(target))
		if status[variant] == "stale":
			warnings.append({"code": "stale", "target": str(target), "path": name, "message": "設定が変わっています。dmm generate で作り直してください"})
		for layer in ["color", "normal", "height", "lit"] if args.layer == "all" else [args.layer]:
			sheet.append(images.view(store, target, layer, variant, args.tile, args.size))
	image = images.join(sheet)
	path = renders.save(store, image, f"{target.name}-{args.layer}", args.out)
	return 0, {"target": str(target), "file": str(path), "size": list(image.size)}, [str(path)], warnings


def run_render_part(args, store):
	target = parse_target(args.target)
	if target.kind != "parts":
		raise ToolError("target_invalid", "パーツを指定してください", args.target)
	if not -90 <= args.pitch <= 90:
		raise ToolError("arguments", "--pitch は -90～90 で指定してください")
	idle = parts.idle(store, target)
	change = motion.pose(idle, args.time) if idle else None
	if args.animation:
		found = [t.format.fill(store.load(t)) for t in (parse_target(f"{target.set}/animations/{a}") for a in store.load(target).get("animations", []))]
		action = next((a for a in found if args.animation in (a.get("action"), a["id"])), None)
		if action is None:
			raise ToolError("not_found", f"アニメーション {args.animation} はありません", str(target))
		change = motion.pose(action, args.time)
	image = parts.picture(store, target, args.angles, args.size, args.yaw, args.pitch, not args.no_normal, args.sharp, change, args.time)
	path = renders.save(store, image, target.name, args.out)
	return 0, {"target": str(target), "file": str(path), "size": list(image.size)}, [str(path)], []


def run_render_particle(args, store):
	target = parse_target(args.target)
	if target.kind != "particles":
		raise ToolError("target_invalid", "パーティクルを指定してください", args.target)
	if not -90 <= args.pitch <= 90:
		raise ToolError("arguments", "--pitch は -90～90 で指定してください")
	if args.size * min(args.frames, 4) > 8192:
		raise ToolError("arguments", "並べた画像が大きくなりすぎます。--size を小さくしてください")
	on = tuple((args.on + ":").split(":")[:2]) if args.on else None
	image = effects.picture(store, target, args.behavior, [args.time + args.step * i for i in range(args.frames)], on, args.size, args.yaw, args.pitch, args.background)
	path = renders.save(store, image, target.name, args.out)
	return 0, {"target": str(target), "file": str(path), "size": list(image.size)}, [str(path)], []


def run_export(args, store):
	target = parse_target(args.set)
	if target.kind != "sets":
		raise ToolError("target_invalid", "セットを指定してください", args.set)
	value, written, removed, fresh = export.export(store, target.set, args.parts, args.dry_run)
	data = {"set": target.set, "parts": [{k: p[k] for k in ("id", "kind", "triangles")} for p in value["parts"]], "particles": [p["id"] for p in value["particles"]], "written": written, "removed": removed, "dryRun": args.dry_run}
	lines = [f"{p['id']}: 三角形 {p['triangles']}" for p in value["parts"]] + [f"{p['id']}: パーティクル" for p in value["particles"]]
	lines.append(f"{'書き出す' if args.dry_run else '書き出した'}ファイル: {len(written)} 個、削除: {len(removed)} 個")
	warnings = [{"code": "triangles", "target": f"{target.set}/parts/{p['id']}", "message": f"三角形が {p['triangles']} 個あります（目安は 500 個以下）"} for p in value["parts"] if p["triangles"] > 500]
	if args.to:
		count, leftover = export.deliver(store, target.set, args.to, value, fresh, args.dry_run)
		data["delivered"] = count
		lines.append(f"{args.to}: {count} 個を{'複製します' if args.dry_run else '複製しました'}")
		warnings += [{"code": "leftover", "target": args.to, "path": k, "message": "使わなくなったファイルが残っています。不要なら利用先で削除してください"} for k in leftover]
	return 0, data, lines, warnings


def run_unity(args, store):
	target = parse_target(args.set)
	if target.kind != "sets" or not store.exists(target):
		raise ToolError("target_invalid", "セットを指定してください", args.set)
	count = unity.install(store, target.set, args.to, args.dry_run)
	lines = [f"{args.to}: {count} 個を{'置きます' if args.dry_run else '置きました'}"]
	if not args.dry_run:
		lines.append("Unity のメニュー Tools/DungeonModelMaster から、Import または Verify Models を実行してください")
	return 0, {"set": target.set, "placed": count, "dryRun": args.dry_run}, lines, []


def run_current(args, store):
	found = opened.current()
	return 0, {"open": found}, [f"{e['project']}  {e['set'] or '（パーツセットなし）'}{'（' + e['setName'] + '）' if e['setName'] else ''}" for e in found] or ["画面で開いているプロジェクトはありません"], []


def run_view(args, store):
	value = preview.current_view(store)
	return 0, {"view": value}, [jsonio.dumps(value).rstrip()], []


def run_render_dungeon(args, store):
	value = {}
	if args.view == "current":
		value = preview.current_view(store)
	elif args.view:
		value = jsonio.load(Path(args.view))
		preview.check_view(value, args.view)
	before = value.get("map", "corridor")
	if args.map and args.map != "all" and args.map != before:
		# 別のマップでは、元の位置が使えるとは限らない
		value["map"] = args.map
		value["camera"] = {k: v for k, v in value.get("camera", {}).items() if k not in ("cell", "yaw", "pitch")}
		value.pop("openDoors", None)
	elsewhere = args.map and args.map != "all" and args.map != before
	camera = {k: v for k, v in (("cell", list(args.cell) if args.cell else None), ("yaw", args.yaw), ("pitch", args.pitch)) if v is not None}
	value = preview.merge(value, {"camera": camera} if camera else {})
	for path, new in assignments(args.set_view):
		*parents, last = path.split(".")
		at = value
		for key in parents:
			at = at.setdefault(key, {})
			if not isinstance(at, dict):
				raise ToolError("path_invalid", f"表示設定の項目が正しくありません: {path}")
		at[last] = new
	view = preview.check_view(value, "表示設定")
	name = args.set or view.get("set")
	if name is None:
		if len(store.sets()) != 1:
			raise ToolError("arguments", "セットを指定してください")
		name = store.sets()[0]
	if not store.exists(parse_target(name)) or "/" in name:
		raise ToolError("not_found", "セットが見つかりません", name)
	shots, warnings, placed = [], [], []
	# ほかのタイプでは、画面で試しに置いた場所が使えるとは限らないため、選び直す
	kept = view.pop("trial", None) if args.place or elsewhere or args.map == "all" else None
	target, on = (args.place, None) if args.place else (kept["target"], kept["on"]) if kept else (None, None)
	with Renderer(args.size) as renderer:
		scene = preview.Scene(store, name, renderer)
		for key in preview.MAPS if args.map == "all" else [view["map"]]:
			one = {**view, "map": key}
			place, yaw, pitch = preview.camera_state(one)
			if place not in preview.MAPS[key].grid.cells:
				raise ToolError("cell_invalid", f"マップ {key} の {place[0]},{place[1]} は通れないマスです")
			trying = {"map": key}
			if target:
				try:
					one["trial"], stand, whole = scene.locate(one, target, args.size[0] / args.size[1], on)
				except ToolError as e:
					if e.code != "no_place" or args.map != "all":
						raise
					scene.warnings.append({"code": e.code, "target": f"{name}/{target}", "message": f"{preview.MAPS[key].title}: {e.message}"})
				else:
					if stand:
						place, yaw, pitch = stand
						one["camera"] = {**one["camera"], "cell": list(place), "yaw": yaw, "pitch": pitch}
					trying.update(moved=stand is not None, whole=whole)
			missing = [w for w in scene.warnings if w["code"] == "no_place"]
			shots.append(scene.draw(one, time=args.time))
			warnings += [w for w in missing if w not in warnings]
			if "trial" in one:
				notes = [] if trying.get("whole", True) else [("not_whole", trial.NOT_WHOLE)]
				notes += scene.notes(one)
				placed.append({**trying, **one["trial"], "camera": {"cell": list(place), "yaw": yaw, "pitch": pitch}, "notes": [{"code": c, "message": m} for c, m in notes]})
				warnings += [{"code": c, "target": f"{name}/{one['trial']['target']}", "message": f"{preview.MAPS[key].title}: {m}"} for c, m in notes]
			warnings += [w for w in scene.warnings if w not in warnings]
	image = images.grid(shots, 2) if len(shots) > 1 else shots[0]
	path = renders.save(store, image, f"dungeon-{args.map or view['map']}", args.out)
	data = {"set": name, "map": args.map or view["map"], "file": str(path), "size": list(image.size)}
	if len(shots) == 1:
		data["camera"] = {"cell": list(place), "yaw": yaw, "pitch": pitch}
	if placed:
		data["trials"] = placed
	return 0, data, [str(path)], warnings


def change(args, store, text):
	"""変更するコマンドを実行する。"""
	if args.writes == "work" or args.dry_run:
		return args.run(args, store)
	result, number = changes.by_ai(store, text, lambda: args.run(args, store))
	if number:
		result[1]["history"] = number
	return result


def execute(argv):
	"""(コマンド名, 終了コード, 結果, 表示する行, エラー, 警告) を返す。"""
	command = None
	try:
		args = build_parser()[0].parse_args(argv)
		command = args.command
		if args.run is run_current:
			# 対象のプロジェクトを知るためのコマンドなので、プロジェクトは開かない
			return command, *run_current(args, None)[:3], [], []
		store = Store(Path(args.root or os.environ.get("DMM_ROOT") or "."))
		adopt(store.root)
		if args.run is run_work_begin:
			# 画面の答えを待つ間、画面の保存を止めないよう、排他は中で取る
			code, data, lines, warnings = args.run(args, store)
		elif args.writes:
			text = " ".join(argv[argv.index(args.command):])[:200]
			began = args.writes != "work" and not args.dry_run and work.enter(store, text)
			try:
				with lock.exclusive(store.root):
					code, data, lines, warnings = change(args, store, text)
			except BaseException:
				# 失敗したときは、画面を止めたままにしない
				if began:
					work.end(store)
				raise
		else:
			code, data, lines, warnings = args.run(args, store)
		return command, code, data, lines, [], warnings
	except ToolError as e:
		return command, {"arguments": 2, "work_released": 4, "work_refused": 4, "work_waiting": 4}.get(e.code, 1), {}, [], [e.to_json()], []
	except OSError as e:
		return command, 1, {}, [], [{"code": "io_failed", "message": f"ファイルを扱えません: {e}"}], []


def main(argv=None):
	argv = list(sys.argv[1:] if argv is None else argv)
	for stream in (sys.stdout, sys.stderr):
		if hasattr(stream, "reconfigure"):
			stream.reconfigure(encoding="utf-8")
	# 引数の誤りも JSON で返せるよう、--json は先に取り出す
	as_json = "--json" in argv
	command, code, data, lines, errors, warnings = execute([a for a in argv if a != "--json"])
	if as_json:
		print(json.dumps({"ok": code == 0, "command": command, "errors": errors, "warnings": warnings, "data": data}, ensure_ascii=False))
		return code
	for line in lines:
		print(line)
	for w in warnings:
		print(f"警告: {w['target']} {w.get('path', '')}: {w['message']}", file=sys.stderr)
	for e in errors:
		print(f"エラー: {e.get('target', '')} {e['message']}", file=sys.stderr)
		for i in e.get("issues", []):
			print(f"  {i['path']}: {i['message']}", file=sys.stderr)
	return code
