"""部品の説明（TIPS）を、マウスを重ねた瞬間に示す。

Qt 標準のツールチップは表示が遅れ、下の部品への操作も受け止める。そのため、マウスを妨げない専用の表示を使う。
仕組みは DungeonFloorMaster と同じで、説明の文は、このファイルに置く。
"""

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QAbstractButton, QAbstractItemView, QAbstractScrollArea, QAbstractSlider, QAbstractSpinBox, QApplication, QComboBox, QGroupBox, QLabel, QLineEdit, QPlainTextEdit, QScrollBar, QSplitterHandle, QTabBar, QWidget
from shiboken6 import isValid

SHOW_TIME, GAP = 12000, 3
CONTROLS = (QAbstractButton, QComboBox, QLineEdit, QAbstractSpinBox, QAbstractSlider)
# 部品の一部だけが説明の対象になるもの
PARTS = (QTabBar, QGroupBox, QSplitterHandle)
HIDING = {QEvent.Type.Leave, QEvent.Type.Hide, QEvent.Type.MouseButtonPress, QEvent.Type.Wheel, QEvent.Type.KeyPress}
CHANGING = {QEvent.Type.ToolTipChange, QEvent.Type.EnabledChange}
MOVING = {QEvent.Type.Enter, QEvent.Type.HoverMove, QEvent.Type.MouseMove}

