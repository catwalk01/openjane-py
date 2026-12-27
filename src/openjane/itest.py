"""itest／kako URL の実サーバー解決（純粋ロジック）。

サーバー名がURLに無い itest（スマホ向け）／kako（過去ログ
閲覧）URLは、板のある実サーバー（hayabusa9.5ch.io 等）が
分からないと dat／subject.txt を取りに行けない。
itest の板ページ（/subback/板）には実サーバーへのリンクが
あるのでそこから探し、結果は30分覚える（板が引っ越す
ことがあるため）。DAT落ち（kako由来）のときは手元の
板一覧を先に使う。古いサーバーでも oyster が外れるだけで、
最後の kako 閲覧ページは板名だけで読めるため。
"""

from __future__ import annotations

import re
import time
from urllib.parse import quote, urlparse

from .dat import decode_html_bytes

# 実サーバー解決結果を覚える秒数
SERVER_CACHE_TTL = 30 * 60


def subback_url(domain: str, board_key: str) -> str:
    """itest の板ページURL。"""
    return (f"https://itest.{domain}/subback/"
            f"{quote(board_key, safe='')}")


def server_host_from_subback(raw: bytes, domain: str,
                             board_key: str) -> str:
    """itest 板ページHTMLから実サーバーホストを取り出す。

    ページ内の https://サーバー.ドメイン/板/ 形式の
    リンクを探す。itest／kako 自身へのリンクは除く。
    見つからなければ空文字。
    """
    text = decode_html_bytes(raw)
    # 大文字ホスト・末尾スラッシュ無し・プロトコル相対・
    # ハイフン入りサーバー名の表記ゆれも拾う
    pattern = re.compile(
        r"(?:https?:)?//([a-z0-9-]+)\." + re.escape(domain)
        + r"/" + re.escape(board_key) + r"(?:/|(?=[\"\'\s<>]))",
        re.IGNORECASE)
    for m in pattern.finditer(text):
        server = m.group(1).lower()
        if server not in ("itest", "kako", "menu"):
            return f"{server}.{domain}"
    return ""


def local_board_url(board_urls, domain: str,
                    board_key: str) -> str:
    """手元の板一覧から板キー・ドメイン一致の板URLを探す。

    itest／kako ホストの登録は実サーバーではないので除く。
    無ければ空文字。
    """
    for url in board_urls or ():
        if not url:
            continue
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if not host.endswith("." + domain):
            continue
        if host.split(".", 1)[0] in ("itest", "kako", "menu"):
            continue
        segments = [s for s in parsed.path.split("/") if s]
        if segments and segments[-1] == board_key:
            return f"https://{host}/{board_key}/"
    return ""


class ServerCache:
    """ドメイン/板キー → 実サーバーホストの30分キャッシュ。"""

    def __init__(self, ttl: float = SERVER_CACHE_TTL):
        self.ttl = ttl
        self._entries: dict[str, tuple[str, float]] = {}

    def get(self, domain: str, board_key: str,
            now: float | None = None) -> str:
        entry = self._entries.get(f"{domain}/{board_key}")
        if entry is None:
            return ""
        host, at = entry
        if (time.monotonic() if now is None else now) - at \
                >= self.ttl:
            return ""
        return host

    def put(self, domain: str, board_key: str, host: str,
            now: float | None = None) -> None:
        if host:
            self._entries[f"{domain}/{board_key}"] = (
                host, time.monotonic() if now is None else now)
