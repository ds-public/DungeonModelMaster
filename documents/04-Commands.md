# 04 コマンド仕様

状態: 確定（2026-12-19 に利用者が承認）。対応する要件は T04、T08～T12、A02、W01～W06、E04。

AI はこのコマンドだけで、作成、確認、修正、書き出しを行う。実行名は `dmm` とする。

## 1. 共通規則

- 対象のプロジェクトは、コマンドの名前より前の `--root <フォルダ>` で指定する。省略すると環境変数 `DMM_ROOT`、なければ、`dmm.bat` では見本の `Samples/DungeonModel` とする。画面で開いているプロジェクトには連動しない。
- 全コマンドで `--json` を使える。結果は標準出力に JSON を 1 つだけ出し、警告も含める。
- 対象は `{セット名}/{種類}/{名前}` で指定する。例: `stone_ruins/parts/wall_arch`。種類は `styles`、`textures`、`parts`、`animations`、`particles` とし、セット自体は `{セット名}` だけで表す。
- `--file -` は標準入力から読む。
- 形式の誤りがある変更は保存しない。参照先がないなど、後から直せる点は警告として返し、保存する。
- 終了コードは、0 が成功、1 が処理の失敗、2 が引数の誤り、3 が検証の不合格、4 が作業状態による拒否とする。
- 失敗したコマンドは、ファイルを途中の状態で残さない。
- 変更するコマンドには `--dry-run` があり、変わる内容だけを返す。

```json
{
	"ok": false,
	"command": "generate",
	"errors": [ { "code": "edits_base_changed", "message": "石の並びが変わったため、手直しの位置が合いません", "target": "stone_ruins/textures/wall_brick" } ],
	"warnings": [],
	"data": {}
}
```

## 2. 調べる、確認する（作業中の表示なし）

| コマンド | 内容 |
| --- | --- |
| `capabilities [種類]` | 使えるコマンド、パーツの生成方法、項目の範囲と既定値 |
| `project [--name 名前] [--memo 説明]` | プロジェクトの名前、説明、最後に保存した日時、フォルダ。`--name` と `--memo` を付けると、それだけを変える。履歴には残さない |
| `current` | 人間が画面で開いているプロジェクトと、選んでいるパーツセット、選択中の対象。複数の画面を開いていれば、新しく開いた順に並べる。`--root` は要らない |
| `list [セット]` | アセットの一覧。セットから除外されていて、ファイルだけがあるものは「除外中」と示す |
| `show <対象>` | 内容と、既定値を補った値、寸法、三角形の数 |
| `validate [対象]` | 形式、参照、寸法、UV、継ぎ目の検査。置き方の気になる点は警告にする |
| `view` | 人間が今見ているパーツ、視点、表示設定 |
| `render texture <対象>` | 色、法線、高さ、点光源を当てた画像（`--layer color\|normal\|height\|lit\|all`）。`--tile 2x2` で継ぎ目を、`--variant base --variant b` で絵柄違いを並べて確認できる |
| `render part <対象>` | パーツ単体の画像。`--angles 4` で複数方向を 1 枚に並べる（片面だけの壁は、表側を左右に振って見る）。`--yaw`、`--pitch` で向きを、`--sharp` で画素のくっきり表示を指定する。`--animation cycle --time 0.5` で、アニメーションの途中の姿勢を見る。`--animation` を省くとパーツの既定の動きになり、流れる絵も `--time` に従う |
| `render particle <対象>` | パーティクルの画像。`--time` で時刻、`--frames 8 --step 0.1` で時刻を変えて並べる枚数と間隔、`--behavior` で挙動、`--background dark\|gray\|light` で背景を指定する。`--with torch:fire` で、パーツの取り付け位置に付けて描く |
| `render dungeon` | 迷宮の画像。`--view current` で人間と同じ視点、`--map`、`--cell`、`--yaw`、`--pitch` で任意の視点。`--map all` で全マップを並べ、`--set-view environment=garden` でセットの環境を選び、`--set-view time=night` で見る時間帯を決める。`--set-view fog.end=20` のように、保存せずに値を試すこともできる。`--time` で、灯りや草など、続けて動くものの時刻（秒）を指定する。`--place parts/torch` で、置物、デカール、パーティクルを 1 つ、見える所に試しに置く（[11](11-Placement.md)）。視点を動かしたか、埋まりや浮きがないかは、結果の `trials` と警告に出る |
| `texture read <対象> --rect x,y,w,h` | 画素値と、座標の目盛りを付けた拡大画像（`--zoom 8`、`--layer color\|height`、`--variant`）。画素値は 4096 画素まで |
| `environment list <セット>` | 環境（光、フォグ、空、色味、画面の演出）の一覧。省いた項目は既定値で補う |
| `history [対象]` | 変更の履歴。新しい順に 20 件。`--limit` で件数を変える |
| `diff <対象> [--with 番号]` | その番号の変更を行う前と今の、値の差と並べた画像。省略時は、見た目に影響した最後の変更と比べる。テクスチャは、変わった範囲が狭ければ拡大図も付ける |