# 説明の文。(説明, 使えないときの理由) とも書ける
SWITCH = "この説明の表示を切り替える"
MENUS = {
	"ファイル": "プロジェクトの選択、変更の保存と破棄", "プロジェクトを開く…": "最近開いたプロジェクトから選ぶ。新しく作ることもできる", "プロジェクトを保存": "履歴から戻した内容と、名前やプロパティの変更を、ファイルに保存する", "未保存の変更を破棄…": "最後に保存した内容に戻す",
	"バックアップ間隔": "保存していない変更を、異常終了に備えて残す間隔", "無し": "バックアップを残さない。プロジェクトを開いた直後に、バックアップを読み込むかも尋ねない",
	**{f"{minutes} 分": f"保存していない変更があれば、{minutes} 分ごとに残す" for minutes in (5, 10, 30, 60)},
	"表示": "画面の配色と、説明の表示", "ライトモード": "明るい配色にする", "ダークモード": "暗い配色にする", "TIPS を表示": SWITCH,
	"ヘルプ": "説明書、更新履歴、このソフトウェアの情報", "このソフトウェアについて": "版、制作、ライセンスを表示する", "マニュアル": "説明書を、ブラウザで開く", "リリースノート": "更新履歴を、ブラウザで開く", "プレビューの操作方法…": "キーとマウスの操作の一覧を開く",
}
START = {
	"新規にプロジェクトを作成する": "フォルダを作る場所を選び、プロジェクトの名前を決める",
	"リストに無い既存のプロジェクトフォルダを選ぶ": "プロジェクトのフォルダの中の *.dmm.json を選ぶ。開いたものは、次からリストに出る",
	"最後に開いたプロジェクトを自動で開く": "次の起動から、この画面を出さずに開く。この画面は「ファイル」の「プロジェクトを開く」でも出せる",
	"開く": ("選んだプロジェクトを開く（Enter）", "開けるプロジェクトを選んでいない"), "キャンセル": "何も変えずに閉じる（Esc）",
	"設定する": ("名前と説明を、直ちに保存する", "入力した内容に、使えないものがある"),
	"プロジェクト作成": ("フォルダと管理ファイルを作り、開く", "入力した内容に、使えないものがある"),
}
START_LIST = "最近開いたプロジェクト。ダブルクリックで開く。右クリックで、名前の設定やリストからの削除をする"
START_MORE = "このプロジェクトのメニューを開く。右クリックでも開ける"
PROJECT_FIELDS = {"name": "表示する名前。日本語も使える", "memo": "プロジェクトの説明。リストでマウスを重ねると表示する"}
NEW_FIELDS = {"folder": "作るフォルダの名前"}
BORDER = "ドラッグで幅を変える"
TABS = ("選んだパーツやテクスチャを、1 つずつ確認する", "パーツを並べた迷宮の中を歩いて確認する")
WINDOW = {
	"一覧": "左の一覧を表示する、隠す", "右側": "右の領域を表示する、隠す。「アセット」ではプロパティ、「プレビュー」では、フロア、パーツの割り当て、並べ方、視点の設定を出す", "履歴": "AI の作業の一覧を開く。変更前との比較と、前の状態への復元ができる", "比較を終える": "変更前と並べるのをやめて、今の状態だけを表示する",
	"設定…": "プレビューの縦横比と、カメラの縦の画角を決める", "表示距離をフォグに合わせる": "見える距離を、フォグの設定に合わせて自動で決める。外すと、右のつまみで決められる",
	"瞬時に動く": "移動と旋回と、扉の開閉の途中の動きを省く", "アニメーション停止": "炎や草、パーティクルなどの動きを止める", "プレビューの操作方法": "キーとマウスの操作の一覧を開く",
	"強制解除": "AI の作業中の表示を解除する。AI が止まっているときに使う", "解除する": "表示を解除して、操作できるようにする。AI の作業が続いていれば、次の変更で止まる", "やめる": "解除せずに、AI の作業が終わるのを待つ",
}
CLOSENESS = "プレビューの倍率。100%～1000%。マウスのある所を中心に、ホイールで変える。100% から下へ回すと、カメラを 5m まで後ろへ下げる。ホイールのクリックで、どちらも戻る"
WHOLE = "表示範囲いっぱいに描く。外すと、決めた縦横比で中央に描き、余った所を黒くする。縦横比と画角は「設定」で決める"
AIR = "プレビューで使う環境。内容は、左の一覧で「パーツ」の「環境」を選ぶと変えられる"
CLOCK = ("プレビューの時刻。ゲームの時刻に従う環境の見え方を確かめる", "この環境は、ゲームの時刻に従わない")
DISTANCE = ("プレビューで見える距離（m）", "「表示距離をフォグに合わせる」を外すと使える")
PREVIEW = {"決定": "入力した値を使う", "やめる": "何も変えずに閉じる（Esc）", "既定の値": "1920×1080、60 度に戻す。「決定」を押すまでは反映しない"}
PREVIEW_FIELDS = {"wide": "想定する画面の幅。縦横比を決めるために使う", "tall": "想定する画面の高さ。縦横比を決めるために使う", "angle": "カメラの縦の画角。大きいほど、広い範囲が小さく見える"}
ASSETS = {
	"sets": "表示するパーツセット", "more": "パーツセットの追加、名前と説明の変更、削除",
	"join": ("ファイルを選んで、このパーツセットに加える。ほかの場所のファイルは、使っているテクスチャなどと一緒に複製する。除外したものも、ここで戻せる", "パーツセットがない"),
	"kind": "一覧に表示する種類。「パーツ」を選ぶと、下のタブで、壁や床などに絞り込むことと、環境の編集ができる", "search": "ID、名前、説明、制作用の説明のどれかに、入力した言葉を含むものだけを表示する。空白で区切ると、すべてを含むものに絞る",
	"items": "選ぶと、アセット表示に出す。右クリックで、迷宮で使うことと、パーツセットからの除外ができる",
}
CLEAR = "検索の言葉を消す"
GROUPS = {
	"すべて": "すべてのパーツを表示する", "壁": "壁、扉用の壁、扉、通路のアーチだけを表示する", "床": "床、床の側面、床に重ねる模様だけを表示する", "天井": "天井だけを表示する", "柱": "柱だけを表示する",
	"階段": "上り階段と下り階段だけを表示する", "置物": "置物だけを表示する", "環境": "パーツの代わりに、パーツセットの環境（光、フォグ、空、色味、画面の演出）を表示する。マップエディタで選んで使う",
}
SEE = {"「更新」の印をすべて消す": "一覧に見えているものを、すべて確認済みにする。絞り込みで隠れているものの印は残す"}
ASSET_MENU = {
	"試しに置く": "プレビューの、今の視点から見える所に 1 つだけ置く。見える場所がなければ、視点を動かす。パーツと割り当ては変わらない",
	"迷宮で使う": "同じ種類の枠に割り当てて、プレビュー表示に切り替える。今のフロアのタイプに置く場所がなければ、場所のあるタイプに変える",
	"パーツセットから除外": "このパーツセットで使わないようにする。ファイルは残り、「パーツを追加」で戻せる。保存するまで、ファイルは変わらない",
}
SET_MENU = {
	"パーツセットを追加…": "空のパーツセットを作る", "名前と説明を変更…": "一覧に出す名前と、説明を変える。保存するまで、ファイルは変わらない",
	"パーツセットを削除…": "確認してから、assets と output のフォルダを削除する",
}
SET_BUTTONS = {
	"追加する": ("フォルダと {id}.set.json を、直ちに作る", "入力した内容に、使えないものがある"), "変更する": ("未保存の変更にする", "入力した内容に、使えないものがある"),
	"キャンセル": "何も変えずに閉じる（Esc）",
}
SET_FIELDS = {
	"id": "フォルダの名前になる。半角の英小文字、数字、アンダースコアを使い、英小文字で始める。後から変えられない",
	"name": "パーツセットを選ぶ一覧に出す名前。日本語も使える。空なら ID を出す", "memo": "パーツセットの説明。一覧でマウスを重ねると表示する",
}
VIEW = {
	"法線マップ": "細かな凹凸の陰影を付ける", "格子": "床の高さに、1 m ごとの格子を表示する", "線画": "三角形の分かれ方を線で示す", "くっきり": "テクスチャの画素の形を残す。外すと、なめらかにする",
	"取り付け位置": "ほかの置物を取り付ける位置を、印と名前で示す",
	"書き出したモデルを表示": "output フォルダに書き出したモデルを読み直して表示する", "動かす": "流れる絵、炎、草などの動きを再生する、止める", "向きを戻す": "回転、拡大、移動を、はじめの状態に戻す。表示の上でホイールをクリックしても戻る",
	"2×2 に並べる": "縦横に 2 枚ずつ並べて、継ぎ目を確認する", "大きさを戻す": "拡大と移動を、はじめの状態に戻す",
}
LABELS = {
	"name": "一覧に出す名前。パーツとパーティクルは、マップエディタ（DungeonFloorMaster）の一覧にも出す。空なら、薄く示した ID を出す。ID は変わらない",
	"memo": "一覧で、マウスを止めたときに、ID と一緒に出す文。改行もできる",
}
# プロパティの項目 → 説明
PROPERTIES = {
	"description": "作り方の説明。一覧の検索に使い、AI も作業のときに参照する",
	"idle": "マップで何も指定しないときに、繰り返し再生する動き", "surface": "マスの境界から壁の表面までの距離。壁に付ける置物の位置を決めるために使う。モデルの形は変わらない",
	"openAbove": "格子や枝など、上が見える天井なら選ぶ", "flow": "絵が動く速さ。負の値にすると、逆へ流れる",
	"mount.id": "マップのデータから参照する名前。英小文字で始まる英小文字、数字、アンダースコアを使う。変えると、この位置に取り付けた作成済みのマップの置物が、位置を見つけられなくなる",
	"mount.name": "マップエディタの「取り付け位置」に出す名前。空なら ID を出す", "mount.memo": "マップエディタで、名前にマウスを重ねたときに出す文",
	"mount.position": "パーツの原点からの位置。変えると、中央の表示の印も動く", "mount.delete": "この取り付け位置をなくす。ここに置物を取り付けた作成済みのマップでは、位置が見つからなくなる",
	"mount.add": ("松明の火の付け根のような、ほかの置物を取り付ける位置を加える。原点に置くので、位置を決める", "取り付け位置は 16 個まで"),
	"light.color": "点光源の色", "light.power": "点光源の強さ", "light.range": "光が届く距離。この距離で暗くなりきる", "light.position": "パーツの原点からの、点光源の位置",
	"glow": "暗い所でも光って見える明るさ。0 なら光らない。絵は変わらない",
	"loop": "終わりまで再生したら、始めに戻って続ける", "stagger": "同じパーツを並べたときに、動きが揃わないようにする",
}
PLACEMENT = {
	"on": "どこに付けるものか。「試しに置く」で置く場所と、AI が確認の画像を作るときの場所に使う", "align": "マスの中央、壁際、部屋の隅、柱の位置のどこに置くか",
	"height": "床から、壁に付ける点までの高さ", "gap": "壁の表面との間。0 なら、壁に触れる", "parent": "付ける置物と、その取り付け位置。「試しに置く」では、一緒に置く",
}
TRIAL = {
	"視点の前へ": "今の視点から見える所に、置き直す。動かした位置と向きは、元に戻る", "片付ける": "試しに置いたものをなくす。パーツは変わらない",
	"置き方に反映": ("今の付ける相手、高さ、壁との間を、パーツの「置き方」にする。保存するまで、ファイルは変わらない。マスの中での細かな位置と向きは含めない", "パーツの「置き方」と同じか、変更前との比較中"),
}
TRIAL_FIELDS = {
	"on": "試しに付ける相手を変える。「置き方に反映」を押すまで、パーツは変わらない", "turn": "付けた面の上での向き。置き方で決まる向きからの角度",
}
TRIAL_OFFSET = ("置き方で決まる場所からの、右への距離。負で左。プレビューでは、左ドラッグで動かせる", "置き方で決まる場所からの、上への距離。負で下", "置き方で決まる場所からの、壁から離れる向きへの距離。負で、壁へ近づく")
VIEW_FIELDS = {
	"layer": "テクスチャの、どの成分を見るか", "variant": "絵柄違いを選ぶ", "play": "アニメーションを再生する、止める", "time": "ドラッグで、アニメーションの時刻を変える",
	"behavior": "パーティクルの挙動を選ぶ", "shade": "パーティクルの後ろの明るさ。見えにくいときに変える",
}
# 表示設定の項目 → 説明
VALUES = {
	"light.on": "視点に付いて動く光源を点ける", "light.kind": "ポイントは全方向、スポットは前だけを照らす", "light.color": "光源の色", "light.power": "光源の明るさ", "light.range": "光源の光が届く距離",
	"light.angle": "スポットで照らす広さ。ポイントでは使わない", "light.offset": ("視点から光源までの、右への距離。負で左", "視点から光源までの、上への距離。負で下", "視点から光源までの、前への距離。負で後ろ"),
	"ambient.color": "光源が届かない所にも当たる光の色", "ambient.power": "光源が届かない所にも当たる光の強さ",
	"sun.on": "天井のないマスに、太陽か月の光を当てる", "sun.color": "太陽と月の光の色", "sun.power": "太陽と月の光の強さ", "sun.yaw": "光が来る方角", "sun.pitch": "光が来る高さ。0 で地平、90 で真上",
	"fog.on": "遠くを、フォグの色に溶け込ませる", "fog.color": "遠くが溶け込む色", "fog.start": "フォグが掛かり始める距離", "fog.end": "フォグの色だけになる距離", "fog.reach": "始まる距離と消える距離に、まとめて掛ける倍率",
	"sky.kind": "天井のないマップで、壁の上に見えるもの", "sky.darkStart": "壁が暗くなり始める高さ。「闇に溶ける」で使う", "sky.darkEnd": "壁が真っ暗になる高さ。「闇に溶ける」で使う",
	"sky.top": "空の、真上の色", "sky.horizon": "空の、地平の近くの色", "sky.mist": "遠くのものと背景の絵に、フォグの色を重ねる濃さ。「空と背景の絵」で使う", "sky.tint": "背景の絵の色に掛け合わせる色。白で元のまま",
	"tone.saturation": "画面全体の彩度。1 で元のまま、0 で白黒", "tone.brightness": "画面全体の明るさ。1 で元のまま", "tone.contrast": "画面全体のコントラスト。1 で元のまま", "tone.tint": "画面全体に掛け合わせる色。白で元のまま",
	"texture.sharp": "迷宮のテクスチャの画素の形を残す。外すと、なめらかにする", "texture.normal": "迷宮のパーツに、細かな凹凸の陰影を付ける",
	"screen.motion": "絵の動き方。変えると、見える数、大きさ、光らせる強さも、その動きに合う値になる", "screen.density": "画面の中に同時に見える数",
	"screen.size": ("奥を流れる粒の大きさ。画面の高さに対する割合", "手前を流れる粒の大きさ。画面の高さに対する割合"), "screen.speed": "落ちる速さと漂う速さの倍率", "screen.wind": "横へ流れる強さ",
	"screen.color": "絵の色に掛け合わせる色。白で元のまま", "screen.glow": "暗い所でも光って見える強さ。0 なら、周りの明るさに従う",
	"map": "確認用のフロアの種類。変えると、入口に戻る", "layout.ceiling": "天井を張るか", "layout.tiers": "天井のない所で、壁を積む段数", "layout.doorsOpen": "フロアのすべての扉を、開いた状態にする",
	"layout.pillars": "柱を置く角。必要な角には、どれを選んでも置く", "layout.pillarRatio": "「不規則に混ぜる」で、必要のない角に柱を置く割合", "layout.seed": "不規則な並びを決める番号。同じ番号なら、同じ並びになる", "layout.variants": "壁や床に、絵柄違いのテクスチャを混ぜる",
	"camera.height": "床から目までの高さ", "camera.back": "マスの中央から、視点を後ろへ下げる距離", "camera.fov": "カメラの縦の画角。大きいほど、広い範囲が小さく見える",
}
ENVIRONMENTS = {
	"追加…": ("既定の値の環境を、一覧の終わりに加える", "環境は 16 個まで"), "複製…": ("選んでいる環境と同じ値の環境を、一覧の終わりに加える", "環境は 16 個まで"), "削除": ("選んでいる環境を消す。使っている作成済みのマップでは、環境が見つからなくなる", "最後の 1 つは消せない"),
	"前へ": ("一覧の並びを 1 つ前にする。先頭は、新しいフロアの基本の環境になる", "先頭にある"), "後へ": ("一覧の並びを 1 つ後にする", "終わりにある"), "既定値に戻す": "ID、名前、説明を残して、ほかの値をすべて既定に戻す",
}
ENVIRONMENT_FIELDS = {
	"chooser": "編集する環境。プレビューにも使う", "name": "マップエディタの一覧に出す名前。空なら ID を出す", "id": "マップのデータから参照する名前。英小文字で始まる英小文字、数字、アンダースコアを使う。変えると、使っている作成済みのマップが、環境を見つけられなくなる",
	"memo": "マップエディタの一覧で、マウスを重ねたときに出す文", "time": "カスタムと「ゲームの時刻に従う」以外では、光、フォグ、空、色味に、その時間帯の決まった値を重ねる",
	"part": "時間帯を選ぶと、下の欄で、その時間帯だけの値を変えられる。プレビューの時刻も合わせる", "fall": "葉、雪、胞子などを、画面の最も手前に降らせる。壁やフォグによらず見える", "falling": "降らせる絵。印を付けたものを混ぜる。8 種類まで",
}
RESTORE = ("この項目を、はじめの値に戻す", "この項目は、変えていない")
LAYERS = {"絵を追加": "背景の絵を、手前に加える。4 枚まで", "絵の設定…": "選んでいる絵の、高さや向きなどを変える", "奥へ": "選んでいる絵を、1 つ奥へ移す", "絵を外す": "選んでいる絵を、背景から外す"}
LAYER_LIST = "背景に描く絵。上にあるものほど奥になる。ダブルクリックで設定を開く"
LAYER = {
	"texture": "背景に使うテクスチャ", "bottom": "絵の下端の高さ（m）。遠景なら、地平からの角度（度）", "top": "絵の上端の高さ（m）。遠景なら、地平からの角度（度）", "repeat": "周りを 1 周する間に、絵を繰り返す数。0 なら、絵の縦横比から決める",
	"turn": "絵を横に回す角度（度）", "color": "絵の色に掛け合わせる色。白で元のまま", "haze": "絵にフォグの色を重ねる割合", "far": "山や雲など、はるか遠くの絵にする",
}
DIALOG = {"決定": "この設定を使う", "やめる": "何も変えずに閉じる（Esc）"}
USE = "{}の枠に使うものを選ぶ。初期値は、パーツセットで決めたもの"
USE_RESET = {"セットの初期割り当てに戻す": "すべての割り当てを、パーツセットで決めたものに戻す"}
WALLS = "迷宮に使う壁。複数を選ぶと、割合に従って不規則に混ぜる"
WALL, RATE = "この壁を使う。最後の 1 つは外せない", "この壁を混ぜる割合。ほかの壁との比で決まる"
OBJECTS = "迷宮に置くオブジェクト。印を付けたものを使う"
HISTORY = {
	"変更前と比べる": ("選んだ作業の前と今を、左右に並べて表示する", "一覧から作業を選ぶと使える"),
	"この作業の前に戻す": ("選んだ作業と、それより新しい作業を取り消す。押すと、確認の画面を出す。保存するまで、ファイルは変わらない", "一覧から作業を選ぶと使える"),
}
HISTORY_DIALOG = {"閉じる": "履歴を閉じる（Esc）。比較の表示は、そのまま残る"}
HISTORY_LIST = "新しい順の作業の一覧。まだ保存していない変更は「未保存」と示す。比べたい所か、戻したい所を選ぶ"


