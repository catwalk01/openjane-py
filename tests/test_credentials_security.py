"""認証情報保存・バックアップ除外の回帰テスト。"""
import json
import zipfile
from datetime import datetime
from pathlib import Path

import pytest

from openjane import credentials
from openjane.backup import (BackupError, create_backup,
                             legacy_plaintext_backups,
                             restore_backup)
from openjane.config import Settings

SECRET = "s3cret-password-value"
MAIL = "user@example.com"


def _config(tmp_path):
    config = tmp_path / "config"
    config.mkdir()
    (config / "config.json").write_text(json.dumps({
        "theme": "dark", "account_id": "acct",
        "account_password": SECRET, "session_id": "sid-value",
        "be_mail": MAIL, "be_password": SECRET,
        "be_last_mail": MAIL,
        "extra": {"api_token": SECRET, "keep": 1},
    }), encoding="utf-8")
    (config / "BEIDList.txt").write_text(
        f"{MAIL}:{SECRET}\n", encoding="utf-8")
    (config / "cookies.txt").write_text(
        f"DMDM={SECRET}", encoding="utf-8")
    (config / "MenuConfig.ini").write_text("[main]\n",
                                          encoding="utf-8")
    return config


def _zip_text(path):
    with zipfile.ZipFile(path) as zf:
        return "\n".join(
            zf.read(name).decode("utf-8", "replace")
            for name in zf.namelist())


def test_default_backup_excludes_plaintext(tmp_path):
    config = _config(tmp_path)
    info = create_backup(config, "auto",
                         now=datetime(2026, 12, 24, 22, 0, 0))
    text = _zip_text(info.path)
    assert SECRET not in text
    assert MAIL not in text
    assert info.credentials_stripped is True
    assert info.credential_mode == "excluded"
    with zipfile.ZipFile(info.path) as zf:
        names = zf.namelist()
        manifest = json.loads(zf.read("_openjane_backup.json"))
    assert "BEIDList.txt" not in names
    assert "cookies.txt" not in names
    assert manifest["credentials_stripped"] is True
    assert manifest["credential_mode"] == "excluded"
    assert "BEIDList.txt" in manifest["stripped_files"]


def test_plain_backup_only_manual_with_confirmation(tmp_path):
    config = _config(tmp_path)
    # 自動では平文ポリシーでも除外へ倒れる
    auto = create_backup(config, "auto", credential_policy="plain",
                         allow_plain=True,
                         now=datetime(2026, 12, 24, 22, 0, 0))
    assert SECRET not in _zip_text(auto.path)
    # 手動でも確認なしでは除外
    manual = create_backup(config, "manual",
                           credential_policy="plain",
                           now=datetime(2026, 12, 24, 22, 1, 0))
    assert SECRET not in _zip_text(manual.path)
    # 手動＋確認でのみ平文入り
    plain = create_backup(config, "manual",
                          credential_policy="plain",
                          allow_plain=True,
                          now=datetime(2026, 12, 24, 22, 2, 0))
    assert SECRET in _zip_text(plain.path)
    assert plain.credential_mode == "plain"


def test_stripped_restore_preserves_current_credentials(tmp_path):
    config = _config(tmp_path)
    info = create_backup(config, "manual",
                         now=datetime(2026, 12, 24, 22, 0, 0))
    # 非秘匿設定を変えてから復元
    data = json.loads((config / "config.json").read_text())
    data["theme"] = "light"
    (config / "config.json").write_text(json.dumps(data))
    result = restore_backup(config, info.path,
                            now=datetime(2026, 12, 24, 23, 0, 0))
    assert result.credential_status == "stripped_preserved"
    restored = json.loads((config / "config.json").read_text())
    assert restored["theme"] == "dark"  # 非秘匿は復元される
    assert restored["be_password"] == SECRET  # 現在分を保持
    assert (config / "BEIDList.txt").exists()
    assert (config / "cookies.txt").exists()
    assert result.pre_restore is not None


def test_tampered_backup_keeps_current(tmp_path):
    config = _config(tmp_path)
    info = create_backup(config, "manual",
                         now=datetime(2026, 12, 24, 22, 0, 0))
    with zipfile.ZipFile(info.path, "a") as zf:
        zf.writestr("extra.txt", "x")
    before = (config / "config.json").read_bytes()
    with pytest.raises(BackupError):
        restore_backup(config, info.path)
    assert (config / "config.json").read_bytes() == before


def _fake_crypto(monkeypatch):
    monkeypatch.setattr(credentials, "encrypt_bytes",
                        lambda data: b"ENC:" + data[::-1])
    monkeypatch.setattr(
        credentials, "decrypt_bytes",
        lambda data: data[4:][::-1] if data.startswith(b"ENC:")
        else (_ for _ in ()).throw(
            credentials.CredentialError("鍵不一致")))


