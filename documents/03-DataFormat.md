# 03 データ形式

状態: 確定（2026-12-19 に利用者が承認）。対応する要件は M02～M13、T01～T12、G11、G12、W06、V01～V08。

## 1. フォルダ構成

関連するパーツとテクスチャを「セット」にまとめる。例: `stone_ruins`（石の遺跡）。次は、プロジェクトのフォルダの中を示す。見本は `Samples/DungeonModel` にある。

```text
{フォルダ名}.dmm.json					プロジェクトの管理ファイル。名前、説明、最後に保存した日時
assets/{セット名}/
	{セット名}.set.json					セットの名前とメモ、参照しているものの一覧、プレビューの初期割り当て
	styles/{様式名}.style.json			質感と配色
	textures/{名前}.texture.json		石の並びなどのレシピ
	textures/{名前}.edits.json			ドット単位の手直し（ある場合だけ）
	parts/{名前}.part.json				形状
	animations/{名前}.anim.json			扉の開閉など
	particles/{名前}.particle.json		炎、煙、霧など（[10](10-Particle.md)）
	generated/							生成した画像。レシピから作り直せるため、Git の対象外
output/{セット名}/
	Models/{種類}/Meshs/{名前}.mesh.json
	Models/{種類}/Textures/{名前}_color.png、{名前}_normal.png
	Models/{種類}/Animations/{名前}.anim.json
	Models/Particle/{名前}.particle.json
	parts.json							利用先とマップエディタ向けの一覧
.DungeonModelMaster/					作業状態、履歴、個人用の表示設定。Git の対象外
```

`.DungeonModelMaster/` は、2026-12-26 より前の版では `.dmm/` だった。`.dmm/` だけがあるプロジェクトは、開くかコマンドの対象にしたときに、中身ごと名前を変える。以前の版の画面で開いている間は変えられないため、エラー `state_busy` で止める。

マップエディタは `output/` を直接読む。利用先へは `export --to` で渡し、そのときにモデルを FBX（`{名前}.fbx`）に変える。ほかのファイルは同じものを渡す。階段は `Object`、穴の側面は `Floor` に置く。`{種類}` は `Wall`、`Door`、`Pole`、`Floor`、`Ceiling`、`Object` とし、DBX_Client に用意されたフォルダ名に合わせる。

### セット（{セット名}.set.json）

ファイルだけを見ても、どのセットのものかが分かるようにする（2026-12-26 に利用者が決定）。以前の版の `set.json` は、画面で開くか、コマンドの対象にしたときに、この名前に変える。以前の履歴の `set.json` も、今の名前として扱う。

```json
{
	"type": "dungeonSet",
	"formatVersion": 1,
	"id": "ice_cave",
	"name": "氷の洞窟",
	"memo": "青白い氷の壁と、霜の降りた床",
	"assets": {
		"textures": [ "wall_ice" ],
		"parts": [ "wall_plain" ],
		"animations": [],
		"particles": []
	}
}
```

- `id` はフォルダの名前と同じとし、作成後は変えられない。`name`（64 文字まで）は一覧に出す名前、`memo`（1000 文字まで）は説明とする。どちらも省ける。
- `environments` は、環境の一覧とする（次の節）。
- `assets` には、セットが参照しているものを書く。フォルダにあっても、ここにないものは、一覧、検査、書き出しの対象にしない。コマンドと画面が書き換えるため、AI が直接書くことはない。
- 様式（`styles`）は、使うテクスチャに付いてくるため、`assets` に書かず、フォルダにあるすべてを対象とする。
- 参照しているものが使うものは、必ず `assets` にも含める。除外されたものを使っていれば、`validate` が `reference_unlisted` で知らせる。
- 2026-12-26 より前の形式（識別名を `name`、説明を `description` に書き、`assets` がない）も読める。`assets` がなければ、フォルダにあるすべてを参照しているものとみなす。次に変更したときに、今の形式で書く。

### 環境（`environments`）

光、フォグ、空、色味、画面の演出を「環境」とし、`{セット名}.set.json` に 1～16 件を並べる（要件 G11）。プレビューで使い、DungeonFloorMaster では、マップの場所ごとにここから選ぶ。書かなければ、既定の値の「基本」（`base`）1 つがあるものとする。

