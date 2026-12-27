"""過去ログDBキャッシュの回帰テスト。"""

import os
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from openjane.model import Board
from openjane.pastdb import (DB_FILENAME, PastLogCancelled,
                             PastLogDatabase, PastLogRecord,
                             folder_fingerprint)
from openjane.pastlog import PastLogOpsMixin

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"
BOARD_URL = "https://greta.5ch.io/poverty/"


def _write_dat(folder: Path, key: str, title: str, count: int):
    folder.mkdir(parents=True, exist_ok=True)
    lines = [f"名無し<>sage<>2026/12/22(火) 00:00:0{i} ID:x<> "
             f"本文{i} <>{title if i == 1 else ''}"
             for i in range(1, count + 1)]
    (folder / f"{key}.dat").write_bytes(
        ("\n".join(lines) + "\n").encode("cp932"))
    (folder / f"{key}.idx").write_bytes(
        "\r\n".join([title, "", str(count), "0", "",
                     BOARD_URL.rstrip("/"), "0", "0", "", "",
                     "0", "0", "0"]).encode("cp932"))


def _board_folder(tmp_path):
    folder = tmp_path / "2ch" / "実況" / "板"
    _write_dat(folder, "1700000000", "古い", 3)
    _write_dat(folder, "1750000000", "新しい", 2)
    return folder


def test_db_build_then_hit_without_rescan(tmp_path):
    folder = _board_folder(tmp_path)
    db = PastLogDatabase(tmp_path)
    records, source, error = db.load_or_build(folder, BOARD_URL)
    assert source == "scan" and error == ""
    assert [r.title for r in records] == ["新しい", "古い"]
    assert (tmp_path / DB_FILENAME).is_file()
    # Jane側の BoardDB.db は作らない／上書きしない
    assert not (tmp_path / "BoardDB.db").exists()

    # idxの中身だけ書き換えてもフォルダmtimeが同じなら
    # DBから返る（毎回走査しない証拠）
    fingerprint = folder_fingerprint(folder)
    _write_dat(folder, "1750000000", "書き換えた", 9)
    os.utime(folder, ns=(fingerprint, fingerprint))
    records, source, _ = db.load_or_build(folder, BOARD_URL)
    assert source == "db"
    assert [(r.title, r.res_count) for r in records] == [
        ("新しい", 2), ("古い", 3)]
    # ファイル指紋は再構築用 load_any 側で保持している
    assert db.load_any(folder)[records[0].dat_key].dat_size > 0
    assert db.load_any(folder)[records[0].dat_key].idx_mtime_ns > 0
    assert records[0].thread_date == 1750000000

    # dat追加でフォルダmtimeが変わっても全再構築せず、
    # 増えた1件だけ差分で足す。既存idxの中身だけの
    # 書き換えは読み直さない（再構成で直す）
    _write_dat(folder, "1800000000", "追加", 1)
    os.utime(folder, ns=(fingerprint + 1_000_000_000,
                         fingerprint + 1_000_000_000))
    progress = []
    records, source, _ = db.load_or_build(
        folder, BOARD_URL,
        progress=lambda done, total: progress.append((done, total)))
    assert source == "sync"
    assert progress == []  # 数件の差分で構築表示を出さない
    assert [r.title for r in records] == [
        "追加", "新しい", "古い"]


def test_db_empty_board_and_invalidate(tmp_path):
    folder = tmp_path / "2ch" / "実況" / "空板"
    folder.mkdir(parents=True)
    db = PastLogDatabase(tmp_path)
    records, source, _ = db.load_or_build(folder, BOARD_URL)
    assert records == [] and source == "scan"
    records, source, _ = db.load_or_build(folder, BOARD_URL)
    assert records == [] and source == "db"
    assert db.invalidate(folder) == ""
    records, source, _ = db.load_or_build(folder, BOARD_URL)
    assert source == "scan"
    assert db.invalidate() == ""
    # 無いフォルダはDBに固定しない（後で作られたら読める）
    missing = tmp_path / "missing"
    assert db.load_or_build(missing, BOARD_URL)[0] == []
    _write_dat(missing, "1700000000", "後から", 1)
    records, source, _ = db.load_or_build(missing, BOARD_URL)
    assert [r.title for r in records] == ["後から"]


