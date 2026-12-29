# OpenJane-Py

Delphi 製 OpenJane を現在の Python で置き換えた、dat 互換・3ペイン・
スキン対応の 5ch ブラウザ。Jane Style / Jane Xeno 系の操作感を
現代化して再実装した非公式プロジェクトです。
Project Open Jane、Jane Style、Jane Xeno、5ch とは無関係です。

対象環境は Windows 64bit（exe 配布）と、Python 3.11+ / PySide6 が
動く環境（ソース実行）です。この README は入口と
クイックスタートに絞り、詳しい仕様は
[仕様](docs/spec.md)、困ったときの対処は
[トラブルシュート](docs/troubleshooting.md) に分けています。
認証情報の保存とバックアップの安全性は
[認証情報・バックアップ設計](docs/credentials-backup.md) を参照。
調整中の挙動には [調整中] と添えます。

## α版について（最初に読んでください）

現在は **0.1.0 α版** です。みんなに使ってもらって不具合を
見つけるための段階で、正式版・ベータ版ではありません。
機能は一通りそろっていますが、Windows 実機での確認が
済んでいない経路が多く残っています。挙動・設定形式は
今後変わることがあります。

使う前に、次の点だけ確認してください。

- **大事なログ・設定はバックアップしてから**使ってください。
  既存の Jane 系フォルダをそのまま指すより、別フォルダに
  展開して「設定→データと接続→Janeからインポート」で
  取り込む方法を推奨します（元フォルダは書き換えません）。
- **Jane Xeno と同じ `Logs` フォルダを同時共有・同時起動
  しないでください。** データベース形式に互換性はなく
  （後方互換なし）、同時共有は未保証です。
- **未検証のものがあります。** 特に UPLIFT の実ログインと、
  認証情報の OS 保護保存（DPAPI）は実アカウント・実機での
  確認が済んでいません。うまくいかない場合は理由表示と
  あわせて報告してもらえると助かります。
- exe は**未署名**です。初回起動時に Windows の
  SmartScreen が「WindowsによってPCが保護されました」と
  出すことがあります。その場合は「詳細情報」→「実行」で
  起動できます。配布元がこのリポジトリの Release /
  Actions 成果物であることを確認してから実行してください。
  また、Windows Defender が
  `Trojan:Win32/Wacatac.B!ml` として検疫することがあります
  （機械学習判定による誤検知）。その場合の復元・除外の
  手順は [トラブルシュート](docs/troubleshooting.md) を
  参照してください。

### 不具合の報告

GitHub の Issue で報告してください（テンプレートがあります）。
次の情報があると再現・修正が速くなります。

- バージョン（ヘルプ→バージョン情報。例: 0.1.0 α版）と、
  exe かソース実行か
- 何をしたら何が起きたか（手順・期待した動作・実際の動作）
- 板・スレの URL（公開できる範囲で）
- 落ちた場合は、実行ファイル直下 `Logs/crash.log` の
  末尾（該当時刻の分）
- スクリーンショット（あれば）

パスワード・BEID・Cookie の中身は貼らないでください。

## クイックスタート

ソースから実行する方法と、Windows 64bit 版 exe のビルド方法です。
通常の利用は exe、開発・確認はソース実行を想定しています。

### ソースから実行

```sh
python3 -m venv .venv
.venv/bin/pip install PySide6
PYTHONPATH=src .venv/bin/python -m openjane.app
```

スレログ・検索索引・画像キャッシュは実行ファイル直下の `Logs` フォルダ（旧既定 `Log` は起動時に `Logs` へ引き継ぐ）、
設定・状態・Cookie は実行ファイル直下の `config` フォルダに保存されます。

### Windows 64bit 版 exe

GitHub Actions が push のたびにビルドし、`OpenJane-Py-win64.zip` を
アーティファクトとして出力します。手元では `packaging\build.bat`
（Python 3.11+ 64bit）でもビルドできます。

## ドキュメント

- [クイックスタート](#クイックスタート)（このページ）: 実行とビルド
- [仕様](docs/spec.md): ディレクトリ・画面・表示・書き込み・
  画像／動画・外部コマンド・検索などの詳しい仕様
- [トラブルシュート](docs/troubleshooting.md): 設定が戻る、
  ログやキャッシュ、検索、スキンなどで困ったときの対処
- [Defender 誤検知への対応](docs/defender-false-positive.md):
  Microsoft への誤検知申告の文面・手順と、コード署名の
  申請下準備
- [WINDOWS-CHECK.md](WINDOWS-CHECK.md): Windows 実機での確認項目
- [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md): 依存ライブラリの表示

## ライセンス・備考

依存ライブラリの表示と、開発中の備考です。

### ライセンス

依存ライブラリ等の表示は [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)
を参照してください。PySide6 / Qt は LGPLv3 で使用しています。
本プロジェクト自体は MIT ライセンスです（`LICENSE`）。

### コード署名ポリシー（Code signing policy）

現時点では exe は未署名です。コード署名を導入する場合は、
署名するのはこの公開リポジトリ
（https://github.com/catwalk01/openjane-py ）の GitHub Actions で
ビルドした成果物だけで、ローカルでビルドしたバイナリは
署名しません。署名の申請下準備（SignPath Foundation の
無償署名を想定）は
[Defender 誤検知への対応](docs/defender-false-positive.md) に
まとめています。

### 備考

- α版のため、挙動は今後変わることがあります [調整中]。
  Windows 実機での確認項目は `WINDOWS-CHECK.md` にまとめています。
- Jane Style / Jane Xeno の `BoardDB.db` とデータベース形式の
  互換性はありません（後方互換なし）。OpenJane-Py は
  `OpenJaneBoard.db` だけを使い、`BoardDB.db` には触りません。
  同じ `Logs` フォルダを両方で同時共有・同時起動する使い方は
  未保証です。移行は「Janeからインポート」で別フォルダへ
  取り込む方法を推奨します。
