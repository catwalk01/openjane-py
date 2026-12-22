"""設定バックアップ（backup.py）の回帰テスト。"""

import json
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from openjane.backup import (BackupError, collect_config_files,
                             create_backup, ensure_periodic_backups,
                             list_backups, period_key, prune_backups,
                             restore_backup, sanitize_keep,
                             trigger_fingerprint)
from openjane.config import Settings


def _make_config(tmp_path: Path) -> Path:
    config = tmp_path / "config"
    config.mkdir()
    (config / "config.json").write_text(
        '{"theme": "dark"}', encoding="utf-8")
    (config / "ng.json").write_text("[]", encoding="utf-8")
    (config / "command.dat").write_text(
        "検索=https://example.com/?q=$TEXTU", encoding="utf-8")
    skin = config / "skin" / "mine"
    skin.mkdir(parents=True)
    (skin / "Res.html").write_text("<NUMBER/>", encoding="utf-8")
    return config


def test_create_and_list_backup(tmp_path):
    config = _make_config(tmp_path)
    # 対象外: backups自身・Susie・.bak・.tmp
    (config / "Susie").mkdir()
    (config / "Susie" / "x.spi").write_bytes(b"dll")
    (config / "config.json.bak").write_text("old", encoding="utf-8")
    (config / "drafts.json.tmp").write_text("tmp", encoding="utf-8")
    info = create_backup(config, "manual",
                         now=datetime(2026, 12, 22, 6, 30, 0))
    assert info.path.parent == config / "backups"
    assert info.file_count == 4
    names = [p.as_posix() for p in collect_config_files(config)]
    assert "skin/mine/Res.html" in names
    assert not any(n.startswith("backups/") for n in names)
    assert not any(n.startswith("Susie/") for n in names)
    listed = list_backups(config)
    assert len(listed) == 1
    assert listed[0].kind == "manual"
    assert listed[0].created_at == datetime(2026, 12, 22, 6, 30, 0)
    assert not listed[0].broken_reason


def test_restore_roundtrip_and_pre_restore(tmp_path):
    config = _make_config(tmp_path)
    info = create_backup(config, "manual",
                         now=datetime(2026, 12, 22, 6, 30, 0))
    # 変更＋追加してから復元
    (config / "config.json").write_text(
        '{"theme": "light"}', encoding="utf-8")
    (config / "favorites.json").write_text("[]", encoding="utf-8")
    (config / "skin" / "mine" / "Res.html").unlink()
    result = restore_backup(config, info.path,
                            now=datetime(2026, 12, 22, 7, 0, 0))
    assert json.loads((config / "config.json").read_text(
        encoding="utf-8")) == {"theme": "dark"}
    # バックアップに無い追加ファイルは消える
    assert not (config / "favorites.json").exists()
    assert result.removed == ["favorites.json"]
    assert (config / "skin" / "mine" / "Res.html").exists()
    # 現状が pre-restore へ退避されている
    assert result.pre_restore.kind == "pre-restore"
    kinds = [i.kind for i in list_backups(config)]
    assert "pre-restore" in kinds


def test_restore_broken_backup_keeps_current(tmp_path):
    config = _make_config(tmp_path)
    folder = config / "backups"
    folder.mkdir()
    broken = folder / "openjane-config-manual-20261222-060000.zip"
    broken.write_bytes(b"not a zip")
    listed = list_backups(config)
    assert listed[0].broken_reason
    with pytest.raises(BackupError):
        restore_backup(config, broken)
    # 現状は無傷で、退避も作られていない
    assert (config / "config.json").exists()
    assert [i.kind for i in list_backups(config)] == ["manual"]


def test_restore_rejects_traversal_and_tamper(tmp_path):
    config = _make_config(tmp_path)
    folder = config / "backups"
    folder.mkdir()
    evil = folder / "openjane-config-manual-20261222-060000.zip"
    manifest = {"version": 1, "kind": "manual",
                "created_at": "2026-12-22T06:00:00",
                "files": [{"path": "../evil.txt", "size": 1,
                           "sha256": "x"}]}
    with zipfile.ZipFile(evil, "w") as zf:
        zf.writestr("../evil.txt", "x")
        zf.writestr("_openjane_backup.json", json.dumps(manifest))
    with pytest.raises(BackupError):
        restore_backup(config, evil)
    assert not (tmp_path / "evil.txt").exists()

    # manifest と中身が食い違う改竄も弾く
    info = create_backup(config, "manual",
                         now=datetime(2026, 12, 22, 6, 30, 0))
    with zipfile.ZipFile(info.path, "a") as zf:
        zf.writestr("extra.txt", "extra")
    with pytest.raises(BackupError):
        restore_backup(config, info.path)


def test_periodic_daily_weekly_monthly(tmp_path):
    config = _make_config(tmp_path)
    now = datetime(2026, 12, 22, 6, 30, 0)  # 火曜
    created = ensure_periodic_backups(config, now=now)
    assert sorted(i.kind for i in created) == [
        "daily", "monthly", "weekly"]
    # 同じ期間では二度作らない
    assert ensure_periodic_backups(
        config, now=now + timedelta(hours=3)) == []
    # 翌日は日次だけ増える（同じ週・月）
    created = ensure_periodic_backups(
        config, now=now + timedelta(days=1))
    assert [i.kind for i in created] == ["daily"]
    assert period_key("weekly", now) != period_key(
        "weekly", now + timedelta(days=7))


