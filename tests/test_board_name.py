"""外部板URLから板名を自動取得するテスト。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.boardname import (board_name_from_head,
                                board_name_from_html,
                                board_name_from_setting,
                                clean_board_name, fetch_board_name,
                                normalize_board_url,
                                should_apply_board_name)
from openjane.net import FetchResult


def _sjis(text: str) -> bytes:
    return text.encode("cp932")


def test_normalize_board_url():
    for text, board_url in [
        ("https://jbbs.shitaraba.net/game/12345/",
         "https://jbbs.shitaraba.net/game/12345/"),
        # スレURLはその板へ正規化する
        ("http://kenmo.org/test/read.cgi/poverty/1797480090/",
         "http://kenmo.org/poverty/"),
        ("http://bbs.eddibb.cc/liveedge/dat/1797567681.dat",
         "http://bbs.eddibb.cc/liveedge/"),
        ("hayabusa9.5ch.io/news4vip/index.html",
         "https://hayabusa9.5ch.io/news4vip/"),
        # 深いパスの板も登録画面では板として扱う
        ("https://example.com/a/b/c/board/",
         "https://example.com/a/b/c/board/"),
        ("https://example.com/a/b/c/board/index.html",
         "https://example.com/a/b/c/board/"),
    ]:
        url, reason = normalize_board_url(text)
        assert url == board_url, (text, url, reason)
        assert reason == ""
    for text in ("", "hello", "ftp://example.com/board/",
                  "https://example.com/",
                  "https://example.com/foo/bar.html"):
        url, reason = normalize_board_url(text)
        assert url == "", (text, url)
        assert reason, text


def test_board_name_parsers():
    assert board_name_from_setting(
        _sjis("BBS_TITLE=なんでも実況\nBBS_NONAME_NAME=名無し\n")
    ) == "なんでも実況"
    assert board_name_from_setting(_sjis("BBS_TITLE=\n")) == ""
    assert board_name_from_html(
        _sjis("<html><head><title>テスト板 &amp; 雑談</title>"
              "</head></html>")) == "テスト板 & 雑談"
    # 移転ページ・汎用タイトルは板名にしない
    assert board_name_from_html(
        _sjis("<title>5chbbs..</title>")) == ""
    assert board_name_from_html(
        _sjis("<title>404 Not Found</title>")) == ""
    assert board_name_from_head(
        _sjis("<b>ローカル板</b><br>ルール本文")) == "ローカル板"
    assert clean_board_name("  <b>板名</b>  ") == "板名"
    # index.html タイトル末尾のサイト名は板名に入れない
    assert board_name_from_html(
        _sjis("<title>なんでも実況 - したらば掲示板</title>")
    ) == "なんでも実況"
    assert board_name_from_head(
        _sjis("<b>ローカルルール</b>")) == ""
    assert clean_board_name("") == ""


def _fake_fetch(pages):
    calls = []

    def fetch_fn(url, *, timeout=10.0, proxy=""):
        calls.append(url)
        status, body = pages.get(url, (404, b""))
        if status == 0:
            return FetchResult(status=0, body=b"", error="接続失敗")
        return FetchResult(status=status, body=body)

    fetch_fn.calls = calls
    return fetch_fn


def test_fetch_board_name_priority_and_fallback():
    board = "http://kenmo.org/poverty/"
    # SETTING.TXT の BBS_TITLE が最優先（index.html は取りに行かない）
    fetch_fn = _fake_fetch({
        board + "SETTING.TXT": (200, _sjis("BBS_TITLE=貧困板\n")),
        board: (200, _sjis("<title>別の名前</title>")),
    })
    # スレURLを貼っても板URLへ正規化して取得する
    result = fetch_board_name(
        "http://kenmo.org/test/read.cgi/poverty/1797480090/",
        fetch_fn=fetch_fn)
    assert result.name == "貧困板"
    assert result.source == "SETTING.TXT"
    assert result.board_url == board
    assert fetch_fn.calls == [board + "SETTING.TXT"]

    # SETTING.TXT が無ければ index.html のタイトル
    fetch_fn = _fake_fetch({
        board: (200, _sjis("<title>貧困板</title>")),
    })
    result = fetch_board_name(board, fetch_fn=fetch_fn)
    assert (result.name, result.source) == ("貧困板", "index.html")

    # それも無ければ head.txt の見出し
    fetch_fn = _fake_fetch({
        board + "head.txt": (200, _sjis("<b>貧困板</b>")),
    })
    result = fetch_board_name(board, fetch_fn=fetch_fn)
    assert (result.name, result.source) == ("貧困板", "head.txt")


def test_fetch_board_name_failure_reason():
    fetch_fn = _fake_fetch({
        "https://example.com/board/SETTING.TXT": (0, b""),
    })
    result = fetch_board_name("https://example.com/board/",
                              fetch_fn=fetch_fn)
    assert result.name == ""
    assert "板名を取得できませんでした" in result.reason
    assert "手入力" in result.reason
    # 開けない入力は取得しに行かず理由を返す
    fetch_fn = _fake_fetch({})
    result = fetch_board_name("hello", fetch_fn=fetch_fn)
    assert result.name == "" and result.reason
    assert fetch_fn.calls == []


def test_manual_name_not_overwritten():
    # 手で直した板名は自動取得で上書きしない
    assert not should_apply_board_name("手入力", "自動", True, False)
    assert not should_apply_board_name("手入力", "自動", False, False)
    # 明示ボタン・空欄・自動値のままなら入れてよい
    assert should_apply_board_name("手入力", "自動", True, True)
    assert should_apply_board_name("", "自動", True, False)
    assert should_apply_board_name("自動", "自動", False, False)
    assert should_apply_board_name("", "", False, False)


def test_dialog_wiring():
    root = Path(__file__).resolve().parents[1] / "src" / "openjane"
    dialogs = (root / "dialogs.py").read_text(encoding="utf-8")
    # URL入力で自動取得（デバウンス＋フォーカスアウト）＋明示ボタン
    assert "self.url_edit.textEdited.connect(self._on_url_edited)" \
        in dialogs
    assert "self.url_edit.editingFinished.connect" in dialogs
    assert "self.fetch_button.clicked.connect" in dialogs
    assert "板名を取得" in dialogs
    # 取得はワーカースレッド、欄更新はGUIスレッド（run_async）
    assert "fetch_board_name(text, proxy=proxy)" in dialogs
    assert "should_apply_board_name" in dialogs
    # 古い結果・閉じた後の結果で書き換えない
    assert "generation != self._fetch_generation" in dialogs
    # プロキシ設定を渡す
    viewops = (root / "viewops.py").read_text(encoding="utf-8")
    assert "proxy_url=self.settings.proxy_url" in viewops
