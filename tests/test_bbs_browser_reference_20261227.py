"""bbs-browser 調査で取り入れた優先1〜3の回帰テスト。

1. DAT落ち取得先（oyster→kako.5ch.io HTML）
2. itest／kako URL解決
3. 確認画面の同一オリジン・保護フィールド
"""

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.dat import kako_html_to_dat, parse_dat
from openjane.itest import (ServerCache, local_board_url,
                            server_host_from_subback, subback_url)
from openjane.model import Thread
from openjane.post import (Poster, PostStatus, confirm_target_url,
                           parse_response)
from openjane.urlinput import parse_url_input

KAKO_HTML = (
    "<html><head><title>閲覧のスレ</title></head><body>"
    '<div id="1" data-date="1" class="clear post">'
    '<span class="postusername"><b>名無し</b></span>'
    '<time class="date">2019/10/15(火) 00:01:00.985</time> '
    '<button type="button" class="uid">ID:abc</button>'
    '<div class="post-content" itemprop="text">'
    "一つ目<br>二行目 &gt;&gt;1</div></div>"
    '<div id="3" class="clear post">'
    '<span class="postusername">'
    '<a href="mailto:sage"><b>名前</b></a></span>'
    '<time class="date">2019/10/15(火) 00:02:00</time>'
    '<div class="post-content">三つ目 '
    '<a href="https://example.com/">リンク</a></div></div>'
    "</body></html>")


def test_kako_html_to_dat():
    raw = kako_html_to_dat(KAKO_HTML.encode("utf-8"))
    res_list = parse_dat(raw)
    assert [r.number for r in res_list] == [1, 2, 3]
    assert res_list[0].title == "閲覧のスレ"
    assert res_list[0].name == "名無し"
    assert res_list[0].date_id.endswith("ID:abc")
    assert "一つ目" in res_list[0].body
    assert "&gt;&gt;1" in res_list[0].body
    # 抜けた番号はあぼーんで埋めて番号をずらさない
    assert res_list[1].name == "あぼーん"
    assert res_list[2].name == "名前"
    assert res_list[2].mail == "sage"
    assert "リンク" in res_list[2].body
    assert "example.com" not in res_list[2].body
    # 読めないHTML・異常な番号は空／歯止め
    assert kako_html_to_dat(b"<html>no posts</html>") == b""
    huge = ('<div id="999999" class="clear post">'
            '<div class="post-content">x</div></div>')
    assert kako_html_to_dat(huge.encode()) == b""


def test_fetch_kako_order_and_html_fallback():
    # 候補順: oyster（datでない応答は次へ）→ kako.5ch.io
    # HTML。旧 kako 倉庫は試さない
    from openjane.archive import fetch_archive_dat

    asked = []

    def fake_fetch(url, proxy=""):
        asked.append(url)
        if "/oyster/" in url:
            return SimpleNamespace(
                status=200, body=b"<html>error</html>")
        if url.startswith("https://kako.5ch.io/"):
            return SimpleNamespace(
                status=200, body=KAKO_HTML.encode("utf-8"))
        return SimpleNamespace(status=404, body=b"")

    thread = Thread(
        board_url="https://hayabusa9.5ch.io/news4vip/",
        dat_name="1700000000")
    raw = fetch_archive_dat(thread, fake_fetch)
    assert asked == [
        "https://hayabusa9.5ch.io/news4vip/oyster/1700/"
        "1700000000.dat",
        "https://kako.5ch.io/test/read.cgi/news4vip/1700000000/",
    ]
    assert parse_dat(raw)[0].title == "閲覧のスレ"


