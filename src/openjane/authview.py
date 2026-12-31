"""外部板認証（ちょっと見ビューワー）の純ロジック（Qtなし）。

認証ページ自体は QtWebView（WindowsではWebView2）で表示し、
ここでは認証URLの決定・取り込んでよいCookieの判定・
document.cookie の解析・Poster への取り込みだけを行う。

取り込みは「対象板のホスト自身かその親ドメイン」で、かつ
外部板（5ch/bbspink以外）のCookieだけに限る。認証ページから
Cloudflare / reCAPTCHA 等の第三者ドメインへ遷移しても、
そちらのCookieは取り込まない。BE（DMDM/MDMD）・UPLIFT
（sid/eid）は .5ch.io 側なので、ここへは決して入らない。

限界: QtWebView の cookieAdded シグナルはドメインと名前
だけで値を渡さないため、値は runJavaScript の
document.cookie から取る。HttpOnly Cookie はここに出ない
ので取り込めない。その場合は認証ページに表示される
トークン（#＋32文字）をコピーしてメール欄へ貼る従来手順か、
外部ブラウザでの認証が代替になる。
"""

from __future__ import annotations

import http.cookiejar
import re
import time
import urllib.parse

from .post import is_external_cookie_domain

_TOKEN_RE = re.compile(r"#([A-Za-z0-9]{32})\b")


def _host(url: str) -> str:
    try:
        return (urllib.parse.urlparse(url).hostname or "").lower()
    except ValueError:
        return ""


def validate_external_url(url: str) -> str:
    """認証対象として開いてよい外部板URLなら正規化して返す。

    http/https 以外・ホスト無し・5ch/bbspink系は空文字。
    スキーム無しは https を補う。
    """
    text = (url or "").strip()
    if not text:
        return ""
    if "://" not in text:
        text = "https://" + text
    try:
        parts = urllib.parse.urlparse(text)
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https"):
        return ""
    host = (parts.hostname or "").lower()
    if not host or not is_external_cookie_domain(host):
        return ""
    return text


def auth_url_for_board(board_url: str) -> str:
    """板URLから認証ページURLを決める。

    エッヂ（*.eddibb.cc）は書き込み認証ページ /auth-code が
    決まっているのでそこを開く。それ以外の外部板は板URL
    自体を開き、ユーザーが認証ページへ移動できるようにする
    （URL欄は編集可能）。対象外なら空文字。
    """
    url = validate_external_url(board_url)
    if not url:
        return ""
    host = _host(url)
    if host == "eddibb.cc" or host.endswith(".eddibb.cc"):
        parts = urllib.parse.urlparse(url)
        return urllib.parse.urlunparse(
            parts._replace(path="/auth-code", params="",
                           query="", fragment=""))
    return url


# 親ドメインとして認めない公的サフィックス（co.jp等）。
# ここを認めると認証Cookieが同サフィックス配下の無関係な
# 板へも送られてしまう。ブラウザはPSLで弾くが、標準
# cookiejarは弾かないため明示する
_PUBLIC_SUFFIXES = frozenset({
    "ac.jp", "ad.jp", "co.jp", "ed.jp", "go.jp", "gr.jp",
    "lg.jp", "ne.jp", "or.jp",
    "com.au", "net.au", "org.au", "co.nz", "org.nz",
    "co.uk", "me.uk", "org.uk", "com.br", "com.cn",
    "net.cn", "org.cn", "com.tw", "org.tw", "co.kr",
    "or.kr", "com.mx", "co.in", "com.in", "com.sg",
    "com.hk", "co.za", "com.ar", "com.co", "com.pl",
    "com.tr", "com.vn", "com.ph", "com.my", "co.id",
    "co.th",
})


def is_importable_cookie(board_url: str, domain: str) -> bool:
    """対象板へ取り込んでよいCookieドメインか。

    板ホスト自身か、その1段上の親ドメインで、外部板
    ドメインのときだけ True。子ドメイン・第三者・5ch系・
    TLDや公的サフィックス（cc・co.jp等、認めると無関係な
    板へ認証Cookieが漏れる）・2段以上上のドメインは False。
    """
    host = _host(board_url)
    dom = str(domain or "").strip().lower().lstrip(".")
    if not host or not dom:
        return False
    if not is_external_cookie_domain(dom):
        return False
    if host == dom:
        return True
    if dom in _PUBLIC_SUFFIXES or "." not in dom:
        return False
    # 親は1段上だけ（bbs.example.co.jp に対して co.jp や
    # example.co.jp の2段上を認めない）
    return host.endswith("." + dom) and \
        host[:-(len(dom) + 1)].count(".") == 0


def parse_document_cookie(text: str) -> list[tuple[str, str]]:
    """document.cookie 文字列を (名前, 値) の列へ。

    値はURLデコードしない（サーバへ送り返す形のまま保持
    する）。名前の無い断片は捨てる。
    """
    result: list[tuple[str, str]] = []
    for part in str(text or "").split(";"):
        name, sep, value = part.partition("=")
        name = name.strip()
        if not sep or not name:
            continue
        result.append((name, value.strip()))
    return result


