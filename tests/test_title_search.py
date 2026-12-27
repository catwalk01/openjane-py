"""外部サイトのスレタイ検索（ff5ch／エッヂ過去ログ）。"""

import json
from pathlib import Path

from openjane.titlesearch import (
    EDDI, FF5CH, normalize_thread_url, parse_eddi, parse_ff5ch,
    parse_results, parse_search_url, search_url,
)

ROOT = Path(__file__).resolve().parents[1] / "src" / "openjane"


def test_search_urls():
    assert search_url(FF5CH, "Jane Style") == (
        "https://ff5ch.syoboi.jp/?alt=json&page=200"
        "&q=Jane+Style")
    url = search_url(EDDI, "RTA in japan")
    assert url.startswith(
        "https://eddiarchive3rd.boy.jp/?keyword=RTA+in+japan")
    assert "sort=new" in url
    assert search_url(FF5CH, "  ") == ""
    assert search_url("unknown", "x") == ""


def test_parse_ff5ch_json():
    body = json.dumps({"total": 2, "items": [
        {"title": "Jane Style Part316 \n", "count": 12,
         "url": "http://egg.5ch.io/test/read.cgi/software/"
                "1798267589/",
         "board": {"title": "ソフトウェア",
                   "url": "http://egg.5ch.io/software/"}},
        {"title": "重複", "count": 1,
         "url": "https://egg.5ch.io/test/read.cgi/software/"
                "1798267589/"},
        {"title": "壊れたURL", "url": "https://example.com/"},
    ]}).encode()
    entries = parse_ff5ch(body)
    assert len(entries) == 1
    entry = entries[0]
    # 自前で扱える形式（https の read.cgi）へ正規化
    assert entry.board_url == "https://egg.5ch.io/software/"
    assert entry.dat_name == "1798267589"
    assert entry.url == (
        "https://egg.5ch.io/test/read.cgi/software/1798267589/")
    assert entry.title == "Jane Style Part316"
    assert entry.res_count == 12
    assert entry.board_name == "ソフトウェア"
    assert parse_ff5ch(b"not json") == []
    assert parse_results(FF5CH, body) == entries


def test_parse_eddi_links_and_copy_urls():
    page = """
    <div class="thread">
      <a href="https://bbs.eddibb.cc/test/read.cgi/liveedge/1786789232/">
        【Twitch】RTA in Japan Day7</a> (845)
    </div>
    <div data-url="https://bbs.eddibb.cc/liveedge/1754956704"
         data-title="RTA in Japan Summer 2025 4日目">
      <span>RTA in Japan Summer 2025 4日目</span>
    </div>
    <p>https://bbs.eddibb.cc/test/read.cgi/liveedge/1786789232/</p>
    """
    entries = parse_eddi(page)
    assert [e.dat_name for e in entries] == [
        "1786789232", "1754956704"]
    assert entries[0].board_url == "https://bbs.eddibb.cc/liveedge/"
    assert entries[0].res_count == 845
    assert entries[1].url == (
        "https://bbs.eddibb.cc/test/read.cgi/liveedge/1754956704/")
    assert "RTA in Japan Summer" in entries[1].title


def test_normalize_and_parse_search_url():
    entry = normalize_thread_url(
        "https://bbs.eddibb.cc/liveedge/1234567890")
    assert entry is not None
    assert entry.url.endswith("/test/read.cgi/liveedge/1234567890/")
    assert normalize_thread_url(
        "https://itest.5ch.io/test/read.cgi/software/123/") is None
    assert parse_search_url(
        "https://ff5ch.syoboi.jp/?q=Jane+Style") == (
        FF5CH, "Jane Style")
    assert parse_search_url(
        "https://eddiarchive3rd.boy.jp/?keyword=RTA&sort=new") == (
        EDDI, "RTA")
    assert parse_search_url("https://example.com/?q=x") is None


def test_wiring():
    menus = (ROOT / "menus.py").read_text(encoding="utf-8")
    assert '"title_search_ff5ch"' in menus
    assert '"title_search_eddi"' in menus
    assert 'search_menu.addAction(a["title_search"])' in menus
    commandops_src = (ROOT / "commandops.py").read_text(
        encoding="utf-8")
    assert "TitleSearchOpsMixin" in commandops_src
    ops = (ROOT / "titlesearchops.py").read_text(encoding="utf-8")
    assert "_fetch_command_list" in ops
    commandops = (ROOT / "commandops.py").read_text(
        encoding="utf-8")
    assert "parse_results(kind, result.body)" in commandops
    boardops = (ROOT / "boardops.py").read_text(encoding="utf-8")
    assert boardops.count("parse_search_url") >= 2
    context = (ROOT / "contextmenus.py").read_text(
        encoding="utf-8")
    assert "スレタイ検索（外部サイト）" in context
