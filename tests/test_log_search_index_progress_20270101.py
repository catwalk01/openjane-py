"""索引更新の進捗表示と disk full 対処の回帰テスト（2027-01-01）。

進捗が無いと初回構築でいつ終わるか分からなかった。走査で
更新対象を数え切ってから更新し、処理済み／総件数（割合）を
間引いて通知する。database or disk is full はWAL肥大でも
出るため、WALを畳んで空きが戻れば1回だけ再試行し、戻ら
なければ空き容量・DB／WALの大きさ付きで知らせる。
"""

import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.search import (LogSearch, format_index_error,
                             format_index_progress)

ROOT = Path(__file__).resolve().parents[1]


def _write_dat(folder: Path, key: str, body: str, title="題"):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{key}.dat").write_bytes(
        f"名無し<><>2026/01/01 ID:X<> {body} <>{title}\n"
        .encode("cp932"))


def test_progress_reports_scan_then_update_total(tmp_path):
    board = tmp_path / "2ch" / "カテゴリ" / "板A"
    for i in range(3):
        _write_dat(board, str(1700000000 + i), f"本文{i}")
    searcher = LogSearch(tmp_path, tmp_path / "search.db")
    events = []
    assert searcher.index_all(progress=events.append) == 3
    assert events[0][0] == "scan"
    updates = [e for e in events if e[0] == "update"]
    assert updates[0] == ("update", 0, 3, 0)
    assert updates[-1] == ("update", 3, 3, 3)
    assert format_index_progress(updates[-1]) == \
        "索引を更新中… 更新 3 / 3件（100%）"
    assert "走査" in format_index_progress(events[0])
    # 無変更の再走査は更新対象0件と分かる
    events.clear()
    assert searcher.index_all(progress=events.append) == 0
    assert ("update", 0, 0, 0) in events
    assert "更新対象はありません" in format_index_progress(
        ("update", 0, 0, 0))


def test_progress_throttled_and_callback_error_isolated(tmp_path):
    board = tmp_path / "2ch" / "カテゴリ" / "板A"
    for i in range(300):
        _write_dat(board, str(1700000000 + i), f"本文{i}")
    searcher = LogSearch(tmp_path, tmp_path / "search.db")
    events = []
    assert searcher.index_all(progress=events.append) == 300
    # datごとに通知しない（更新自体を遅くしない）
    assert len(events) < 50

    def broken(_event):
        raise RuntimeError("表示側の失敗")

    _write_dat(board, "1700009999", "追加本文")
    assert searcher.index_all(progress=broken) == 1
    assert len(searcher.instant_search("追加本文")) == 1


def test_progress_cleanup_for_deleted(tmp_path):
    board = tmp_path / "2ch" / "カテゴリ" / "板A"
    _write_dat(board, "1700000000", "残る本文")
    _write_dat(board, "1700000001", "消える本文")
    searcher = LogSearch(tmp_path, tmp_path / "search.db")
    assert searcher.index_all() == 2
    (board / "1700000001.dat").unlink()
    events = []
    assert searcher.index_all(progress=events.append) == 1
    cleanups = [e for e in events if e[0] == "cleanup"]
    assert cleanups and cleanups[-1][1] == cleanups[-1][2] == 1
    assert "掃除 1 / 1件（100%）" in format_index_progress(
        cleanups[-1])


def test_disk_full_retries_once_after_wal_checkpoint(tmp_path,
                                                      monkeypatch):
    board = tmp_path / "2ch" / "カテゴリ" / "板A"
    _write_dat(board, "1700000000", "本文")
    searcher = LogSearch(tmp_path, tmp_path / "search.db")
    calls = []
    real_index = searcher._index_all

    def flaky(db, progress=None):
        calls.append(1)
        if len(calls) == 1:
            raise sqlite3.OperationalError(
                "database or disk is full")
        return real_index(db, progress)

    monkeypatch.setattr(searcher, "_index_all", flaky)
    # WALを畳んで空きが戻った場合だけ再試行する
    monkeypatch.setattr(searcher, "_checkpoint_wal",
                        lambda db: 1024)
    assert searcher.index_all() == 1
    assert len(calls) == 2
    assert len(searcher.instant_search("本文")) == 1


def test_disk_full_without_freed_space_raises(tmp_path,
                                               monkeypatch):
    board = tmp_path / "2ch" / "カテゴリ" / "板A"
    _write_dat(board, "1700000000", "本文")
    searcher = LogSearch(tmp_path, tmp_path / "search.db")
    calls = []

    def always_full(db, progress=None):
        calls.append(1)
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(searcher, "_index_all", always_full)
    monkeypatch.setattr(searcher, "_checkpoint_wal", lambda db: 0)
    try:
        searcher.index_all()
    except sqlite3.OperationalError as exc:
        assert "full" in str(exc)
    else:
        raise AssertionError("fullが知らされていない")
    assert len(calls) == 1  # 空きが戻らなければ繰り返さない


def test_disk_full_message_is_actionable_and_copyable(tmp_path):
    db_path = tmp_path / "search.db"
    db_path.write_bytes(b"x" * 2048)
    Path(str(db_path) + "-wal").write_bytes(b"y" * 4096)
    text = format_index_error(
        "OperationalError: database or disk is full", db_path)
    assert "空き容量" in text
    assert "索引DB" in text and "WAL" in text
    assert "空きを増やして" in text
    assert "古い索引で検索します" in text
    assert "database or disk is full" in text  # 元の理由も残す
    other = format_index_error("OperationalError: locked", db_path)
    assert "locked" in other and "空き" not in other


def test_dialog_has_dedicated_progress_label():
    dialog = (ROOT / "src" / "openjane" / "search_dialog.py") \
        .read_text(encoding="utf-8")
    # 進捗は検索結果の件数表示を上書きしない専用欄へ
    assert "index_progress_label" in dialog
    assert "format_index_progress" in dialog
    assert "format_index_error" in dialog
    assert "索引の更新が終わりました" in dialog
    # エラー文面は選択・コピーできる
    assert dialog.count("TextSelectableByMouse") >= 2