```json
{
	"type": "dungeonSet",
	"formatVersion": 1,
	"id": "ice_cave",
	"environments": [
		{ "id": "ruins", "name": "石の遺跡", "fog": { "end": 24 } },
		{
			"id": "garden", "name": "庭", "memo": "天井のない中庭", "time": "clock",
			"sky": { "kind": "backdrop", "layers": [ { "texture": "treeline_far", "top": 10 } ] },
			"times": { "night": { "fog": { "color": "#102040" } } },
			"screen": { "texture": [ "leaf_green" ], "motion": "leaf" }
		}
	]
}
```

- 先頭のものを、何も選ばないときに使う。どの環境も、それだけで決まり、ほかの環境の値を引き継がない。省いた項目は既定値になる。項目、範囲、既定値は `dmm capabilities sets` で調べる。
- `id` は、セットの中で重ねられない。マップが参照するため、変えるか消すと、作成済みのマップでは見つからなくなる。`name`（64 文字まで）は一覧に出す名前、`memo`（1000 文字まで）は説明とする。
- 組は `light`、`ambient`、`sun`、`fog`、`sky`、`tone` とする。
- `time` は、`custom`（時刻によらない。既定）、`clock`（ゲームの時刻に従う）、`morning`、`day`、`evening`、`night`（その時間帯に固定）のどれかとする。`custom` 以外では、環境の値、`dungeon_kit` の `daytime.PRESETS` の値、`times` のその時間帯の値の順に重ねる。
- `times` には、時間帯、組、項目の順に、変えたいものだけを書く。`screen` は時間帯では変えられない。
- `screen` は、画面の最も手前に降らせる葉、雪、胞子などとする。`texture`（1～8 個）と `motion`（`leaf`、`snow`、`spore`）は省けない。ほかは、`motion` に合う値で補う。項目ごとなければ、何も降らせない。
- `sky.layers` と `screen.texture` には、同じセットのテクスチャの名前を書く。`backdrops`、`overlays` になくても書き出す。
- 値の意味（見える距離の倍率、背景の絵の高さなど）は、DungeonFloorMaster の仕様書 03 の 3.5 節と 04 の第 12 章に示す。

### 管理ファイル

プロジェクトのフォルダの直下に、フォルダと同じ名前の `{フォルダ名}.dmm.json` を置く（2026-12-26 に利用者の依頼で追加）。

```json
{
	"type": "dungeonModelAbout",
	"formatVersion": 1,
	"name": "森の遺跡",
	"memo": "体験版のパーツ",
	"savedAt": "2026-12-26T03:00:00Z"
}
```

- `name` は名前（1～100 文字）、`memo` は説明（1000 文字まで）、`savedAt` は最後に保存した日時（UTC）とする。どれも省ける。名前がなければフォルダの名前を使う。
- `savedAt` は、コマンドと画面のどちらでも、制作データが変わるたびに書く。`output/` への書き出しだけでは変えない。管理ファイルを読めなければ、制作データも変えずに止める。
- 管理ファイルのない以前のプロジェクトも開ける。次に制作データを変えたときに作る。
- フォルダの名前を変えた後も、直下の `*.dmm.json` が 1 つだけなら、そのまま使う。複数あればフォルダと同じ名前のものを使い、なければエラーにする。
- 変更の履歴と復元の対象には含めない。

## 2. 共通規則

- JSON は UTF-8（BOM なし）、タブ、LF で保存し、`type` と `formatVersion` を必須とする。
- 名前は英小文字、数字、アンダースコアとし、同じ種類の中で重複させない。パーツとパーティクルは、互いにも重複させない。説明文には日本語を使える。
- どの種類も、`id`、`name`（表示用の名前）、`memo`（説明）の 3 つを持つ（第 7 章。2026-12-26 に利用者が決定）。`description` は、検索と AI の作業に使う制作用の説明とする。
- 長さはメートル、角度は度、色は `#RRGGBB`。座標は右手系で Y が上。
- 項目の範囲と既定値は、`dmm capabilities` の出力を正本とする。本書の例にない項目もある。
- 知らない項目はエラーにする。省略した項目には既定値を使い、保存時に書き足さない。
- 保存は一時ファイルに書いてから置き換え、途中で失敗しても元のファイルを壊さない。

## 3. 様式（style）

壁、扉付き壁、床などで共用する見た目。形状や石の大きさは含めない。

