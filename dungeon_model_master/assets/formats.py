"""各アセットの形式。項目、範囲、既定値の正本で、capabilities もここから出力する。"""

import copy

from dungeon_kit import daytime

from .fields import OMIT, REQUIRED, Cell, Choice, Color, Flag, Mapping, Name, Number, Record, Sequence, Text, Union

VERSION = 1
PART_KINDS = ("wall", "doorWall", "door", "pillar", "openingArch", "floor", "ceiling", "object", "floorSide", "stairsUp", "stairsDown", "decal")
EASES = ("Linear", "Step", "InQuad", "OutQuad", "InOutQuad", "InOutCubic", "OutBack", "OutBounce")


def number(default=REQUIRED, low=None, high=None, doc=""):
	return Number(default, low, high, doc)


def integer(default=REQUIRED, low=None, high=None, doc=""):
	return Number(default, low, high, doc, integer=True)


def vector(size, low=-100, high=100, default=REQUIRED, doc=""):
	return Sequence(Number(low=low, high=high), size, size, default, doc)


def record(fields, doc=""):
	"""中の項目がすべて省略できる、省略可能なオブジェクト。"""
	return Record(fields, {}, doc)


# すべてのアセットが、id とともに持つ名前と説明。空なら書き出さず、一覧には id を出す
NAME_LIMIT, MEMO_LIMIT = 64, 1000
LABELS = {
	"name": Text("", "表示用の名前。画面の一覧に出す。パーツとパーティクルは、マップエディタの一覧にも出す。空なら ID を出す", NAME_LIMIT, True),
	"memo": Text("", "説明。一覧で、マウスを重ねたときに出す", MEMO_LIMIT),
}


def asset(type_name, fields, described=True):
	"""described でなければ、description を持たない。"""
	return Record({
		"type": Choice([type_name]),
		"formatVersion": Choice([VERSION]),
		"id": Name(doc="ID。ファイル名と同じにする"),
		**LABELS,
		**({"description": Text("", "制作用の説明。検索と、AI の作業に使う")} if described else {}),
		**fields,
	})


def part_ref(kind, default=OMIT):
	return Name(default, ref="parts", part_kind=kind)


# 穴、吹き抜け、階段のあるマップで使う枠。upperWall は天井のない所の上の段、bridge は下が見える床、grate は上が見える天井
OPENINGS = {"upperWall": part_ref("wall"), "bridge": part_ref("floor"), "grate": part_ref("ceiling"), "stairsUp": part_ref("stairsUp"), "stairsDown": part_ref("stairsDown")}
# 灯りと装飾のマップで使う枠
DECOR = {"torch": part_ref("object"), "grass": part_ref("object"), "runeFloor": part_ref("floor"), "decal": part_ref("decal")}

# 灯りと装飾のマップに置くパーティクル
PARTICLES = {k: Name(OMIT, ref="particles") for k in ("fire", "mist", "dust")}

# 環境の組。プレビューの表示設定（preview.VIEW）でも、試しに重ねる値の形式として使う。DungeonFloorMaster の floor/environment.py と揃える
PICTURE = Record({
	"texture": Name(ref="textures", doc="絵"),
	"bottom": number(0, -90, 200, "下端の高さ（m）。far なら地平からの角度（度）"),
	"top": number(8, -90, 200, "上端の高さ"),
	"repeat": integer(0, 0, 64, "1 周で繰り返す数。0 なら絵の縦横比から決め、90 度ごとに同じ絵にする"),
	"turn": number(0, -360, 360, "回す角度（度）"),
	"color": Color("#FFFFFF", "絵に掛ける色"),
	"haze": number(0, 0, 1, "フォグの色を重ねる割合"),
	"far": Flag(False, "山や雲など、はるか遠くの絵。高さを角度で指定する"),
})
AIR = {
	"light": record({
		"on": Flag(True),
		"kind": Choice(["point", "spot"], "point"),
		"color": Color("#FFDEA9"),
		"power": number(1.6, 0, 20, "明るさ"),
		"range": number(14, 0.5, 50, "届く距離の目安（m）"),
		"angle": number(38, 5, 80, "スポットの片側の角度（度）"),
		"offset": vector(3, -5, 5, [0.8, 0.9, 0.6], "視点から見た右、上、前への距離（m）"),
	}, "視点に付いて動く光源"),
	"ambient": record({"color": Color("#C8E0E0"), "power": number(0.38, 0, 5)}, "環境光"),
	"sun": record({
		"on": Flag(False, "太陽や月の光。天井のない場所にだけ当たる"),
		"color": Color("#FFF4DC"),
		"power": number(1, 0, 20, "明るさ"),
		"yaw": number(135, -360, 360, "光の来る方角（度）。0 が北、右回り"),
		"pitch": number(50, 0, 90, "高さの角度（度）"),
	}, "太陽と月"),
	"fog": record({"on": Flag(True), "color": Color("#000000"), "start": number(5, 0, 200), "end": number(27, 0.1, 500), "reach": number(1, 0.1, 3, "start と end に掛ける倍率")}, "フォグ"),
	"sky": record({
		"kind": Choice(["dark", "sky", "backdrop"], "dark", "天井のない場所の上側。dark は闇に溶け、sky は空を描く。backdrop は空と背景の絵を描き、遠くのものを絵に溶かす"),
		"top": Color("#0B1230"),
		"horizon": Color("#232B42"),
		"darkStart": number(3.5, 0, 50, "闇に溶け始める高さ（m）"),
		"darkEnd": number(10, 0.1, 100, "溶けきる高さ（m）"),
		"mist": number(0.4, 0, 1, "backdrop のとき、遠くのものと背景の絵に、フォグの色を重ねる割合"),
		"tint": Color("#FFFFFF", "背景の絵に掛ける色"),
		"layers": Sequence(PICTURE, 0, 4, [], "背景の絵。奥から順に並べる"),
	}, "天井のない場所の上側"),
	"tone": record({"saturation": number(1, 0, 3, "鮮やかさ"), "brightness": number(1, 0, 3), "contrast": number(1, 0, 3), "tint": Color("#FFFFFF", "画面全体に掛ける色")}, "画面全体の色味"),
}


