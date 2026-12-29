# Windows Defender 誤検知への対応（申告・署名の下準備）

2026-12-29、Windows Defender が `OpenJane-Py.exe` を
`Trojan:Win32/Wacatac.B!ml` として検疫した。末尾の `!ml` は
シグネチャ一致ではなく機械学習による判定で、Wacatac は
「実行時に何かを展開する形のファイル」が入る汎用枠である。
PyInstaller 製 exe は構造がパッカーに似るため、未署名・
配布実績なしの段階ではこの誤検知を受けやすい。

この文書は、(1) Microsoft への誤検知申告にそのまま使える
文面と手順、(2) SignPath Foundation の無償コード署名の
申請下準備、(3) ビルド側で誤検知を下げるために実施済みの
対策をまとめたものである。申告の送信・署名申請の送信は
リポジトリ所有者が行う（ここでは行わない）。

## まず応急処置（利用者向け）

詳しくは [トラブルシュート](troubleshooting.md) の
「Defender に検疫された／ウイルス扱いされた」を参照。
要点は、配布元を確認したうえで保護履歴から復元し、必要なら
展開先フォルダだけを除外に入れること、WinRAR 等の一時展開
フォルダから直接実行しないことである。Defender 自体を
無効化したり、ドライブ全体を除外に入れたりしない。

## Microsoft への誤検知申告

### 手順

1. 検知された exe そのものを用意する（再ビルドすると
   ハッシュが変わり、申告の対象がずれる）。
2. SHA-256 を取得する。PowerShell なら
   `Get-FileHash .\OpenJane-Py.exe -Algorithm SHA256`、
   コマンドプロンプトなら
   `certutil -hashfile OpenJane-Py.exe SHA256`。