```json
{
	"type": "dungeonStyle",
	"formatVersion": 1,
	"id": "brick_moss",
	"name": "苔のあるレンガ",
	"memo": "黄色みがかった茶色のレンガ。ところどころに苔がある。",
	"description": "黄色みがかった茶色のレンガ。ところどころに苔",
	"palette": [
		{ "color": "#75542C", "weight": 2 },
		{ "color": "#9C7B42", "weight": 3 }
	],
	"mortar": "#4A3B27",
	"paint": { "stroke": 0.1, "bleed": 0.5, "smoothing": 0.8, "temperature": 0.022 },
	"edge": { "outline": 0.016, "rim": 0.22, "roughness": 0.004 },
	"wear": { "grime": "#9A8A70", "crackChance": 0.04 },
	"moss": { "amount": 0.16, "mortarBias": 0.9, "bottomBias": 0.35, "dark": "#36431E", "light": "#7C8C40" }
}
```

`moss` は省略すると生えない。

## 4. テクスチャ（texture）

```json
{
	"type": "dungeonTexture",
	"formatVersion": 1,
	"id": "wall_brick",
	"style": "brick_moss",
	"size": [ 5.0, 5.0 ],
	"pixels": [ 512, 512 ],
	"paintPixels": [ 1024, 1024 ],
	"seed": 11,
	"pattern": {
		"kind": "courses",
		"rowHeight": 0.31,
		"rowJitter": 0.12,
		"blockWidth": 0.66,
		"widthJitter": 0.28,
		"splitChance": 0.0,
		"warp": 0.012,
		"gap": 0.02
	},
	"relief": { "height": 0.035, "bevel": 0.05, "normalStrength": 1.0 },
	"variants": [
		{ "name": "b", "colorSeed": 101 }
	]
}
```

| `pattern.kind` | 用途 |
| --- | --- |
| `courses` | 段積みの石、レンガ、縁石。`rowJitter` を 0 にすると段の高さが揃う |
| `planks` | 木の板 |
| `plain` | 鉄、漆喰などの一様な面 |
| `ornament` | 紋様。円、多角形、線、星形を組み合わせ、高さとして彫る |
| `turf` | 草地。細い葉を重ね、`bare` の割合で土を見せる。`slope` を付けると、下ほど土が多い土手の絵になる（横だけがつながる） |
| `image` | 取り込んだ画像。`dmm texture import` が書く |

### 切り抜きと発光

`alpha` を指定すると、背景が透明な絵になり、色の PNG が不透明度を持つ。`shape` で形を選ぶ。

| `alpha.shape` | 用途 |
| --- | --- |
| `patch` | 苔、しみ、汚れ。縁が乱れ、絵の端には届かない。`amount` で広さを変える |
| `ornament` | `pattern` の紋様の線だけを残す。`halo` で、線の周りに光をにじませる |
| `blades` | 草。下端から葉が伸びる。葉の色は様式の `palette` から選ぶ |
| `tree`、`bush`、`leaves`、`mushroom` | 1 本の木、低木、上から垂れる枝葉、キノコ。カメラを向く板に貼る。葉の色は様式の `palette` から選ぶ |
| `leaf` | 1 枚の葉か花びら。根元が下、先が上。`form` の `leaf` は葉脈と柄のある葉、`petal` は先の割れた花びら。`tone` が主な色、`tip` が先の色、`width` が幅 |
| `image` | 取り込んだ画像の、透明な所 |
| `flame` | 炎。`core` が芯、`edge` が縁の色 |
| `puff` | 煙、霧。輪郭のはっきりしない塊。色は様式の `palette` に従う |
| `spark` | 火の粉、ほこり。中心の明るい点。`core` が芯、`edge` が縁の色 |
| `treeline` | 木を横に並べた遠くの森。左右がつながる。`rows` が木の列の数、`count` が 1 列の本数で、奥の列ほど `haze` の色に寄せる。葉の色は様式の `palette` から選ぶ。幹の間は霞んだ暗がりでふさぐ |
| `ridge` | 重なる山並み。左右がつながる。奥の列ほど高く、`haze` の色に寄せる |
| `stream` | 上へ流れる光の筋。上下と左右がつながる。`lines` が横に並べる筋の数、`width` が太さ、`pulses` が 1 本を流れる光の数、`length` が尾の長さ、`base` が光のない所の明るさ。パーツの `flow` と組み合わせる |