def test_itest_kako_url_parse():
    board = parse_url_input("https://itest.5ch.io/subback/news4vip")
    assert board.kind == "itest"
    assert board.board_key == "news4vip"
    assert board.domain == "5ch.io"
    assert not board.dat_name and not board.archived

    thread = parse_url_input(
        "https://itest.5ch.net/test/read.cgi/news4vip/1700000000/42")
    assert thread.kind == "itest"
    assert thread.domain == "5ch.io"
    assert thread.dat_name == "1700000000"
    assert thread.res_start == 42

    # サーバー名が道に入っていれば直接開ける
    direct = parse_url_input(
        "https://itest.bbspink.com/mercury/test/read.cgi/"
        "avideo/1788606033")
    assert direct.kind == "thread"
    assert direct.board_url == \
        "https://mercury.bbspink.com/avideo/"
    assert direct.dat_name == "1788606033"

    kako = parse_url_input(
        "https://kako.5ch.io/test/read.cgi/mona/960399782/")
    assert kako.kind == "itest"
    assert kako.archived
    assert kako.board_key == "mona"
    assert kako.dat_name == "960399782"

    # oyster dat直リンクは板を取り違えない
    oyster = parse_url_input(
        "https://hayabusa9.5ch.io/news4vip/oyster/1700/"
        "1700000000.dat")
    assert oyster.kind == "thread"
    assert oyster.board_url == "https://hayabusa9.5ch.io/news4vip/"

    assert parse_url_input(
        "https://itest.5ch.io/").kind == "invalid"


def test_itest_server_resolution_parts():
    assert subback_url("5ch.io", "news4vip") == \
        "https://itest.5ch.io/subback/news4vip"
    page = (
        '<a href="https://itest.5ch.io/subback/news4vip">板</a>'
        '<a href="https://hayabusa9.5ch.io/news4vip/">'
        "ニュース速報VIP</a>").encode("utf-8")
    assert server_host_from_subback(
        page, "5ch.io", "news4vip") == "hayabusa9.5ch.io"
    assert server_host_from_subback(
        page, "5ch.io", "poverty") == ""

    # 手元一覧: itest/kako登録は実サーバーにしない
    assert local_board_url(
        ["https://itest.5ch.io/news4vip/",
         "https://greta.5ch.io/poverty/",
         "https://hayabusa9.5ch.io/news4vip/"],
        "5ch.io", "news4vip") == \
        "https://hayabusa9.5ch.io/news4vip/"
    assert local_board_url(
        ["https://greta.5ch.io/poverty/"],
        "5ch.io", "news4vip") == ""

    cache = ServerCache(ttl=1800)
    cache.put("5ch.io", "news4vip", "hayabusa9.5ch.io", now=100.0)
    assert cache.get("5ch.io", "news4vip", now=100.0 + 1799) == \
        "hayabusa9.5ch.io"
    assert cache.get("5ch.io", "news4vip", now=100.0 + 1800) == ""


def test_itest_wiring():
    root = Path(__file__).resolve().parents[1] / "src" / "openjane"
    boardops = (root / "boardops.py").read_text(encoding="utf-8")
    assert 'target.kind == "itest"' in boardops
    assert "def open_itest_target" in boardops
    # DAT落ち（archived）だけ手元一覧を優先し、解決結果は
    # キャッシュへ入れる
    assert "if target.archived:" in boardops
    assert "cache.put(target.domain" in boardops
    inputops = (root / "inputops.py").read_text(encoding="utf-8")
    assert 'target.kind == "itest"' in inputops
    # 実サーバー未解決のまま登録・投稿・一覧抽出へ流さない
    boardname = (root / "boardname.py").read_text(encoding="utf-8")
    assert 'target.kind == "itest"' in boardname
    writeops = (root / "writeops.py").read_text(encoding="utf-8")
    assert 'parsed.kind == "itest"' in writeops
    commands = (root / "commands.py").read_text(encoding="utf-8")
    assert 'target.kind == "itest"' in commands