3. [Microsoft Security Intelligence ファイル提出ポータル](https://www.microsoft.com/en-us/wdsi/filesubmission)
   にサインインして提出する。
   - 提出者の区分は **Software developer**（ソフトウェア開発者）。
   - 申告内容は **Incorrectly detected as malware/malicious**
     （マルウェアとして誤検知）。
   - 検知されたファイル、検知名
     `Trojan:Win32/Wacatac.B!ml`、製品名・バージョン、
     入手元（GitHub Actions 成果物 / Release の URL）を添える。
   - 対象製品は Microsoft Defender Antivirus、定義
     （セキュリティインテリジェンス）のバージョンも
     保護の履歴／更新画面で確認して添える。
4. 提出後は申請 ID を控え、申請履歴ページで状態
   （Submitted / In progress / Closed）を追う。判定に
   不服がある場合は、開発者区分で提出しておくと
   付いてくる連絡フォームから再調査を依頼する。
5. 誤検知と判定されたら、定義を更新してから同じ exe を
   再スキャンし、検疫されなくなったことを確認する。

注意: 申告が通っても効くのは**そのビルドのハッシュだけ**で
ある。コードが変わって再ビルドすればハッシュが変わり、
再び検知されることがある。つまり申告はリリース（配布する
ビルド）ごとに必要になり得る。恒久対策は下記のコード署名。

### 申告文面（英語、そのまま貼れる形）

`<...>` の部分だけ実際の値に置き換える。

```text
Subject: False positive detection of OpenJane-Py.exe as Trojan:Win32/Wacatac.B!ml

Hello,

I am the developer of OpenJane-Py, an open-source (MIT) desktop
application for Windows: a dat-compatible, three-pane browser for
2ch/5ch-style bulletin boards. The source code is public at
https://github.com/catwalk01/openjane-py and the executable was
built from that source by GitHub Actions (PyInstaller, onedir
layout, UPX disabled, unsigned alpha build).

Microsoft Defender quarantined the executable with the detection
name "Trojan:Win32/Wacatac.B!ml". I believe this is a false
positive from the machine-learning model: the program is a GUI
application written in Python (PySide6/Qt), and the PyInstaller
bootloader structure resembles a packer, but the program contains
no malware functionality. It does not download or execute remote
code. Network access is for bulletin-board data (subject.txt /
dat files), thumbnails and images in threads the user opens,
account login to the board services, and posting messages the
user writes. External commands run only when the user has
configured them (command.dat) and invokes them.

File: OpenJane-Py.exe
Version: 0.1.0 alpha
SHA-256: <SHA-256 of the submitted file>
Detection name: Trojan:Win32/Wacatac.B!ml
Source repository: https://github.com/catwalk01/openjane-py
Build: GitHub Actions artifact / Release <URL>

Please re-analyze the file and remove the detection if it is
confirmed to be a false positive. Thank you.
```

### 申告文面（日本語版、参考）

```text
件名: OpenJane-Py.exe の Trojan:Win32/Wacatac.B!ml 検知は誤検知です

OpenJane-Py の開発者です。OpenJane-Py は MIT ライセンスの
オープンソースの Windows 向けデスクトップアプリで、dat 互換・
3ペインの 2ch/5ch 系掲示板ブラウザです。ソースは
https://github.com/catwalk01/openjane-py で公開しており、exe は
そのソースから GitHub Actions でビルドしたものです
（PyInstaller、onedir 形式、UPX 無効、未署名の α版）。

Microsoft Defender がこの exe を
「Trojan:Win32/Wacatac.B!ml」として検疫しました。末尾の !ml が
示すとおり機械学習による判定であり、PyInstaller のブート
ローダ構造がパッカーに似ているための誤検知だと考えます。
本プログラムにマルウェアとしての機能はなく、リモートコードの
ダウンロードや実行はしません。通信は、掲示板データ
（subject.txt / dat）、開いたスレ内のサムネイル・画像の取得、
掲示板サービスへのログイン、ユーザーが書いたメッセージの
投稿に限られます。外部コマンドは、ユーザーが設定
（command.dat）して実行したときだけ動きます。

ファイル: OpenJane-Py.exe
バージョン: 0.1.0 alpha
SHA-256: <提出ファイルの SHA-256>
検知名: Trojan:Win32/Wacatac.B!ml
ソース: https://github.com/catwalk01/openjane-py
ビルド: GitHub Actions 成果物 / Release <URL>

再解析のうえ、誤検知であれば検知の解除をお願いいたします。
```

## SignPath Foundation 無償コード署名の申請下準備

恒久対策はコード署名である。SignPath Foundation は
オープンソースプロジェクト向けに無償で Authenticode 署名を
提供しており、GitHub Actions でビルドした成果物を提出して
署名してもらう形になる。申請の送信はリポジトリ所有者が
行う。ここでは条件チェックと申請文面の下準備だけを行う。

### 条件チェック（2026-12-29 時点）

- [x] OSI 承認ライセンス: MIT（`LICENSE`）
- [x] 公開リポジトリ: https://github.com/catwalk01/openjane-py
- [x] 自動ビルド: GitHub Actions（push のたびに
      `OpenJane-Py-win64.zip` を成果物として出力）
- [x] 機能の説明: README に記載
- [ ] **署名する形で既にリリース済み**: 未達。α版を
      GitHub Release に一度出してから申請する順番になる
- [ ] 参加者全員の MFA（GitHub / SignPath）: 所有者が確認
- [ ] コード署名ポリシーの公開: README に下準備済み
      （下記「コード署名ポリシー」節）。申請時点では
      英語見出し「Code signing policy」をホーム
      （README）とダウンロード／リリースページに置き、
      帰属表示文・チーム役割（Authors / Reviewers /
      Approvers と担当者）・プライバシー文
      （「This program will not transfer any information
      to other networked systems unless specifically
      requested by the user or the person installing or
      operating it」またはプライバシーポリシーへの
      リンク）をそろえる必要がある
- [ ] リリースごとの手動承認: Foundation 署名は毎回、
      指名された承認者の承認が要る運用になる
- [ ] 評判（reputation）: 実行ファイルは「検証可能な
      評判」が要ると明記されている。リリースして
      使われている実績が申請の前提になる
- [ ] メタデータ制限: 署名する全バイナリで product name
      属性をプロジェクト名に、product version 属性を
      ビルド内で同一値にそろえて強制する設定が要る
      （現行 version_info.txt はその形になっている）

### 申請文面（英語、そのまま使える形）

```text
Project name: OpenJane-Py
Repository: https://github.com/catwalk01/openjane-py
License: MIT
Description: OpenJane-Py is an open-source Windows desktop
application: a dat-compatible, three-pane browser for
2ch/5ch-style bulletin boards, reimplemented in Python
(PySide6/Qt) from the legacy Delphi OpenJane. It is currently
in alpha (0.1.0) and distributed as a PyInstaller onedir build
produced by GitHub Actions.
Artifacts to sign: OpenJane-Py.exe (Windows x64, built by
GitHub Actions from this public repository)
CI system: GitHub Actions
```

申請先は SignPath Foundation の申請ページ
（https://signpath.org/apply 。条件の正本は
https://signpath.org/terms.html ）から。
承認後は、SignPath の GitHub 連携で Actions 成果物を提出し、
承認者が承認すると署名済み exe が返る形になる。申請時点で
README のコード署名ポリシーに次の帰属表示を入れる
（署名開始後ではない）。

> Free code signing provided by SignPath.io, certificate by
> SignPath Foundation

### コード署名ポリシー（README 掲載文）

README の「コード署名ポリシー」節に掲載済み。要点は、
署名するのはこの公開リポジトリの GitHub Actions で
ビルドした成果物だけで、ローカルでビルドしたバイナリは
署名しないこと、現時点では未署名であること。

## ビルド側で誤検知を下げるために実施済みの対策

効果はいずれも推定であり、検知が消える保証はない。
署名と配布実績が本命で、以下は補助である。

- **UPX 無効**（推定: 圧縮・展開の形がパッカーらしく
  見えるのを避ける）。`packaging/openjane.spec` で
  `upx=False` を明示済み（EXE / COLLECT 両方）。
- **onedir 形式**（推定: onefile の「起動のたびに一時
  フォルダへ展開して実行」がドロッパーらしく見えるのを
  避ける）。既定は onedir で、onefile は環境変数で
  明示したときだけ。
- **バージョン情報の埋め込み**: `packaging/version_info.txt`
  で CompanyName / FileDescription / FileVersion /
  InternalName / LegalCopyright / OriginalFilename /
  ProductName / ProductVersion と prerelease フラグを
  exe に埋め込んでいる（推定: 出所不明の素の exe より
  判定材料が増える）。
- **アイコンの埋め込み**: 生成できないままアイコン無しの
  exe を作らないよう、spec 側で生成を必須にしている。
- **マニフェスト**: PyInstaller 既定のマニフェスト
  （DPI 対応等）をそのまま使い、UAC 昇格は要求しない
  （`uac_admin` は既定の False）。管理者権限を要求する
  形は判定を悪くし得るため、要求しない方針を維持する。