- `alpha.mode` は、縁で切り抜く `clip` と、半透明で重ねる `blend` とする。草のように重なり合うものは `clip` にする。
- `glow` を 0 より大きくすると、周りの光によらず、その明るさで光る。変えても絵は作り直さない。
- 切り抜いた絵は並べて使わないため、継ぎ目は調べない。`stream` だけは、流して使うため上下と左右に並べ、試験で継ぎ目を確かめる。`treeline` と `ridge` は、横にだけ並べる背景の絵とし、試験で左右の継ぎ目を確かめる。
- 背景に使う絵は、`{セット名}.set.json` の `backdrops` に名前を並べる。`Models/Backdrop/` へ書き出し、`parts.json` の `materials` と `backdrops` に載せる。
- 画面の手前に降らせる絵は、`{セット名}.set.json` の `overlays` に名前を並べる。`Models/Overlay/` へ書き出し、`parts.json` の `materials` と `overlays` に載せる。葉と花びらは `leaf`、雪と胞子は `spark` で作る。

### 画像の取り込みと、色の調整

- `dmm texture import` で、png、jpg、webp の画像（4096 画素まで）を取り込む。元の画像は、そのままの内容で `textures/{名前}.source.{形式}` に残し、照合値を `pattern.hash` に記録する。複製、改名、削除、履歴の復元では、元の画像も一緒に扱う。
- 透明な画素があれば、`alpha.shape` を `image` とし、縁で切り抜く。透明な所の色は、縁ににじまないよう、周りの色で埋める。
- `pattern.seamless` を `x` か `both` にすると、端の 1 割を重ねて混ぜ、継ぎ目をなくす。
- すでにあるテクスチャに取り込むと、名前、大きさ、参照を保ったまま、絵だけを差し替える。レシピで作った絵も差し替えられる。
- `adjust` で、明るさ、明暗の差、鮮やかさ、色相、掛ける色を変えられる。レシピの絵にも使える。元の画像は変えない。手直しは、調整の後に重ねる。


- 絵は `paintPixels` の大きさで描き、`pixels` へ縮めて出力する。`pixels` だけを変えれば、絵柄を保ったまま解像度を変えられる。既定は 5 m あたり 512 とする。
- 画像は上下左右に継ぎ目なく並べられる。`size` の縦横比と `pixels` の縦横比は一致させる。
- `variants` は、石の並びを共通にした色違いである。左右の端を元の絵に寄せ、隣り合わせても石が切れないようにする。
- `ornament` の座標は、絵の左下を原点とし、x は右、y は上へ測る（m）。端からはみ出した部分は反対側へ続く。`depth` は正で盛り上げ、負で彫り込む。
- 並びも変えた絵柄違いは `"layoutSeed"` で指定する。このとき、左右の端をまたぐ石だけは元の並びを使う。
- 出力は色と法線の PNG とする。法線は +X が右、+Y が上（Unity と Godot の向き）。高さは `generated/` にだけ置き、16 ビットの PNG に -0.5～0.5 m を割り当てる。
- 生成した画像は保存しておき、明示的に指示したときだけ作り直す。ライブラリの更新で絵が変わるのを防ぐため、生成した版も `generated/{名前}.generated.json` に記録する。説明や名前だけの変更では作り直さない。

## 5. 手直し（edits）

生成した画像は直接書き換えず、手直しを順番に記録して重ねる。

```json
{
	"type": "dungeonTextureEdits",
	"formatVersion": 1,
	"texture": "wall_brick",
	"baseHash": "3f0c…",
	"operations": [
		{ "op": "setPixels", "layer": "color", "x": 120, "y": 340, "rows": [ [ "#7C8C40", null, "#36431E" ] ] },
		{ "op": "copyRect", "layers": [ "color", "height" ], "from": [ 10, 10, 64, 48 ], "to": [ 300, 10 ], "feather": 3 },
		{ "op": "setPixels", "layer": "height", "x": 122, "y": 340, "rows": [ [ 0.012 ] ] }
	]
}
```