def _partly(group):
	"""どの項目も省略でき、省いても補わない組。"""
	out = {}
	for key, field in group.fields.items():
		out[key] = copy.copy(field)
		out[key].default = OMIT
	return Record(out, OMIT, group.doc)


PARTLY = {k: _partly(v) for k, v in AIR.items()}
# 画面の演出の動かし方 → 省いた項目の値。動かし方ごとに、合う大きさや数が違う
MOTIONS = {
	"leaf": {"density": 30, "size": [0.025, 0.1], "speed": 1, "wind": 0.15, "color": "#FFFFFF", "glow": 0},
	"snow": {"density": 180, "size": [0.01, 0.055], "speed": 1, "wind": 0.1, "color": "#FFFFFF", "glow": 0},
	"spore": {"density": 50, "size": [0.03, 0.12], "speed": 1, "wind": 0.05, "color": "#FFFFFF", "glow": 1.2},
}
# 動かし方を変えたときに、合う値へ変える項目
SUITED = ("density", "size", "glow")
SCREEN = {
	"texture": Sequence(Name(ref="textures"), 1, 8, doc="降らせる絵。複数を混ぜられる"),
	"motion": Choice(tuple(MOTIONS), doc="動かし方。leaf は揺れながら落ち、snow はまっすぐ落ち、spore は漂って明滅する。省いた項目は、動かし方に合わせて補う"),
	"density": integer(OMIT, 1, 300, "画面の中に同時に見える数"),
	"size": vector(2, 0.001, 0.5, OMIT, "奥の粒と手前の粒の大きさ。画面の高さに対する割合"),
	"speed": number(OMIT, 0, 5, "速さの倍率"),
	"wind": number(OMIT, -3, 3, "横へ流れる強さ。負で左"),
	"color": Color(OMIT, "絵に掛ける色"),
	"glow": number(OMIT, 0, 5, "暗い所でも光って見える強さ"),
}
ENVIRONMENTS = 16
ENVIRONMENT = Record({
	"id": Name(doc="マップのデータから参照する名前。変えると、作成済みのマップが見つけられなくなる"),
	"name": Text("", "表示用の名前。空なら ID を出す", NAME_LIMIT, True),
	"memo": Text("", "説明。マップエディタの一覧で、マウスを重ねたときに出す", MEMO_LIMIT),
	"time": Choice(daytime.CHOICES, "custom", "時間帯。custom は、下の値をそのまま使う。clock は、ゲームの時刻に従う。ほかは、その時間帯の決まった値を重ねる"),
	**AIR,
	"times": record({t: Record(PARTLY, OMIT) for t in daytime.TIMES}, "時間帯ごとに変える値。時間帯の決まった値の上に重ねる"),
	"screen": Record(SCREEN, OMIT, "画面の最も手前に降らせる、葉、雪、胞子などの演出。項目ごとなければ、何も降らせない"),
})
# 環境を書いていないセットの一覧
FIRST = [{"id": "base", "name": "基本"}]

# {id}.set.json の一覧で、セットに含めるかを決める種類。質感（styles）は、使うテクスチャに付いてくるため、一覧に書かない
LISTED = ("textures", "parts", "animations", "particles")
SET = asset("dungeonSet", {
	"name": Text("", "表示用の名前。画面でセットを選ぶ一覧に出す。空なら ID を出す", NAME_LIMIT, True),
	"memo": Text("", "セットの説明。画面で、マウスを重ねたときに出す", MEMO_LIMIT, True),
	"assets": record({k: Sequence(Name(ref=k), 0, 4096, []) for k in LISTED}, "セットが参照しているもの。ここにないファイルは、フォルダにあっても使わない。dmm の new、delete、rename、import、include、exclude が書き換える。項目ごとなければ、フォルダにあるすべてを使う"),
	"cell": record({
		"size": number(5.0, 1, 20, "1 マスの大きさ"),
		"height": number(5.0, 1, 20, "天井高"),
	}),
	"preview": record({
		"walls": Sequence(Record({"part": part_ref("wall", REQUIRED), "weight": number(1, 0.01, 100)}), 0, 16, []),
		"doorWall": part_ref("doorWall"),
		"door": part_ref("door"),
		"pillar": part_ref("pillar"),
		"openingArch": part_ref("openingArch"),
		"floor": part_ref("floor"),
		"ceiling": part_ref("ceiling"),
		"objects": Sequence(part_ref("object", REQUIRED), 0, 16, []),
		**OPENINGS,
		**DECOR,
		**PARTICLES,
	}, "プレビューの初期割り当て"),
	"backdrops": Sequence(Name(ref="textures"), 0, 16, [], "屋外の背景に使う絵。パーツで使っていなくても書き出す"),
	"overlays": Sequence(Name(ref="textures"), 0, 32, [], "葉や雪など、画面の手前に降らせる絵。パーツで使っていなくても書き出す"),
	"environments": Sequence(ENVIRONMENT, 1, ENVIRONMENTS, FIRST, "環境。マップエディタで、フロアやマスごとに選んで使う。先頭が、選ばないときに使うもの。dmm environment で変える"),
}, False)