class Tips(QObject):
	"""すべての画面で共通の説明表示。"""

	enabled = True
	_shared = None

	def __init__(self, parent):
		super().__init__(parent)
		self.target = self.label = self.part = None
		self.timer = QTimer(self, singleShot=True, interval=SHOW_TIME, timeout=self.hide)
		QApplication.instance().applicationStateChanged.connect(lambda state: None if state == Qt.ApplicationState.ApplicationActive else self.hide())

	@classmethod
	def shared(cls):
		if cls._shared is None or not isValid(cls._shared):
			cls._shared = cls(QApplication.instance())
		return cls._shared

	@classmethod
	def set_enabled(cls, on):
		cls.enabled = on
		if not on:
			cls.shared().hide()

	def eventFilter(self, target, event):
		kind = event.type()
		if kind == QEvent.Type.ToolTip:
			wide = target.parent() if target.property("tipsInner") else target
			if is_wide(wide):
				self.show(wide, item_message(wide, event.globalPos()), QRect(event.globalPos(), QSize(1, 16)))
			# 標準の表示は、どの部品でも使わない
			return True
		if isinstance(target, PARTS):
			if kind in MOVING:
				self._follow(target, event.position().toPoint())
			elif kind in HIDING and target is self.target:
				self.hide()
		elif kind == QEvent.Type.Enter:
			if not is_wide(target) and not target.property("tipsInner"):
				self.show(target, message(target))
		elif self.target is not None and (target is self.target or target.property("tipsInner") and target.parent() is self.target):
			if kind in HIDING or kind == QEvent.Type.HoverMove and is_wide(self.target):
				self.hide()
			elif kind in CHANGING and target is self.target:
				self.show(target, message(target))
		return False

	def _follow(self, target, pos):
		"""部品の中の、マウスのある部分に合わせる。"""
		text, rect = part_of(target, pos)
		if not text:
			if target is self.target:
				self.hide()
		elif (target, text) != (self.target, self.part):
			self.show(target, text, QRect(target.mapToGlobal(rect.topLeft()), rect.size()))
			self.part = text if self.target is target else None

	def show(self, target, text, rect=None, side=False):
		"""rect は、説明を添える画面上の四角。side なら右に、ほかは下に出す。"""
		self.hide()
		# ほかのアプリの使用中に出すと、Windows が主画面をダイアログの手前へ移してしまう
		if not Tips.enabled or not text or not active():
			return
		rect = rect or QRect(target.mapToGlobal(QPoint(0, 0)), target.size())
		label = label_of(target.window())
		label.setMinimumSize(0, 0)
		label.setText(text)
		label.adjustSize()
		area, size = target.screen().availableGeometry(), label.size()
		if side:
			x, y = rect.right() + GAP, rect.top()
			if x + size.width() > area.right():
				x = rect.left() - size.width() - GAP
		else:
			x, y = rect.left(), rect.bottom() + GAP
			if y + size.height() > area.bottom():
				y = rect.top() - size.height() - GAP
		label.move(max(area.left(), min(x, area.right() - size.width())), max(area.top(), min(y, area.bottom() - size.height())))
		label.show()
		label.raise_()
		self.target, self.label = target, label
		self.timer.start()

	def hide(self):
		# ダイアログごと消えた場合は、表示も先に消えている
		if self.label is not None and isValid(self.label):
			self.label.hide()
		self.target = self.label = self.part = None
		self.timer.stop()

	def hover_menu(self, menu, action):
		"""メニューの項目の説明を、メニューの横に出す。"""
		rect = menu.actionGeometry(action)
		self.show(menu, action_message(action), QRect(menu.mapToGlobal(QPoint(0, rect.y())), QSize(menu.width(), rect.height())), True)

	def hover_bar(self, bar, action):
		"""メニューを開いていない間だけ、メニューの名前の説明を出す。"""
		if any(a.menu() and a.menu().isVisible() for a in bar.actions()):
			return
		rect = bar.actionGeometry(action)
		self.show(bar, action_message(action), QRect(bar.mapToGlobal(rect.topLeft()), rect.size()))