- 座標は、出力する画像（`pixels`）の左上を原点とする画素で表す。
- `null` の画素は変更しない。`feather` は、複製した範囲の縁を元の絵になじませる幅（画素）。
- 範囲が画像の端を越えた場合は反対側へ続け、継ぎ目を保つ。
- `height` を変えると、法線マップを計算し直す。
- `baseHash` は、石の並びと画素の位置を決める項目（大きさ、画素数、乱数の種、並び）から求める。配色の変更では変わらない。並びが変わったら警告し、`--keep-edits` の指定がなければ生成を止める。
- 色違い（`variants`）には個別の手直しを持たせられる。ファイル名は `{名前}.{色違いの名前}.edits.json` とし、`variant` に色違いの名前を書く。元の絵の手直しは、色違いには適用しない。
- 左右の端を変えると、ほかの絵柄違いと並べたときに継ぎ目が見えることがあるため、警告する。

## 6. パーツ（part）

```json
{
	"type": "dungeonPart",
	"formatVersion": 1,
	"id": "wall_arch",
	"name": "アーチの壁",
	"kind": "wall",
	"description": "くぼんだアーチのある壁",
	"shape": {
		"generator": "wall",
		"width": 5.0,
		"height": 5.0,
		"inset": 0.25,
		"base": { "height": 0.4, "depth": 0.1 },
		"cornice": { "height": 0.4, "depth": 0.12 },
		"niche": { "halfWidth": 1.35, "spring": 2.1, "rise": 1.35, "depth": 0.23, "ringWidth": 0.42 }
	},
	"materials": { "wall": "wall_brick", "trim": "trim_stone" }
}
```

| `kind` | 原点 | 生成方法（`generator`） |
| --- | --- | --- |
| `wall` | 境界の中央の床。+Z がマスの内側 | `wall` |
| `doorWall` | 同上 | `doorWall`（開口部の形は角形とアーチ形） |
| `door` | 回転軸の床。板は +X へ伸びる | `doorLeaf`、`portcullis`（格子戸） |
| `pillar` | 角の床 | `pillar` |
| `openingArch` | 境界の中央の床 | `openingArch` |
| `floor`、`ceiling` | マスの中央の床の高さ | `slab`、`vault`（天井のアーチ） |
| `object` | 底面の中央。壁に付けるものは、壁に触れる面を z = 0 とし、+Z へ出っ張らせる。天井に吊るすものは、天井に触れる面の中央とし、下へ垂らす | `primitives`、`cards`（切り抜いた絵を貼る板を、向きを変えて重ねる。草や炎に使う）、`trunk`（根元の広がりとねじれのある幹）、`mound`（地面の盛り上がり）、`bank`（土手） |
| `floorSide` | 境界の中央の床。+Z が穴の内側で、下へ伸びる | `side` |
| `stairsUp`、`stairsDown` | マスの中央の床。+Z へ進む | `stairsUp`、`stairsDown` |
| `decal` | 絵の中央。+Z が表、+Y が絵の上 | `decal` |

### 置き方（`placement`）

`object`、`decal`、パーティクルに、どこへどう置くものかを指定できる。項目と決まりは [11](11-Placement.md) に示す。例: `"placement": { "on": "wall", "height": 2.4 }`

### 灯りとデカール

- `lights` に点光源を並べる。`name` はアニメーションで指定する名前、`position` はパーツの原点からの位置、`color` は色、`power` は強さ、`range` は光が届く距離（m）とする。どの種類のパーツにも付けられる。`flicker` を加えると、強さが不規則に揺らぐ。
- `mounts` に、ほかの置物を取り付ける位置を並べる。`id` はマップのデータから参照する識別名、`name` は表示用の名前（64 文字以内、改行なし）、`memo` は説明（1000 文字以内、改行可）、`position` はパーツの原点からの位置とする。`name` と `memo` は省略できる。松明の台座は、火の付け根を `fire` として持つ。
- 光は `range` でちょうど 0 になり、壁と閉じた扉を越えない。届くマスは `Grid.lit` で求める。遠回りしないと届かないマスは、壁のすぐ裏が照らされるのを防ぐため除く。
- 壁と扉付き壁の `surface` は、境界から表面までの距離で、デカールや松明を付ける位置に使う。省略すると `shape` の `inset` になる。くぼみや出っ張りは表さない。
- デカールは、面との重なりがちらつかないよう、表面から 0.01 m 離して置く。
- 床のパーツに光る模様を重ねるときは、模様の部品の種類を `decal` にする。