STYLE = asset("dungeonStyle", {
	"palette": Sequence(Record({"color": Color(), "weight": number(1, 0.01, 100)}), 1, 16, doc="石や板の色と割合"),
	"mortar": Color("#3A3422", "目地の色"),
	"paint": record({
		"stroke": number(0.11, 0, 1, "筆跡の濃さ"),
		"strokeAngle": number(OMIT, -180, 180, "筆跡の向き（度）。省略時は石ごとに変える"),
		"bleed": number(0.5, 0, 1, "石の中で別の色がにじむ量"),
		"smoothing": number(0.8, 0, 1, "塗り面のまとまり"),
		"temperature": number(0.022, 0, 0.2, "明部を暖色、暗部を寒色に寄せる量"),
		"valueJitter": number(0.1, 0, 0.5, "石ごとの明るさの差"),
		"hueJitter": number(0.015, 0, 0.2, "石ごとの色みの差"),
	}),
	"edge": record({
		"outline": number(0.016, 0, 0.1, "輪郭の暗さの幅（m）"),
		"rim": number(0.22, 0, 1, "輪郭の内側の明るさ"),
		"roughness": number(0.004, 0, 0.05, "輪郭の乱れ（m）"),
	}),
	"wear": record({
		"grime": Color("#8C9A80", "汚れの色"),
		"crackChance": number(0.04, 0, 1, "ひびが入る石の割合"),
	}),
	"moss": Record({
		"amount": number(0.16, 0, 1, "苔が覆う割合"),
		"mortarBias": number(0.9, 0, 3, "目地に生えやすくする度合い"),
		"bottomBias": number(0.35, -3, 3, "下側に生えやすくする度合い"),
		"dark": Color("#36431E"),
		"light": Color("#7C8C40"),
	}, OMIT, "省略すると苔は生えない"),
})

# 取り込める画像の形式
IMAGES = ("png", "jpg", "webp")

CORNER = vector(2, 0, 1, [0.25, 0.6], "角の丸みの範囲（短い辺の半分に対する割合）")

ALPHA = Choice(["clip", "blend"], "blend", "clip は縁で切り抜き、blend は半透明で重ねる")
CLIP = Choice(["clip", "blend"], "clip", "clip は縁で切り抜き、blend は半透明で重ねる")

