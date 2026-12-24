"""BEアカウント — BEIDList.txt とログイン。

BEIDList.txt 書式（1行1件、#はコメント）:
    メールアドレス:パスワード
"""

from __future__ import annotations

import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from .net import USER_AGENT

BE_LOGIN_URL = "https://be.5ch.io/test/login.php"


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
    DMDM/MDMDを手で付けるのも同じ理由。
    """
    import http.cookiejar
    for old in [c for c in jar if c.name in BE_COOKIE_NAMES]:
        if old.domain == ".5ch.io":
            continue
        jar.clear(old.domain, old.path, old.name)
        jar.set_cookie(http.cookiejar.Cookie(
            old.version, old.name, old.value, old.port,
            old.port_specified, ".5ch.io", True, True, "/",
            True, old.secure, old.expires, old.discard,
            old.comment, old.comment_url, dict(old._rest)))


def be_login(opener, account: BEAccount, jar=None) -> bool:
    """BEにログインし、Cookieをopenerのjarに保持させる。

    成功判定はJDim方式: HTTP 200 かつ DMDM/MDMD の両Cookieが
    そろったときだけ成功。本文に「エラー」がないだけでは、
    ログイン失敗ページでも成功と誤判定してBEなしで書いてしまう。
    """
    body = (
        "m=" + urllib.parse.quote_plus(account.mail)
        + "&p=" + urllib.parse.quote_plus(account.password)
        # submit=登録（EUC-JP。JDimのBEログイン送信形式に合わせる）
        + "&submit=" + urllib.parse.quote_plus("登録".encode("euc_jp"))
    ).encode("ascii")
    req = urllib.request.Request(BE_LOGIN_URL, data=body, method="POST")
    req.add_header("User-Agent", USER_AGENT)
    req.add_header("Referer", "https://be.5ch.io/")
    req.add_header("Content-Type", "application/x-www-form-urlencoded")
    try:
        with opener.open(req, timeout=30) as resp:
            resp.read()
            if resp.status != 200:
                return False
            set_cookies = []
            headers = getattr(resp, "headers", None)
            if headers is not None and hasattr(headers, "get_all"):
                set_cookies = headers.get_all("Set-Cookie") or []
    except OSError:
        return False
    # 成功は今回の応答で発行されたCookieで判定する
    # （jarに残った前回分を数えると失敗でも成功になる）
    names = set()
    for cookie in set_cookies:
        name, _, value = cookie.partition("=")
        if value.split(";")[0].strip():
            names.add(name.strip())
    if not set_cookies and jar is not None:
        names = {c.name for c in jar if c.value}
    if jar is not None and BE_COOKIE_NAMES <= names:
        _normalize_be_cookie_domains(jar)
    return BE_COOKIE_NAMES <= names