### 流れる絵と、既定の動き

- `flow` に、材質の枠ごとの、絵が右と上へ動く速さ（m/秒）を書く。例: `"flow": { "surface": [ 0, 1.5 ] }`。アニメーションの指定がなくても、常に流れる。
- `shape` を持つパーツだけに指定できる。光る部分だけを流すには、その部分を別の材質の枠か、別の部品に分ける。同じテクスチャを使う枠は、同じ速さにする。
- 流れの向きは、パーツを回すと一緒に回る。床に寝かせたデカールでは、絵の上が北になる。
- 隣のマスと模様をつなげるには、流れる向きの長さを、テクスチャの `size` の整数倍にする。5 m の床なら、`size` を 2.5 m や 5 m にする。
- `idle` に、マップで何も指定しないときに再生するアニメーションを、`animations` の中から書く。`loop` が `true` のものに限る。

### カメラを向く板と、風の揺れ

- `assembly` の部品に `facing` を書くと、カメラを向く板になる。`upright` は縦の軸を保ち、`camera` は上下にも向く。部品の原点を中心に回る。省略すると、置いた向きのままとする。
- 幹をモデル、葉を板にした木も、1 つのパーツで作れる。壁や床のパーツにも使える。
- `sway` で、風の揺れを付ける。`amount` は先端が動く幅（m）、`cycle` は 1 往復の秒数とする。原点から離れた所ほど大きく動き、周期の異なる小さな波が重なる。アニメーションの指定がなくても、常に揺れる。
- 板の光は、上を向いた面として求める。
- 板には、`count` を 1、`fit` を `true` にした `cards` を使う。`fit` は、絵 1 枚を板の全体に合わせる。`hang` を `true` にすると、上端を原点として下へ垂らす。
- `bounds` は、どこから見ても、揺れても、はみ出さない範囲とする。

### 床と天井が開いている場所

- 床の `side` に、穴の側面（`floorSide`）のパーツ名を指定する。穴の縁に、下へ並べて使う。`side` のない床は、下が見える床（橋）として扱う。
- 天井の `openAbove` を `true` にすると、格子のように上が見える天井として扱う。
- 穴の側面と、天井のない所の上の段の壁（`wall_upper`）は、表面を境界の真上に置く。床や天井の縁との間に隙間ができず、角でも途切れない。
- 階段は、1 マスで 1 ブロックを上り下りする。床より下、天井より上の囲いと、奥の闇へ続く出入り口を含む。上り階段の左右と奥の、床から天井までの壁は含まない。

### 基本形状の組み合わせ（`primitives`）

樽、木箱、宝箱、祭壇などは、プログラムを増やさずに JSON だけで作れるようにする。ほかの `kind` でも使える。

```json
{
	"generator": "primitives",
	"items": [
		{ "shape": "lathe", "material": "wood", "segments": 18, "profile": [ [ 0.36, 0 ], [ 0.46, 0.55 ], [ 0.36, 1.1 ] ] },
		{ "shape": "box", "material": "iron", "size": [ 0.1, 0.3, 0.05 ], "position": [ 0, 0.5, 0.46 ], "bevel": 0.01 }
	]
}
```

- `shape` は `box`（面取り可）、`lathe`（回転体）、`prism`（多角形の押し出し）、`sweep`（断面を線に沿わせる）とする。
- 各項目に `position`、`rotation`（Z、X、Y の順に回す）、`mirror`、`repeat`（等間隔または円形）を指定できる。この順に適用する。`uvRotation` を 90 にすると、木目などを横向きにできる。
- 原点は、`box` が中心、`lathe` が回転軸の高さ 0、`prism` が断面の原点で奥行きの中央とする。`lathe` の輪郭は下から順に並べる。
- 形のくり抜きは設けない。穴のある壁は専用の `generator` で作る。

### 組み立て（`assembly`）

両開きの扉のように、動く部品を持つパーツで使う。モデルは部品ごとに書き出し、親子関係と位置は `parts.json` で渡す。

```json
{
	"assembly": [
		{ "node": "LeafL", "part": "door_leaf", "position": [ -1.15, 0, 0 ], "rotation": [ 0, 0, 0 ] },
		{ "node": "LeafR", "part": "door_leaf", "position": [ 1.15, 0, 0 ], "rotation": [ 0, 180, 0 ] }
	],
	"animations": [ "door_open", "door_close", "door_open_back", "door_close_back" ]
}
```

