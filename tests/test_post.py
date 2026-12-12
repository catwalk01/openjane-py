"""書き込み（post.py）のテスト — 実サーバへは投稿しない。"""

import io
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.post import Poster, PostStatus, build_params, parse_response


def test_build_params_reply():
    body = build_params("news4vip", name="名無し", mail="sage",
                        message="テスト本文", key="1700000000",
                        time_value=1700000000)
    params = dict(kv.split("=", 1) for kv in body.split("&"))
    assert params["bbs"] == "news4vip"
    assert params["key"] == "1700000000"
    assert params["time"] == "1700000000"
    # Shift_JIS でエンコードされていること
    assert urllib.parse.unquote_to_bytes(params["MESSAGE"]) == \
        "テスト本文".encode("cp932")
    assert urllib.parse.unquote_to_bytes(params["submit"]) == \
        "書き込む".encode("cp932")


def test_build_params_new_thread():
    body = build_params("news4vip", name="", mail="", message="本文",
                        subject="新スレ", time_value=1)
    params = dict(kv.split("=", 1) for kv in body.split("&"))
    assert "key" not in params
    assert urllib.parse.unquote_to_bytes(params["subject"]) == \
        "新スレ".encode("cp932")


def test_parse_success():
    r = parse_response("書きこみました。\n<html>...", 200)
    assert r.status is PostStatus.SUCCESS
    r = parse_response("<!-- 2ch_X:true -->\n<html>", 200)
    assert r.status is PostStatus.SUCCESS
    r = parse_response("", 302)
    assert r.status is PostStatus.SUCCESS


def test_parse_confirm():
    html = ("<html>\n書き込み確認\n"
            '<input type=hidden name="code" value="abc123">'
            '<input type="hidden" name="time" value="1700000000">')
    r = parse_response(html, 200)
    assert r.status is PostStatus.CONFIRM
    assert r.confirm_fields["code"] == "abc123"
    assert r.confirm_fields["time"] == "1700000000"


def test_parse_error():
    r = parse_response("<html><body>ERROR: 本文が長すぎます</body></html>", 200)
    assert r.status is PostStatus.ERROR
    assert "長すぎます" in r.message


class _FakeResponse:
    def __init__(self, body: bytes, status: int = 200):
        self._body = body
        self.status = status

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakeOpener:
    """リクエストを記録し、用意した応答を順に返す。"""

    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def open(self, req, timeout=None):
        self.requests.append(req)
        return self.responses.pop(0)


def test_poster_confirm_flow():
    confirm_html = ("<html>\n書き込み確認\n"
                    '<input type=hidden name="code" value="xyz">'
                    ).encode("cp932")
    success_html = "書きこみました。\n".encode("cp932")
    opener = _FakeOpener([_FakeResponse(confirm_html),
                          _FakeResponse(success_html)])
    poster = Poster(opener=opener)

    r1 = poster.post_reply("https://hayabusa9.5ch.net/news4vip/",
                           "1700000000", name="", mail="sage",
                           message="テスト")
    assert r1.status is PostStatus.CONFIRM
    assert opener.requests[0].full_url == \
        "https://hayabusa9.5ch.net/test/bbs.cgi"

    r2 = poster.confirm("https://hayabusa9.5ch.net/news4vip/",
                        r1.confirm_fields, name="", mail="sage",
                        message="テスト", dat_name="1700000000")
    assert r2.status is PostStatus.SUCCESS
    assert opener.requests[1].full_url == \
        "https://hayabusa9.5ch.net/test/subbbs.cgi"
    body = opener.requests[1].data.decode("ascii")
    params = dict(kv.split("=", 1) for kv in body.split("&"))
    assert params["code"] == "xyz"
    assert params["key"] == "1700000000"
    assert urllib.parse.unquote_to_bytes(params["submit"]) == \
        "全責任を負うことを承諾して書き込む".encode("cp932")
