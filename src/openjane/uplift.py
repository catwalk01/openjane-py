"""UPLIFT（旧●／浪人）ログイン。

現行5chの有料会員は●ではなくUPLIFTで、ログイン画面は
https://uplift.5ch.io/login （メールアドレス／パスワード）。
専ブラ向けの扱いは、ログインで得た sid を Cookie として
板ホストへ送る方式が推奨されている（2025-03-24の専ブラ
開発者向け告知）。eid は uplift 側スコープで板へは送らない。

実アカウントが無いため、送り先・項目名（/log へ
mail/pass/login、BEと同じ形式）は公開情報とログイン画面から
の推定で、実機未確認。失敗時は呼び出し側が理由を出して
投稿を止める（UPLIFTなしで黙って書かない）。
"""
from __future__ import annotations

import http.client
import http.cookiejar
import urllib.error
import urllib.parse
import urllib.request

from .net import USER_AGENT

UPLIFT_LOGIN_URL = "https://uplift.5ch.io/log"
UPLIFT_COOKIE_NAMES = {"sid", "eid"}


def uplift_applies_to_board(board_url: str | None) -> bool:
    host = (urllib.parse.urlparse(board_url or "").hostname
            or "").lower()
    return host == "5ch.io" or host.endswith(".5ch.io")


def clear_uplift_cookies(jar) -> int:
    targets = [(c.domain, c.path, c.name) for c in jar
               if c.name in UPLIFT_COOKIE_NAMES]
    for domain, path, name in targets:
        jar.clear(domain, path, name)
    return len(targets)


def _cookies_from_headers(set_cookies) -> dict[str, str]:
    """Set-Cookie群から有効な sid/eid だけを取り出す。

    空値・Max-Age=0・期限切れは消去として数えない。
    """
    import time
    from email.utils import parsedate_to_datetime
    values: dict[str, str] = {}
    for cookie in set_cookies or []:
        name, _, rest = cookie.partition("=")
        name = name.strip()
        if name not in UPLIFT_COOKIE_NAMES:
            continue
        value, _, attrs = rest.partition(";")
        value = value.strip().strip('"')
        if not value:
            values.pop(name, None)
            continue
        dead = False
        for attr in attrs.split(";"):
            key, _, val = attr.partition("=")
            key = key.strip().lower()
            val = val.strip()
            if key == "max-age":
                try:
                    dead = int(val) <= 0
                except ValueError:
                    pass
            elif key == "expires" and val:
                try:
                    when = parsedate_to_datetime(val)
                    if when is not None and \
                            when.timestamp() <= time.time():
                        dead = True
                except (TypeError, ValueError, OverflowError):
                    pass
        if dead:
            values.pop(name, None)
        else:
            values[name] = value
    return values


def install_sid_cookie(jar, sid: str) -> None:
    """sid を板ホストへ送れる形（.5ch.io・パス/）で入れる。"""
    for domain, path, name in [
            (c.domain, c.path, c.name) for c in jar
            if c.name == "sid"]:
        jar.clear(domain, path, name)
    if sid:
        jar.set_cookie(http.cookiejar.Cookie(
            0, "sid", sid, None, False, ".5ch.io", True, True,
            "/", True, True, None, True, None, None, {}))


def _install_uplift_cookies(jar, values: dict[str, str]) -> None:
    clear_uplift_cookies(jar)
    if values.get("sid"):
        install_sid_cookie(jar, values["sid"])
    if values.get("eid"):
        # eid は uplift 側だけへ送る（板ホストへ漏らさない）
        jar.set_cookie(http.cookiejar.Cookie(
            0, "eid", values["eid"], None, False,
            "uplift.5ch.io", False, False, "/", True, True,
            None, True, None, None, {}))


def sid_sendable(jar) -> bool:
    req = urllib.request.Request(
        "https://uplift-check.5ch.io/test/bbs.cgi")
    jar.add_cookie_header(req)
    header = req.get_header("Cookie") or ""
    sent = {part.partition("=")[0].strip()
            for part in header.split(";") if "=" in part}
    return "sid" in sent and "eid" not in sent


def uplift_login(opener, mail: str, password: str, jar=None) -> str:
    """UPLIFTにログインし sid を返す。失敗は空文字。

    成功判定は今回の応答で発行された sid が板ホストへ
    実際に送れる形になったときだけ（本文判定に頼らない）。
    """
    if jar is not None:
        clear_uplift_cookies(jar)
    if not (mail or "").strip() or not password:
        return ""
    body = urllib.parse.urlencode({
        "mail": mail.strip(),
        "pass": password,
        "login": "login",
    }).encode("ascii")
    req = urllib.request.Request(
        UPLIFT_LOGIN_URL, data=body, method="POST")
    req.add_header("User-Agent", USER_AGENT)
    req.add_header("Referer", "https://uplift.5ch.io/login")
    req.add_header("Content-Type",
                   "application/x-www-form-urlencoded")

    def fail() -> str:
        if jar is not None:
            clear_uplift_cookies(jar)
        return ""

    set_cookies = []
    try:
        with opener.open(req, timeout=30) as resp:
            resp.read()
            if resp.status != 200:
                return fail()
            headers = getattr(resp, "headers", None)
            if headers is not None and hasattr(headers, "get_all"):
                set_cookies = headers.get_all("Set-Cookie") or []
    except urllib.error.HTTPError as e:
        if e.code not in (301, 302, 303, 307, 308):
            return fail()
        headers = getattr(e, "headers", None)
        if headers is not None and hasattr(headers, "get_all"):
            set_cookies = headers.get_all("Set-Cookie") or []
    except (OSError, http.client.HTTPException):
        return fail()
    values = _cookies_from_headers(set_cookies)
    if not values.get("sid"):
        # リダイレクトを追う opener では jar 側に入っている
        # ことがある。呼び出し側は事前に消去済みが前提
        if set_cookies or jar is None:
            return fail()
        sid = next((c.value for c in jar if c.name == "sid"), "")
        if sid:
            _install_uplift_cookies(jar, {"sid": sid})
            if sid_sendable(jar):
                return sid
        return fail()
    if jar is not None:
        _install_uplift_cookies(jar, values)
        if not sid_sendable(jar):
            return fail()
    return values["sid"]
