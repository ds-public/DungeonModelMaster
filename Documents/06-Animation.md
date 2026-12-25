# 06 アニメーションと Unity 用ツールの仕様

状態: 確定（2026-12-19 に利用者が承認）。対応する要件は A01～A06、E05、E06、U10。

## 1. JSON 形式

```json
{
	"type": "dungeonAnimation",
	"formatVersion": 1,
	"name": "door_open",
	"description": "両開きの扉を奥へ開く",
	"target": "door_double",
	"action": "open",
	"duration": 1.2,
	"loop": false,
	"tracks": [
		{
			"node": "LeafL",
			"property": "rotation",
			"keys": [
				{ "time": 0.0, "value": [ 0, 0, 0 ] },
				{ "time": 1.2, "value": [ 0, 80, 0 ], "ease": "InOutCubic" }
			]
		},
		{
			"node": "LeafR",
			"property": "rotation",
			"keys": [
				{ "time": 0.0, "value": [ 0, 0, 0 ] },
				{ "time": 1.2, "value": [ 0, -80, 0 ], "ease": "InOutCubic" }
			]
		}
	],
	"events": [
		{ "time": 0.0, "name": "DoorOpenStart" }
	]
}
```

| 項目 | 規則 |
| --- | --- |
| `target` | `assembly` を持つパーツ。`node` はその部品名か、`lights` の点光源の名前 |
| `action` | 利用先で再生するときの短い名前。`parts.json` の `animations` の `name` になる。省略すると `name` と同じ。1 つのパーツの中では重複できない。扉は `open` と `close` とし、扉の種類を調べずに開閉できるようにする |
| `property` | 変えるもの。下の表 |
| `value` | `property` ごとの値。下の表 |
| `stagger` | `true` なら、置いた場所ごとに開始をずらす。`loop` のときだけ指定できる |
| `time` | 秒。昇順で重複を禁止し、`duration` を超えない |
| `ease` | 直前のキーからの補間。`Linear`（既定）、`Step`、`InQuad`、`OutQuad`、`InOutQuad`、`InOutCubic`、`OutBack`、`OutBounce` |
| `events` | 効果音などの合図。省略できる |

| `property` | 対象 | `value` | 途中の値 |
| --- | --- | --- | --- |
| `position` | 部品 | 組み立て時の位置からの差（m）。上下に動く格子戸は、これで表す | 補間する |
| `rotation` | 部品 | 組み立て時の向きからの差（度） | 補間する |
| `visible` | 部品 | `true` で表示、`false` で隠す | キーの時刻に切り替える |
| `material` | 部品 | テクスチャの名前。`slot` で、部品のパーツの材質の枠を選ぶ。元の絵と同じ `size` のものに限る | キーの時刻に切り替える |
| `color` | 点光源 | `#RRGGBB` | 補間する |
| `power` | 点光源 | 強さ | 補間する |

- 切り替えるもののキーに `ease` は付けない。
- 開始のずれは、マスの位置 X、Y とマスの中の場所の番号 n から、`dungeon_kit` の `stagger` で求める。マップエディタとゲームでも同じ式を使う。
- 扉以外の、続けて再生するアニメーションは、必ず `loop` を `true` にする。消えた灯りのように動かないものも、同じ姿勢を続けるループとして作る。
- 座標は右手系で Y が上とし、部品の親を基準とする。
- 回転は X、Y、Z の角度をそのまま補間し、360 度を超える回転も表せる。1 つのトラックで動かす軸は 1 本に限り、軸の順序による違いを避ける。
- 最初のキーより前は最初の値、最後のキーより後は最後の値を保つ。

## 2. Unity での変換

今のツールは、部品の移動と回転だけに対応する。`visible`、`material`、`color`、`power` を使うアニメーションは、`export --to` で渡す一覧から除く。点光源、透過、発光も、まだ取り込まない。Unity での検証とあわせて、版が 1.0.0 程度になってから対応する。

