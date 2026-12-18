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


def test_thread_link_click_and_external_board():
    root = Path(__file__).resolve().parents[1] / "src" / "openjane"
    boardops = (root / "boardops.py").read_text(encoding="utf-8")
    # クリックではスレURLだけ内部で開く（板の形は一般サイトと
    # 区別が付かないため外部ブラウザへ任せる）
    assert "def open_thread_link" in boardops
    assert 'target.kind != "thread"' in boardops
    dialogs = (root / "dialogs.py").read_text(encoding="utf-8")
    assert "self.on_thread_link(text)" in dialogs
    # URLExec が優先（従来の順序を変えない）
    assert dialogs.index("self.on_url_exec(text)") < \
        dialogs.index("self.on_thread_link(text)")
    for fname in ("threadops.py", "contextmenus.py"):
        src = (root / fname).read_text(encoding="utf-8")
        assert "view.on_thread_link = self.open_thread_link" in src
    popupops = (root / "popupops.py").read_text(encoding="utf-8")
    assert "self.open_thread_link(url_text)" in popupops
    assert popupops.index("run_url_exec(url_text)") < \
        popupops.index("self.open_thread_link(url_text)")


def test_external_board_registration_normalizes():
    from openjane.external import ExternalBoards
    ext = ExternalBoards()
    # スレURLを貼ったらその板を登録する
    board = ext.add("外部板", "http://kenmo.org/test/read.cgi/"
                              "poverty/1797480090/")
    assert board is not None
    assert board.url == "http://kenmo.org/poverty/"
    # index.html 付き・スキーム無しも板URLへ
    board = ext.add("板2", "hayabusa9.5ch.io/news4vip/index.html")
    assert board is not None
    assert board.url == "https://hayabusa9.5ch.io/news4vip/"
    # 深いパスの板は従来通り登録できる
    board = ext.add("板3", "https://example.com/a/b/c/board/")
    assert board is not None
    assert board.url == "https://example.com/a/b/c/board/"
    # 開けない入力は弾く
    assert ext.add("板4", "ftp://example.com/board/") is None
    assert ext.add("板5", "hello") is None
