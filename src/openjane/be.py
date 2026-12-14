"""BEアカウント — BEIDlist.txt とログイン。

BEIDlist.txt 書式（1行1件、#はコメント）:
    メールアドレス:パスワード
"""

from __future__ import annotations

import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from .net import USER_AGENT

BE_LOGIN_URL = "https://be.5ch.io/test/login.php"


@dataclass
class BEAccount:
    mail: str
    password: str

    @property
    def label(self) -> str:
        return self.mail


def load_be_list(path: str | Path) -> list[BEAccount]:
    p = Path(path)
    if not p.exists():
        return []
    accounts = []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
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


def be_login(opener, account: BEAccount) -> bool:
    """BEにログインし、Cookieをopenerのjarに保持させる。"""
    body = urllib.parse.urlencode(
        {"m": account.mail, "p": account.password}).encode("ascii")
    req = urllib.request.Request(BE_LOGIN_URL, data=body, method="POST")
    req.add_header("User-Agent", USER_AGENT)
    req.add_header("Referer", "https://be.5ch.io/")
    req.add_header("Content-Type", "application/x-www-form-urlencoded")
    try:
        with opener.open(req, timeout=30) as resp:
            text = resp.read().decode("shift_jis", errors="replace")
            return resp.status == 200 and "エラー" not in text[:2000]
    except OSError:
        return False
