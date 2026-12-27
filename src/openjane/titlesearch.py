"""外部サイトのスレッドタイトル検索（純粋ロジック）。

Jane系のスレタイ検索に相当する外部連携。
- ff5ch（https://ff5ch.syoboi.jp/）: ``?alt=json&q=…&page=200``
  のJSON（items[].title/count/url/board）を拾う。
- エッヂの過去ログ3代目（https://eddiarchive3rd.boy.jp/）:
  ``?keyword=…&sort=new`` のHTMLから、スレURL
  （bbs.eddibb.cc の read.cgi 形式／板/キー形式）と
  近くのタイトル文字列を拾う。サイト側は「スレタイを
  タッチするとURLをコピー」方式でリンクになっていない
  場合があるため、href だけでなく属性・本文中のURLも見る。

結果のスレURLは自前で扱える形式
（https://ホスト/test/read.cgi/板/キー/）へ正規化する。
5ch系の http は https へ寄せる（現行ドメインは5ch.io）。
"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass
from urllib.parse import parse_qs, quote_plus, unquote_plus, urljoin, urlparse

FF5CH = "ff5ch"
EDDI = "eddi"

PROVIDERS = {
    FF5CH: "ff5ch（5chスレタイ検索）",
    EDDI: "エッヂの過去ログ（3代目）",
}


@dataclass
class TitleEntry:
    board_url: str
    dat_name: str
    title: str = ""
    res_count: int = 0
    url: str = ""
    board_name: str = ""


def search_url(provider: str, query: str) -> str:
    """検索ページURL。未知のprovider・空クエリは空文字。"""
    query = (query or "").strip()
    if not query:
        return ""
    if provider == FF5CH:
        return ("https://ff5ch.syoboi.jp/?alt=json&page=200&q="
                + quote_plus(query))
    if provider == EDDI:
        return ("https://eddiarchive3rd.boy.jp/?keyword="
                + quote_plus(query)
                + "&onor=&keyword_exclude=&NoR=&sort=new"
                  "&start_date=&end_date=")
    return ""


def board_name(provider: str, query: str) -> str:
    label = PROVIDERS.get(provider, provider)
    return f"スレタイ検索「{query.strip()}」({label})"


def normalize_thread_url(url: str) -> TitleEntry | None:
    """スレURLを自前で扱える形式へ。扱えなければ None。

    read.cgi 形式と 板/キー 形式の両方を受け、板URLと
    datキーへ分ける。itest/kako（実サーバー解決が要る）は
    ここでは拾わない。
    """
    url = html.unescape((url or "").strip()).strip("<>\"'")
    if not url.lower().startswith(("http://", "https://")):
        return None
    from .urlinput import parse_url_input
    target = parse_url_input(url)
    if target.kind == "thread":
        board_url = _https_5ch(target.board_url)
        thread_url = _https_5ch(target.url)
        return TitleEntry(board_url=board_url,
                          dat_name=target.dat_name,
                          url=thread_url)
    if target.kind == "itest":
        return None
    parsed = urlparse(url)
    segments = [s for s in parsed.path.split("/") if s]
    if len(segments) >= 2 and segments[-1].isdigit() \
            and parsed.netloc:
        # …/板/キー 形式（エッヂ等）。末尾がキーで、その前が板
        board_segments = segments[:-1]
        if board_segments[-1] in ("dat", "oyster", "kako"):
            return None
        board_url = (f"{parsed.scheme}://{parsed.netloc}/"
                     + "/".join(board_segments) + "/")
        thread_url = (f"{parsed.scheme}://{parsed.netloc}"
                      "/test/read.cgi/"
                      + "/".join(board_segments)
                      + f"/{segments[-1]}/")
        return TitleEntry(board_url=_https_5ch(board_url),
                          dat_name=segments[-1],
                          url=_https_5ch(thread_url))
    return None


def _https_5ch(url: str) -> str:
    """5ch系ホストの http を https へ寄せる。"""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "http" and (
            host.endswith((".5ch.io", ".5ch.net",
                           ".bbspink.com"))
            or host in ("5ch.io", "5ch.net", "bbspink.com")):
        return "https://" + url[len("http://"):]
    return url


def _clean_title(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text or "")
    return " ".join(html.unescape(text).split()).strip()


def parse_ff5ch(body: bytes) -> list[TitleEntry]:
    """ff5ch の alt=json 応答を拾う。壊れていれば空。"""
    try:
        data = json.loads(body.decode("utf-8", "replace"))
    except (ValueError, AttributeError):
        return []
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []
    entries: list[TitleEntry] = []
    seen: set[tuple[str, str]] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        entry = normalize_thread_url(str(item.get("url") or ""))
        if entry is None:
            continue
        key = (entry.board_url, entry.dat_name)
        if key in seen:
            continue
        seen.add(key)
        entry.title = _clean_title(str(item.get("title") or ""))
        count = item.get("count")
        entry.res_count = count if isinstance(count, int) \
            and count > 0 else 0
        board = item.get("board")
        if isinstance(board, dict):
            entry.board_name = _clean_title(
                str(board.get("title") or ""))
        entries.append(entry)
    return entries


# エッヂ側でスレURLとして現れうる形（href・属性・本文）
_EDDI_URL_RE = re.compile(
    r"https?://[^\s<>\"'\\]+?(?:/test/read\.cgi/[^\s<>\"'\\]+"
    r"|/liveedge/\d{9,10}/?)")
_COUNT_RE = re.compile(r"[(（](\d{1,4})(?:\s*レス)?[)）]")


def parse_eddi(page_text: str,
               base_url: str = "https://eddiarchive3rd.boy.jp/"
               ) -> list[TitleEntry]:
    """エッヂ過去ログ検索結果HTMLからスレを拾う。

    まずリンク（href）で拾い、足りなければページ中の
    スレURL文字列（コピー用属性等）も拾う。タイトルは
    リンク本文、無ければURLの前後の行から推定する。
    """
    entries: list[TitleEntry] = []
    seen: set[tuple[str, str]] = set()

    def add(url: str, title: str, count: int) -> None:
        entry = normalize_thread_url(urljoin(base_url, url))
        if entry is None:
            return
        key = (entry.board_url, entry.dat_name)
        if key in seen:
            # 後からタイトルが取れたら補う
            for old in entries:
                if (old.board_url, old.dat_name) == key \
                        and not old.title and title:
                    old.title = title
                    old.res_count = old.res_count or count
            return
        seen.add(key)
        entry.title = title
        entry.res_count = count
        entry.board_name = "エッヂ"
        entries.append(entry)

    link_re = re.compile(
        r"<a[^>]+href=[\"']([^\"']+)[\"'][^>]*>(.*?)</a>"
        r"\s*(?:[(（](\d{1,4})[)）])?",
        re.IGNORECASE | re.DOTALL)
    for match in link_re.finditer(page_text or ""):
        add(match.group(1), _clean_title(match.group(2)),
            int(match.group(3)) if match.group(3) else 0)
    # 属性・スクリプト・本文中のURL（タッチでコピー方式）
    for match in _EDDI_URL_RE.finditer(page_text or ""):
        url = match.group(0).rstrip(".,)）")
        start = max(0, match.start() - 400)
        before = page_text[start:match.start()]
        # 同じタグ内の後続属性（data-title 等）も見る
        tag_tail = page_text[match.end():match.end() + 400]
        tag_tail = tag_tail.split(">", 1)[0]
        title = _title_before(before + tag_tail)
        after = page_text[match.end():match.end() + 200]
        count_m = _COUNT_RE.search(after)
        add(url, title,
            int(count_m.group(1)) if count_m else 0)
    return entries


def _title_before(fragment: str) -> str:
    """URL直前のHTML断片からタイトルらしき文字列を取る。"""
    # data-title / title 属性があればそれを優先
    attr = re.findall(
        r"(?:data-title|title|data-thread-title)=[\"']([^\"']+)[\"']",
        fragment)
    if attr:
        return _clean_title(attr[-1])
    # 属性の途中で切れた末尾タグ断片を落とす
    fragment = re.sub(r"<[^>]*$", "", fragment)
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "",
                  fragment)
    text = re.sub(r"<[^>]+>", "\n", text)
    lines = [_clean_title(line) for line in
             html.unescape(text).splitlines()]
    lines = [line for line in lines if line
             and not line.startswith(("http://", "https://"))]
    if not lines:
        return ""
    title = lines[-1]
    # 「2026/01/01 12:34」等の日時行・レス数だけの行は除く
    if re.fullmatch(r"[\d/:.\- ()（）レス]+", title):
        title = lines[-2] if len(lines) > 1 else ""
    return title[:200]


def parse_results(provider: str, body: bytes) -> list[TitleEntry]:
    if provider == FF5CH:
        return parse_ff5ch(body)
    if provider == EDDI:
        from .image_url_replace import decode_page_text
        return parse_eddi(decode_page_text(body))
    return []


def parse_search_url(url: str) -> tuple[str, str] | None:
    """ff5ch／エッヂ過去ログの検索URLなら (provider, 語)。

    アドレスバーへ貼られた検索URLや本文中の検索リンクを、
    外部ブラウザではなくアプリ内の仮想板で開くために使う。
    """
    parsed = urlparse(html.unescape((url or "").strip()))
    host = (parsed.hostname or "").lower()
    params = parse_qs(parsed.query)
    if host == "ff5ch.syoboi.jp":
        query = (params.get("q") or [""])[0].strip()
        return (FF5CH, query) if query else None
    if host == "eddiarchive3rd.boy.jp":
        query = (params.get("keyword") or [""])[0].strip()
        return (EDDI, unquote_plus(query)) if query else None
    return None