def test_db_cancel_does_not_store_partial(tmp_path):
    folder = tmp_path / "board"
    for i in range(2001):
        _write_dat(folder, str(1700000000 + i), f"題{i}", 1)
    db = PastLogDatabase(tmp_path)
    cancelled = {"on": False}

    def progress(done, total):
        if done:
            cancelled["on"] = True

    with pytest.raises(PastLogCancelled):
        db.load_or_build(folder, BOARD_URL, progress=progress,
                         is_cancelled=lambda: cancelled["on"])
    # 半端な結果はDBに入っていない。次回は構築できる
    assert db.load(folder) is None
    records, source, _ = db.load_or_build(folder, BOARD_URL)
    assert source == "scan" and len(records) == 2001


def test_db_corrupt_is_quarantined_and_rebuilt(tmp_path):
    folder = _board_folder(tmp_path)
    (tmp_path / DB_FILENAME).write_bytes(b"not a database" * 100)
    db = PastLogDatabase(tmp_path)
    records, source, _ = db.load_or_build(folder, BOARD_URL)
    assert [r.title for r in records] == ["新しい", "古い"]
    assert list(tmp_path.glob(DB_FILENAME + ".broken-*"))
    records, source, _ = db.load_or_build(folder, BOARD_URL)
    assert source == "db"


def test_db_unwritable_falls_back_to_scan(tmp_path):
    folder = _board_folder(tmp_path)
    # DBパスをフォルダにして保存不能にする
    (tmp_path / DB_FILENAME).mkdir()
    db = PastLogDatabase(tmp_path)
    records, source, error = db.load_or_build(folder, BOARD_URL)
    assert [r.title for r in records] == ["新しい", "古い"]
    assert source == "scan" and error


def test_db_upsert_only_for_built_board(tmp_path):
    folder = _board_folder(tmp_path)
    db = PastLogDatabase(tmp_path)
    record = PastLogRecord("1800000000", "新規", 5, 1800000000,
                           100, 1, 50, 1)
    fingerprint = folder_fingerprint(folder)
    # 未構築では1件だけのDBにしない
    assert db.upsert(folder, BOARD_URL, record,
                     fingerprint, fingerprint) is False
    assert not (tmp_path / DB_FILENAME).exists()
    db.load_or_build(folder, BOARD_URL)
    _write_dat(folder, "1800000000", "新規", 5)
    after = folder_fingerprint(folder)
    assert db.upsert(folder, BOARD_URL, record,
                     fingerprint, after) is True
    # 指紋は進めないので次回は差分同期（構築表示なし）で
    # 追いつき、その次からDBヒット
    records, source, _ = db.load_or_build(folder, BOARD_URL)
    assert source == "sync"
    assert db.load_or_build(folder, BOARD_URL)[1] == "db"
    assert records[0].title == "新規"
    assert records[0].res_count == 5


def test_db_location_follows_log_dir(tmp_path):
    # プロファイル分離／カスタム指定は log_dir で分かれる
    for name in ("profile-a", "profile-b"):
        log_dir = tmp_path / name
        folder = log_dir / "2ch" / "実況" / "板"
        _write_dat(folder, "1700000000", name, 1)
        db = PastLogDatabase(log_dir)
        assert db.path == log_dir / DB_FILENAME
        records, _, _ = db.load_or_build(folder, BOARD_URL)
        assert records[0].title == name
        assert (log_dir / DB_FILENAME).is_file()