_AUTH_MARKERS = ("認証", "auth-code", "cloudflare", "captcha",
                 "recaptcha", "トークン", "人間である",
                 "コードを入力", "auth required",
                 "authentication required")


# 認証要求と断定できる言い回し。通常エラー（Samba等）の
# ページ抜粋に「認証」リンク等の弱い語が混ざっても、これが
# 無ければ自動起動しない
_STRONG_AUTH_MARKERS = ("認証が必要", "認証してください",
                        "認証してから", "auth required",
                        "authentication required")
_NON_AUTH_MARKERS = ("samba", "二重投稿", "連続投稿",
                     "投稿間隔")


def needs_auth_viewer(board_url: str, message: str) -> bool:
    """書き込みエラーが外部板認証を要求しているか。

    対象は外部板だけ。5ch/bbspink のエラーや通常の規制・
    Samba・二重投稿では立ち上げない（エラー文抜粋に認証
    ページへのリンク文言等が混ざる場合も含む。ただし
    「認証が必要です」等の強い言い回しがあれば開く）。
    """
    if not validate_external_url(board_url or ""):
        return False
    text = str(message or "").lower()
    if any(marker in text for marker in _NON_AUTH_MARKERS) \
            and not any(marker in text
                        for marker in _STRONG_AUTH_MARKERS):
        return False
    return any(marker in text for marker in _AUTH_MARKERS)


def extract_auth_token(text: str) -> str:
    """認証ページ本文から #＋32文字のトークンを拾う（無ければ空）。

    値は表示・ログへ出さず、コピー操作のときだけ使う。
    """
    match = _TOKEN_RE.search(str(text or ""))
    return "#" + match.group(1) if match else ""


def _jar_snapshot(poster) -> list:
    """Cookie jarの写し。投稿ワーカーが同時にCookieを
    足していると走査が RuntimeError になるため数回試す。"""
    for _ in range(5):
        try:
            return list(poster.jar)
        except RuntimeError:
            continue
    return []


def import_cookies(poster, board_url: str,
                   cookies: list[tuple[str, str, str]]) -> int:
    """(名前, 値, ドメイン) 列を Poster の jar へ取り込む。

    取り込めた件数を返す。1件でも入ったら既存の保存経路
    （外部板Cookieだけ external_cookies.txt へ）で保存する。
    値が空のCookieは「削除」の意味になり得るので、既存の
    同名Cookieを消すだけにして件数には数えない。書き込み
    ワーカーが投稿中（post_lock保持中）は jar を触らず
    -1 を返す（呼び出し側が終わってから取り込み直す。
    GUIを止めて待つと認証窓が固まるため待たない）。
    """
    lock = getattr(poster, "post_lock", None)
    if lock is not None and not lock.acquire(blocking=False):
        return -1
    try:
        return _import_cookies_locked(poster, board_url, cookies)
    finally:
        if lock is not None:
            lock.release()


def _import_cookies_locked(poster, board_url: str,
                           cookies: list[tuple[str, str, str]]
                           ) -> int:
    imported = 0
    changed = False
    for name, value, domain in cookies:
        name = str(name or "").strip()
        domain = str(domain or "").strip().lower().lstrip(".")
        if not name or not is_importable_cookie(board_url, domain):
            continue
        if not value:
            # 空値は削除として扱い、古い認証Cookieを残さない
            for cookie in _jar_snapshot(poster):
                if cookie.name == name and \
                        cookie.domain.lstrip(".") == domain:
                    poster.jar.clear(cookie.domain, cookie.path,
                                     cookie.name)
                    changed = True
            continue
        poster.jar.set_cookie(http.cookiejar.Cookie(
            version=0, name=name, value=value,
            port=None, port_specified=False,
            domain=domain, domain_specified=True,
            domain_initial_dot=True,
            path="/", path_specified=True,
            secure=board_url.lower().startswith("https://"),
            expires=int(time.time()) + 365 * 24 * 3600,
            discard=False, comment=None, comment_url=None,
            rest={}, rfc2109=False))
        imported += 1
        changed = True
    if changed:
        poster.save_cookies()
    return imported


def seed_cookies(poster, board_url: str) -> list[tuple[str, str, str]]:
    """ビューワーへ渡してよい既存Cookie（対象板分だけ）。

    認証済みの状態で認証ページを開けるようにする。対象外
    ドメイン・期限切れは渡さない。
    """
    result = []
    for cookie in _jar_snapshot(poster):
        if cookie.is_expired():
            continue
        if is_importable_cookie(board_url, cookie.domain):
            result.append((cookie.name, cookie.value,
                           cookie.domain.lstrip(".")))
    return result