TEXTURE = asset("dungeonTexture", {
	"style": Name(ref="styles"),
	"size": vector(2, 0.1, 20, [5.0, 5.0], "絵の幅と高さ（m）"),
	"pixels": Sequence(integer(low=16, high=4096), 2, 2, [512, 512], "出力する画像の幅と高さ（画素）。変えても絵柄は変わらない"),
	"paintPixels": Sequence(integer(low=16, high=4096), 2, 2, [1024, 1024], "絵を描くときの幅と高さ。pixels の整数倍。変えると絵柄も変わる"),
	"seed": integer(1, 0, 2 ** 31 - 1, "乱数の種"),
	"pattern": Union("kind", {
		"courses": {
			"rowHeight": number(0.4, 0.02, 20, "段の高さ（m）"),
			"rowJitter": number(0.3, 0, 0.9, "段の高さのばらつき"),
			"blockWidth": number(0.52, 0.02, 20, "石の幅（m）"),
			"widthJitter": number(0.45, 0, 0.9, "石の幅のばらつき"),
			"splitChance": number(0.16, 0, 1, "1 段を上下 2 つの石に分ける割合"),
			"warp": number(0.028, 0, 0.2, "石の形のゆがみ（m）"),
			"tilt": number(0.02, 0, 0.3, "石の傾き"),
			"gap": number(0.018, 0, 0.2, "目地の幅（m）"),
			"corner": CORNER,
		},
		"planks": {
			"plankWidth": number(0.25, 0.02, 5, "板の幅（m）"),
			"widthJitter": number(0.15, 0, 0.9),
			"warp": number(0.004, 0, 0.1),
			"gap": number(0.01, 0, 0.1),
			"corner": vector(2, 0, 1, [0.05, 0.1]),
		},
		"plain": {},
		"turf": {
			"count": integer(5200, 0, 40000, "草の葉の数"),
			"blade": number(0.24, 0.02, 3, "葉の長さ（m）"),
			"width": number(0.022, 0.002, 0.5, "葉の幅（m）"),
			"lean": number(0.5, 0, 1, "葉の向きの乱れ。0 なら、すべて絵の上を向く"),
			"soil": Color("#5A4630", "土の色"),
			"bare": number(0.12, 0, 1, "土が見える割合"),
			"clump": number(0.9, 0.05, 10, "土と草のかたまりの大きさ（m）"),
			"slope": number(0, 0, 3, "絵の下へ行くほど土を多くする度合い。0 でなければ、上下はつながらない"),
			"stones": integer(0, 0, 400, "小石の数"),
			"stone": Color("#8A8672", "小石の色"),
		},
		"image": {
			"format": Choice(IMAGES, doc="元の画像の形式。元の画像は textures/{名前}.source.{形式} に置く"),
			"hash": Text(doc="元の画像の照合値。dmm texture import が書く"),
			"seamless": Choice(["none", "x", "both"], "none", "継ぎ目をなくす向き。端どうしを重ねて混ぜるため、絵の端の 1 割が狭くなる。x は横だけ、both は上下も"),
		},
		"ornament": {
			"items": Sequence(Union("shape", {
				"circle": {"center": vector(2), "radius": number(low=0.005, high=20), "width": number(0.03, 0.002, 5, "線の太さ（m）。fill が true なら使わない"),
					"fill": Flag(False), "depth": number(0.01, -0.2, 0.2, "正は盛り上げ、負は彫り込み（m）")},
				"polygon": {"center": vector(2), "radius": number(low=0.005, high=20), "sides": integer(6, 3, 64), "rotation": number(0, -360, 360),
					"width": number(0.03, 0.002, 5), "fill": Flag(False), "depth": number(0.01, -0.2, 0.2)},
				"star": {"center": vector(2), "radius": number(low=0.005, high=20), "inner": number(0.5, 0.05, 0.95, "内側の頂点の半径の割合"), "points": integer(8, 3, 32),
					"rotation": number(0, -360, 360), "width": number(0.03, 0.002, 5), "fill": Flag(False), "depth": number(0.01, -0.2, 0.2)},
				"line": {"points": Sequence(vector(2), 2, 64), "width": number(0.03, 0.002, 5), "depth": number(0.01, -0.2, 0.2)},
			}), 1, 256),
		},
	}),
	"relief": record({
		"height": number(0.035, 0, 0.3, "石の出っ張り（m）"),
		"bevel": number(0.05, 0.001, 0.5, "縁の丸みの幅（m）"),
		"normalStrength": number(1.0, 0, 5, "法線マップの強さ"),
	}),
	"alpha": Union("shape", {
		"patch": {"mode": ALPHA, "amount": number(0.55, 0, 1, "覆う割合"), "clump": number(0.5, 0.02, 10, "かたまりの大きさ（m）"), "softness": number(0.12, 0.01, 1, "縁のなめらかさ")},
		"ornament": {"mode": ALPHA, "halo": number(0.0, 0, 1, "線の周りににじむ光の幅（m）")},
		"image": {"mode": CLIP},
		"tree": {"mode": CLIP, "form": Choice(["round", "cone"], "round", "round は丸い葉のかたまり、cone は針葉樹"), "height": number(0.96, 0.1, 1, "絵の高さに対する割合"), "trunk": Color("#5A4632", "幹の色"),
			"trunkWidth": number(0.32, 0.02, 5, "幹の太さ（m）"), "crown": number(1.5, 0.1, 10, "葉の広がりの半分（m）"), "bare": number(0.34, 0, 0.95, "葉のない高さの割合"), "clumps": integer(34, 1, 300, "葉のかたまりの数"),
			"clump": number(0.45, 0.02, 5, "葉のかたまりの大きさ（m）"), "leaf": number(0.12, 0.01, 2, "葉の大きさ（m）")},
		"bush": {"mode": CLIP, "clumps": integer(26, 1, 300, "葉のかたまりの数"), "clump": number(0.34, 0.02, 5, "葉のかたまりの大きさ（m）"), "leaf": number(0.1, 0.01, 2, "葉の大きさ（m）"),
			"berry": Color(OMIT, "実や花の色。省略すると付けない"), "berries": integer(14, 0, 300, "実や花の数")},
		"leaves": {"mode": CLIP, "clumps": integer(60, 1, 400, "葉のかたまりの数"), "clump": number(0.42, 0.02, 5, "葉のかたまりの大きさ（m）"), "leaf": number(0.12, 0.01, 2, "葉の大きさ（m）"),
			"drop": number(0.75, 0.1, 1, "垂れ下がる長さ。絵の高さに対する割合"), "branch": Color("#4A3A28", "枝の色")},
		"leaf": {"mode": CLIP, "form": Choice(["leaf", "petal"], "leaf", "leaf は葉脈と柄のある葉、petal は花びら"), "tone": Color("#7E9A3C", "主な色"), "tip": Color("#A8B054", "先の色"), "width": number(0.5, 0.1, 1, "幅。絵の幅に対する割合")},
		"mushroom": {"mode": CLIP, "count": integer(3, 1, 20, "本数"), "cap": Color("#B4472E", "かさの色"), "stem": Color("#E4D8B8", "軸の色"), "spots": Color(OMIT, "かさの斑点の色。省略すると付けない"), "size": number(0.5, 0.05, 1, "かさの幅。絵の幅に対する割合")},
		"blades": {"mode": Choice(["clip", "blend"], "clip"), "count": integer(24, 1, 200, "葉の数"), "width": number(0.05, 0.002, 2, "根元の幅（m）")},
		"flame": {"mode": ALPHA, "core": Color("#FFF3B8", "芯の色"), "edge": Color("#FF6A14", "縁の色"), "height": number(0.94, 0.1, 1, "絵の高さに対する割合"), "sway": number(0.22, 0, 0.5, "揺れの大きさ")},
		"puff": {"mode": ALPHA, "clump": number(0.3, 0.01, 10, "むらの大きさ（m）"), "ragged": number(0.5, 0, 1, "輪郭の乱れ"), "softness": number(0.6, 0.05, 1, "縁のなめらかさ")},
		"spark": {"mode": ALPHA, "core": Color("#FFF6D0", "芯の色"), "edge": Color("#FF8A2A", "縁の色"), "size": number(0.35, 0.02, 1, "芯の大きさ。絵の幅に対する割合")},
		"stream": {"mode": ALPHA, "core": Color("#F0FFFF", "芯の色"), "edge": Color("#2FB4E8", "縁の色"), "lines": integer(1, 1, 64, "横に並べる筋の数"), "width": number(0.3, 0.02, 1, "筋の太さ。筋の間隔に対する割合"),
			"pulses": integer(3, 1, 64, "1 本の筋を流れる光の数"), "length": number(0.3, 0.01, 1, "光の尾の長さ。絵の高さに対する割合"), "base": number(0.3, 0, 1, "光のない所の明るさ")},
		"treeline": {"mode": ALPHA, "rows": integer(3, 1, 6, "奥から手前へ重ねる列の数"), "count": integer(7, 1, 60, "1 列の木の数"), "height": number(0.96, 0.1, 1, "木の高さ。絵の高さに対する割合"),
			"trunk": Color("#4A3B2C", "幹の色"), "trunkWidth": number(0.5, 0.02, 5, "幹の太さ（m）"), "crown": number(1.7, 0.1, 10, "葉の広がりの半分（m）"), "bare": number(0.38, 0, 0.9, "葉のない高さの割合"),
			"bush": number(0.9, 0, 5, "足元の茂みの大きさ（m）。0 なら茂みなし"), "haze": Color("#9DB8A8", "奥の列を寄せる色")},
		"ridge": {"mode": ALPHA, "rows": integer(3, 1, 6, "重ねる山並みの数"), "height": number(0.9, 0.1, 1, "最も高い山の、絵の高さに対する割合"), "rugged": number(0.5, 0, 1, "尾根の険しさ"), "haze": Color("#B8CCD8", "奥の山と、ふもとを寄せる色")},
	}, OMIT, "絵の切り抜き。省略すると不透明。patch は苔やしみ、ornament は pattern の紋様の線、blades は草、tree、bush、leaves、mushroom は 1 本の木、低木、上から垂れる枝葉、キノコ（カメラを向く板に使う）、image は取り込んだ画像の透明な所、flame は炎、puff は煙や霧、spark は火の粉やほこり、stream は上へ流れる光の筋（上下と左右に継ぎ目なく並ぶ。パーツの flow と組み合わせる）、treeline と ridge は背景に使う森と山並み（左右に継ぎ目なく並ぶ）"),
	"adjust": Record({
		"brightness": number(1, 0, 4, "明るさ"),
		"contrast": number(1, 0, 4, "明暗の差"),
		"saturation": number(1, 0, 4, "鮮やかさ。0 で白黒"),
		"hue": number(0, -180, 180, "色相を回す角度（度）"),
		"tint": Color("#FFFFFF", "絵に掛ける色"),
	}, OMIT, "描いた絵や取り込んだ絵に重ねる、色の調整。元の画像は変えない。手直しは、調整の後に重ねる"),
	"glow": number(0, 0, 20, "光る明るさ。0 より大きければ、周りの光によらず、この明るさで表示する。変えても絵は変わらない"),
	"variants": Sequence(Record({
		"name": Name(doc="画像名は {テクスチャ名}_{この名前}"),
		"colorSeed": integer(OMIT, 0, 2 ** 31 - 1, "石の並びを変えない色違い"),
		"layoutSeed": integer(OMIT, 0, 2 ** 31 - 1, "石の並びも変える絵柄違い"),
	}), 0, 8, []),
})

