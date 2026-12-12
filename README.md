# OpenJane-Py — 現代版 OpenJane

Delphi 製 OpenJane（約36,000行）を、現在の Python で置き換えた
dat 互換・3ペイン・スキン対応の 2ch/5ch ブラウザ。

## 特徴

- **dat 互換**: 旧 OpenJane と同じ dat 形式・ログ配置（`Log/<板>/<キー>.dat`）。
  既存の Jane ログをそのまま読める。差分取得（Range）・条件付き取得対応。
- **3ペイン**: 板ツリー | スレッド一覧 | スレッド表示（PySide6 + QWebEngineView）。
- **スキン対応**: 旧 Jane のスキン形式（Header.html / Res.html / NewRes.html /
  PopupRes.html、`<NUMBER/>` `<NAME/>` `<MESSAGE/>` 等のプレースホルダ）に互換。
  `style.css` を置けば CSS テーマになる。既定スキンはダークモード対応。
- **絵文字表示の最適化**: dat 内の数値文字参照（`&#x1F600;`）を Unicode 絵文字へ
  復元し、カラー絵文字フォントで描画。画像置換しないので拡大・コピー・検索が効く。
- **過去ログ検索の最適化**: SQLite FTS5（trigram）で全 dat をインデックス化。
  旧版の全ファイル走査 grep と違い、日本語部分文字列検索が即座に返る。
  ファイルの mtime/size で差分だけ再インデックスする。

## 構成（旧ユニットとの対応）

| Python | 旧 Delphi | 役割 |
|---|---|---|
| `src/openjane/dat.py` | U2chThread / U2chBoard / U2chCatList | dat・subject.txt・bbsmenu のパース |
| `src/openjane/model.py` | TBoard / TThreadItem | データモデル |
| `src/openjane/net.py` | UAsync / HTTPSub | 差分取得・gzip・条件付き取得 |
| `src/openjane/skin.py` | UDat2HTML | スキンテンプレート |
| `src/openjane/render.py` | UDat2HTML / HogeTextView | 本文整形・アンカー・絵文字 |
| `src/openjane/search.py` | UGrepDlg | 過去ログ検索（FTS5） |
| `src/openjane/post.py` | UWriteForm | 書き込み・確認画面 |
| `src/openjane/ng.py` / `favorites.py` | NG / UFavorite | あぼーん・お気に入り |
| `src/openjane/readstate.py` | idx ファイル | 既読管理 |
| `src/openjane/app.py` | Main.pas | 3ペインGUI・タブ・ポップアップ |

コア（dat/model/net/skin/render/search）は標準ライブラリのみ。
GUI だけ PySide6 が必要。

## 実行

```sh
python3 -m venv .venv
.venv/bin/pip install PySide6
PYTHONPATH=src .venv/bin/python -m openjane.app --log-dir Log --skin skins/default
```

既存の Jane ログを使う場合は `--log-dir` にそのフォルダを指定する。
過去ログ検索はツールバーの検索欄から（初回はインデックス構築が走る）。

## Windows 64bit 版 exe のビルド

PyInstaller はクロスコンパイルできないため、exe のビルドは
Windows 上（または GitHub Actions）で行う。準備はすべて済んでいる。

- **手元で**: `packaging\build.bat` をダブルクリック（Python 3.11+ 64bit が必要）。
  `dist\OpenJane-Py\OpenJane-Py.exe` ができる。
  PowerShell なら `.\packaging\build.ps1`（`-OneFile` で単一 exe）。
- **CI で**: GitHub に push して Actions の「Build Windows exe」を実行すると
  `OpenJane-Py-win64.zip` がアーティファクトとして得られる。

最適化の内容: onedir 形式（QtWebEngine の一時展開がなく起動が速い）、
使わない Qt モジュールの除外、UPX 無効（QtWebEngine 破損と誤検知回避）、
コンソール窓なし、アイコン・バージョン情報付き。
ログ・設定・Cookie は `%APPDATA%\OpenJane-Py` に保存される。

## テスト

```sh
python3 -m pytest tests/   # または tests/test_core.py の関数を直接実行
```

## 実装済み（2026-12-13 追加）

- **書き込み**: bbs.cgi 投稿・スレ立て、確認画面（subbbs.cgi）フロー、
  Cookie 保持、sage。ツールバーの「書き込む」「新規スレッド」から。