### 陰影

角や床の近くの暗さを頂点カラーの RGB に持たせる。アルファは 1 とする。使わない利用先では無視してよい。

## 7. 書き出す一覧（parts.json）

モデルの材質名はテクスチャ名と同じにする。利用先に渡した一覧では、`mesh` と `files` が FBX を指す。`files` は書き出したファイルと照合値（SHA-256）で、利用先での変更を見分けるために使う。複数の種類のパーツで使うテクスチャは最初の種類のフォルダに置き、その後は場所を変えない。

利用先とマップエディタは、このファイルだけでパーツを選んで配置できる。

```json
{
	"type": "dungeonPartList",
	"formatVersion": 1,
	"set": "stone_ruins",
	"cell": { "size": 5.0, "height": 5.0 },
	"materials": [
		{ "id": "wall_brick", "name": "苔むしたレンガ", "color": "Models/Wall/Textures/wall_brick_color.png", "normal": "Models/Wall/Textures/wall_brick_normal.png", "size": [ 5.0, 5.0 ],
			"variants": [ { "id": "wall_brick_b", "color": "Models/Wall/Textures/wall_brick_b_color.png", "normal": "Models/Wall/Textures/wall_brick_b_normal.png" } ] }
	],
	"parts": [
		{
			"id": "wall_arch",
			"name": "アーチの壁",
			"kind": "wall",
			"mesh": "Models/Wall/Meshs/wall_arch.mesh.json",
			"bounds": { "min": [ -2.5, 0, 0.02 ], "max": [ 2.5, 5, 0.37 ] },
			"triangles": 186,
			"materials": [ "wall_brick", "trim_stone" ],
			"slots": { "wall": "wall_brick", "trim": "trim_stone" }
		}
	],
	"files": { "Models/Wall/Meshs/wall_arch.mesh.json": "3f0c…" }
}
```

どの種類も、次の 3 つの項目を持つ。`id` は、フロアのデータやゲームから参照する名前で、ファイル名と同じになる。書き出す一覧では、テクスチャ（`materials`）、パーツ、パーティクルに、`name` と `memo` を、空でない場合だけ加える。パーティクルの定義のファイル（`.particle.json`）には書き出さない。テクスチャの絵柄違い（`variants`）は `id` だけを持つ。書き出したアニメーション（`.anim.json` と、一覧の `animations`）は、利用先が読む形式を変えないため、`name` に ID か再生する名前を書き、表示用の名前と説明を含めない。

| 項目 | 内容 |
| --- | --- |
| `id` | ID。必須 |
| `name` | 表示用の名前（64 文字以内、改行なし）。画面の一覧に出し、パーツとパーティクルはマップエディタの一覧にも出す。なければ `id` を出す。重複してもよい |
| `memo` | 説明（1000 文字以内、改行可）。一覧で、マウスを重ねたときに出す |

2026-12-25 より前は、テクスチャ、パーツ、パーティクルの識別名を `name`、表示用の名前を `displayName` に持っていた。取り付け位置の識別名も `name` だった。2026-12-26 の途中までは、様式とアニメーションの識別名も `name` だった。以前のファイルは、読み込むときに今の項目名に直し、変更したときに書き直す。

床の `side` は側面のパーツ名、天井の `openAbove` は上が見えるかどうかを表し、指定のあるパーツだけが持つ。同じく、次の項目は、指定のある場合だけ加わる。

| 項目 | 内容 |
| --- | --- |
| 材質の `alpha` | `clip`（縁で切り抜く）か `blend`（半透明で重ねる）。ない材質は不透明 |
| 材質の `glow` | 周りの光によらず光る明るさ |
| パーツの `lights` | 点光源の名前、位置、色、強さ、届く距離、揺らぎ |
| パーツの `mounts` | 取り付け位置の `id`、`name`、`memo`、`position`。`name` と `memo` は、空でない場合だけ加える |
| パーツの `surface` | 壁と扉付き壁の、境界から表面までの距離（m） |
| パーツの `flow` | 材質の枠 → 絵が右と上へ流れる速さ（m/秒） |
| パーツの `idle` | 何も指定しないときに再生するアニメーション。`animations` の `name` で書く。`export --to` では、渡さない動きを指すものを省く |
| パーツの `placement` | 置き方（[11](11-Placement.md)）。省いた項目も既定値で補って書く。置き方のあるパーティクルの項目にも加える |
| 部品の `facing`、`sway` | カメラを向く板と、風の揺れ。`assembly` の部品に、ある場合だけ書く |