def active():
	return QGuiApplication.applicationState() == Qt.ApplicationState.ApplicationActive


def is_wide(widget):
	"""一覧など、重ねてすぐに出すと操作の邪魔になる広い部品。マウスが止まったときに出す。"""
	return isinstance(widget, (QAbstractScrollArea, QPlainTextEdit))


def label_of(window):
	"""画面ごとの表示。画面と一緒に消えるよう、画面の子にする。"""
	label = window.findChild(QLabel, "tips", Qt.FindChildOption.FindDirectChildrenOnly)
	if label is None:
		kind = Qt.WindowType
		label = QLabel(window, kind.ToolTip | kind.WindowTransparentForInput | kind.WindowDoesNotAcceptFocus)
		label.setObjectName("tips")
		label.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
		label.setTextFormat(Qt.TextFormat.PlainText)
		label.setStyleSheet("background: #34373C; color: #F0F0F0; border: 1px solid #FFB000; padding: 5px 8px; font-size: 12px; font-weight: normal;")
	return label


def part_of(widget, pos):
	"""(説明, 部品の中の四角)。"""
	if isinstance(widget, QTabBar):
		i = widget.tabAt(pos)
		return (widget.tabToolTip(i), widget.tabRect(i)) if i >= 0 else ("", QRect())
	if isinstance(widget, QSplitterHandle):
		# 境目は長いため、マウスの近くに出す
		return widget.toolTip(), QRect(pos + QPoint(10, 0), QSize(1, 12))
	title = QRect(0, 0, widget.width(), widget.fontMetrics().height() + 8)
	return (message(widget), title) if title.contains(pos) else ("", QRect())


