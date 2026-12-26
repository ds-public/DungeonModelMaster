# DungeonModelMaster

グリッドベースのダンジョン RPG の迷宮パーツ（壁、扉付き壁、床、天井、単純なオブジェクト）の 3D モデル（FBX）とテクスチャを作成するツールを開発する。AI が作成し、人間が GUI で確認して言葉で修正を指示する。

## 仕様

- [要件定義書](documents/01-Requirements.md) を正本とする。仕様書は `documents/` に格納し、一覧は [README](documents/README.md) に示す。
- 要件の状態は「確定」「案」「未決」で区別する。「案」と「未決」は、利用者が承認するまで実装の前提にしない。承認されたら要件定義書の状態を更新する。
- 技術検証（[記録](documents/02-TechnicalVerification.md)）と仕様の策定は完了し、初版（I1～I8）を 2026-12-20 に終えた。経過と、その後の変更は [開発記録](documents/09-DevelopmentLog.md) に残す。使い方は [説明書](Manual/index.html) に示す。検証用の試作 `Prototype/` は削除した（Git の `a032d3d` に残る）。

## 守ること

- FBX の生成と確認は Python 単体で行い、Blender を必要としない。
- GUI に、AI へのプロンプト入力欄や AI を呼び出す機能を設けない。
- AI の作業中は、GUI 全体を暗くして「作業中」と表示し、人間の入力を止める。
- 画風の参考作品のテクスチャや紋様を複製しない。
- 作業フォルダの外は、一覧の取得も含め、利用者の許可なく読まない。DBX_Client で読み書きしてよいのは `Assets/DungeonModelMaster` の中だけとする。
- 動作検証のために DBX_Client のほかの場所が必要なときは、作業ごとに、対象のパス、目的、読み取りか書き込みかを示して確認し、許可を得てから行う。許可はその作業に限り、次の作業に引き継がない。拒否された場合は、別の手段で同じ場所に触れない。この制限は本プロジェクトの作業にだけ適用する。
- 画風と見え方の合否は、利用者が画像を見て判断する。

## 開発

- 準備: `setup.bat dev`。コマンド: `dmm.bat`（例: `./dmm.bat list`）。GUI: `dmm-gui.bat`（プロジェクトを選ぶ画面で始まる）。`dmm.bat` の対象は、`--root <フォルダ>` で指定しなければ見本の `Samples/DungeonModel` とする。
- 試験: `.venv/Scripts/python.exe -m pytest -q`。変更したら全件を通す。
- パーツセットの指定がない依頼では、画面で開いているセットを対象にし、始める前に対象を伝える。`./dmm.bat current` で調べ、見本以外のプロジェクトなら、以後のコマンドに `--root` を付ける。
- `Samples/DungeonModel/assets/` の内容は、ファイルを直接編集せず `dmm` で変更する。
- 画面、コマンド、見本を変えたら、`Manual/` と `ReleaseNote/index.html` も直す。決まりは [08](documents/08-Manual.md) に示す。版は、利用者の指示があったときだけ上げる。
- 実装は `main` ブランチで行う。

## フォルダ構成

DungeonFloorMaster と揃える（確定）。

| フォルダ | 用途 |
| --- | --- |
| `ai_temporary/` | 自動試験や検証用のファイルなど、削除してもソフトウェアの動作に影響しない開発用のもの。Git で管理するのは `tests/` と `requirements-dev.txt` だけとする |
| `documents/` | 要件定義書と仕様書 |
| `dungeon_model_master/` | ソフトウェアの本体（Python パッケージ）。`src/` を挟まない |
| `Manual/` | 利用者向けの説明書 |
| `ReleaseNote/` | 利用者向けの更新履歴 |
| `packages/` | DungeonFloorMaster と共有するパッケージ |
| `tools/` | AI の応答の終了時に、画面の操作を戻す処理。AI のアプリのフックから呼び出す |
| `unity/` | `dmm unity` が利用先に置く、Unity 用のツールとシェーダーの原本。ソフトウェアの一部とする |
| `Samples/DungeonModel/` | 見本のプロジェクト。作成したセット（`assets/`）と、書き出し先（`output/`、Git で管理しない） |

AI の応答の終了時に画面の操作を戻す設定（`.claude/settings.json` と `.codex/hooks.json`）は、Git で管理する。利用者ごとの設定（`.claude/settings.local.json`）は管理しない。

## 情報の保存先

- 原則として、ツールのフォルダの外に、ツールに関わる情報を残さない。レジストリ、利用者のフォルダ（`%APPDATA%`、`%LOCALAPPDATA%`、`%TEMP%` など）、ほかの OS の同様の場所も使わない。ツールのフォルダを消せば、すべて消えるようにする。利用者が場所を選んで作ったファイルは除く。
- すべてのプロジェクトに共通の個人用の設定と作業用のファイルは、ツールのフォルダ直下の `.system/` に置く。Git で管理しない。
- ファイルや色を選ぶ画面は、Qt がレジストリに記録を残さないよう、`gui/qt_dialogs.py` の `FileDialog` と `ColorDialog` を使う。
- 外に保存しなければ動かない機能が必要になったら、実装する前に人間に確認する。