def test_request_uses_db_and_no_loading_note_when_cached(
        tmp_path, monkeypatch):
    folder = _board_folder(tmp_path)
    captured = {}

    def fake_run_async(parent, fn, callback, on_error=None,
                       on_progress=None):
        captured.update(fn=fn, callback=callback,
                        on_progress=on_progress)
        return SimpleNamespace(set=lambda: None)

    monkeypatch.setattr(
        "openjane.asyncutil.run_async_cancellable", fake_run_async)

    class _Window(PastLogOpsMixin):
        ng_filter = SimpleNamespace(is_ng_thread=lambda t: False)

        def __init__(self):
            self.log_dir = tmp_path
            self.messages = []
            self.settings = SimpleNamespace(
                log_dir_path="", show_past_logs_in_list=True)

        def board_log(self, url):
            return SimpleNamespace(folder=folder)

        def statusBar(self):
            return SimpleNamespace(showMessage=self.messages.append)

    window = _Window()
    board = Board(name="板", url=BOARD_URL, category="実況")
    window.current_board = board
    ready = []
    assert window._request_past_threads(
        board, on_ready=ready.append) is None
    # 初回構築の進捗が出る
    progress = []
    result = captured["fn"](
        lambda value: progress.append(value), lambda: False)
    assert progress and progress[0] == (0, 0)
    captured["callback"](result)
    assert [t.title for t in ready[0]] == ["新しい", "古い"]

    # メモリキャッシュを捨ててもDBヒットで進捗は出ない
    window._past_log_cache.clear()
    ready.clear()
    assert window._request_past_threads(
        board, on_ready=ready.append) is None
    progress.clear()
    result = captured["fn"](
        lambda value: progress.append(value), lambda: False)
    assert progress == []
    captured["callback"](result)
    assert [t.title for t in ready[0]] == ["新しい", "古い"]

    # 表示済みキャッシュがある間の裏確認は「読み込み中」と
    # 言わない
    window._past_log_cache[str(folder)]["at"] -= 3600
    window._request_past_threads(board)
    assert window._past_status_note(board) == ""


def test_rebuild_and_delete_wiring():
    pastlog = (SRC / "pastlog.py").read_text(encoding="utf-8")
    # ボード再構成でDBも強制再構築、完了時はメモリだけ捨てる
    assert "force=True" in pastlog
    assert "_invalidate_past_cache(real.url, database=False)" \
        in pastlog
    # 初回構築は進捗ダイアログ＋キャンセル付き
    assert "過去ログのデータベースを" in pastlog
    assert "dialog.canceled.connect(event.set)" in pastlog
    # dat保存経路はDB単体反映を通る
    for name in ("threadops.py", "resurlops.py"):
        source = (SRC / name).read_text(encoding="utf-8")
        assert "_save_dat_and_record(" in source
        assert ".save_dat(" not in source
    # 一括削除でDBも空にし、失敗は理由に出す
    logclean = (SRC / "logcleanops.py").read_text(encoding="utf-8")
    assert "過去ログのデータベースを空にできません" in logclean


def test_db_hit_is_fast(tmp_path):
    folder = tmp_path / "board"
    for i in range(2000):
        _write_dat(folder, str(1700000000 + i), f"題{i}", 1)
    db = PastLogDatabase(tmp_path)
    start = time.perf_counter()
    db.load_or_build(folder, BOARD_URL)
    build = time.perf_counter() - start
    start = time.perf_counter()
    records, source, _ = db.load_or_build(folder, BOARD_URL)
    hit = time.perf_counter() - start
    assert source == "db" and len(records) == 2000
    # 走査より十分速いこと（絶対値は環境依存なので比で見る）
    assert hit < build


