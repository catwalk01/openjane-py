"""BEアカウント — BEIDList.txt とログイン。

BEIDList.txt 書式（1行1件、#はコメント）:
    メールアドレス:パスワード
"""

from __future__ import annotations

import http.client
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from .net import USER_AGENT

# 現行 BE2.1 のログイン画面（https://be.5ch.io/）のフォーム送り先。
# 旧 /test/login.php へ m/p/submit=登録 を送る形式は現行画面と
# 合っておらず、実機で「Beログインしてください(t)」になった
BE_LOGIN_URL = "https://be.5ch.io/log"


@dataclass
class BEAccount:
    mail: str
    # repr に出さない（ログ・例外表示へ漏らさない）
    password: str = field(repr=False)

    @property
    def label(self) -> str:
        return self.mail


BE_COOKIE_NAMES = {"DMDM", "MDMD"}


def be_applies_to_board(board_url: str | None) -> bool:
    """BEが効く板か（5ch.io の板だけ）。

    外部板（kenmo.org 等）へ書くときにBEログインを走らせると、
    ログイン失敗だけで外部板への投稿まで止まってしまう。
    BE Cookie（.5ch.io）も外部板へは送られない。
    """
    host = (urllib.parse.urlparse(board_url or "").hostname
            or "").lower()
    return host == "5ch.io" or host.endswith(".5ch.io")


def be_checkout_due(last_used: float, minutes: int, now: float) -> bool:
    """最後にBEで書いてから指定分経過していたら自動チェックアウト対象。

    last_used が 0（未使用）や minutes が 0（無効）なら対象外。
    チェックアウト後も last_used は消さないこと。消すと次に書き込み欄を
    開いたときにBEチェックが復活してしまう。
    """
    return bool(last_used and minutes > 0
                and now - last_used > minutes * 60)


def clear_be_cookies(jar) -> int:
    """BEのCookie（DMDM/MDMD）をjarから消す。消した数を返す。

    チェックを外したとき・別アカウントへ切り替えるときに呼ぶ。
    消さないと cookies.txt に残った前回のアカウントで書き込まれる。
    """
    targets = [(c.domain, c.path, c.name) for c in jar
               if c.name in BE_COOKIE_NAMES]
    for domain, path, name in targets:
        jar.clear(domain, path, name)
    return len(targets)


def find_be_list(config_dir: str | Path | None = None,
                 log_dir: str | Path | None = None,
                 app_dir: str | Path | None = None) -> Path | None:
    """BEIDList.txt を探す。config フォルダが正。

    旧配置（実行ファイル直下・Log直下）は移行できていない
    場合のフォールバックとして後ろで見る。作業フォルダ
    （cwd）や %APPDATA% は見ない。新配置にあればそちらが
    優先される。移行済み（.migrated-v1 あり）なら旧配置は
    見ない（config 側で消したアカウントが旧配置から
    復活しないように）。
    """
    from .paths import (default_app_dir, has_migration_marker,
                        resolve_configured_path)
    candidates = []
    if config_dir:
        candidates.append(Path(config_dir))
        if has_migration_marker(config_dir):
            for name in ("BEIDList.txt", "BEIDlist.txt",
                         "beidlist.txt"):
                p = Path(config_dir) / name
                if p.exists():
                    return p
            return None
    app = (resolve_configured_path(app_dir) if app_dir
           else default_app_dir())
    candidates.append(app)
    if log_dir:
        candidates.append(resolve_configured_path(log_dir, app))
    for folder in candidates:
        for name in ("BEIDList.txt", "BEIDlist.txt", "beidlist.txt"):
            p = folder / name
            if p.exists():
                return p
    return None


def load_be_list(path: str | Path) -> list[BEAccount]:
    p = Path(path)
    if not p.exists():
        return []
    raw = p.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("shift_jis", errors="replace")
    accounts = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        sep = ":"
        if sep not in line:
            continue
        mail, _, password = line.partition(sep)
        if mail.strip():
            accounts.append(BEAccount(mail.strip(), password.strip()))
    return accounts


def _normalize_be_cookie_domains(jar) -> None:
    """BE Cookieのドメインを .5ch.io にそろえる。

    be.5ch.io のホスト限定Cookieのままだと、板のホスト
    （greta.5ch.io 等）への書き込みにCookieが送られず、
    BEなしで書き込まれてしまう。JDimが書き込み時に
    DMDM/MDMDを手で付けるのも同じ理由。パスも / へそろえる
    （/log 等のパス限定だと /test/bbs.cgi へ送られない）。
    """
    import http.cookiejar
    for old in [c for c in jar if c.name in BE_COOKIE_NAMES]:
        if old.domain == ".5ch.io" and old.path == "/":
            continue
        jar.clear(old.domain, old.path, old.name)
        jar.set_cookie(http.cookiejar.Cookie(
            old.version, old.name, old.value, old.port,
            old.port_specified, ".5ch.io", True, True, "/",
            True, old.secure, old.expires, old.discard,
            old.comment, old.comment_url, dict(old._rest)))


