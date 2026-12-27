"""DAT落ちスレの過去ログ取得。

候補の順序は Thread.kako_urls（5ch・bbspink は oyster
先行、5ch は旧 kako 倉庫を試さない）に従い、最後に
kako.5ch.io の閲覧ページHTMLを dat 化する。
dat の形でない応答（エラーHTML等）で止まらず次へ進む。
"""

from __future__ import annotations

import zlib

from .dat import kako_html_to_dat, parse_dat

# gzip 展開の上限（壊れた／巨大な gzip でメモリを
# 食い潰さない）
_MAX_DAT_BYTES = 64 * 1024 * 1024


def fetch_archive_dat(thread, fetch, proxy: str = "") -> bytes | None:
    """過去ログ dat を探す。見つからなければ None。

    fetch は net.fetch 互換（url, proxy=... → status/body）。
    """
    for url in thread.kako_urls():
        result = fetch(url, proxy=proxy)
        if result.status == 200 and result.body:
            body = result.body
            if body[:2] == b"\x1f\x8b":  # gzip マジック
                try:
                    body = zlib.decompressobj(31).decompress(
                        body, _MAX_DAT_BYTES + 1)
                except Exception:  # noqa: BLE001 — 壊れたgzipは次候補へ
                    continue
                if len(body) > _MAX_DAT_BYTES:
                    continue
            if parse_dat(body):
                return body
    html_url = thread.kako_html_url()
    if html_url:
        result = fetch(html_url, proxy=proxy)
        if result.status == 200 and result.body:
            body = kako_html_to_dat(result.body)
            if body and parse_dat(body):
                return body
    return None