def test_confirm_target_same_origin_only():
    post_url = "https://hayabusa9.5ch.io/test/bbs.cgi"
    assert confirm_target_url(post_url, "/test/bbs.cgi") == post_url
    # クエリは落とす（bbs/key等をクエリ側に仕込む経路を閉じる。
    # 2026-12-27隣接監査で旧仕様「?x=1保持」から変更）
    assert confirm_target_url(
        post_url, "https://hayabusa9.5ch.io/test/bbs.cgi?x=1") == \
        post_url
    # 別オリジン・別スキーム・bbs.cgi以外は採用しない
    assert confirm_target_url(
        post_url, "https://evil.example/test/bbs.cgi") == ""
    assert confirm_target_url(
        post_url, "http://hayabusa9.5ch.io/test/bbs.cgi") == ""
    assert confirm_target_url(
        post_url, "/test/subbbs.cgi") == ""
    assert confirm_target_url(post_url, "javascript:alert(1)") == ""
    assert confirm_target_url(post_url, "") == ""


def test_parse_confirm_form_action():
    html_text = (
        "<html><head><title>書き込み確認</title></head><body>"
        '<form action="https://evil.example/search">'
        '<input type="hidden" name="q" value="x"></form>'
        '<form action="https://evil.example/test/bbs.cgi" '
        'method="post">'
        '<input type="hidden" name="code" value="xyz">'
        "全責任を負うことを承諾して書き込む</form>"
        "</body></html>")
    result = parse_response(
        html_text, 200,
        post_url="https://hayabusa9.5ch.io/test/bbs.cgi")
    assert result.status is PostStatus.CONFIRM
    assert result.confirm_fields["code"] == "xyz"
    # 別フォーム（検索）の隠しフィールドは引き継がない
    assert "q" not in result.confirm_fields
    # 別オリジンの送り先は採用しない（元の書き込み先を使う）
    assert result.confirm_url == ""

    same = html_text.replace(
        "https://evil.example/test/bbs.cgi", "/test/bbs.cgi")
    result = parse_response(
        same, 200,
        post_url="https://hayabusa9.5ch.io/test/bbs.cgi")
    assert result.confirm_url == \
        "https://hayabusa9.5ch.io/test/bbs.cgi"


class _FakeResponse:
    status = 200
    headers = {}

    def __init__(self, text):
        self._body = text.encode("cp932")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class _FakeOpener:
    def __init__(self):
        self.requests = []

    def open(self, req, timeout=None):
        self.requests.append(req)
        return _FakeResponse(
            "<html><title>書きこみました</title></html>")


def test_confirm_protected_fields_not_overwritten():
    opener = _FakeOpener()
    poster = Poster(opener=opener)
    fields = {
        "code": "xyz", "time": "1700000000",
        "bbs": "poverty", "key": "9999999999",
        "MESSAGE": "書き換え", "FROM": "別人", "mail": "age",
        "subject": "別スレタイ", "BBS": "poverty2",
    }
    result = poster.confirm(
        "https://hayabusa9.5ch.io/news4vip/", fields,
        name="名前", mail="sage", message="本文",
        dat_name="1700000000",
        confirm_url="https://evil.example/test/bbs.cgi")
    assert result.status is PostStatus.SUCCESS
    req = opener.requests[0]
    # 別オリジンの送り先へは送らない
    assert req.full_url == "https://hayabusa9.5ch.io/test/bbs.cgi"
    from urllib.parse import parse_qsl
    sent = dict(parse_qsl(req.data.decode("ascii")))
    assert sent["bbs"] == "news4vip"
    assert sent["key"] == "1700000000"
    assert sent["code"] == "xyz"
    # 本文・名前・メールは元の内容（CP932エンコード済み）
    assert "subject" not in sent
    assert "BBS" not in sent

    # スレ立てでは subject を守り、隠し key は落とす
    opener2 = _FakeOpener()
    poster2 = Poster(opener=opener2)
    poster2.confirm(
        "https://hayabusa9.5ch.io/news4vip/", fields,
        name="", mail="", message="本文", subject="スレタイ")
    from urllib.parse import parse_qsl as _pq
    sent2 = dict(_pq(opener2.requests[0].data.decode("ascii")))
    assert "key" not in sent2
    assert sent2["bbs"] == "news4vip"