def _be_cookies_from_headers(set_cookies) -> dict[str, str]:
    """Set-Cookie 群から有効な DMDM/MDMD の値だけを取り出す。

    空値・Max-Age=0・過去の Expires は「消去」なので数えない
    （失敗／ログアウト応答のCookieを成功と誤判定しない）。
    """
    import time
    from email.utils import parsedate_to_datetime
    values: dict[str, str] = {}
    for cookie in set_cookies or []:
        name, _, rest = cookie.partition("=")
        name = name.strip()
        if name not in BE_COOKIE_NAMES:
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


def _install_be_cookies(jar, values: dict[str, str]) -> None:
    """DMDM/MDMD を .5ch.io・パス / で jar へ入れる。

    応答のドメイン／パス限定のままだと板ホストの
    /test/bbs.cgi へ送られないことがあるため、値だけを
    引き継いで送れる形へそろえる。
    """
    import http.cookiejar
    clear_be_cookies(jar)
    for name, value in values.items():
        jar.set_cookie(http.cookiejar.Cookie(
            0, name, value, None, False, ".5ch.io", True, True,
            "/", True, True, None, True, None, None, {}))


def _be_cookies_sendable(jar) -> bool:
    """板ホストへの書き込みに DMDM/MDMD が実際に付くか。"""
    req = urllib.request.Request(
        "https://be-check.5ch.io/test/bbs.cgi")
    jar.add_cookie_header(req)
    header = req.get_header("Cookie") or ""
    sent = {part.partition("=")[0].strip()
            for part in header.split(";") if "=" in part}
    return BE_COOKIE_NAMES <= sent


def be_login(opener, account: BEAccount, jar=None) -> bool:
    """BEにログインし、Cookieをopenerのjarに保持させる。

    現行 BE2.1 のログイン画面のフォーム形式で送る
    （POST https://be.5ch.io/log、mail/pass/login）。
    成功判定は今回の応答で発行された DMDM/MDMD の両Cookieが
    そろい、板ホストへ実際に送れる形になったときだけ。
    リダイレクト応答（書き込み用 opener は 302 を追わない）
    でCookieが発行される場合も、HTTPError のヘッダから
    取り込んで成功とする。本文に「エラー」がないだけでは、
    ログイン失敗ページでも成功と誤判定してBEなしで書いてしまう。
    """
    if jar is not None:
        # 前回アカウントのCookieを残したまま判定・投稿しない
        # （呼び出し側の事前消去に頼らない）
        clear_be_cookies(jar)
    if not account.mail.strip() or not account.password:
        # 空パスワードで試行しても失敗するだけ。認証情報の
        # セッション保持化でパスワード未入力のまま選ばれた
        # アカウント等を、無言でBEなし投稿にしないための前提
        return False
    body = urllib.parse.urlencode({
        "mail": account.mail.strip(),
        "pass": account.password,
        "login": "login",
    }).encode("ascii")
    req = urllib.request.Request(BE_LOGIN_URL, data=body, method="POST")
    req.add_header("User-Agent", USER_AGENT)
    req.add_header("Referer", "https://be.5ch.io/")
    req.add_header("Content-Type", "application/x-www-form-urlencoded")
    def fail() -> bool:
        # 片方だけ発行されたCookie等を残すと、後の外部板投稿の
        # save_cookies で永続化されたり次回判定を汚したりする
        if jar is not None:
            clear_be_cookies(jar)
        return False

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
        # 302 等のリダイレクトでログイン完了する形。書き込み用
        # opener の _NoRedirect が HTTPError にするので、
        # ヘッダのCookieを取り込めれば成功として扱う
        if e.code not in (301, 302, 303, 307, 308):
            return fail()
        headers = getattr(e, "headers", None)
        if headers is not None and hasattr(headers, "get_all"):
            set_cookies = headers.get_all("Set-Cookie") or []
    except (OSError, http.client.HTTPException):
        return fail()
    values = _be_cookies_from_headers(set_cookies)
    if not BE_COOKIE_NAMES <= set(values):
        # リダイレクトを追う opener では中間応答のCookieが
        # jar に入り、最終応答には Set-Cookie が無いことがある。
        # その場合だけ jar 側で判定する（呼び出し側は事前に
        # clear_be_cookies 済みなので前回分は数えない）
        if set_cookies or jar is None:
            return fail()
        _normalize_be_cookie_domains(jar)
        return _be_cookies_sendable(jar) or fail()
    if jar is not None:
        _install_be_cookies(jar, values)
        return _be_cookies_sendable(jar) or fail()
    return True
