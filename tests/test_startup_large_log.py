"""10GB級ログフォルダ指定時の起動遅延の回帰テスト。

起動時に全dat分 resolve / 走査しないこと、過去ログ走査が
バックグラウンド化されていることを確認する。
"""

import time
from pathlib import Path
from types import SimpleNamespace

from openjane.model import Board
from openjane.pastlog import PastLogOpsMixin
from openjane.paths import is_non_log_path
from openjane.search import LogSearch

BOARD_URL = "https://greta.5ch.io/poverty/"


def test_search_init_does_not_resolve_every_indexed_file(
        tmp_path, monkeypatch):
    root = tmp_path / "Log"
    root.mkdir()
    searcher = LogSearch(root, root / "search.db")
    rows = [(str(root / "2ch" / "cat" / f"board{i % 50}"
                 / f"{1700000000 + i}.dat"), 1.0, 100)
            for i in range(20000)]
    searcher.db.executemany(
        "INSERT INTO files VALUES (?, ?, ?)", rows)
    searcher.db.commit()
    searcher.db.close()

    calls = []
    real_resolve = Path.resolve

    def counting_resolve(self, *args, **kwargs):
        calls.append(str(self))
        return real_resolve(self, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", counting_resolve)
    start = time.perf_counter()
    reopened = LogSearch(root, root / "search.db")
    elapsed = time.perf_counter() - start
    # log_root 自体の1回だけ。全行 resolve だと数秒かかる
    assert len(calls) <= 2
    assert elapsed < 1.0
    count = reopened.db.execute(
        "SELECT COUNT(*) FROM files").fetchone()[0]
    assert count == 20000  # 同じフォルダなら索引を捨てない
    reopened.db.close()


def test_search_db_meta_mismatch_clears_index(tmp_path):
    import shutil
    old = tmp_path / "old" / "Log"
    board = old / "2ch" / "cat" / "board"
    board.mkdir(parents=True)
    dat = ("名無し<>sage<>2026/01/01(木) 00:00:00 ID:x<> "
           "旧ログ本文 <>タイトル\n")
    (board / "1700000000.dat").write_bytes(dat.encode("cp932"))
    searcher = LogSearch(old, old / "search.db")
    searcher.index_all()
    assert len(searcher.search("旧ログ本文")) == 1
    searcher.db.close()
    new = tmp_path / "new" / "Log"
    new.mkdir(parents=True)
    shutil.copy2(old / "search.db", new / "search.db")
    fresh = LogSearch(new, new / "search.db")
    assert fresh.search("旧ログ本文") == []
    fresh.db.close()


def test_is_non_log_path_avoids_resolve_for_log_dats(
        tmp_path, monkeypatch):
    log = tmp_path / "Log"
    config = tmp_path / "config"
    dat = log / "2ch" / "cat" / "board" / "1700000000.dat"
    calls = []
    real_resolve = Path.resolve

    def counting_resolve(self, *args, **kwargs):
        calls.append(str(self))
        return real_resolve(self, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", counting_resolve)
    for _ in range(100):
        assert not is_non_log_path(dat, log, config)
    assert calls == []
    # 旧設定・キャッシュ判定は従来どおり
    assert is_non_log_path(log / "mouse.dat", log, config)
    assert is_non_log_path(
        log / "VwCache" / "x.dat", log, config)
    assert is_non_log_path(
        config / "command.dat", log, config)


class _FakeWindow(PastLogOpsMixin):
    def __init__(self, folder):
        self._folder = folder
        self.ng_filter = SimpleNamespace(
            is_ng_thread=lambda title: False)
        self.messages = []

    def board_log(self, url):
        return SimpleNamespace(folder=self._folder)

    def statusBar(self):
        return SimpleNamespace(
            showMessage=self.messages.append)


def test_past_scan_is_background_and_cached(tmp_path, monkeypatch):
    folder = tmp_path / "board"
    folder.mkdir()
    (folder / "1700000000.dat").write_bytes(
        "名無し<>sage<>2026/01/01(木) 00:00:00 ID:x<> "
        "本文 <>過去タイトル\n".encode("cp932"))
    (folder / "1700000000.idx").write_bytes(
        "過去タイトル\r\n\r\n1\r\n".encode("cp932"))
    captured = {}

    def fake_run_async(parent, fn, callback, on_error=None,
                       on_progress=None):
        captured["fn"] = fn
        captured["callback"] = callback
        captured["on_progress"] = on_progress

    monkeypatch.setattr(
        "openjane.asyncutil.run_async_cancellable", fake_run_async)
    window = _FakeWindow(folder)
    board = Board(name="板", url=BOARD_URL, category="cat")
    ready = []
    # キャッシュ無しでは即返し（None）、走査はまだ走らない
    assert window._request_past_threads(
        board, on_ready=ready.append) is None
    assert ready == []
    # ワーカー完了で初めて結果が届く
    captured["callback"](
        captured["fn"](lambda count: None, lambda: False))
    assert [t.title for t in ready[0]] == ["過去タイトル"]
    # 2回目はキャッシュから即返る
    again = window._request_past_threads(board)
    assert [t.title for t in again] == ["過去タイトル"]
    # 削除で無効化するとキャッシュは捨てられる
    window._invalidate_past_cache(BOARD_URL)
    assert window._request_past_threads(board) is None


def test_find_board_folder_discovers_existing_jane_layout(tmp_path):
    from openjane.loglayout import board_folder, find_board_folder
    url = BOARD_URL
    # カテゴリ名違い
    real = tmp_path / "2ch" / "旧カテゴリ" / "ニュー速(嫌儲)"
    real.mkdir(parents=True)
    (real / "1700000000.dat").write_bytes(b"x\n")
    assert find_board_folder(
        tmp_path, "実況", "ニュー速(嫌儲)", url) == real
    # 2chフォルダ自体を指定
    root2 = tmp_path / "only2ch"
    real2 = root2 / "実況" / "板"
    real2.mkdir(parents=True)
    (real2 / "subject.txt").write_bytes(b"x")
    assert find_board_folder(root2, "実況", "板", url) == real2
    # Janeルート（Log/2ch）を指定
    root3 = tmp_path / "jane"
    real3 = root3 / "Log" / "2ch" / "実況" / "板"
    real3.mkdir(parents=True)
    (real3 / "1700000000.dat").write_bytes(b"x\n")
    assert find_board_folder(root3, "実況", "板", url) == real3
    # 正規の場所にログがあればそちら優先
    canon = board_folder(tmp_path, "実況", "ニュー速(嫌儲)", url)
    canon.mkdir(parents=True)
    (canon / "1800000000.dat").write_bytes(b"x\n")
    assert find_board_folder(
        tmp_path, "実況", "ニュー速(嫌儲)", url) == canon
    # 無ければ正規の場所（空理由表示の確認先になる）
    empty = tmp_path / "empty"
    empty.mkdir()
    assert find_board_folder(empty, "実況", "板", url) == \
        board_folder(empty, "実況", "板", url)


def test_find_board_folder_logs_vs_log_and_subject_poisoning(
        tmp_path):
    """Janeは Logs、こちらは Log。指定の形によらず読めること。

    Janeルート指定のまま板を開くと正規の場所へ subject.txt
    だけ保存され、それが実配置判定を固定して Logs 側の
    過去ログが二度と出なくなる経路の回帰テスト。
    """
    from openjane.loglayout import board_folder, find_board_folder
    url = BOARD_URL
    jane = tmp_path / "jane"
    real = jane / "Logs" / "2ch" / "実況" / "ニュー速(嫌儲)"
    real.mkdir(parents=True)
    (real / "1700000000.dat").write_bytes(b"x\n")
    # Janeルート指定 / Logs指定 / Logs/2ch指定 / Log側の形
    assert find_board_folder(
        jane, "実況", "ニュー速(嫌儲)", url) == real
    assert find_board_folder(
        jane / "Logs", "実況", "ニュー速(嫌儲)", url) == real
    assert find_board_folder(
        jane / "Logs" / "2ch", "実況", "ニュー速(嫌儲)",
        url) == real
    # 正規の場所に subject.txt だけあっても Logs 側を優先
    canon = board_folder(jane, "実況", "ニュー速(嫌儲)", url)
    canon.mkdir(parents=True)
    (canon / "subject.txt").write_bytes(b"x")
    assert find_board_folder(
        jane, "実況", "ニュー速(嫌儲)", url) == real
    # カテゴリ名違い＋subject.txtだけの正規フォルダでも同様
    canon2 = board_folder(
        jane / "Logs", "雑談系２", "ニュー速(嫌儲)", url)
    canon2.mkdir(parents=True)
    (canon2 / "subject.txt").write_bytes(b"x")
    assert find_board_folder(
        jane / "Logs", "雑談系２", "ニュー速(嫌儲)", url) == real
    # 板フォルダ名の全角括弧表記
    jane2 = tmp_path / "jane2"
    real2 = jane2 / "Logs" / "2ch" / "実況" / "ニュー速（嫌儲）"
    real2.mkdir(parents=True)
    (real2 / "1700000000.dat").write_bytes(b"x\n")
    assert find_board_folder(
        jane2, "実況", "ニュー速(嫌儲)", url) == real2
    # Log/2ch 形（こちら側の既存配置）も従来どおり
    ours = tmp_path / "ours"
    real3 = ours / "Log" / "2ch" / "実況" / "板"
    real3.mkdir(parents=True)
    (real3 / "1700000000.dat").write_bytes(b"x\n")
    assert find_board_folder(ours, "実況", "板", url) == real3
    assert find_board_folder(
        ours / "Log", "実況", "板", url) == real3


def test_scan_past_threads_without_idx_reads_title_only(tmp_path):
    """idx無しでもdat本文を全部読まない（スレタイだけ）。

    従来はレス数を数えるため全datを読みに行っており、
    10GB級では走査が終わらず一覧へ反映されなかった。
    """
    from openjane.pastlog import scan_past_threads
    folder = tmp_path / "board"
    folder.mkdir()
    line = ("名無し<>sage<>2026/01/01(木) 00:00:00 ID:x<> "
            "本文 <>タイトル\n")
    (folder / "1700000000.dat").write_bytes(
        (line * 5000).encode("cp932"))
    threads = scan_past_threads(folder, BOARD_URL)
    # 5000レスあっても数えない。タイトルだけ先頭行から取る
    assert [(t.title, t.res_count) for t in threads] == [
        ("タイトル", 0)]


def test_logs_direct_specification_reads_past_threads(tmp_path):
    """実配置形（空白入り Jane Xeno/Logs 直指定）で読めること。

    カテゴリ名違い＋正規の場所に subject.txt だけ保存された
    状態でも、Logs/2ch 配下の dat が過去ログになる。
    その上の Jane フォルダ指定でも同じ。
    """
    from openjane.loglayout import board_folder, find_board_folder
    from openjane.pastlog import scan_past_threads
    logs = tmp_path / "Jane Xeno" / "Logs"
    real = logs / "2ch" / "実況" / "ニュー速(嫌儲)"
    real.mkdir(parents=True)
    line = ("名無し<>sage<>2026/01/01(木) 00:00:00 ID:x<> "
            "本文 <>過去タイトル\n")
    (real / "1700000000.dat").write_bytes(line.encode("cp932"))
    (real / "1700000000.idx").write_bytes(
        "過去タイトル\r\n\r\n1\r\n".encode("cp932"))
    # 正規の場所（カテゴリ違い）へ subject.txt だけ保存済み
    canon = board_folder(logs, "雑談系２", "ニュー速(嫌儲)",
                         BOARD_URL)
    canon.mkdir(parents=True)
    (canon / "subject.txt").write_bytes(b"1800000000.dat<>x (1)\n")
    for spec in (logs, logs.parent):
        folder = find_board_folder(
            spec, "雑談系２", "ニュー速(嫌儲)", BOARD_URL)
        assert folder == real
        threads = scan_past_threads(
            folder, BOARD_URL, current_keys={"1800000000"})
        assert [(t.title, t.res_count) for t in threads] == [
            ("過去タイトル", 1)]