画像は `--out` で指定した場所、省略時は `.DungeonModelMaster/renders/` に書く。`.DungeonModelMaster/renders/` は新しい 100 枚だけを残す。

## 3. 変更する（作業中の表示あり）

| コマンド | 内容 |
| --- | --- |
| `new <対象> [--from 対象] [--file 内容.json]` | 新規作成、または複製。セットは `new <セット名>` で作る。ほかのセットからも複製でき、足りない参照先は警告で知らせる |
| `set <対象> <項目>=<値> …` | 項目の変更。例: `set stone_ruins/styles/brick_moss moss.amount=0.1`。`--unset <項目>` で既定値に戻す |
| `import <ファイル>… --set <セット>` | ほかの場所にある `*.part.json`、`*.texture.json`、`*.anim.json`、`*.particle.json` を、参照しているもの、手直し、元の画像ごと複製して、セットに加える。同じ名前で同じ内容のものは、今あるものを使う。内容が違えば `import_conflict` で止め、`--rename` を付けると、別の名前にして参照も直す |
| `exclude <対象>` | ファイルを残したまま、セットが参照しないようにする。パーツなら、そのパーツを動かすアニメーションも外す。ほかで使っていれば止める |
| `include <対象>` | 除外したものを、使っているものごと戻す。セットを指定すると、フォルダにあるすべてを戻す |
| `apply <対象> --file 変更.json` | 複数の項目をまとめて変更（JSON Merge Patch） |
| `environment add <セット> <識別名> name=広間 fog.end=20 …` | 環境を加える。`--from <識別名>` で複製する。`--file 一覧.json` なら、配列に書いたものをまとめて加える（DungeonFloorMaster の `dfm environment convert` の出力も読める） |
| `environment set <セット> <識別名> <項目>=<値> …` | 環境の変更。時間帯ごとの値は `times.night.fog.color=#102040`、背景の絵は `sky.layers=[{"texture":"mountains","top":10}]`、画面の演出は `screen.texture=["snow"] screen.motion=snow` のように指定する。`--unset <項目>` で既定値に戻し、`--unset screen` で演出をなくす |
| `environment move <セット> <識別名> <位置>`、`remove <セット> <識別名>` | 並べ替え（先頭が、選ばないときに使うもの）と削除。最後の 1 つは消せない |
| `generate [対象]` | テクスチャの生成。変更の影響を受けるものだけを作り直す。`--force` ですべて作り直す |
| `texture set-pixels <対象> --file 内容.json` | 画素の書き換え。内容は `{layer, x, y, rows}` か、その配列 |
| `texture copy-rect <対象> --from x,y,w,h --to x,y` | 範囲の複製。`--feather` で縁をなじませ、`--layers` で色と高さを選ぶ |
| `texture undo <対象>` | 最後の手直しを取り消す。`--count` で数を指定し、`--all` ですべて取り消す |
| `texture import <対象> --file 画像` | 画像ファイルを取り込み、テクスチャを作るか、差し替える。`--size 幅[,高さ]`（m）、`--pixels 幅,高さ`、`--seamless none\|x\|both`、`--mode clip\|blend\|opaque`、`--style` を指定できる。取り込んだ後、画像を生成する |
| `rename`、`delete` | 改名、削除。参照があれば一覧を返し、`--force` がなければ止める。セットを削除すると、`assets/{セット}` と `output/{セット}` をフォルダごと消し、履歴から戻せないファイルを警告で知らせる |
| `restore <履歴番号> [対象]` | その番号の変更を行う前の状態に戻す。対象を省略すると、変更が触れたセットの全体を戻す。戻す操作も履歴に残るため、その番号を指定すれば取り消せる |
| `export <セット> [--parts …]` | パーツとパーティクルを、検証してから `output/` に書き出し、読み戻して照合する |
| `unity <セット> --to <フォルダ>` | Unity 用のツール、シェーダー、照合の正解データを利用先に置く。先に `export --to` で同じ内容を複製しておく |

`new`、`rename`、`delete`、`texture import`、`import` は、`{セット名}.set.json` の参照の一覧も合わせて書き換える。

`export` は `output/` の外に書かない。利用先への複製は `--to <フォルダ>` を明示したときだけ行う。このときモデルを FBX に変え、`output/` の一覧にあるファイルだけを書き換える。利用先の側で編集されたファイルを検知したら、何も書き換えずに止める。使わなくなったファイルは利用先では削除せず、警告で知らせる。`--parts` を指定すると、ほかのパーツは前回書き出した内容を残す。

`unity` も、利用先で編集されたファイルや、このツールが置いたものではないファイルを見つけたら、何も書き換えずに止める。`export --to` と `unity` に `--dry-run` を付けると、書き込まずに結果だけを確かめられる。