def test_scan_reuses_unchanged_records(tmp_path):
    """再構築時は変わっていないスレを読み直さない。"""
    import os

    from openjane.pastdb import scan_past_records
    folder = tmp_path / "board"
    _write_dat(folder, "1700000000", "元の題", 5)
    first = scan_past_records(folder)
    existing = {r.dat_key: r for r in first}
    idx = folder / "1700000000.idx"
    stat = idx.stat()
    # 同じ大きさ・更新時刻のまま中身だけ変えても再利用される
    # （＝idxを開いていない）。更新時刻が変われば読み直す
    raw = idx.read_bytes().replace(
        "元の題".encode("cp932"), "別の題".encode("cp932"))
    assert len(raw) == stat.st_size
    idx.write_bytes(raw)
    os.utime(idx, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    reused = scan_past_records(folder, existing=existing)
    assert reused[0].title == "元の題"
    os.utime(idx, ns=(stat.st_atime_ns,
                      stat.st_mtime_ns + 1_000_000_000))
    reread = scan_past_records(folder, existing=existing)
    assert reread[0].title == "別の題"


def test_scan_count_zero_idx_title_without_dat(tmp_path):
    """レス数0でもスレタイが読めるidxではdatを開かない。"""
    from openjane.pastdb import scan_past_records
    folder = tmp_path / "board"
    _write_dat(folder, "1700000000", "dat側の題", 3)
    (folder / "1700000000.idx").write_bytes(
        "idx側の題\r\n\r\n0\r\n".encode("cp932"))
    records = scan_past_records(folder)
    assert records[0].title == "idx側の題"
    assert records[0].res_count == 0


def test_db_load_any_and_date_index(tmp_path):
    import sqlite3
    folder = tmp_path / "board"
    _write_dat(folder, "1700000000", "古い", 1)
    _write_dat(folder, "1800000000", "新しい", 2)
    db = PastLogDatabase(tmp_path)
    db.load_or_build(folder, BOARD_URL)
    assert set(db.load_any(folder)) == {"1700000000", "1800000000"}
    conn = sqlite3.connect(str(db.path))
    try:
        names = {row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index'")}
    finally:
        conn.close()
    assert "threads_board_date" in names
    assert "threads_board_list" in names


def test_db_load_threads_direct_and_light_columns(tmp_path):
    folder = tmp_path / "board"
    _write_dat(folder, "1700000000", "古い", 1)
    _write_dat(folder, "1800000000", "新しい", 2)
    db = PastLogDatabase(tmp_path)
    threads, source, _ = db.load_or_build_threads(folder, BOARD_URL)
    assert source == "scan"
    assert [t.title for t in threads] == ["新しい", "古い"]
    threads, source, _ = db.load_or_build_threads(folder, BOARD_URL)
    assert source == "db"
    assert [(t.dat_name, t.res_count, t.past_log)
            for t in threads] == [("1800000000", 2, True),
                                  ("1700000000", 1, True)]
    # 一覧用loadは指紋列を持ち帰らない
    records = db.load(folder)
    assert records[0].dat_size == 0
    assert db.load_any(folder)["1800000000"].dat_size > 0


def test_db_delete_records_only_that_row(tmp_path):
    """ログ削除は該当行だけ消し、次回もDBヒットになる。"""
    folder = _board_folder(tmp_path)
    db = PastLogDatabase(tmp_path)
    db.load_or_build(folder, BOARD_URL)
    before = folder_fingerprint(folder)
    (folder / "1750000000.dat").unlink()
    (folder / "1750000000.idx").unlink()
    after = folder_fingerprint(folder)
    assert db.delete_records(
        folder, ["1750000000"], before, after) is True
    progress = []
    records, source, _ = db.load_or_build(
        folder, BOARD_URL,
        progress=lambda done, total: progress.append((done, total)))
    # 次回は差分同期だけ（構築表示なし）で、その次から
    # DBヒット。全再構築にはならない
    assert source == "sync" and progress == []
    assert [r.title for r in records] == ["古い"]
    assert db.load_or_build(folder, BOARD_URL)[1] == "db"
    # 未構築の板では何もしない
    other = tmp_path / "other"
    other.mkdir()
    assert db.delete_records(other, ["1"], None, None) is False


def test_db_sync_external_delete_and_subject_mtime(tmp_path):
    """外部削除は差分で消え、subject保存だけでは走査しない。"""
    folder = _board_folder(tmp_path)
    db = PastLogDatabase(tmp_path)
    db.load_or_build(folder, BOARD_URL)
    # subject.txt 保存でフォルダmtimeだけ変わる場合
    (folder / "subject.txt").write_bytes(b"x")
    os.utime(folder, ns=(folder_fingerprint(folder) + 10**9,) * 2)
    progress = []
    records, source, _ = db.load_or_build(
        folder, BOARD_URL,
        progress=lambda done, total: progress.append((done, total)))
    assert source == "sync" and progress == []
    assert [r.title for r in records] == ["新しい", "古い"]
    # 指紋が更新され、次回はDBヒット
    assert db.load_or_build(folder, BOARD_URL)[1] == "db"
    # 外部で1件消えた場合も差分だけ
    (folder / "1700000000.dat").unlink()
    (folder / "1700000000.idx").unlink()
    records, source, _ = db.load_or_build(folder, BOARD_URL)
    assert source == "sync"
    assert [r.title for r in records] == ["新しい"]
    assert db.load_or_build(folder, BOARD_URL)[1] == "db"


def test_db_delete_with_external_change_syncs_next(tmp_path):
    """外部追加が混ざった削除でも、次回差分同期で拾う。"""
    folder = _board_folder(tmp_path)
    db = PastLogDatabase(tmp_path)
    db.load_or_build(folder, BOARD_URL)
    before = folder_fingerprint(folder)
    _write_dat(folder, "1800000000", "外部追加", 1)
    (folder / "1750000000.dat").unlink()
    (folder / "1750000000.idx").unlink()
    after = folder_fingerprint(folder)
    assert db.delete_records(
        folder, ["1750000000"], before, after) is True
    records, source, _ = db.load_or_build(folder, BOARD_URL)
    assert source == "sync"
    assert [r.title for r in records] == ["外部追加", "古い"]


def test_db_store_writes_only_changed_rows(tmp_path):
    """強制再構築でも変わっていない行は書き直さない。"""
    import sqlite3
    folder = _board_folder(tmp_path)
    db = PastLogDatabase(tmp_path)
    db.load_or_build(folder, BOARD_URL)

    def rowids():
        conn = sqlite3.connect(str(db.path))
        try:
            return dict(conn.execute(
                "SELECT dat_key, rowid FROM threads"))
        finally:
            conn.close()

    before = rowids()
    _write_dat(folder, "1750000000", "書き換えた", 9)
    records, source, _ = db.load_or_build(
        folder, BOARD_URL, force=True)
    assert source == "scan"
    assert records[0].title == "書き換えた"
    after = rowids()
    assert after["1700000000"] == before["1700000000"]
    assert after["1750000000"] != before["1750000000"]


def test_refresh_after_delete_keeps_db_and_cache(tmp_path):
    """削除後の再表示でDBもメモリキャッシュも捨てない。"""
    folder = _board_folder(tmp_path)
    db = PastLogDatabase(tmp_path)
    db.load_or_build(folder, BOARD_URL)

    class _Window(PastLogOpsMixin):
        def __init__(self):
            self.log_dir = tmp_path
            self.settings = SimpleNamespace(
                log_dir_path="", show_past_logs_in_list=True)
            self._thread_list_source = None

        def board_log(self, url):
            return SimpleNamespace(folder=folder)

    window = _Window()
    threads, source, _ = db.load_or_build_threads(folder, BOARD_URL)
    assert source == "db"
    window._past_log_cache = {
        str(folder): {"threads": list(threads), "at": 0.0}}
    window._refresh_past_logs_after_delete(
        BOARD_URL, ["1750000000"])
    cached = window._past_log_cache[str(folder)]["threads"]
    assert [t.title for t in cached] == ["古い"]
    # DB行は削除経路側の担当で、ここでは捨てていない
    assert set(db.load_any(folder)) == {
        "1700000000", "1750000000"}
