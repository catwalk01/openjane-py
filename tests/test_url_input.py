"""アドレスバー／ドロップURL判別のテスト。

スレURLが板判定に先に当たってスレ一覧へ読み込もうとする
回帰（ユーザー報告）を防ぐ。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.urlinput import parse_url_input


def test_thread_url_not_board():
    for url, board_url, key in [
        ("https://hayabusa9.5ch.io/test/read.cgi/news4vip/"
         "1700000000/",
         "https://hayabusa9.5ch.io/news4vip/", "1700000000"),
        ("https://hayabusa9.5ch.io/test/read.cgi/news4vip/"
         "1700000000/l50",
         "https://hayabusa9.5ch.io/news4vip/", "1700000000"),
        ("http://bbs.eddibb.cc/test/read.cgi/liveedge/1797567681/",
         "http://bbs.eddibb.cc/liveedge/", "1797567681"),
        ("http://kenmo.org/test/read.cgi/poverty/1797480090/42",
         "http://kenmo.org/poverty/", "1797480090"),
        ("https://hayabusa9.5ch.io/news4vip/dat/1700000000.dat",
         "https://hayabusa9.5ch.io/news4vip/", "1700000000"),
        ("https://hayabusa9.5ch.io/news4vip/kako/1700/17000/"
         "1700000000.dat.gz",
         "https://hayabusa9.5ch.io/news4vip/", "1700000000"),
    ]:
        target = parse_url_input(url)
        assert target.kind == "thread", (url, target)
        assert target.board_url == board_url
        assert target.dat_name == key


def test_board_url():
    for url, board_url in [
        ("https://hayabusa9.5ch.io/news4vip/",
         "https://hayabusa9.5ch.io/news4vip/"),
        ("https://hayabusa9.5ch.io/news4vip",
         "https://hayabusa9.5ch.io/news4vip/"),
        ("hayabusa9.5ch.io/news4vip/",
         "https://hayabusa9.5ch.io/news4vip/"),
        ("http://bbs.eddibb.cc/liveedge/",
         "http://bbs.eddibb.cc/liveedge/"),
        ("http://kenmo.org/poverty",
         "http://kenmo.org/poverty/"),
        ("https://hayabusa9.5ch.io/news4vip/subject.txt",
         "https://hayabusa9.5ch.io/news4vip/"),
        ("https://hayabusa9.5ch.io/news4vip/index.html",
         "https://hayabusa9.5ch.io/news4vip/"),
    ]:
        target = parse_url_input(url)
        assert target.kind == "board", (url, target)
        assert target.board_url == board_url


def test_external_and_invalid():
    assert parse_url_input(
        "https://example.com/foo/bar.html").kind == "external"
    assert parse_url_input("https://example.com/").kind == "external"
    for url in ("", "   ", "hello", "ftp://example.com/board/"):
        target = parse_url_input(url)
        assert target.kind == "invalid", (url, target)
        assert target.reason


def test_address_bar_wiring():
    root = Path(__file__).resolve().parents[1] / "src" / "openjane"
    boardops = (root / "boardops.py").read_text(encoding="utf-8")
    # スレ判定を板より先に処理し、失敗理由を出す
    assert boardops.index('target.kind == "thread"') < \
        boardops.index('target.kind == "board"')
    assert "URLを開けません" in boardops
    assert "load_thread(Thread(board_url=target.board_url" in boardops
    menus = (root / "menus.py").read_text(encoding="utf-8")
    assert "returnPressed.connect(self.open_board_url)" in menus
    assert "go_button.clicked.connect(self.open_board_url)" in menus
    inputops = (root / "inputops.py").read_text(encoding="utf-8")
    assert "parse_url_input(text)" in inputops
    # 旧ドロップ判定（https+5chのみ）に戻っていない
    assert '"5ch.io" in url' not in inputops
