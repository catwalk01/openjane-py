"""前スレリンクをたどる過去ログ取得の純粋ロジック。

>>1（設定で >>N まで）に書かれた前スレURLを選び出す。
テンプレ内の無関係なリンクを追わないよう、同じ板・現在より
古いキー・「前スレ」等の文脈・タイトル連番の前倒しで採点する。
"""

from __future__ import annotations

import html
import math
import re
from urllib.parse import urlparse

from .model import Thread
from .urlinput import parse_url_input

DEFAULT_PAST_FETCH_INTERVAL = 10
MIN_PAST_FETCH_INTERVAL = 1
MAX_PAST_FETCH_INTERVAL = 3600
DEFAULT_PAST_FETCH_MAX = 10000
MAX_PAST_FETCH_MAX = 100000
DEFAULT_PAST_FETCH_SEARCH_RES = 5
MAX_PAST_FETCH_SEARCH_RES = 100

_URL_RE = re.compile(
    r"(?:https?://|ttps?://|//)[^\s<>\"'　]+", re.IGNORECASE)
_HREF_RE = re.compile(
    r"href\s*=\s*[\"']([^\"']+)[\"']", re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]+>")
_PREV_WORDS = (
    "前スレ", "前回", "過去ログ", "前thread", "前スレッド",
    "続きは", "前はこちら", "前は", "previous")
_NEXT_WORDS = ("次スレ", "次回", "次はこちら", "next")


def _sanitize_int(value, default: int, lo: int, hi: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return max(lo, min(hi, number))


def sanitize_past_fetch_interval(value) -> int:
    return _sanitize_int(
        value, DEFAULT_PAST_FETCH_INTERVAL,
        MIN_PAST_FETCH_INTERVAL, MAX_PAST_FETCH_INTERVAL)


def sanitize_past_fetch_max(value) -> int:
    return _sanitize_int(
        value, DEFAULT_PAST_FETCH_MAX, 1, MAX_PAST_FETCH_MAX)


def past_fetch_limit_reached(fetched, existing, limit) -> bool:
    """1回でたどる上限に達したか。

    新規取得だけでなく、既存ログをたどる分も数える。
    既存分を数えないと、ログがそろった板では上限が
    効かず延々とたどり続けてしまうため。開始スレ自体は
    呼び出し側で数えない。
    """
    try:
        total = int(fetched) + int(existing)
    except (TypeError, ValueError, OverflowError):
        total = 0
    return total >= sanitize_past_fetch_max(limit)


def sanitize_past_fetch_search_res(value) -> int:
    return _sanitize_int(
        value, DEFAULT_PAST_FETCH_SEARCH_RES,
        1, MAX_PAST_FETCH_SEARCH_RES)


def _plain_body(body: str) -> str:
    text = html.unescape(body or "")
    # href のURLは本文から消える前に残す（リンク文字だけの
    # 前スレ案内でもたどれるように）
    hrefs = _HREF_RE.findall(text)
    text = _TAG_RE.sub(" ", text)
    if hrefs:
        text += " " + " ".join(html.unescape(h) for h in hrefs)
    return text


def _normalize_url(url: str) -> str:
    url = url.strip().rstrip(".,;:!?。、；：！？")
    # 閉じ括弧はURLの一部でないことが多い。対応する開きが
    # URL内に無い分だけ落とす
    for close, open_ in ((")", "("), ("）", "（"),
                         ("]", "["), ("】", "【")):
        while url.endswith(close) and \
                url.count(close) > url.count(open_):
            url = url[:-1]
    lower = url.lower()
    if lower.startswith("ttps://"):
        url = "h" + url
    elif lower.startswith("ttp://"):
        url = "h" + url
    elif url.startswith("//"):
        url = "https:" + url
    return url


def _board_identity(board_url: str) -> tuple[str, str]:
    parsed = urlparse(board_url or "")
    host = (parsed.hostname or "").lower()
    # http/https と www の表記ゆれは同じ板として見る
    if host.startswith("www."):
        host = host[4:]
    path = "/" + parsed.path.strip("/") + "/"
    return host, path.lower()


def _title_number(title: str) -> int | None:
    """タイトル末尾寄りの連番（hololive 9853 等）。"""
    numbers = re.findall(r"(?<!\d)(\d{1,9})(?!\d)", title or "")
    if not numbers:
        return None
    # 年号らしい4桁だけのタイトルは連番とみなさない
    value = int(numbers[-1])
    if 1900 <= value <= 2100 and len(numbers) == 1:
        return None
    return value


def extract_previous_thread(thread: Thread, res_list,
                            search_res: int =
                            DEFAULT_PAST_FETCH_SEARCH_RES):
    """前スレ候補 Thread。無ければ None。

    探索対象は先頭から search_res レス目まで（既定 >>5）。
    現在より新しい／同じキーは前スレではないので除く。
    """
    if thread is None or not thread.board_url \
            or not thread.dat_name:
        return None
    limit = sanitize_past_fetch_search_res(search_res)
    current_key = str(thread.dat_name).removesuffix(".dat")
    current_num = int(current_key) if current_key.isdigit() else None
    current_board = _board_identity(thread.board_url)
    title_num = _title_number(thread.title)
    best = None
    best_score = -10**9
    seen: set[tuple[str, str]] = set()
    for res in list(res_list or [])[:limit]:
        text = _plain_body(getattr(res, "body", ""))
        for match in _URL_RE.finditer(text):
            url = _normalize_url(match.group(0))
            target = parse_url_input(url)
            board_url = target.board_url
            dat_name = target.dat_name
            if target.kind == "itest" and dat_name:
                # サーバー名なしURLは、同じ板キーなら現在の板の
                # サーバーで読める。別板は実サーバー不明なので
                # バックグラウンドでは追わない
                current_key_board = thread.board_url.rstrip(
                    "/").rsplit("/", 1)[-1]
                if target.board_key != current_key_board:
                    continue
                board_url = thread.board_url
            elif target.kind != "thread" or not dat_name:
                continue
            if not board_url.endswith("/"):
                board_url += "/"
            dat_name = str(dat_name).removesuffix(".dat")
            if not dat_name.isdigit():
                continue
            identity = (board_url, dat_name)
            if identity in seen:
                continue
            seen.add(identity)
            if current_num is not None and \
                    int(dat_name) >= current_num:
                continue
            same_board = _board_identity(board_url) == current_board
            context = text[max(0, match.start() - 160):
                           match.end() + 80].lower()
            prev_context = any(w in context for w in _PREV_WORDS)
            next_context = any(w in context for w in _NEXT_WORDS)
            if next_context and not prev_context:
                continue
            if not same_board and not prev_context:
                # 別板リンクはテンプレ・関連スレが多いので、
                # 前スレと明記されたものだけ追う
                continue
            score = 0
            if same_board:
                score += 40
            if prev_context:
                score += 100
            # >>1 を最優先し、後ろのレスほど弱くする
            score += max(0, 30 - (int(getattr(res, "number", 1))
                                  - 1) * 8)
            if title_num is not None and title_num > 1:
                wanted = str(title_num - 1)
                if re.search(rf"(?<!\d){wanted}(?!\d)", context):
                    score += 90
            if current_num is not None:
                # 近い過去ほど前スレらしい（対数で緩く）
                score += max(0, 30 - int(math.log10(
                    max(1, current_num - int(dat_name))) * 6))
            if score > best_score:
                best_score = score
                best = Thread(board_url=board_url,
                              dat_name=dat_name, title="")
    return best