def message(widget):
	"""説明に、入力できる範囲と、使えない理由を、当てはまる場合だけ添える。"""
	lines = [widget.toolTip()]
	if not lines[0]:
		return ""
	if isinstance(widget, QAbstractSpinBox):
		lines.append(f"入力できる範囲: {widget.minimum():.10g}～{widget.maximum():.10g}")
	if not widget.isEnabled():
		reason = widget.property("tipsReason")
		if reason:
			lines.append(f"今は使えません: {reason}")
	return "\n".join(lines)


def item_message(widget, pos):
	"""一覧では、マウスのある項目そのものの説明を優先する。"""
	if isinstance(widget, QAbstractItemView):
		text = widget.indexAt(widget.viewport().mapFromGlobal(pos)).data(Qt.ItemDataRole.ToolTipRole)
		if text:
			return text
	return message(widget)


def action_message(action):
	"""メニューの項目の説明とショートカットキー。説明を付けていない項目は空とする。"""
	text = action.toolTip()
	# Qt は、説明がなければ項目名を返す
	if text == action.text().replace("&", "").removesuffix("…"):
		return ""
	if not action.shortcut().isEmpty():
		text += f"（{action.shortcut().toString()}）"
	return text


def put(widget, entry):
	"""部品に説明を付ける。"""
	text, reason = entry if isinstance(entry, tuple) else (entry, "")
	widget.setToolTip(text)
	widget.setProperty("tipsReason", reason)
	watch(widget)


