"""外部板URLから板名を自動取得する（純粋ロジック＋取得）。

取得元は既存の板情報経路と同じ SETTING.TXT（BBS_TITLE）を
最優先し、無ければ板トップ index.html の <title>、最後に
head.txt のタイトル／見出しを見る。取得自体はワーカースレッド
から呼び、GUI更新は呼び出し側（ダイアログ）がGUIスレッドで
行う。ここではQtに触らない。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlparse

from .dat import decode, parse_setting_txt
from .net import fetch as _default_fetch
from .render import decode_entities
from .urlinput import parse_url_input

_BOARD_FILES = {"index.html", "index.htm", "subject.txt",
                "head.txt", "setting.txt"}
_FILE_SUFFIXES = (".html", ".htm", ".php", ".asp", ".aspx", ".jsp",
                  ".jpg", ".jpeg", ".png", ".gif", ".webp", ".mp4",
                  ".webm", ".mov", ".pdf", ".zip", ".txt", ".xml",
                  ".json", ".css", ".js")
# 板名として採用しない汎用タイトル（移転ページ・エラー等）
_GENERIC_TITLES = {
    "2chbbs..", "5chbbs..", "index of", "404 not found",
    "403 forbidden", "not found", "forbidden", "無題",
    "untitled", "index", "home",
    "ローカルルール", "お知らせ", "注意事項", "ルール",
}
# index.html タイトル末尾のサイト名（板名ではない）
_SITE_SUFFIX_RE = re.compile(
    r"\s*[-|｜]\s*(したらば掲示板|まちBBS|5ちゃんねる|"
    r"2ちゃんねる|5ch|2ch)\s*$", re.IGNORECASE)
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>",
                       re.IGNORECASE | re.DOTALL)
_HEADING_RE = re.compile(r"<(?:h1|h2|b|strong)[^>]*>(.*?)</(?:h1|h2|b|strong)>",
                         re.IGNORECASE | re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")


@dataclass(frozen=True)
class BoardNameResult:
    """板名取得の結果。name が空なら reason に理由が入る。"""

    name: str = ""
    source: str = ""       # SETTING.TXT / index.html / head.txt
    board_url: str = ""
    reason: str = ""


def normalize_board_url(text: str) -> tuple[str, str]:
    """入力を板URLへ正規化する。(板URL, 失敗理由) を返す。

    スレURLはその板へ、index.html／subject.txt 付き・スキーム
    無しも板URLへ寄せる（アドレスバー・外部板登録と同じ判別）。
    深いパスの板（a/b/c/board/ 等）は判別では external になるが、
    外部板登録ではユーザーが板と明示して入れる画面なので
    従来通りそのパスを板として扱う。サイトトップやファイル
    URLは板ではないので理由を返す。
    """
    target = parse_url_input(text)
    if target.kind in ("board", "thread"):
        return target.board_url, ""
    if target.kind == "invalid":
        return "", target.reason or "URLの形式が分かりません"
    if target.kind == "itest":
        return "", ("itest／kako のURLは実サーバーが分からない"
                    "ため登録できません（アドレスバーで開いて"
                    "から、その板を登録してください）")
    # external: 深いパスの板だけ拾う
    parsed = urlparse(target.url)
    segments = [s for s in parsed.path.split("/") if s]
    if segments and segments[-1].lower() in _BOARD_FILES:
        segments = segments[:-1]
    if not segments:
        return "", "板URLを入力してください（サイトのトップは板ではありません）"
    if segments[-1].lower().endswith(_FILE_SUFFIXES):
        return "", "板URLを入力してください（ファイルのURLは板ではありません）"
    origin = f"{parsed.scheme}://{parsed.netloc.lower()}"
    return origin + "/" + "/".join(segments) + "/", ""


def clean_board_name(text: str) -> str:
    """取得した板名候補を整える。採用できないものは空文字。"""
    name = _TAG_RE.sub("", text or "")
    name = decode_entities(name)
    name = re.sub(r"\s+", " ", name).strip(" \t\r\n-_|｜・")
    name = _SITE_SUFFIX_RE.sub("", name).strip()
    if not name or len(name) > 100:
        return ""
    if name.lower() in _GENERIC_TITLES:
        return ""
    if any(tag in name for tag in ("2chbbs", "5chbbs")):
        return ""  # 板移転ページのタイトル
    return name


def board_name_from_setting(raw: bytes) -> str:
    """SETTING.TXT の BBS_TITLE から板名を取る。"""
    return clean_board_name(parse_setting_txt(raw).get("BBS_TITLE", ""))


def board_name_from_html(raw: bytes) -> str:
    """index.html 等の <title> から板名を取る。"""
    m = _TITLE_RE.search(decode(raw))
    return clean_board_name(m.group(1)) if m else ""


def board_name_from_head(raw: bytes) -> str:
    """head.txt から板名を取る（<title>、無ければ最初の見出し）。"""
    name = board_name_from_html(raw)
    if name:
        return name
    for m in _HEADING_RE.finditer(decode(raw)):
        name = clean_board_name(m.group(1))
        # ローカルルールの見出し等、長すぎるものは板名にしない
        if name and len(name) <= 40:
            return name
    return ""


def should_apply_board_name(current: str, auto_value: str,
                            manual: bool, explicit: bool) -> bool:
    """取得した板名を欄へ入れてよいか。

    ユーザーが手で直した板名は自動取得で上書きしない。
    「板名を取得」ボタンの明示操作なら上書きする。
    """
    if explicit or not current.strip():
        return True
    if manual:
        return False
    # 手入力フラグが無くても、自動で入れた値と違う文字が
    # 入っていたら手入力とみなして守る
    return not current.strip() or current.strip() == auto_value.strip()


def fetch_board_name(text: str, *, proxy: str = "",
                     fetch_fn=None, timeout: float = 10.0
                     ) -> BoardNameResult:
    """板名を取得する。ワーカースレッドから呼ぶ想定（Qt不使用）。"""
    board_url, reason = normalize_board_url(text)
    if not board_url:
        return BoardNameResult(reason=reason)
    fetch = fetch_fn or _default_fetch
    attempts = [
        ("SETTING.TXT", f"{board_url}SETTING.TXT",
         board_name_from_setting),
        ("index.html", board_url, board_name_from_html),
        ("head.txt", f"{board_url}head.txt", board_name_from_head),
    ]
    errors: list[str] = []
    for source, url, parser in attempts:
        result = fetch(url, timeout=timeout, proxy=proxy)
        if result.status == 200 and result.body:
            name = parser(result.body)
            if name:
                return BoardNameResult(name=name, source=source,
                                       board_url=board_url)
            errors.append(f"{source}に板名がありません")
        elif result.status == 0:
            errors.append(f"{source}: {result.error or '接続失敗'}")
        else:
            errors.append(f"{source}: HTTP {result.status}")
    return BoardNameResult(
        board_url=board_url,
        reason="板名を取得できませんでした（"
               + "、".join(errors) + "）。板名を手入力してください")
