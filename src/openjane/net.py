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
import os
from pathlib import Path
import urllib.error
import urllib.request
from dataclasses import dataclass

# UAの版表記は認証・規制判定を変えないためα版でも据え置く
USER_AGENT = "Monazilla/1.00 OpenJane-Py/0.1.0"


class _RefererSafeRedirectHandler(
        urllib.request.HTTPRedirectHandler):
    """別ホスト・https→http へのリダイレクトで Referer を落とす。

    urllib 既定はリダイレクト先へも Referer をそのまま
    転送するため、補正で付けたリファラが別サーバーへ
    漏れる。同ホスト内のリダイレクトでは維持する。
    """

    def redirect_request(self, req, fp, code, msg, headers,
                         newurl):
        new = super().redirect_request(
            req, fp, code, msg, headers, newurl)
        if new is None:
            return None
        from urllib.parse import urlparse
        old = urlparse(req.full_url)
        dest = urlparse(newurl)
        if (old.hostname or "").lower() != \
                (dest.hostname or "").lower() or (
                old.scheme.lower() == "https"
                and dest.scheme.lower() == "http"):
            new.remove_header("Referer")
            # unredirected_hdrs 側にも残さない
            new.unredirected_hdrs.pop("Referer", None)
        return new


def _opener(proxy: str = ""):
    handlers = [_RefererSafeRedirectHandler()]
    if proxy:
        handlers.append(urllib.request.ProxyHandler(
            {"http": proxy, "https": proxy}))
    return urllib.request.build_opener(*handlers)


@dataclass
class FetchResult:
    status: int  # 200 / 206 / 304 / 404 / 416 ... / 0=接続失敗
    body: bytes
    last_modified: str | None = None
    date: str | None = None  # サーバ時刻（書き込み time 補正用）
    error: str = ""  # status=0 のときの失敗理由（DNS・タイムアウト等）


def fetch(url: str, *, if_modified_since: str | None = None,
          range_from: int | None = None, timeout: float = 30.0,
          proxy: str = "", referer: str = "",
          max_bytes: int = 0) -> FetchResult:
    """GET する。range_from 指定時はその位置から差分取得。"""
    req = urllib.request.Request(url)
    req.add_header("User-Agent", USER_AGENT)
    req.add_header("Accept-Encoding", "gzip")
    if referer:
        req.add_header("Referer", referer)
    if if_modified_since:
        req.add_header("If-Modified-Since", if_modified_since)
    if range_from is not None and range_from > 0:
        # 末尾1バイトを重ねて取る（dat が壊れていないかの確認用）
        req.add_header("Range", f"bytes={range_from - 1}-")
    # proxy 未設定時は環境変数/システム設定に従う
    # （build_opener は ProxyHandler を自動で足す）
    opener = _opener(proxy)
    try:
        with opener.open(req, timeout=timeout) as resp:
            if max_bytes > 0:
                body = resp.read(max_bytes + 1)
                if len(body) > max_bytes:
                    return FetchResult(
                        status=0, body=b"",
                        error=f"レスポンスが大きすぎます"
                              f"（上限{max_bytes // (1024 * 1024)}"
                              "MB）")
            else:
                body = resp.read()
            if resp.headers.get("Content-Encoding") == "gzip":
                if max_bytes > 0:
                    import zlib
                    body = zlib.decompressobj(31).decompress(
                        body, max_bytes + 1)
                    if len(body) > max_bytes:
                        return FetchResult(
                            status=0, body=b"",
                            error="展開後のレスポンスが"
                                  "大きすぎます")
                else:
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


@dataclass
class DownloadResult:
    status: int
    size: int = 0       # 書き込んだバイト数
    error: str = ""


def download(url: str, dest: str | Path, *, timeout: float = 60.0,
             proxy: str = "", referer: str = "") -> DownloadResult:
    """ファイルをストリーミングで保存する（動画保存用）。

    fetch() と違い全体をメモリへ読まない。一時ファイルへ書いて
    から置き換えるので、途中で失敗しても壊れたファイルや
    既存ファイルを残さない。ワーカースレッドから呼ぶ想定。
    """
    req = urllib.request.Request(url)
    req.add_header("User-Agent", USER_AGENT)
    if referer:
        req.add_header("Referer", referer)
    opener = _opener(proxy)
    dest = Path(dest)
    tmp = Path(f"{dest}.part")
    try:
        with opener.open(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200) or 200
            size = 0
            with open(tmp, "wb") as f:
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    size += len(chunk)
        os.replace(tmp, dest)
        return DownloadResult(status=status, size=size)
    except urllib.error.HTTPError as e:
        tmp.unlink(missing_ok=True)
        return DownloadResult(status=e.code, error=str(e))
    except (urllib.error.URLError, OSError, EOFError,
            http.client.HTTPException) as e:
        tmp.unlink(missing_ok=True)
        return DownloadResult(status=0, error=str(e))
