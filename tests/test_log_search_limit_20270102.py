"""ログ検索の上限設定の回帰テスト。"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.config import Settings
from openjane.search import LogSearch
from openjane.searchlimit import (DEFAULT_LOG_SEARCH_LIMIT,
                                  MAX_LOG_SEARCH_LIMIT,
                                  MIN_LOG_SEARCH_LIMIT,
                                  sanitize_log_search_limit)

ROOT = Path(__file__).resolve().parents[1] / "src" / "openjane"


def _make_logs(tmp_path, threads=30, res_per_thread=20):
    board = tmp_path / "2ch" / "雑談系2" / "板A"
    board.mkdir(parents=True)
    for t in range(threads):
        lines = []
        for r in range(res_per_thread):
            title = "上限テストスレ" if r == 0 else ""
            lines.append(
                f"名無し<>sage<>2026/01/01(木) 00:00:00 "
                f"ID:A{t:03d}{r:03d}<>共通の検索語です{r}<>{title}")
        (board / f"{1700000000 + t}.dat").write_bytes(
            ("\n".join(lines) + "\n").encode("cp932"))
    searcher = LogSearch(tmp_path, tmp_path / "search.db")
    searcher.index_all()
    return searcher


def test_sanitize_and_default():
    assert DEFAULT_LOG_SEARCH_LIMIT == 300
    assert sanitize_log_search_limit(None) == 300
    assert sanitize_log_search_limit("50") == 300
    assert sanitize_log_search_limit(True) == 300
    assert sanitize_log_search_limit(float("nan")) == 300
    assert sanitize_log_search_limit(1) == MIN_LOG_SEARCH_LIMIT
    assert sanitize_log_search_limit(99999) == MAX_LOG_SEARCH_LIMIT
    assert sanitize_log_search_limit(50) == 50
    assert Settings().log_search_limit == 300


def test_config_load_clamps_limit(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"log_search_limit": 99999}),
                    encoding="utf-8")
    assert Settings.load(path).log_search_limit == \
        MAX_LOG_SEARCH_LIMIT
    path.write_text(json.dumps({"log_search_limit": "壊れた値"}),
                    encoding="utf-8")
    assert Settings.load(path).log_search_limit == 300


def test_indexed_search_stops_at_limit(tmp_path):
    searcher = _make_logs(tmp_path)
    assert len(searcher.instant_search(
        "共通の検索語", limit=10)) == 10
    # ダイアログは打ち切り判定のため上限+1件を要求する
    assert len(searcher.instant_search(
        "共通の検索語", limit=11)) == 11


def test_scan_search_stops_at_limit(tmp_path):
    searcher = _make_logs(tmp_path)
    # 2文字語は dat 走査経路
    assert len(searcher.instant_search("共通", limit=10)) == 10
    # 正規表現も dat 走査経路
    assert len(searcher.instant_search(
        r"共通の検索語です\d+", regex_mode=True, limit=10)) == 10


def test_dialog_and_settings_wiring():
    dialog = (ROOT / "search_dialog.py").read_text(
        encoding="utf-8")
    assert "log_search_limit" in dialog
    assert 'kwargs["limit"] = limit + 1' in dialog
    assert "上限{limit}件で打ち切り" in dialog
    assert "上限300件" not in dialog
    settings = (ROOT / "settings_dialog.py").read_text(
        encoding="utf-8")
    assert "ログ検索の上限" in settings
    assert "log_search_limit_spin" in settings
    # 設定画面の検索でも当たるよう項目名をページに入れる
    assert 'add_page("見つける・隠す", "検索・抽出"' in settings
