"""ログ検索の方式選択（索引／走査）の回帰テスト。"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.config import Settings
from openjane.search import LogSearch
from openjane.searchmode import (DEFAULT_LOG_SEARCH_MODE,
                                 log_search_mode,
                                 sanitize_log_search_mode)

ROOT = Path(__file__).resolve().parents[1] / "src" / "openjane"


def _make_logs(tmp_path):
    board_a = tmp_path / "2ch" / "雑談系2" / "板A"
    board_b = tmp_path / "2ch" / "雑談系2" / "板B"
    board_a.mkdir(parents=True)
    board_b.mkdir(parents=True)
    (board_a / "1700000000.dat").write_bytes((
        "名無し<>sage<>2026/01/01(木) 00:00:00 ID:AAA<>"
        "コンコンダンスの本文です<>題名テスト\n"
        "名無し<>sage<>2026/01/02(金) 00:00:00 ID:BBB<>"
        "別の本文です<>\n").encode("cp932"))
    (board_b / "1700001000.dat").write_bytes((
        "名無し<>sage<>2025/06/01(日) 00:00:00 ID:CCC<>"
        "コンコンダンスの別板本文<>別板の題名\n").encode("cp932"))
    return board_a, board_b


def test_sanitize_and_default():
    assert DEFAULT_LOG_SEARCH_MODE == "index"
    assert Settings().log_search_mode == "index"
    assert sanitize_log_search_mode("scan") == "scan"
    assert sanitize_log_search_mode(" SCAN ") == "scan"
    assert sanitize_log_search_mode("index") == "index"
    assert sanitize_log_search_mode("壊れた値") == "index"
    assert sanitize_log_search_mode(None) == "index"
    assert sanitize_log_search_mode(True) == "index"
    assert log_search_mode(None) == "index"


def test_config_load_sanitizes_mode(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"log_search_mode": "scan"}),
                    encoding="utf-8")
    assert Settings.load(path).log_search_mode == "scan"
    path.write_text(json.dumps({"log_search_mode": "grep"}),
                    encoding="utf-8")
    assert Settings.load(path).log_search_mode == "index"


def test_scan_mode_creates_no_index_db(tmp_path):
    _make_logs(tmp_path)
    searcher = LogSearch(tmp_path, tmp_path / "search.db",
                         mode="scan")
    assert searcher.db is None
    assert not (tmp_path / "search.db").exists()
    assert searcher.index_all() == 0
    assert searcher.index_stats() == (0, 0)
    searcher.clear_all()  # 索引が無くても落ちない
    assert not (tmp_path / "search.db").exists()
    hits = searcher.instant_search("コンコンダンス")
    assert {(h.board, h.res_number) for h in hits} == {
        ("板A", 1), ("板B", 1)}
    assert not (tmp_path / "search.db").exists()


def test_scan_mode_filters_match_index_mode(tmp_path):
    _make_logs(tmp_path)
    scan = LogSearch(tmp_path, tmp_path / "search.db",
                     mode="scan")
    index = LogSearch(tmp_path, tmp_path / "search.db")
    index.index_all()
    import datetime
    cases = [
        dict(query="コンコンダンス", scope="body"),
        dict(query="題名テスト", scope="title"),
        dict(query="コンコンダンス", scope="title"),
        dict(query="コンコンダンス",
             boards={"2ch/雑談系2/板A"}),
        dict(query="コンコンダンス", boards=set()),
        dict(query="コンコンダンス",
             date_from=datetime.date(2026, 1, 1),
             date_to=datetime.date(2026, 12, 31)),
        dict(query="コンコンダンス !別板"),
        dict(query="title:別板"),
        dict(query="猫"),  # 1文字（索引では走査に落ちる語）
        dict(query="コンコンダンス|別の本文"),
        dict(query="コンコンダンス.*本文", regex_mode=True),
        dict(query="dat", limit=2),
    ]
    for case in cases:
        query = case.pop("query")
        scan_hits = [(h.board_path, h.dat_name, h.res_number)
                     for h in scan.instant_search(query, **case)]
        index_hits = [(h.board_path, h.dat_name, h.res_number)
                      for h in index.instant_search(query, **case)]
        if "limit" in case:
            # 上限で切れる分は、どちらの方式でも上限件数で
            # 止まることだけが共通（並びの先頭は方式で違う）
            assert len(scan_hits) == len(index_hits) == \
                case["limit"]
        else:
            assert sorted(scan_hits) == sorted(index_hits), case


def test_scan_mode_limit_and_cancel(tmp_path):
    board = tmp_path / "2ch" / "雑談系2" / "板A"
    board.mkdir(parents=True)
    for t in range(30):
        lines = [f"名無し<>sage<>2026/01/01(木) ID:X{r}<>"
                 f"共通の検索語です{r}<>{'題名' if r == 0 else ''}"
                 for r in range(10)]
        (board / f"{1700000000 + t}.dat").write_bytes(
            ("\n".join(lines) + "\n").encode("cp932"))
    searcher = LogSearch(tmp_path, tmp_path / "search.db",
                         mode="scan")
    assert len(searcher.instant_search("共通の検索語",
                                       limit=51)) == 51
    assert searcher.instant_search(
        "共通の検索語", is_cancelled=lambda: True) == []


def test_scan_mode_search_threads(tmp_path):
    _make_logs(tmp_path)
    searcher = LogSearch(tmp_path, tmp_path / "search.db",
                         mode="scan")
    assert searcher.search_threads("題名テスト") == [
        ("板A", "1700000000", "題名テスト", 2)]
    assert searcher.search_threads(
        "題名", boards={"2ch/雑談系2/板B"}) == [
        ("板B", "1700001000", "別板の題名", 1)]


def test_switching_modes_after_scan_start(tmp_path):
    _make_logs(tmp_path)
    searcher = LogSearch(tmp_path, tmp_path / "search.db",
                         mode="scan")
    assert searcher.instant_search("コンコンダンス")
    # 設定で索引方式へ切り替えたら、その場で索引を作って引ける
    assert searcher.index_all(mode="index") >= 1
    assert searcher.instant_search("コンコンダンス",
                                   mode="index")
    # 走査方式へ戻しても索引DBには触らず引ける
    assert searcher.instant_search("コンコンダンス",
                                   mode="scan")


def test_settings_and_dialog_wiring():
    settings = (ROOT / "settings_dialog.py").read_text(
        encoding="utf-8")
    assert "ログ検索の方式" in settings
    assert "log_search_mode_combo" in settings
    assert "容量がゼロで構築待ちもありません" in settings
    dialog = (ROOT / "search_dialog.py").read_text(
        encoding="utf-8")
    assert "_search_mode" in dialog
    assert "走査方式（索引なし）" in dialog
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert "mode=log_search_mode(self.settings)" in app
