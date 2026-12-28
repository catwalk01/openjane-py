"""Jane側 BoardDB.db との互換なし・共有警告の回帰テスト。

Jane Xeno が BoardDB.db の malformed で起動できなくなった
報告への対応。うちは BoardDB.db を開く・書く・消す・
動かすのいずれもしないこと、検出したら警告を出すことを
固定する。
"""

from pathlib import Path
from types import SimpleNamespace

from openjane.janeimport import scan_jane_folder
from openjane.logclean import scan_log_dir
from openjane.pastdb import (PastLogDatabase, find_jane_board_db,
                             jane_board_db_warning)
from openjane.pastlog import PastLogOpsMixin
from openjane.paths import migrate_default_log_dir

BOARD_URL = "https://greta.5ch.io/poverty/"


def _jane_logs(root: Path) -> Path:
    board = root / "Logs" / "2ch" / "実況" / "板"
    board.mkdir(parents=True)
    (board / "BoardDB.db").write_bytes(b"jane-db-bytes")
    (board / "1700000000.dat").write_bytes(
        "名無し<>sage<>2026/12/22 ID:x<> 本文 <>題\n"
        .encode("cp932"))
    (board / "1700000000.idx").write_bytes(
        "題\r\n\r\n1\r\n0\r\n\r\nhttps://greta.5ch.io/poverty"
        .encode("cp932"))
    return board


def test_find_jane_board_db_board_folder_layouts(tmp_path):
    board = _jane_logs(tmp_path)
    expected = board / "BoardDB.db"
    # Janeルート／Logs／2ch のどの指定でも当たる
    assert find_jane_board_db(tmp_path) == expected
    assert find_jane_board_db(tmp_path / "Logs") == expected
    assert find_jane_board_db(tmp_path / "Logs" / "2ch") \
        == expected
    assert "互換性は無く" in jane_board_db_warning(tmp_path)
    assert "同時共有は未保証" in jane_board_db_warning(tmp_path)
    # 無ければ警告なし
    empty = tmp_path / "empty"
    empty.mkdir()
    assert find_jane_board_db(empty) is None
    assert jane_board_db_warning(empty) == ""
    assert jane_board_db_warning("") == ""


def test_past_db_build_does_not_touch_boarddb(tmp_path):
    board = _jane_logs(tmp_path)
    before = (board / "BoardDB.db").read_bytes()
    mtime = (board / "BoardDB.db").stat().st_mtime_ns
    db = PastLogDatabase(tmp_path / "Logs")
    records, source, error = db.load_or_build(board, BOARD_URL)
    assert source == "scan" and error == ""
    assert [r.title for r in records] == ["題"]
    assert (tmp_path / "Logs" / "OpenJaneBoard.db").is_file()
    assert (board / "BoardDB.db").read_bytes() == before
    assert (board / "BoardDB.db").stat().st_mtime_ns == mtime
    # 一括削除の集計にも BoardDB.db は入らない
    scan = scan_log_dir(tmp_path / "Logs")
    assert all(p.name != "BoardDB.db" for p in scan.log_paths)
    assert all(p.name != "OpenJaneBoard.db"
               for p in scan.log_paths)


def test_log_migration_skips_jane_folder(tmp_path):
    # exe直下に Jane の Log がある形。リネームも移動もしない
    board = tmp_path / "Log" / "2ch" / "実況" / "板"
    board.mkdir(parents=True)
    (board / "BoardDB.db").write_bytes(b"jane")
    (board / "BoardDB.db-journal").write_bytes(b"journal")
    (board / "1700000000.dat").write_bytes(b"dat")
    use, _notes, errors = migrate_default_log_dir(
        tmp_path / "Logs", app_dir=tmp_path)
    assert use == tmp_path / "Log"
    assert errors and "BoardDB.db" in errors[0]
    assert (board / "BoardDB.db").read_bytes() == b"jane"
    assert (board / "BoardDB.db-journal").exists()
    assert not (tmp_path / "Logs").exists()

    # Logs も既にある場合は Logs を使い、旧側は残す
    (tmp_path / "Logs").mkdir()
    use, _notes, errors = migrate_default_log_dir(
        tmp_path / "Logs", app_dir=tmp_path)
    assert use == tmp_path / "Logs"
    assert (board / "BoardDB.db").exists()
    assert (board / "1700000000.dat").exists()


def test_import_skips_boarddb_with_warning(tmp_path):
    _jane_logs(tmp_path / "jane")
    plan = scan_jane_folder(tmp_path / "jane",
                            tmp_path / "config",
                            tmp_path / "dest-logs")
    assert any("BoardDB.db" in w and "互換性" in w
               for w in plan.warnings)
    copies = [c for item in plan.items for c in item.copies]
    assert all("BoardDB.db" not in str(src)
               for src, *_ in copies)


def test_log_dir_change_note_warns(tmp_path):
    _jane_logs(tmp_path)
    fake = SimpleNamespace(
        settings=SimpleNamespace(
            log_dir_path=str(tmp_path / "Logs"),
            show_past_logs_in_list=True),
        app_dir=tmp_path)
    note = PastLogOpsMixin._log_dir_note(fake, "")
    assert "再起動後" in note
    assert "BoardDB.db" in note and "同時共有は未保証" in note