LAYER = Choice(["color", "height"])
EDITS = Record({
	"type": Choice(["dungeonTextureEdits"]),
	"formatVersion": Choice([VERSION]),
	"texture": Name(ref="textures"),
	"variant": Name(OMIT, doc="色違い、絵柄違いに対する手直し"),
	"baseHash": Text(doc="石の並びを決める項目から求めた値"),
	"operations": Sequence(Union("op", {
		"setPixels": {"layer": LAYER, "x": integer(low=0, high=4095), "y": integer(low=0, high=4095),
			"rows": Sequence(Sequence(Cell(doc="色は #RRGGBB、高さは数値（m）、null は変更しない"), 1, 4096), 1, 4096)},
		"copyRect": {"layers": Sequence(LAYER, 1, 2), "from": Sequence(integer(low=0, high=4096), 4, 4, doc="x、y、幅、高さ"),
			"to": Sequence(integer(low=0, high=4095), 2, 2), "feather": integer(0, 0, 256)},
	}), 0),
})

TRIM = {"height": number(0.4, 0, 5), "depth": number(0.1, 0, 1)}
ARCH = {
	"halfWidth": number(1.35, 0.1, 10, "開口部の幅の半分"),
	"spring": number(2.1, 0, 20, "アーチが始まる高さ"),
	"rise": number(1.35, 0, 10, "アーチの高さ。0 なら角形"),
	"ringWidth": number(0.42, 0, 2, "石組みの縁の幅"),
	"ringDepth": number(0.07, 0, 1, "縁の出っ張り"),
	"segments": integer(14, 2, 64, "アーチの分割数"),
}
WALL = {
	"width": number(5.0, 0.5, 40),
	"height": number(5.0, 0.5, 40),
	"inset": number(0.25, 0, 2, "壁の表面を境界から内側へずらす量"),
	"base": Record(TRIM, {}, "腰石。height を 0 にすると付けない"),
	"cornice": Record({"height": number(0.4, 0, 5), "depth": number(0.12, 0, 1)}, {}, "天井際の縁石"),
}
PLACE = {
	"material": Name(),
	"position": vector(3, default=[0, 0, 0]),
	"rotation": vector(3, -360, 360, [0, 0, 0]),
	"uvRotation": Choice([0, 90], 0, "絵の向き（度）。90 で木目などを横向きにする"),
	"mirror": Choice(["x", "y", "z"], OMIT, "反対側にも置く軸"),
	"repeat": Union("kind", {
		"linear": {"count": integer(low=2, high=256), "step": vector(3)},
		"radial": {"count": integer(low=2, high=256), "axis": Choice(["x", "y", "z"], "y")},
	}, OMIT),
}
PRIMITIVE = Union("shape", {
	"box": {**PLACE, "size": vector(3, 0.001, 40), "bevel": number(0, 0, 5)},
	"lathe": {**PLACE, "profile": Sequence(vector(2), 2, 64, doc="半径と高さの組を、下から順に並べる"), "segments": integer(16, 3, 64)},
	"prism": {**PLACE, "points": Sequence(vector(2), 3, 64, doc="断面の頂点。反時計回り"), "depth": number(low=0.001, high=40)},
	"sweep": {**PLACE, "section": Sequence(vector(2), 3, 32, doc="断面の頂点。反時計回り"), "path": Sequence(vector(3), 2, 128), "closed": Flag(False)},
})
OPENING = Record({**ARCH, "halfWidth": number(1.15, 0.1, 10), "rise": number(1.15, 0, 10), "ringDepth": number(0.1, 0, 1)}, {})
STAIRS = {
	"size": number(5.0, 0.5, 40), "height": number(5.0, 0.5, 40, "上り下りする高さ"),
	"steps": integer(16, 2, 64, "段の数"), "landing": number(0.7, 0.05, 20, "奥の踊り場の奥行き。size より小さくする"),
	"inset": WALL["inset"], "base": WALL["base"], "cornice": WALL["cornice"], "opening": OPENING,
}
SHAPE = Union("generator", {
	"wall": {**WALL, "niche": Record({**ARCH, "depth": number(0.23, 0.01, 2)}, OMIT, "くぼんだアーチ")},
	"doorWall": {**WALL, "opening": OPENING},
	"doorLeaf": {"width": number(1.14, 0.1, 10), "thickness": number(0.1, 0.01, 1), "spring": number(2.1, 0, 20), "rise": number(1.15, 0, 10),
		"bands": Sequence(number(low=0, high=20), 0, 8, [0.45, 1.35, 2.2], "鉄の帯の高さ")},
	"portcullis": {"halfWidth": number(1.15, 0.1, 10), "height": number(3.2, 0.1, 20), "spacing": number(0.25, 0.05, 5), "bar": number(0.05, 0.005, 1)},
	"pillar": {"height": number(5.0, 0.5, 40), "radius": number(0.43, 0.05, 5), "base": number(0.6, 0.05, 5, "台座の幅の半分"), "impost": number(3.1, 0.1, 40, "受け石の高さ"), "segments": integer(16, 4, 64)},
	"openingArch": {"width": number(5.0, 0.5, 40), "height": number(5.0, 0.5, 40), "inset": number(0.25, 0, 2),
		**ARCH, "halfWidth": number(2.0, 0.1, 20), "spring": number(3.5, 0, 20), "rise": number(0.95, 0, 10), "ringWidth": number(0.36, 0, 2), "ringDepth": number(0.08, 0, 1)},
	"slab": {"size": number(5.0, 0.5, 40), "height": number(0.0, -20, 40, "面の高さ"), "facing": Choice(["up", "down"], "up")},
	"vault": {"size": number(5.0, 0.5, 40), "spring": number(4.0, 0, 40), "rise": number(1.0, 0.01, 20), "axis": Choice(["x", "z"], "z"), "segments": integer(16, 2, 64)},
	"side": {"width": number(5.0, 0.5, 40), "height": number(5.0, 0.5, 40, "床の高さから下へ伸ばす長さ"), "lip": number(0.4, 0, 5, "上端の縁石の高さ")},
	"stairsUp": STAIRS,
	"stairsDown": {**STAIRS, "rail": Record({"height": number(0.8, 0, 3), "width": number(0.65, 0, 2)}, {}, "左右の手すり。height を 0 にすると付けない")},
	"decal": {"width": number(2.0, 0.05, 20), "height": number(2.0, 0.05, 20)},
	"cards": {"width": number(0.8, 0.02, 10), "height": number(0.6, 0.02, 10), "count": integer(2, 1, 8, "向きを変えて重ねる板の数"), "lean": number(0, -60, 60, "外へ傾ける角度（度）"), "hang": Flag(False, "true なら上端の中央を原点とし、下へ垂らす"), "fit": Flag(False, "true なら、絵 1 枚を板の全体に合わせる。false なら、絵の大きさのまま貼る")},
	"trunk": {"height": number(6.5, 0.1, 40), "radius": number(0.5, 0.02, 5, "幹の半径"), "top": number(0.75, 0.05, 2, "上端の半径。radius に対する割合"), "flare": number(0.55, 0, 5, "根元の広がり（m）"),
		"flareHeight": number(1.1, 0.05, 10, "根元が広がり始める高さ"), "roots": integer(5, 0, 16, "根の数"), "twist": number(60, -720, 720, "上端までのねじれ（度）"), "bend": number(0.18, 0, 5, "幹の曲がり（m）"),
		"rough": number(0.05, 0, 1, "表面のでこぼこ（m）"), "segments": integer(16, 5, 64), "rings": integer(12, 2, 64, "高さの分割数"), "seed": integer(1, 0, 2 ** 31 - 1)},
	"mound": {"size": number(5.0, 0.5, 40), "height": number(0.0, -20, 20, "端の高さ"), "rise": number(0.35, 0, 10, "中央の盛り上がり（m）"), "rough": number(0.12, 0, 5, "でこぼこ（m）"), "segments": integer(8, 2, 64), "seed": integer(1, 0, 2 ** 31 - 1)},
	"bank": {"form": Choice(["straight", "round"], "straight", "straight は壁に使う土手、round は柱に使う、同じ断面を 1 周させた盛り土"), "width": number(5.0, 0.5, 40), "height": number(1.2, 0.1, 20), "depth": number(0.9, 0.05, 10, "境界から、すその先まで"),
		"rough": number(0.16, 0, 2, "すその出入り（m）。両端では 0 になる"), "segments": integer(14, 3, 128, "横（round では 1 周）の分割数"), "rings": integer(6, 2, 32, "高さの分割数"), "seed": integer(1, 0, 2 ** 31 - 1)},
	"primitives": {"items": Sequence(PRIMITIVE, 1, 256)},
}, OMIT)
# 生成方法ごとに必要な材質の枠。primitives は items の指定から求める
SLOTS = {
	"wall": ("wall", "trim"), "doorWall": ("wall", "trim"), "doorLeaf": ("wood", "iron"), "portcullis": ("iron",), "pillar": ("trim",),
	"openingArch": ("wall", "trim"), "slab": ("surface",), "vault": ("surface",),
	"side": ("wall", "trim"), "stairsUp": ("step", "wall", "trim", "dark"), "stairsDown": ("step", "wall", "trim", "dark"),
	"decal": ("surface",), "cards": ("surface",), "trunk": ("bark",), "mound": ("surface",), "bank": ("surface",),
}