- **お気に入り・NG・あぼーん**: 板／スレッドのお気に入り（板ツリー先頭）、
  NGワード／ネーム／メール／ID／正規表現、通常・透明あぼーん。JSON 保存。
- **画像ビューア・ポップアップ**: 画像URLのサムネイル埋め込み、クリックで
  ビューア表示、アンカー >>N ホバーでレスポップアップ。
- **スレッドタブ・既読管理**: タブで複数スレッド、既読数から新着を
  NewRes スキンで描画、スレッド一覧に未読数表示。

## Jane Style 相当の完成度（2026-12-13）

設定・データファイルはログフォルダ（Windows: `%APPDATA%\OpenJane-Py\Log`）に置く。
サンプルは `sample/` フォルダ参照。

| Jane Style | OpenJane-Py |
|---|---|
| Jane2ch.ini | config.json（設定ダイアログ: 基本/書き込み/あぼーん/アカウント/接続） |
| jane2ch.brd | boardlist.json（板一覧キャッシュ、起動時に即表示→更新） |
| favorites.dat(.bak) | favorites.json（世代バックアップ付き保存） |
| session.dat | session.dat（終了時の板・タブを次回復元） |
| name.dat / mail.dat | 同名ファイル（書き込み欄の履歴コンボボックス） |
| kakikomi.txt | 同名ファイル（書き込み履歴） |
| NGnames/NGaddrs/NGwords/NGid/NGEx/NGThread.txt | NG管理ダイアログ＋同名txtの取り込み/書き出し、あぼーん回数記録 |
| AAList.txt | 同名ファイル（書き込み画面のAAボタン） |
| ReplaceStr.txt | 同名ファイル（タブ区切り、rxで正規表現） |
| WriteWait.ini | 同名ファイル（Samba待ちカウントダウン、規制時に自動学習） |
| command.dat / URLExec.dat | 同名ファイル（外部コマンドメニュー、URLクリック実行） |
| SearchEngineList.ini / SearchHistory.txt | 同名ファイル |
| RecentlyClosed/Read/Wrote.dat | 同名ファイル（履歴メニュー） |
| brdcustomize.ini | 同名ファイル（板別 名前/メール/スキン） |
| mtoolbar.txt | 同名ファイル（ツールバー構成） |
| keyconf.ini | 同名ファイル（全アクションのキー＋メニューキャプション変更。ツール→keyconf.ini更新で書き出し） |
| mouse.dat | 同名ファイル（右ボタンドラッグのジェスチャ→アクション） |
| VwCache / ImageView.ini | VwCache フォルダ（画像キャッシュ、設定でON/OFF） |
| Sound フォルダ | Sound/ に wav（新着時に再生、Windowsのみ） |
| BookMark.html / NewMark.html | スキン対応（ここまで読んだ／新着区切り） |
| account.cfg / BEIDList.txt | 設定のアカウントタブ（sid は投稿に付与） |
| Proxy.txt | 設定の接続タブ（Proxy URL） |

## まだ無いもの（今後の課題）

- ●ログインの自動実行（sid の手動設定は可）、BEログイン
- Susieプラグイン
- ID・ワッチョイの色分け、レス抽出表示

## ショートカット（Jane Style デフォルト準拠）

Ctrl+W タブを閉じる / Ctrl+R 新着チェック / Ctrl+Enter URLジャンプ /
F4・Shift+F4 ペイン移動 / Alt+←→ 戻る・進む /
Shift+Ctrl+X お気に入りを板として開く / Shift+Ctrl+Y ログ一覧 /
Shift+Ctrl+N 新着スレを一件開く / Ctrl+↑↓ 前後のレス /
Ctrl+I ビューア表示切替 / Ctrl+F 検索フォーカス /
Ctrl+PgUp/PgDn タブ切替 / Shift+F5〜F7・Ctrl+F5/F6 別ウィンドウの配置

固定キー: スレッド一覧で Enter/O/N/H 開く、Delete ログ削除、A お気に入り、
M 印、L/T URLコピー、S ソート。レス表示欄で数字キー レスジャンプ、
Ctrl+数字 ポップアップ、BackSpace/Shift+BackSpace 進む/戻る。
書き込み画面で Ctrl+Space AAリスト。

マウスジェスチャ既定: ←戻る →進む ↑前タブ ↓次タブ ↓→タブを閉じる
↑↓新着チェック →↓次のレス →↑前のレス（mouse.dat で変更可）