def watch(widget):
	tips = Tips.shared()
	if isinstance(widget, PARTS):
		widget.setAttribute(Qt.WidgetAttribute.WA_Hover)
	widget.installEventFilter(tips)
	if is_wide(widget):
		# 一覧の中身へのマウスの操作でも、消せるようにする
		inner = widget.viewport()
		inner.setProperty("tipsInner", True)
		inner.setAttribute(Qt.WidgetAttribute.WA_Hover)
		inner.installEventFilter(tips)


def describe(root, table=None, owner=None, fields=None):
	"""root の中のボタンに、文字が一致する説明を付ける。fields は、owner の属性の名前 → 説明。"""
	table = table or {}
	for button in root.findChildren(QAbstractButton):
		if button.text() in table:
			put(button, table[button.text()])
	for name, entry in (fields or {}).items():
		put(getattr(owner or root, name), entry)


def describe_tabs(bar, texts):
	for i, text in enumerate(texts):
		bar.setTabToolTip(i, text)
	watch(bar)


def describe_menu(menu, table=None):
	"""項目に説明を付け、マウスを重ねた瞬間に示す。"""
	for action in menu.actions():
		if (table or {}).get(action.text()):
			action.setToolTip(table[action.text()])
		if action.menu():
			describe_menu(action.menu(), table)
	tips = Tips.shared()
	menu.installEventFilter(tips)
	menu.hovered.connect(lambda action: tips.hover_menu(menu, action))
	menu.aboutToHide.connect(tips.hide)


def missing(root):
	"""説明のない部品。Qt が内部で作る、名前のない部品は除く。試験で使う。"""
	found = []
	for w in root.findChildren(QWidget):
		if not isinstance(w, CONTROLS) or isinstance(w, QScrollBar) or w.toolTip():
			continue
		names = [p.objectName() for p in (w, w.parent()) if p]
		if any(n.startswith(("qt_", "Scroll")) for n in names) or type(w) is QAbstractButton or isinstance(w.parent(), (QComboBox, QAbstractSpinBox)):
			continue
		found.append((type(w).__name__, w.text() if hasattr(w, "text") else "", type(w.parent()).__name__))
	return found
