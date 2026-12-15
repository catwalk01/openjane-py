# OpenJane-Py — 現代版 OpenJane

Delphi 製 OpenJane を現在の Python で置き換えた、dat 互換・3ペイン・
スキン対応の 5ch ブラウザ。Jane Style / Jane Xeno 系の操作感を
現代化して再実装した非公式プロジェクトです。
Project Open Jane、Jane Style、Jane Xeno、5ch とは無関係です。

## 特徴

- **dat 互換**: 旧 Jane と同じ dat 形式・ログ配置
  （`Log/2ch/<カテゴリ>/<板名>/<キー>.dat` + idx/idb）。
  板一覧は `jane2ch.brd`（実行ファイル直下）に保存。
  差分取得（Range）・条件付き取得（If-Modified-Since）対応。
- **3ペイン + 分離**: 板一覧 / スレッド一覧 / スレッド表示。
  ペインやタブを分離して別モニタへ、分割ビュー、多段タブ
  （スレ一覧タブ／スレ欄タブで別設定）、タブロック、
  タブサイズ設定（幅・高さpx）、最前面固定。
  スレ一覧は番号・レス・取得・新着・since（分まで表示）・勢いで
  ソート可能。
- **書き込み**: bbs.cgi 投稿・スレ立て・確認画面（同意文表示）、
  Cookie 保持、Samba 待ちカウントダウン、BE チェックと
  `BEIDList.txt`（実行ファイル直下、`メアド:パスワード`）による
  複数 BEID 切り替え。絵文字・特殊文字・クォーテーションは
  数値文字参照で書き込み・表示でき、名前・スレタイ等も復元する。
- **下書きモード**: スレ立て/レスの下書きリスト（自動保存）。
  ステータスバー Ctrl+右クリックでスレ立て下書き、
  Shift+クリックでレス下書き。書き込み画面を閉じても下書きに残る。
- **スキン対応**: Header/Res/NewRes/PopupRes/BookMark/NewMark、
  `<THREADNAME/>` `<THREADURL/>` `<GETRESCOUNT/>` `<MESSAGENOBR/>`
  等のキーワード、一行スキン、CustomSkin.ini による板別スキン。
  実行ファイル直下の `skin` フォルダに置くだけで使える。
- **レス表示**: 通常 / アウトライン / ツリー表示、
  人気レス抽出（アンカー数の閾値設定）、NG・あぼーん、
  書き込み数に応じたID色分け（4段階、既定2/3/10/20レス、
  閾値と色を設定可能）、ID横の [何回目/総数] 表示と
  IDマウスオーバーでそのIDのレス一覧ポップアップ、
  インライン画像サムネイル（切替可）、絵文字の Unicode 復元。
- **ログ検索**: SQLite FTS5（trigram）で dat フォルダ内を高速検索。
  演算子（AND/OR/NOT/フレーズ/フィールド指定）、正規表現、
  年・月・日・期間の絞り込み、本文/タイトル範囲切替、履歴とハイライト。
- **操作**: マウスジェスチャ（描いて割り当てる編集画面）、
  keyconf.ini / mouse.dat、右クリックメニュー、ドラッグ＆ドロップ、
  Ctrl+F 検索バー（フォーカス連動）、Ctrl+ホイールで文字サイズ、
  領域別フォントサイズ、ライト/ダークテーマ、オートリロード。
- **画像**: ポップアッププレビュー、タブ式ビューア（見開き二画面・
  右開き／左開き、ホイールでタブ移動、全画面 F11、最前面固定、
  ウィンドウ位置・サイズ記憶、右クリックで外部ブラウザ／保存／コピー）、
  Susie プラグイン対応（Windows のみ）。

## 実行

```sh
python3 -m venv .venv
.venv/bin/pip install PySide6
PYTHONPATH=src .venv/bin/python -m openjane.app
```

ログ・設定・Cookie は実行ファイル直下の `Log` フォルダに保存されます。

## Windows 64bit 版 exe

GitHub Actions が push のたびにビルドし、`OpenJane-Py-win64.zip` を
アーティファクトとして出力します。手元では `packaging\build.bat`
（Python 3.11+ 64bit）でもビルドできます。

## ライセンス

依存ライブラリ等の表示は [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)
を参照してください。PySide6 / Qt は LGPLv3 で使用しています。
