import email.message
import http.cookiejar
import urllib.error
import urllib.parse
import urllib.request

from openjane.be import BEAccount, be_login, clear_be_cookies, load_be_list


def _cookie(name, domain=".5ch.io"):
    return http.cookiejar.Cookie(
        0, name, "v", None, False, domain, True, domain.startswith("."),
        "/", True, False, None, True, None, None, {})


def test_clear_be_cookies_only_be():
    jar = http.cookiejar.CookieJar()
    for name in ("DMDM", "MDMD", "PREN"):
        jar.set_cookie(_cookie(name))
    assert clear_be_cookies(jar) == 2
    assert [c.name for c in jar] == ["PREN"]
    assert clear_be_cookies(jar) == 0


def test_load_be_list_colon_and_sjis(tmp_path):
    path = tmp_path / "BEIDlist.txt"
    path.write_bytes(
        "# comment\na@example.jp:p:a:ss\nb@example.jp:パス\nbadline\n"
        .encode("shift_jis"))
    accounts = load_be_list(path)
    assert accounts == [BEAccount("a@example.jp", "p:a:ss"),
                        BEAccount("b@example.jp", "パス")]


def test_load_be_list_missing(tmp_path):
    assert load_be_list(tmp_path / "none.txt") == []

class _FakeResp:
    def __init__(self, set_cookies, status=200):
        self.status = status
        self.headers = email.message.Message()
        for c in set_cookies:
            self.headers["Set-Cookie"] = c

    def read(self):
        return b"<html>ok</html>"

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakeOpener:
    def __init__(self, resp, jar=None):
        self.resp = resp
        self.jar = jar
        self.body = None

    def open(self, req, timeout=None):
        self.url = req.full_url
        self.body = req.data.decode("ascii")
        if self.jar is not None:
            # HTTPCookieProcessor 相当: Set-Cookie を jar へ入れる
            for c in self.resp.headers.get_all("Set-Cookie") or []:
                name, _, rest = c.partition("=")
                self.jar.set_cookie(http.cookiejar.Cookie(
                    0, name.strip(), rest.split(";")[0].strip(), None,
                    False, "be.5ch.io", False, False, "/", True, False,
                    None, True, None, None, {}))
        return self.resp


def test_be_login_requires_both_cookies():
    account = BEAccount("a@example.jp", "pw")
    # 200でもCookieがなければ失敗（失敗ページの誤判定防止）
    opener = _FakeOpener(_FakeResp([]))
    assert be_login(opener, account) is False
    # 現行 BE2.1 フォーム形式（旧 /test/login.php の
    # m/p/submit=登録 ではない）
    assert opener.url == "https://be.5ch.io/log"
    assert urllib.parse.parse_qs(opener.body) == {
        "mail": ["a@example.jp"], "pass": ["pw"],
        "login": ["login"]}
    opener = _FakeOpener(_FakeResp(["DMDM=x; Path=/"]))
    assert be_login(opener, account) is False
    opener = _FakeOpener(_FakeResp(["DMDM=x; Path=/", "MDMD=; Path=/"]))
    assert be_login(opener, account) is False


def test_be_login_success_normalizes_cookie_domain():
    jar = http.cookiejar.CookieJar()
    opener = _FakeOpener(
        _FakeResp(["DMDM=x; Path=/", "MDMD=y; Path=/"]), jar=jar)
    assert be_login(opener, BEAccount("a@example.jp", "pw"), jar=jar)
    # 板ホストへの書き込みにもBE Cookieが送られる
    req = urllib.request.Request("https://greta.5ch.io/test/bbs.cgi")
    jar.add_cookie_header(req)
    cookie = req.get_header("Cookie") or ""
    assert "DMDM=x" in cookie and "MDMD=y" in cookie


def test_be_login_empty_password_does_not_try():
    class _Boom:
        def open(self, req, timeout=None):
            raise AssertionError("空パスワードで試行しない")
    assert be_login(_Boom(), BEAccount("a@example.jp", "")) is False
    assert be_login(_Boom(), BEAccount("", "pw")) is False


def test_be_login_redirect_cookies_are_installed():
    # 書き込み用 opener は 302 を追わず HTTPError にする。
    # そのヘッダで発行されたCookieでもログイン成功として
    # jar へ取り込み、板ホストへ送れる形にする
    headers = email.message.Message()
    headers["Set-Cookie"] = "DMDM=x; Domain=.5ch.io; Path=/log"
    headers["Set-Cookie"] = "MDMD=y; Domain=be.5ch.io; Path=/log"
    headers["Location"] = "https://be.5ch.io/"

    class _RedirectOpener:
        def open(self, req, timeout=None):
            raise urllib.error.HTTPError(
                req.full_url, 302, "Found", headers, None)
    jar = http.cookiejar.CookieJar()
    assert be_login(_RedirectOpener(),
                    BEAccount("a@example.jp", "pw"), jar=jar)
    req = urllib.request.Request("https://greta.5ch.io/test/bbs.cgi")
    jar.add_cookie_header(req)
    cookie = req.get_header("Cookie") or ""
    assert "DMDM=x" in cookie and "MDMD=y" in cookie


def test_be_login_path_limited_cookies_normalized():
    jar = http.cookiejar.CookieJar()
    opener = _FakeOpener(_FakeResp([
        "DMDM=x; Domain=.5ch.io; Path=/log",
        "MDMD=y; Domain=.5ch.io; Path=/log"]), jar=jar)
    assert be_login(opener, BEAccount("a@example.jp", "pw"), jar=jar)
    req = urllib.request.Request("https://greta.5ch.io/test/bbs.cgi")
    jar.add_cookie_header(req)
    cookie = req.get_header("Cookie") or ""
    assert "DMDM=x" in cookie and "MDMD=y" in cookie


def test_be_login_deleted_cookies_are_failure():
    account = BEAccount("a@example.jp", "pw")
    opener = _FakeOpener(_FakeResp([
        "DMDM=x; Path=/; Max-Age=0", "MDMD=y; Path=/"]))
    assert be_login(opener, account) is False
    opener = _FakeOpener(_FakeResp([
        "DMDM=x; Path=/; Expires=Thu, 01 Jan 1970 00:00:00 GMT",
        "MDMD=y; Path=/"]))
    assert be_login(opener, account) is False


def test_write_dialog_stops_on_empty_be_password():
    from pathlib import Path
    dialog = (Path(__file__).parent.parent / "src" / "openjane"
              / "write_dialog.py").read_text(encoding="utf-8")
    assert "BEパスワードが空です" in dialog
    assert "書き込みはしていません" in dialog


def test_be_login_failure_clears_partial_cookies():
    jar = http.cookiejar.CookieJar()
    opener = _FakeOpener(_FakeResp(["DMDM=x; Path=/"]), jar=jar)
    assert be_login(opener, BEAccount("a@example.jp", "pw"),
                    jar=jar) is False
    assert [c.name for c in jar] == []