LIGHTS = Sequence(Record({
	"name": Name(node=True, doc="アニメーションで指定する名前"),
	"position": vector(3, default=[0, 0, 0]),
	"color": Color("#FFB060"),
	"power": number(1.5, 0, 20, "強さ"),
	"range": number(9, 0.5, 40, "光が届く距離（m）"),
	"flicker": Record({"amount": number(0.25, 0, 1, "強さが変わる幅の割合"), "speed": number(6, 0.1, 60, "1 秒に変わる回数")}, OMIT, "揺らぎ"),
}), 0, 8, [], "点光源")

# 組み合わせの決まりは placing.py で調べる
PLACEMENT = Record({
	"on": Choice(["floor", "wall", "ceiling", "prop"], doc="付ける相手。床、壁、天井、ほかの置物"),
	"align": Choice(["center", "wall", "corner", "pillar"], OMIT, "床と天井での寄せ方。中央、壁際、部屋の隅、柱の位置（マスの角）。省略時は center"),
	"height": number(OMIT, 0, 20, "壁で、床から原点までの高さ（m）。省略時は 1.6"),
	"gap": number(OMIT, 0, 2, "壁の表面との間（m）。on が wall のときと、align が wall か corner のときに指定できる。省略時は 0"),
	"parent": Record({"part": Name(ref="parts", part_kind="object"), "mount": Name(doc="親の mounts の id")}, OMIT, "on が prop のときに必須。標準の親と、取り付け位置"),
}, OMIT, "どこへどう置くものか。object、decal、パーティクルに指定できる。省略時は、object は床の壁際、decal は壁、パーティクルは床の中央とみなす")