- `bounds` は、組み立て時の姿勢と、ループするアニメーションで動く範囲を含む。扉の開閉のように、ループしない動きは含めない。扉の大きさの確認に使えるようにするため。
- アニメーションで切り替えるだけの材質も、`materials` に含める。

一覧の先頭には、`set`（セットの `id`）と、空でなければ `name`、`memo` を書く。`environments` には、環境の一覧を、省いた項目も既定値で補って書く。DungeonFloorMaster は、これを読む。

パーティクルは、`parts` とは別の `particles` に並べる。各項目は、`id`、`name`、`memo`、`description`、`file`（既定値を補った定義の JSON）、`bounds`、`materials`、`behaviors`（挙動の `name` と `lights`）を持つ。`bounds` は、粒子が取り得る範囲をすべて囲む。Unity 用のツールが対応するまで、`export --to` では渡さない。`backdrops`（背景に使える材質の名前。なければ省く）、`overlays`、`environments` も同じとする。

`assembly` を持つパーツは、`mesh` の代わりに `assembly` と `animations` を持つ。`animations` の各項目は次のとおりとする。

| 項目 | 内容 |
| --- | --- |
| `name` | 再生するときの名前。アニメーションの `action`（[06](06-Animation.md)）。1 つのパーツの中では重複しない |
| `file` | アニメーション JSON への相対パス |
| `loop` | 繰り返すかどうか |
| `stagger` | `true` なら、場所ごとに開始をずらす（[06](06-Animation.md)） |

### モデル（`{名前}.mesh.json`）

```json
{
	"type": "dungeonModel",
	"formatVersion": 1,
	"name": "floor",
	"surfaces": [
		{
			"material": "floor_stone",
			"position": [ -2.5, 0, -2.5, 2.5, 0, -2.5, 2.5, 0, 2.5, -2.5, 0, 2.5 ],
			"normal": [ 0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1, 0 ],
			"uv": [ 0, 1, 1, 1, 1, 0, 0, 0 ],
			"shade": [ 1, 1, 1, 1 ],
			"triangles": [ 0, 3, 2, 0, 2, 1 ]
		}
	]
}
```

- 材質ごとに、頂点の配列と、三角形の頂点番号（0 から）を持つ。`position` と `normal` は 1 頂点に 3 つ、`uv` は 2 つ、`shade` は 1 つの数値を順に並べる。数値は小数 6 桁までとする。
- 座標は右手系で Y が上、単位はメートル、反時計回りが表とする。UV は絵 1 枚を 1 とし、下端を 0 とする。
- 接線は含めない。読む側で計算する。
- 書き出すたびに読み戻し、元の形と一致することを確かめる。FBX に変えるときも同じように確かめる。

柱が必要な角の判定規則は共通パッケージに置き、本ツールとマップエディタで同じ結果にする。

## 8. 個人用の状態（.DungeonModelMaster）

| ファイル | 内容 |
| --- | --- |
| `work.json` | AI の作業状態（[GUI 仕様](05-GUI.md)） |
| `view.json` | 人間が選択中のパーツ、視点、割り当て、試し置き（`trial`）、環境、見る時間帯。光やフォグなどの値は、環境が持つため書かない（以前の版が書いたものは使わない） |
| `backup.json` | 保存していない変更のバックアップ。1 つだけを上書きする |
| `window.json` | ウィンドウの位置、大きさ、最大化 |
| `seen.json` | 人間が最後に見た内容。一覧の「更新」の印に使う |
| `cache/` | 生成した画像の控え。比較と復元で描き直さないために、新しい 60 枚分を残す。消してもよい |
| `thumbs/` | 左の一覧の縮小画像の控え。パーツや、使っているテクスチャなどの内容ごとに 1 枚とし、新しい 1000 枚を残す。消してもよい |
| `gui.log` | GUI で起きたエラー |
| `history/` | 変更前のファイル。1 つの作業を 1 件とし、新しい 50 件を残す |
