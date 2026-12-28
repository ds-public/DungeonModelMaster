# DungeonModelMaster

グリッドで作られた迷宮を歩く 3D ダンジョン RPG の、パーツの 3D モデル（FBX）とテクスチャを作るツールです。壁、扉付きの壁、床、天井、柱、階段、置物、炎や霧などを作れます。AI がコマンドでパーツを作り、人間が画面で確かめて、言葉で直してもらいます。

![見本の「石の遺跡」をプレビューで歩いている画面](Manual/images/window_preview.png)

図のある[マニュアル](https://ds-public.github.io/DungeonModelMaster/Manual/)と[更新履歴](https://ds-public.github.io/DungeonModelMaster/ReleaseNote/)は、ブラウザで読めます。導入した後は、画面の「ヘルプ」からも開けます。手元のファイルは `Manual/index.html` と `ReleaseNote/index.html` です。

人物やモンスター、石像などの有機的な形と、当たり判定のデータは作れません。

## 導入

必要なものは、Windows 11、Python 3.15、OpenGL 3.3 以上に対応したグラフィックス、インターネット接続です。

1. [Python](https://www.python.org/) 3.15 を導入し、PATH に登録します。
2. PowerShell でこのフォルダを開き、次を実行します。このフォルダの中だけに、必要なライブラリを導入します。

```powershell
.\setup.bat
```

3. `Setup completed.` と表示されたら、見本のテクスチャを生成します。30 秒ほど掛かります。

```powershell
.\dmm.bat generate
```

Python を更新した場合と、フォルダを移した場合は、`setup.bat` をもう一度実行してください。

## 試す

1. `dmm-gui.bat` をダブルクリックし、見本の `Samples\DungeonModel` を選んで「開く」を押します。
2. 「プレビュー」のタブを開き、迷宮を 1 度クリックすると、W、A、S、D キーで中を歩けます。

見本には「石の遺跡」と「森」の 2 つのパーツセットがあります。

## AI に作ってもらう

コマンドを実行できる AI に、このフォルダを開いてもらい、次のように頼みます。ツール自体に AI は入っていません。

> 黄色みがかった茶色で、ところどころ苔が生えたレンガの壁を作ってください。

- 画面でパーツセットを開いておくと、AI はそれを対象にします。
- 画面で変えた内容は、頼む前に `Ctrl+S` で保存してください。AI の作業中は画面が暗くなり、操作できません。

ほかの頼み方は、[AI にパーツを頼む](https://ds-public.github.io/DungeonModelMaster/Manual/ai.html)に示します。

## ゲームやマップで使う

AI に「書き出して」と頼むと、プロジェクトの `output` フォルダに書き出します。

- マップを作るツール [DungeonFloorMaster](https://github.com/ds-public/DungeonFloorMaster) で、迷宮のパーツとして使えます。
- Unity 6（URP、Linear 色空間）には、取り込み用のツールがあります。
- Godot では、FBX とテクスチャを読み込めます。マテリアルと扉の動きは、Godot の側で用意します。

手順は、[ゲームやマップで使う](https://ds-public.github.io/DungeonModelMaster/Manual/export.html)に示します。

## 開発する人へ

開発の決まりは [AGENTS.md](AGENTS.md)、仕様書の一覧は [documents/README.md](documents/README.md) にあります。次のコマンドで、開発用のライブラリの導入と試験ができます。

```powershell
.\setup.bat dev
```

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

コマンドだけを使う場合は `.\setup.bat cli` で、画面用のライブラリを省けます。

## ライセンス

このソフトウェアは [MIT ライセンス](LICENSE.txt)（[日本語の参考訳](LICENSE.ja.txt)）で公開しています。

Copyright (c) 2026 DS-Works
