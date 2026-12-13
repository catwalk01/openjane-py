"""HTTP 取得 — 差分取得（Range）と条件付き取得（If-Modified-Since）。

2ch 仕様メモ（Samba24）に準拠:
- User-Agent は「Monazilla/1.00 ブラウザ名/バージョン」
- dat は {board}/dat/{key}.dat、差分は Range + If-Modified-Since
  （206=差分あり / 304=新着なし / 416=あぼーんでサイズ不一致）
- gzip 対応
"""

from __future__ import annotations

import gzip
import http.client
import urllib.error
import urllib.request
from dataclasses import dataclass

USER_AGENT = "Monazilla/1.00 OpenJane-Py/0.1.0"


@dataclass
class FetchResult:
    status: int  # 200 / 206 / 304 / 404 / 416 ... / 0=接続失敗
    body: bytes
    last_modified: str | None = None
    date: str | None = None  # サーバ時刻（書き込み time 補正用）
    error: str = ""  # status=0 のときの失敗理由（DNS・タイムアウト等）


def fetch(url: str, *, if_modified_since: str | None = None,
          range_from: int | None = None, timeout: float = 30.0,
          proxy: str = "") -> FetchResult:
    """GET する。range_from 指定時はその位置から差分取得。"""
    req = urllib.request.Request(url)
    req.add_header("User-Agent", USER_AGENT)
    req.add_header("Accept-Encoding", "gzip")
    if if_modified_since:
        req.add_header("If-Modified-Since", if_modified_since)
    if range_from is not None and range_from > 0:
        # 末尾1バイトを重ねて取る（dat が壊れていないかの確認用）
        req.add_header("Range", f"bytes={range_from - 1}-")
    if proxy:
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    else:
        # 未設定時は環境変数/システムのプロキシ設定に従う
        opener = urllib.request.build_opener()
    try:
        with opener.open(req, timeout=timeout) as resp:
            body = resp.read()
            if resp.headers.get("Content-Encoding") == "gzip":
                body = gzip.decompress(body)
            return FetchResult(status=resp.status, body=body,
                               last_modified=resp.headers.get("Last-Modified"),
                               date=resp.headers.get("Date"))
    except urllib.error.HTTPError as e:
        return FetchResult(status=e.code, body=b"")
    except (urllib.error.URLError, OSError, EOFError,
            http.client.HTTPException) as e:
        # DNS失敗・接続拒否・タイムアウト・壊れたgzip等。
        # 例外を投げるとワーカースレッドで握り潰され、UIが
        # 「取得中…」のまま固まるので status=0 で返す。
        return FetchResult(status=0, body=b"", error=str(e))


def merge_diff(old: bytes, diff_body: bytes) -> bytes | None:
    """差分取得の結果を既存 dat に結合する。

    差分の先頭1バイトは既存末尾と一致するはず。一致しなければ
    dat が作り直された（あぼーん等）とみなし None を返す。
    """
    if not old:
        return diff_body
    if not diff_body:
        return old
    if old[-1:] != diff_body[:1]:
        return None
    return old + diff_body[1:]
