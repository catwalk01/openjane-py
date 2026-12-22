"""自分／返信／重要レス判定 — MYPOST・REPLY・MARK マーカー用。

自分のレス番号と重要（チェック）レス番号はスレごとに保存し
（readstate.json）、返信は「自分のレスへアンカーしたレス」を
描画時に導出する。投稿成功時のレス番特定は、応答ヘッダ
X-Resnum があればそれを優先し、無ければ再取得した dat の
本文一致で探す。本文一致は同文の他人レスと区別できないため、
候補が複数ある場合は特定せず手動指定に委ねる（限界）。
"""

from __future__ import annotations

import html
import re

from .model import Res
from .tree import anchor_targets

_TAG_RE = re.compile(r"</?[a-zA-Z][^>]*>")
_WS_RE = re.compile(r"\s+")


def sanitize_numbers(value) -> list[int]:
    """保存されたレス番号一覧を安全な形（昇順・重複なし）へ。"""
    if not isinstance(value, (list, tuple, set)):
        return []
    out = {v for v in value
           if isinstance(v, int) and not isinstance(v, bool) and v >= 1}
    return sorted(out)


def reply_numbers(res_list: list[Res], my_posts) -> set[int]:
    """自分のレスへアンカーしたレス番号（返信）の集合。

    自分自身のレス同士のアンカーは返信に数えない（自分の
    レスは MYPOST 側で表示される）。存在しない番号・未来の
    レスへのアンカーは anchor_counts と同じく数えない。
    """
    mine = set(sanitize_numbers(list(my_posts or ())))
    if not mine:
        return set()
    numbers = {r.number for r in res_list}
    out: set[int] = set()
    for res in res_list:
        if res.number in mine:
            continue
        for target in set(anchor_targets(res.body)):
            if target in mine and target in numbers \
                    and target < res.number:
                out.add(res.number)
                break
    return out


def _normalize_body(text: str) -> str:
    """投稿本文と dat 本文を比べられる形へ寄せる。

    dat 本文は <br> 区切りで、&gt; 等の実体参照や数値文字
    参照（絵文字）が混ざる。タグを改行へ、実体参照を復元し、
    空白の連続を潰して比べる。
    """
    text = re.sub(r"<br\s*/?>", "\n", text or "", flags=re.IGNORECASE)
    text = _TAG_RE.sub("", text)
    text = html.unescape(text)
    return _WS_RE.sub(" ", text).strip()


def _normalize_name(text: str) -> str:
    # dat 由来の名前は実体参照が再エスケープ済みなので戻す
    return _WS_RE.sub(
        " ", html.unescape(_TAG_RE.sub("", text or ""))).strip()


def find_my_res_number(res_list: list[Res], message: str, *,
                       name: str = "",
                       after_number: int = 0) -> int | None:
    """本文一致で自分のレス番を探す。特定できなければ None。

    after_number より後のレスだけを候補にする（投稿前に既に
    あった同文レスを自分のものと誤認しない）。名前が指定され
    ていれば名前も一致する候補を優先する。候補が複数残る
    場合は同文の他人と区別できないので None（手動指定へ）。
    """
    wanted = _normalize_body(message)
    if not wanted:
        return None
    candidates = [r for r in res_list
                  if r.number > after_number
                  and _normalize_body(r.body) == wanted]
    if name:
        named = [r for r in candidates
                 if _normalize_name(r.name) == _normalize_name(name)]
        if named:
            candidates = named
    if len(candidates) == 1:
        return candidates[0].number
    return None


def parse_resnum_header(headers) -> int | None:
    """投稿応答の X-Resnum ヘッダからレス番を読む。

    headers は dict でも email.message.Message でもよい
    （get で引ければよい）。大文字小文字の違いを吸収する。
    """
    if headers is None:
        return None
    value = None
    get = getattr(headers, "get", None)
    if callable(get):
        for key in ("X-Resnum", "X-ResNum", "x-resnum"):
            value = get(key)
            if value:
                break
    if value is None and hasattr(headers, "items"):
        for key, val in headers.items():
            if str(key).lower() == "x-resnum":
                value = val
                break
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if number >= 1 else None
