import http.cookiejar

from openjane.be import BEAccount, clear_be_cookies, load_be_list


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
