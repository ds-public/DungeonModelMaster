# 08 説明書

利用者向けの説明書は、[Manual](../Manual/index.html) に移した（2026-12-27）。画面の「ヘルプ」の「マニュアル」からも開ける。以前の内容は Git に残る。

## 利用者向けの文書の更新

- 画面、コマンド、見本を変えたら、[Manual](../Manual/index.html) の該当するページと画像を直し、[ReleaseNote](../ReleaseNote/index.html) に日付と内容を加える。時刻は書かず、同じ版に同じ日付があれば、その一覧の先頭に加える。
- 版は、利用者の指示があったときだけ上げる。`dungeon_model_master/__init__.py` の `__version__` と `pyproject.toml` を直し、ReleaseNote の先頭に新しい版の見出しを加える。
- リンク、説明書の手順のコマンド、版の一致は、`ai_temporary/tests/test_manual.py` で確かめる。