## 4. 作業状態

| コマンド | 内容 |
| --- | --- |
| `work begin "<内容>"` | 作業を始め、GUI に「作業中」と内容を表示する |
| `work note "<内容>"` | 表示する内容を更新する |
| `work end` | 作業を終え、GUI の操作を戻す |

- `work begin` を呼ばずに変更した場合も、最初の変更で自動的に作業を始める。
- 作業は、複数のコマンドにまたがって `work end` まで続く。変更するコマンドは、そのつど更新時刻を記録する。
- 画面に未保存の変更（[GUI 仕様](05-GUI.md) の第 6 章）がある間に作業を始めると、人間が扱いを選ぶまで最長 90 秒待つ。断られたとき（`work_refused`）と、答えがないとき（`work_waiting`）は、何も変えずに終了コード 4 で終わる。AI は、人間に確かめてからやり直す。未保存の変更がなければ、待たずに始める。
- 人間が GUI で強制解除した後は、変更するコマンドを終了コード 4 で拒否する。AI は理由を伝え、`work begin` からやり直す。人間の操作と AI の変更が重なるのを防ぐためである。
- AI が `work end` を忘れるか中断した場合に備え、応答の終了などのときに、AI のアプリのフックから `tools/end_work.bat` を呼ぶ。作業状態はプロジェクトごとに置くため、AI が作業を始めたプロジェクトを、ツールのフォルダの `.system/working/` に控える。フックは、控えのあるすべてのプロジェクトの作業を終える。作業を終えたプロジェクトの控えは消す。

| AI | 設定 | 呼び出すとき |
| --- | --- | --- |
| Claude Code | `.claude/settings.json` | 応答の終了、API のエラーによる中断、セッションの終了。利用者が応答を途中で止めた場合は呼ばれない |
| Codex | `.codex/hooks.json` | 応答の終了、利用者による中断、セッションの終了。利用者が Codex の `/hooks` で内容を確かめ、信頼するまでは動かない |
| その他 | なし | `dmm work end` か、強制解除で戻す |

- フックは、このツールのフォルダを開いた AI のアプリだけで働く。ツールの場所は `end_work.bat` 自身の場所から求め、AI ごとに違う環境変数に頼らない。Codex はツールの場所を伝えないため、Git の別名を使い、リポジトリの直下で実行する。
- 呼ばれた時刻、AI、イベント、結果を `.system/end_work.log` に新しいものから 50 件まで残す。フックが動いていない場合は、記録が増えないことで分かる。
- 失敗した場合は終了コード 1 を返す。2 は、AI に応答を続けさせる意味になるため返さない。Codex が誤りとして扱うため、標準出力には何も書かない。

### 履歴

- 変更するコマンドごとに、`assets/` のレシピ全体の状態を番号付きで `.DungeonModelMaster/history/` に残す。生成した画像と `output/` は含めない。
- `dmm` の外で変わった分（Git の操作など）は、次の変更のときに 1 件の履歴として残す。
- 手直しは、画像が最新のときだけ受け付ける。古い絵を見て位置を決めるのを防ぐためである。

## 5. 標準の手順

始める前に、対象のプロジェクトとパーツセットを決める。利用者が指定しなければ、`dmm current` で画面の内容を調べ、開いているパーツセットを対象にして、そのことを利用者に伝える。プロジェクトが見本でなければ、以後のコマンドに `--root <project の値>` を付ける。画面を開いていないか、複数開いていて決められなければ、利用者に尋ねる。

例: 「黄色みがかった茶色の壁で、ところどころ苔が生えたような質感のレンガの壁モデルを作って」

```text
dmm capabilities --json
dmm work begin "レンガの壁を作成中"
dmm new stone_ruins/styles/brick_moss
dmm apply stone_ruins/styles/brick_moss --file style.json
dmm new stone_ruins/textures/wall_brick
dmm apply stone_ruins/textures/wall_brick --file texture.json
dmm generate stone_ruins/textures/wall_brick
dmm render texture stone_ruins/textures/wall_brick --tile 2x2
dmm new stone_ruins/parts/wall_brick --from stone_ruins/parts/wall_plain
dmm set stone_ruins/parts/wall_brick materials.wall=wall_brick
dmm set stone_ruins/parts/wall_brick "name=苔むしたレンガ壁" "memo=通路の基本の壁"
dmm set stone_ruins/parts/barrel "mounts.0.name=ふたの上" "mounts.0.memo=小物を置ける"
dmm set forest/textures/leaf_green "name=緑の葉" "memo=木から散る葉"
dmm render part stone_ruins/parts/wall_brick --angles 4
dmm set stone_ruins/parts/torch placement.on=wall placement.height=2.4
dmm render dungeon stone_ruins --place parts/torch
dmm render dungeon --map corridor
dmm validate stone_ruins
dmm work end
```

AI は画像を自分で見て直してから、作業を終える。書き出しは、人間が確認した後に行う。
