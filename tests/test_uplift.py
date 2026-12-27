"""UPLIFTログインと sid の扱い。"""
import http.cookiejar
import urllib.error
import urllib.parse
import urllib.request

from openjane.post import Poster
from openjane.uplift import (UPLIFT_LOGIN_URL, sid_sendable,
                             uplift_applies_to_board, uplift_login)


class _Headers:
    def __init__(self, cookies):
        self._cookies = cookies

    def get_all(self, name):
        return list(self._cookies) if name == "Set-Cookie" else []


class _Resp:
    status = 200

    def __init__(self, cookies):
        self.headers = _Headers(cookies)

    def read(self):
        return b"ok"

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _Opener:
    def __init__(self, cookies=None, error=None):
        self.cookies = cookies or []
        self.error = error
        self.requests = []

    def open(self, req, timeout=0):
        self.requests.append(req)
        if self.error is not None:
            raise self.error
        return _Resp(self.cookies)


def test_login_posts_current_form_and_installs_sid():
    jar = http.cookiejar.CookieJar()
    opener = _Opener([
        "sid=SIDVALUE; Domain=.5ch.io; Path=/",
        "eid=EIDVALUE; Domain=.uplift.5ch.io; Path=/",
    ])
    sid = uplift_login(opener, "user@example.com", "secret", jar=jar)
    assert sid == "SIDVALUE"
    req = opener.requests[0]
    assert req.full_url == UPLIFT_LOGIN_URL
    form = urllib.parse.parse_qs(req.data.decode())
    assert form == {"mail": ["user@example.com"],
                    "pass": ["secret"], "login": ["login"]}
    assert sid_sendable(jar)
    # eid は板ホストへ送られない
    board_req = urllib.request.Request(
        "https://greta.5ch.io/test/bbs.cgi")
    jar.add_cookie_header(board_req)
    header = board_req.get_header("Cookie") or ""
    assert "sid=SIDVALUE" in header
    assert "eid=" not in header


def test_login_redirect_cookies():
    jar = http.cookiejar.CookieJar()
    err = urllib.error.HTTPError(
        UPLIFT_LOGIN_URL, 302, "Found",
        _Headers(["sid=REDSID; Path=/log"]), None)
    # _Headers は get_all を持つのでそのまま使える
    opener = _Opener(error=err)
    assert uplift_login(opener, "a@b.c", "pw", jar=jar) == "REDSID"
    assert sid_sendable(jar)


def test_login_failure_clears_and_empty_password_skips():
    jar = http.cookiejar.CookieJar()
    opener = _Opener(["eid=ONLY; Path=/"])
    assert uplift_login(opener, "a@b.c", "pw", jar=jar) == ""
    assert not list(jar)
    opener2 = _Opener(["sid=X; Path=/"])
    assert uplift_login(opener2, "a@b.c", "", jar=jar) == ""
    assert opener2.requests == []


def test_deleted_sid_cookie_is_failure():
    jar = http.cookiejar.CookieJar()
    opener = _Opener(["sid=; Max-Age=0; Path=/"])
    assert uplift_login(opener, "a@b.c", "pw", jar=jar) == ""


def test_applies_only_to_5ch():
    assert uplift_applies_to_board("https://greta.5ch.io/poverty/")
    assert not uplift_applies_to_board("https://kenmo.org/live/")
    assert not uplift_applies_to_board("")


def test_poster_sid_cookie_and_no_external_leak():
    poster = Poster(session_id="MYSID")
    assert sid_sendable(poster.jar)
    bodies = []

    class _Ok:
        status = 200
        headers = _Headers([])

        def read(self):
            return "書きこみました".encode("cp932")

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class _Capture:
        def open(self, req, timeout=0):
            bodies.append((req.full_url, req.data.decode()))
            return _Ok()

    poster.opener = _Capture()
    poster.post_reply("https://greta.5ch.io/poverty/", "123",
                      name="", mail="", message="hi")
    poster.post_reply("https://example.org/board/", "123",
                      name="", mail="", message="hi")
    assert "sid=MYSID" in bodies[0][1]
    assert "sid=" not in bodies[1][1]
    # 確認画面の隠しsidで現在のsidを上書きさせない
    # （2026-12-27隣接監査。重複もしない）
    poster.confirm("https://greta.5ch.io/poverty/",
                   {"sid": "FORMSID", "code": "x"},
                   name="", mail="", message="hi",
                   dat_name="123")
    assert bodies[2][1].count("sid=") == 1
    assert "sid=MYSID" in bodies[2][1]
    assert "FORMSID" not in bodies[2][1]
    # 明示的に消すとCookieも消える
    poster.session_id = ""
    assert not sid_sendable(poster.jar)