def test_prune_keeps_newest_per_kind(tmp_path):
    config = _make_config(tmp_path)
    base = datetime(2026, 12, 22, 6, 0, 0)
    for i in range(5):
        create_backup(config, "auto", now=base + timedelta(minutes=i))
    create_backup(config, "manual", now=base)
    removed = prune_backups(config, {"auto": 2, "manual": 1})
    assert len(removed) == 3
    kinds = [i.kind for i in list_backups(config)]
    assert kinds.count("auto") == 2
    assert kinds.count("manual") == 1
    # 最新が残る
    autos = [i for i in list_backups(config) if i.kind == "auto"]
    assert autos[0].created_at == base + timedelta(minutes=4)


def test_trigger_fingerprint_ignores_volatile_state(tmp_path):
    config = _make_config(tmp_path)
    before = trigger_fingerprint(config)
    # 既読・セッション等の状態変化では発火しない
    (config / "readstate.json").write_text("{}", encoding="utf-8")
    (config / "session.dat").write_text("x", encoding="utf-8")
    (config / "drafts.json").write_text("[]", encoding="utf-8")
    assert trigger_fingerprint(config) == before
    # 設定ファイルの変更では発火する
    (config / "config.json").write_text(
        '{"theme": "light", "font_size": 16}', encoding="utf-8")
    assert trigger_fingerprint(config) != before
    # 新規の設定ファイル追加でも発火する
    before = trigger_fingerprint(config)
    (config / "keyconf.ini").write_text("[Key]\n", encoding="utf-8")
    assert trigger_fingerprint(config) != before


def test_settings_backup_defaults_and_sanitize(tmp_path):
    settings = Settings()
    assert settings.backup_auto_enabled is True
    assert settings.backup_periodic_enabled is True
    assert settings.backup_keep_daily == 7
    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "backup_auto_enabled": "yes",
        "backup_periodic_enabled": False,
        "backup_auto_interval_minutes": 99999,
        "backup_keep_auto": 0,
        "backup_keep_monthly": "many",
    }), encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.backup_auto_enabled is True  # 文字列で切れない
    assert loaded.backup_periodic_enabled is False
    assert loaded.backup_auto_interval_minutes == 1440
    assert loaded.backup_keep_auto == 1
    assert loaded.backup_keep_monthly == 6
    assert sanitize_keep(None, "weekly") == 4
    assert sanitize_keep(float("nan"), "weekly") == 4


def test_wiring_source():
    root = Path(__file__).resolve().parents[1]
    app = (root / "src/openjane/app.py").read_text(encoding="utf-8")
    menus = (root / "src/openjane/menus.py").read_text(
        encoding="utf-8")
    keyconf = (root / "src/openjane/keyconf.py").read_text(
        encoding="utf-8")
    settings = (root / "src/openjane/settings_dialog.py").read_text(
        encoding="utf-8")
    assert "BackupOpsMixin" in app
    assert "_init_config_backup" in app
    assert "_backup_restored_pending" in app
    assert "flush_pending_auto_backup" in app
    assert "設定バックアップ" in menus
    assert "config_backup_now" in keyconf
    assert "config_backup_restore" in keyconf
    assert '"バックアップ"' in settings


def test_adjacent_audit_regressions(tmp_path):
    # Infinity で起動時クラッシュしない
    assert sanitize_keep(float("inf"), "auto") == 20
    config = _make_config(tmp_path)
    (config / ".migrated-v1").write_text("marker", encoding="utf-8")
    (config / "config.json.restore-tmp").write_text(
        "secret", encoding="utf-8")
    names = [p.as_posix() for p in collect_config_files(config)]
    assert ".migrated-v1" not in names
    assert "config.json.restore-tmp" not in names
    # 同一秒の2世代: 新しい方（-2）が先に並び、保持1で残る
    t = datetime(2026, 12, 22, 7, 0, 0)
    first = create_backup(config, "manual", now=t)
    second = create_backup(config, "manual", now=t)
    assert list_backups(config)[0].path == second.path
    prune_backups(config, {"manual": 1})
    assert second.path.exists() and not first.path.exists()
    # 復元対象は保持数超過でもローテーションで消えない
    create_backup(config, "manual", now=t)
    result = restore_backup(config, second.path,
                            keep={"manual": 1})
    assert result.restored.path == second.path
    assert (config / ".migrated-v1").exists()  # 復元で消えない
    # 同内容の再保存は mtime を変えない（自動世代の誤発火防止）
    from openjane.config import save_with_backup
    target = tmp_path / "x.json"
    save_with_backup(target, "{}")
    mtime = target.stat().st_mtime_ns
    save_with_backup(target, "{}")
    assert target.stat().st_mtime_ns == mtime
    # 復元後の設定保存フリーズ
    settings = Settings()
    settings._save_frozen = True
    frozen = tmp_path / "frozen.json"
    settings.save(frozen)
    assert not frozen.exists()