PART = asset("dungeonPart", {
	"kind": Choice(PART_KINDS),
	"placement": PLACEMENT,
	"shape": SHAPE,
	"materials": Mapping(Name(ref="textures"), {}, "材質の枠からテクスチャへの対応"),
	"assembly": Sequence(Record({
		"node": Name(node=True, doc="部品名。アニメーションの対象になる"),
		"part": Name(ref="parts"),
		"position": vector(3, default=[0, 0, 0]),
		"rotation": vector(3, -360, 360, [0, 0, 0]),
		"facing": Choice(["upright", "camera"], OMIT, "カメラを向く板にする。upright は縦の軸を保って向き、camera は上下にも向く。部品の原点を中心に回る。省略すると置いた向きのまま"),
		"sway": Record({"amount": number(0.08, 0, 5, "先端が動く幅（m）"), "cycle": number(4, 0.1, 60, "1 往復の秒数")}, OMIT, "風の揺れ。原点から離れた所ほど大きく傾ける。場所ごとにずれ、常に動く"),
	}), 1, 64, OMIT, "部品の組み合わせ。shape とは同時に使えない"),
	"flow": Mapping(vector(2, -20, 20, doc="絵の右と上へ動く速さ（m/秒）"), {}, "材質の枠から、絵が流れる速さへの対応。アニメーションの指定がなくても、常に流れる。shape を持つパーツだけに指定できる"),
	"animations": Sequence(Name(ref="animations"), 0, 32, []),
	"idle": Name(OMIT, ref="animations", doc="マップで何も指定しないときに再生する動き。animations のうち、loop が true のもの"),
	"side": Name(OMIT, ref="parts", part_kind="floorSide", doc="床の側面。穴の縁に、下へ並べる。省略した床は、下が見える床（橋）として扱う"),
	"openAbove": Flag(OMIT, "天井の上が見えるか。格子などで true にする"),
	"surface": number(OMIT, 0, 2, "境界から壁の表面までの距離（m）。壁と扉付き壁だけに指定できる。省略時は shape の inset"),
	"lights": LIGHTS,
	"mounts": Sequence(Record({
		"id": Name(doc="ID。マップのデータから参照する"),
		"name": Text("", "表示用の名前。マップエディタの「取り付け位置」に出す。空なら ID を出す", NAME_LIMIT, True),
		"memo": Text("", "説明。マップエディタで、名前にマウスを重ねたときに出す", MEMO_LIMIT),
		"position": vector(3, default=[0, 0, 0]),
	}), 0, 16, [], "ほかの置物を取り付ける位置。例: 松明の火の付け根"),
})

EASE = Choice(EASES, "Linear", "直前のキーからの補間")


