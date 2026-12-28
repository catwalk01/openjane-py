# 認証情報保存・設定バックアップ設計

ポータブル性（exe 直下 `config/`・`Logs/` 基準、`%APPDATA%` 等へ
自動保存しない）と安全性を両立するための設計メモ。

## 変更対象ファイル

| ファイル | 役割 |
|---|---|
| `src/openjane/credentials.py`（新規） | 保存ポリシー、config マスク、DPAPI ストア |
| `src/openjane/config.py` | `credential_storage` / `backup_credential_policy`、保存時の除外・旧平文移行、復号失敗時の縮退 |
| `src/openjane/backup.py` | バックアップ除外／暗号化／平文（手動のみ）、manifest 拡張、復元フォールバック、旧世代検出 |
| `src/openjane/backupops.py` | ポリシー受け渡し、平文手動確認、旧世代警告、復元結果の区別表示 |
| `src/openjane/settings_dialog.py` | 設定項目、BEIDList インポート、旧バックアップ整理 |
| `src/openjane/write_dialog.py` | インポート済み／OS保護アカウントの利用 |
| `src/openjane/app.py` | Cookie 永続化をオプトイン時のみに限定 |
| `src/openjane/profiles.py` | プロファイル複製で認証ポリシーを持ち回らない |
| `tests/test_credentials_security.py`（新規） | 平文非混入・manifest・除外/復号失敗の区別・非秘匿維持 |

## 認証情報の保存（設定→書く→アカウント「認証情報の保存」）

- **保存しない（セッション中のみ・既定）**: UPLIFTメール/パスワード、sid、
  BE メール/パスワード、最後に選んだ BE メールはメモリ保持のみ。
  `config.json` とその `.bak` 世代、DPAPI ストア、Cookie ファイルへ
  残さない。
- **OS保護で保存する（Windows DPAPI）**: 明示オプトイン。
  `config/credentials.dpapi` に同一 Windows ユーザーだけが復号
  できる形で保存する。別 PC・別ユーザーでは復号できず、認証情報
  だけ再入力待ちになる（他の設定は正常に読める）。DPAPI が
  使えない環境では平文へ落とさずセッション保持へ縮退する。
- **平文で保存する（非推奨）**: 明示オプトインのみ。従来互換。
- 旧 `config.json` の平文は移行のためそのセッションでは読み込むが、
  次回保存でポリシーに従って取り除かれ、起動時にステータスバーで
  知らせる。
- `BEIDList.txt` は既定の自動保存先ではなく、手動配置／
  「BEIDList.txt をインポート…」の読み込み元として扱う。
  インポートしたアカウントは選択中の保存方法で扱い、元ファイルは
  変更しない。

## 設定バックアップ（設定→データと接続→バックアップ「認証情報の含め方」）

- **認証情報を除外する（既定）**: `config.json` のパスワード／
  トークン／メール系フィールドをマスクし、`BEIDList.txt`、
  `cookies.txt`、`external_cookies.txt`（外部板の認証Cookie。
  設定→書く→アカウント「外部板の認証Cookieを保存する」既定
  オンで永続化する分）、`credentials.dpapi` を含めない。
- **暗号化済み認証情報のみ含める**: 認証情報を DPAPI で暗号化した
  `_openjane_credentials.dpapi` エントリだけを追加する。暗号化
  できない環境では平文へ落とさず除外し、manifest に理由を残す。
- **平文も含める（非推奨・手動のみ）**: 自動・日次・週次・月次・
  復元前の退避には決して含めず、手動作成時の警告ダイアログで
  確認した場合だけ含める。

### manifest 拡張スキーマ（後方互換）

`version` は 1 のまま、任意フィールドを追加する（旧版は無視）。

```json
{
  "version": 1,
  "kind": "auto",
  "created_at": "2026-12-24T22:00:00",
  "files": [{"path": "config.json", "size": 123, "sha256": "..."}],
  "credentials_stripped": true,
  "credential_mode": "excluded",
  "stripped_files": ["BEIDList.txt", "cookies.txt"]
}
```

`credential_mode` は `excluded` / `encrypted` / `plain`。
メタデータの無い旧世代は `legacy-plain`（平文入りの可能性）と
して扱い、起動時・復元画面・設定画面で警告と整理導線を出す。

## 復元・フォールバック

1. ZIP 破損・manifest のパス／サイズ／sha256 不一致は、現行
   `config/` を一切変更せず理由を表示して中断する。
2. 検証を通ったら現状を「復元前の退避」（5 世代保持）へ残して
   から当てる。途中失敗時は退避から巻き戻す。復元後は再起動まで
   メモリ上の旧セッションを書き戻さない。
3. 認証情報の結果を区別して通知する:
   - 除外世代: 「除外して保存されていたため現在のものを保持」
     （`stripped_preserved`）。除外ファイルの不在はエラーにしない。
   - 暗号化世代の復号失敗: 「復号できなかったため未復元
     （再入力）」（`decrypt_failed`）。非秘匿設定（レイアウト・
     スキン・`MenuConfig.ini`・`keyconf.ini` 等）は復元し、
     認証情報だけ未設定へ縮退する。
   - 平文／旧世代: 平文が含まれていた旨を明示する。

## 旧世代バックアップ

`config/backups/` に平文入り ZIP が残っている可能性があるため、
起動時ステータスバー、復元ダイアログ、設定→データと接続→バックアップの
「平文入りの可能性がある旧バックアップを整理…」で件数を知らせ、
確認後に削除して認証情報除外で作り直す導線を用意する。
