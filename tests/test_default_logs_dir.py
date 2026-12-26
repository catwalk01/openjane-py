"""既定ログフォルダ Log→Logs 化と旧 Log の引き継ぎ。"""

import json

from openjane.paths import (
    default_log_dir, migrate_default_log_dir,
    normalized_log_dir_setting, prepare_paths)


def _dat(folder, name="123.dat", body=b"dat"):
    path = folder / "2ch" / "cat" / "board" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    return path


def test_default_is_logs_and_legacy_renamed(tmp_path):
    assert default_log_dir(tmp_path) == tmp_path / "Logs"
    _dat(tmp_path / "Log")
    (tmp_path / "Log" / "crash.log").write_text("x")
    paths = prepare_paths(tmp_path / "Logs", tmp_path / "config",
                          app_dir=tmp_path)
    assert paths.log_dir == tmp_path / "Logs"
    assert (tmp_path / "Logs" / "2ch" / "cat" / "board"
            / "123.dat").read_bytes() == b"dat"
    assert (tmp_path / "Logs" / "crash.log").exists()
    assert not (tmp_path / "Log").exists()
    assert paths.errors == []


def test_both_exist_merge_missing_logs_wins(tmp_path):
    _dat(tmp_path / "Log", "1.dat", b"old-only")
    _dat(tmp_path / "Log", "2.dat", b"old")
    _dat(tmp_path / "Logs", "2.dat", b"new")
    _dat(tmp_path / "Logs", "3.dat", b"new-only")
    log, notes, errors = migrate_default_log_dir(
        tmp_path / "Logs", tmp_path)
    assert log == tmp_path / "Logs"
    board = tmp_path / "Logs" / "2ch" / "cat" / "board"
    assert (board / "1.dat").read_bytes() == b"old-only"
    assert (board / "2.dat").read_bytes() == b"new"
    assert (board / "3.dat").read_bytes() == b"new-only"
    # 同名は旧側に残り理由が出る
    assert (tmp_path / "Log" / "2ch" / "cat" / "board"
            / "2.dat").read_bytes() == b"old"
    assert notes and errors


def test_saved_legacy_pointer_translated(tmp_path):
    _dat(tmp_path / "profiles" / "p1" / "Log")
    log, _notes, errors = migrate_default_log_dir(
        tmp_path / "profiles" / "p1" / "Log", tmp_path)
    assert log == tmp_path / "profiles" / "p1" / "Logs"
    assert (log / "2ch" / "cat" / "board" / "123.dat").exists()
    assert errors == []
    assert normalized_log_dir_setting("Log", tmp_path) == "Logs"
    assert normalized_log_dir_setting(
        "profiles/p1/Log", tmp_path) == "profiles/p1/Logs"
    assert normalized_log_dir_setting(
        str(tmp_path / "Log"), tmp_path) == str(tmp_path / "Logs")
    # カスタム指定は触らない
    custom = tmp_path / "Jane" / "Log"
    _dat(custom)
    log, notes, errors = migrate_default_log_dir(custom, tmp_path)
    assert log == custom and notes == [] and errors == []
    assert normalized_log_dir_setting(
        "Jane/Log", tmp_path) == "Jane/Log"
    assert normalized_log_dir_setting("", tmp_path) == ""


def test_explicit_log_dir_respected_in_prepare(tmp_path):
    _dat(tmp_path / "Log")
    paths = prepare_paths(tmp_path / "Log", tmp_path / "config",
                          app_dir=tmp_path)
    assert paths.log_dir == tmp_path / "Log"
    assert (tmp_path / "Log").is_dir()
    assert not (tmp_path / "Logs").exists()


def test_deleted_config_not_resurrected_after_rename(tmp_path):
    # 移行済みマーカーが旧 Log を指していても、Logs へ
    # リネーム後に config 側で消した設定が復活しない
    config = tmp_path / "config"
    config.mkdir()
    (config / ".migrated-v1").write_text(json.dumps(
        {"sources": [str(tmp_path / "Log"), str(tmp_path)],
         "late_files": {}}), encoding="utf-8")
    legacy = tmp_path / "Log"
    legacy.mkdir()
    (legacy / "favorites.json").write_text("[]", encoding="utf-8")
    paths = prepare_paths(tmp_path / "Logs", config,
                          app_dir=tmp_path)
    assert paths.log_dir == tmp_path / "Logs"
    assert not (config / "favorites.json").exists()


def test_search_index_survives_rename(tmp_path):
    from openjane.search import LogSearch
    legacy = tmp_path / "Log"
    dat = _dat(legacy, body=(
        "名無し<>sage<>2026/01/01 ID:x<> 探す本文 <>題名\n"
    ).encode("cp932"))
    searcher = LogSearch(legacy, legacy / "search.db")
    searcher.index_all()
    assert searcher.search("探す本文")
    searcher.db.close()
    log, _notes, errors = migrate_default_log_dir(
        tmp_path / "Logs", tmp_path)
    assert errors == [] and not dat.exists()
    # 索引を捨てずにそのまま検索でき、再索引でも消えない
    searcher = LogSearch(log, log / "search.db")
    assert searcher.search("探す本文")
    searcher.index_all()
    assert searcher.search("探す本文")
    rows = searcher.db.execute(
        "SELECT path FROM files").fetchall()
    assert rows and all("Logs" in row[0] for row in rows)
    searcher.db.close()


def test_deleted_logs_file_not_resurrected_from_legacy(tmp_path):
    """Logs側で消した同名ファイルが旧Logから復活しない。"""
    _dat(tmp_path / "Log", "1.dat", b"old-only")
    _dat(tmp_path / "Log", "2.dat", b"old")
    _dat(tmp_path / "Logs", "2.dat", b"new")
    log, _notes, errors = migrate_default_log_dir(
        tmp_path / "Logs", tmp_path)
    assert errors
    board = tmp_path / "Logs" / "2ch" / "cat" / "board"
    assert (board / "1.dat").exists()
    # Logs側で消して再起動（引き継ぎ再実行）しても戻らない
    (board / "2.dat").unlink()
    log, notes, errors = migrate_default_log_dir(
        tmp_path / "Logs", tmp_path)
    assert not (board / "2.dat").exists()
    assert (tmp_path / "Log" / "2ch" / "cat" / "board"
            / "2.dat").read_bytes() == b"old"
    # 記録済みの同名は毎回エラーにしない
    assert errors == []
    # 旧Logへ後から増えた新規ファイルは引き継ぐ
    _dat(tmp_path / "Log", "3.dat", b"later")
    migrate_default_log_dir(tmp_path / "Logs", tmp_path)
    assert (board / "3.dat").read_bytes() == b"later"