def track(value, ease=True, **more):
	"""アニメーションの 1 つのトラック。ease のないものは、キーの時刻に切り替わる。"""
	return {"node": Name(node=True, doc="部品か点光源の名前"), **more,
		"keys": Sequence(Record({"time": number(low=0, high=600), "value": value, **({"ease": EASE} if ease else {})}), 1, 1024)}


ANIMATION = asset("dungeonAnimation", {
	"target": Name(ref="parts"),
	"action": Name(OMIT, doc="利用先で再生するときの短い名前。例: open、close。省略時は id と同じ"),
	"duration": number(low=0.01, high=600, doc="長さ（秒）"),
	"loop": Flag(False),
	"stagger": Flag(False, "場所ごとに開始をずらす。loop のときだけ指定できる"),
	"tracks": Sequence(Union("property", {
		"position": track(vector(3, -36000, 36000, doc="組み立て時の姿勢からの差（m）")),
		"rotation": track(vector(3, -36000, 36000, doc="組み立て時の姿勢からの差（度）")),
		"visible": track(Flag(), False),
		"material": track(Name(ref="textures"), False, slot=Name(doc="部品のパーツの、材質の枠")),
		"color": track(Color()),
		"power": track(number(low=0, high=20)),
	}), 1, 64),
	"events": Sequence(Record({"time": number(low=0, high=600), "name": Text()}), 0, 256, []),
})



def between(default, low, high, doc):
	"""粒子ごとに、間の値を選ぶもの。"""
	return vector(2, low, high, [default, default], f"{doc}。[小, 大] の間から、粒子ごとに選ぶ")


def curve(high, doc):
	return Sequence(vector(2, 0, high), 0, 32, [], f"{doc}。[寿命の割合, 値] を並べ、間は直線でつなぐ")


# 1 つの挙動で、同時に出せる粒子の数
CROWD = 256
EMITTER = Record({
	"name": Name(node=True),
	"textures": Sequence(Name(ref="textures"), 1, 16, doc="使う絵。alpha のあるテクスチャ"),
	"frames": Choice(["random", "life"], "random", "random は粒子ごとに 1 枚を選ぶ。life は寿命に沿って順に替える"),
	"blend": Choice(["alpha", "add"], "alpha", "alpha は重ねる（煙、霧）、add は光を足す（炎、火の粉）"),
	"facing": Choice(["camera", "upright", "velocity"], "camera", "camera は常に正面を向く。upright は縦の軸を保つ。velocity は絵の上を進む向きに合わせる"),
	"rate": number(10, 0.01, 1000, "1 秒あたりの発生数"),
	"position": vector(3, default=[0, 0, 0]),
	"shape": Union("kind", {
		"point": {},
		"sphere": {"radius": number(low=0, high=20)},
		"box": {"size": vector(3, 0, 40)},
	}, {"kind": "point"}, "発生する範囲"),
	"lifetime": between(1, 0.05, 30, "寿命（秒）"),
	"direction": vector(3, -1, 1, [0, 1, 0], "進む向き"),
	"spread": number(0, 0, 180, "向きからの広がり（度）"),
	"speed": between(0, 0, 50, "初速（m/秒）"),
	"gravity": vector(3, -50, 50, [0, 0, 0], "加速度（m/秒²）。風にも使う"),
	"drag": number(0, 0, 50, "減衰。大きいほど早く止まる"),
	"sway": Record({"amount": number(low=0, high=5, doc="寿命の終わりでの幅（m）"), "cycle": number(2, 0.1, 60, "1 往復の秒数")}, OMIT, "左右と前後の揺れ"),
	"size": between(0.3, 0.001, 20, "高さ（m）"),
	"aspect": number(1, 0.05, 20, "高さに対する幅の比"),
	"rotation": between(0, -360, 360, "始めの角度（度）"),
	"spin": between(0, -3600, 3600, "1 秒あたりの回転（度）"),
	"color": Color("#FFFFFF", "絵に掛ける色"),
	"sizeOverLife": curve(20, "大きさに掛ける値"),
	"colorOverLife": Sequence(Record({"time": number(low=0, high=1), "color": Color()}), 0, 32, [], "寿命に沿って、絵に掛ける色"),
	"opacityOverLife": curve(1, "不透明度"),
	"glow": number(0, 0, 20, "光る明るさ。0 なら、環境光と点光源を受ける"),
})
PARTICLE = asset("dungeonParticle", {
	"placement": PLACEMENT,
	"behaviors": Sequence(Record({
		"name": Name(doc="利用先で選ぶときの名前。例: burn"),
		"seed": integer(1, 0, 2 ** 31 - 1, "乱数の種"),
		"emitters": Sequence(EMITTER, 0, 16, []),
		"lights": LIGHTS,
	}), 1, 16, doc="挙動。先頭のものを、選ばないときに使う"),
})

# 種類 → (形式, フォルダ, 拡張子)
KINDS = {
	"styles": (STYLE, "styles", ".style.json"),
	"textures": (TEXTURE, "textures", ".texture.json"),
	"parts": (PART, "parts", ".part.json"),
	"animations": (ANIMATION, "animations", ".anim.json"),
	"particles": (PARTICLE, "particles", ".particle.json"),
}


def describe():
	"""AI に示す、全形式の項目、範囲、既定値。"""
	formats = {"sets": SET.describe(), **{k: v[0].describe() for k, v in KINDS.items()}, "edits": EDITS.describe()}
	return {"formatVersion": VERSION, "formats": formats, "slots": {k: list(v) for k, v in SLOTS.items()}}