def test_encrypted_backup_and_decrypt_failure(tmp_path,
                                              monkeypatch):
    _fake_crypto(monkeypatch)
    config = _config(tmp_path)
    info = create_backup(config, "auto",
                         credential_policy="encrypted",
                         now=datetime(2026, 12, 24, 22, 0, 0))
    assert info.credential_mode == "encrypted"
    assert SECRET not in _zip_text(info.path)
    # 復号できる環境では認証情報が戻る（DPAPIストアへ）
    (config / "BEIDList.txt").unlink()
    result = restore_backup(config, info.path,
                            credential_policy="encrypted",
                            now=datetime(2026, 12, 24, 23, 0, 0))
    assert result.credential_status == "included"
    assert (config / "BEIDList.txt").exists()
    assert (config / "credentials.dpapi").exists()
    restored = json.loads((config / "config.json").read_text())
    assert restored["theme"] == "dark"
    assert SECRET not in json.dumps(restored)

    # 復号失敗: 非秘匿は復元、認証情報だけ再入力待ち
    def _fail(data):
        raise credentials.CredentialError("鍵不一致")
    monkeypatch.setattr(credentials, "decrypt_bytes", _fail)
    data = json.loads((config / "config.json").read_text())
    data["theme"] = "light"
    (config / "config.json").write_text(json.dumps(data))
    result = restore_backup(config, info.path,
                            credential_policy="encrypted",
                            now=datetime(2026, 12, 24, 23, 30, 0))
    assert result.credential_status == "decrypt_failed"
    assert "復号できなかった" in result.credential_message
    restored = json.loads((config / "config.json").read_text())
    assert restored["theme"] == "dark"
    assert not (config / "BEIDList.txt").exists()


def test_settings_default_session_not_saved(tmp_path):
    settings = Settings()
    assert settings.credential_storage == "session"
    assert settings.backup_credential_policy == "exclude"
    settings.be_mail = MAIL
    settings.be_password = SECRET
    settings.account_password = SECRET
    path = tmp_path / "config.json"
    # 旧平文入りを置いてから保存しても .bak に残らない
    path.write_text(json.dumps({"be_password": SECRET}))
    settings.save(path)
    assert SECRET not in path.read_text()
    assert MAIL not in path.read_text()
    for suffix in (".bak", ".bak2", ".bak3"):
        bak = Path(f"{path}{suffix}")
        assert not bak.exists() or SECRET not in bak.read_text()
    # メモリ上は保持される
    assert settings.be_password == SECRET


def test_settings_os_store_roundtrip_and_failure(tmp_path,
                                                 monkeypatch):
    _fake_crypto(monkeypatch)
    settings = Settings()
    settings.credential_storage = "os"
    settings.be_mail = MAIL
    settings.be_password = SECRET
    settings._session_be_accounts = [
        {"mail": MAIL, "password": SECRET}]
    path = tmp_path / "config.json"
    settings.save(path)
    assert SECRET not in path.read_text()
    assert (tmp_path / "credentials.dpapi").exists()
    loaded = Settings.load(path)
    assert loaded.be_mail == MAIL
    assert loaded.be_password == SECRET
    assert loaded._session_be_accounts[0]["mail"] == MAIL
    # 復号失敗でも非秘匿設定は読める
    def _fail(data):
        raise credentials.CredentialError("鍵不一致")
    monkeypatch.setattr(credentials, "decrypt_bytes", _fail)
    loaded = Settings.load(path)
    assert loaded.be_password == ""
    assert loaded._credential_status.startswith("decrypt_failed")
    assert loaded.theme == settings.theme


def test_legacy_backup_detection(tmp_path):
    config = _config(tmp_path)
    folder = config / "backups"
    folder.mkdir()
    legacy = folder / "openjane-config-manual-20261220-100000.zip"
    manifest = {"version": 1, "kind": "manual",
                "created_at": "2026-12-20T10:00:00",
                "files": []}
    with zipfile.ZipFile(legacy, "w") as zf:
        zf.writestr("_openjane_backup.json", json.dumps(manifest))
    found = legacy_plaintext_backups(config)
    assert [i.path for i in found] == [legacy]
    assert found[0].credential_mode == "legacy-plain"


def test_wiring_source():
    root = Path(__file__).resolve().parents[1]
    settings = (root / "src/openjane/settings_dialog.py").read_text(
        encoding="utf-8")
    assert "認証情報の保存" in settings
    assert "認証情報の含め方" in settings
    assert "BEIDList.txt をインポート" in settings
    assert "旧バックアップを整理" in settings