Unity のエディタ拡張として作り、メニュー `Tools/DungeonModelMaster/Import` から実行する。自動では動かさない。

| 入力 | 作るもの |
| --- | --- |
| FBX | 読み込み設定（法線は読み込み、接線は計算、カメラなどは除外） |
| テクスチャ | 読み込み設定（法線マップの指定、異方性フィルター） |
| `parts.json` | マテリアル、Prefab。`assembly` は親子構造の Prefab にする |
| アニメーション JSON | AnimationClip。ファイル名は `name`（例: `door_open.anim`）とし、`action` ではない。`events` は AnimationEvent にする |

- 右手系から左手系への変換は、位置が (−x, y, z)、回転が (x, −y, −z) である。
- 補間は毎秒 60 回の値に直してキーにし、Ease の形を保つ。`Step` は切り替わりのキーにし、`OutBounce` は着地の瞬間にもキーを置く。
- 同じ名前のアセットは、GUID を保ったまま中身を更新する。シーンや Prefab からの参照は切れない。
- 書き込む範囲は、設定した 1 つのフォルダの中に限る。既定は `Assets/DungeonModelMaster`。対象外のアセットは保存しない。
- 利用者がマテリアルを調整した場合に備え、既存のマテリアルはテクスチャの参照だけを更新する。
- Animator Controller は作らない。再生方法はゲーム側で選ぶ。

### 取り込みの動作

- 読み込み設定は最初の 1 回だけ適用する。以後に利用者が変えた設定は残る。
- モデル単体の Prefab は最初の 1 回だけ作る。`assembly` の Prefab は、部品の位置と親子構造を更新する。
- 設定は `Tools/DungeonModelMaster/Settings` で変える。取り込み先のフォルダと、使うシェーダーを選べる。設定はプロジェクトではなく、その PC に保存する。
- `events` を受け取る処理がなくても、エラーは出ない。

### 照合（`Verify Models`）

検証 3 で使った照合の仕組みを、メニュー `Tools/DungeonModelMaster/Verify Models` として残す。取り込みを実行してから、次を行う。結果は、設定したフォルダの中だけに書く。

| 内容 | 出力 |
| --- | --- |
| 全パーツの頂点と、全アニメーションの姿勢を正解データと比べる。シェーダーの警告とエラーも集める | `Verification/report.json` |
| 確認用のシーンを作る。再生すると、扉と格子戸が開閉を繰り返す | `Scenes/DungeonPreview.unity`、`Scenes/DungeonCorridor.unity` |
| 決まった視点から撮影する | `Verification/Captures/*.png` |

シーンの光と環境光は、本ツールの既定の見た目に近づけてある。本ツールの光はなだらかに弱まり、Unity の光は距離の 2 乗で弱まるため、完全には一致しない。

開閉を繰り返す `DoorLoop` は確認用であり、ゲームでの使用は想定しない。

## 3. 専用シェーダー

URP の標準シェーダーは、モデルに持たせた陰影（頂点カラー）を使わない。法線マップ、頂点カラーの陰影、点光源、スポットライト、フォグに対応した軽いシェーダーを 1 つ用意する。使うかどうかは利用者が選べ、標準シェーダーでも表示できる。名前は `DungeonModelMaster/Dungeon Surface` とする。

- 陰影の強さ（「モデルの陰影の強さ」）と、光の回り込み（「光の回り込み」）をマテリアルごとに調整できる。
- ライトマップには対応しない。
- 天井のないマップで壁の上端を闇に溶かす表現は、本ツールの表示だけの機能で、このシェーダーには含めない。

減色やディザリングなどの加工は、ゲーム側のポストプロセスで行い、このシェーダーには含めない。

## 4. Godot

初版では変換ツールを作らない。FBX とテクスチャを読み込んで表示できることだけを、実装の最後に確かめる。
