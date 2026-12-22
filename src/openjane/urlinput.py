"""アドレスバー／ドロップで受け取るURLの判別（純粋ロジック）。

従来アドレスバーは入力を全部「板URL」として扱っていたため、
スレURL（…/test/read.cgi/板/キー/）を貼ってEnterしても
その下の subject.txt を取りに行って失敗し、「読み込まない」
ように見えた。ドロップ側も https の5ch板／スレしか拾わず、
http の外部板（eddibb.cc、kenmo.org 等）は外部ブラウザへ
逃げていた。ここで一元的に判別して両経路で共有する。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import unquote, urlparse

_BOARD_FILES = {"index.html", "index.htm", "subject.txt",
                "head.txt", "setting.txt"}
_FILE_SUFFIXES = (".html", ".htm", ".php", ".asp", ".aspx", ".jsp",
                  ".jpg", ".jpeg", ".png", ".gif", ".webp", ".mp4",
                  ".webm", ".mov", ".pdf", ".zip", ".txt", ".xml",
                  ".json", ".css", ".js")


@dataclass(frozen=True)
class UrlTarget:
    """判別結果。kind: board / thread / external / invalid。"""

    kind: str
    url: str = ""
    board_url: str = ""
    board_key: str = ""
    dat_name: str = ""
    reason: str = ""
    # レス指定（…/841、…/841-850、…/l50 等）。0=指定なし。
    # res_start<0 は「末尾から |res_start| 件」（l50）。
    # res_end=0 は「末尾まで」。
    res_start: int = 0
    res_end: int = 0

    @property
    def has_res_spec(self) -> bool:
        return self.res_start != 0


def parse_res_spec(spec: str) -> tuple[int, int]:
    """read.cgi のレス指定を (開始, 終了) へ。指定でなければ (0, 0)。

    841 / 841-850 / 841- / -850 / l50（末尾50件）/ 末尾 n 付き
    （841n・841-850n は read.cgi の表示オプション）。
    終了0は末尾まで、開始負数は末尾からの件数。
    """
    text = (spec or "").strip().lower()
    if len(text) > 12:
        return (0, 0)  # 巨大桁で int 変換上限例外にしない
    if text.endswith("n") and len(text) > 1:
        text = text[:-1]
    m = re.fullmatch(r"l(\d+)", text)
    if m:
        count = int(m.group(1))
        return (-count, 0) if count > 0 else (0, 0)
    m = re.fullmatch(r"(\d+)(?:-(\d*))?", text)
    if m:
        start = int(m.group(1))
        if start <= 0:
            return (0, 0)
        end_text = m.group(2)
        if end_text is None:
            return (start, start)
        return (start, int(end_text) if end_text else 0)
    m = re.fullmatch(r"-(\d+)", text)
    if m:
        end = int(m.group(1))
        return (1, end) if end > 0 else (0, 0)
    return (0, 0)


def resolve_res_range(start: int, end: int,
                      count: int) -> tuple[int, int, str]:
    """レス指定を実レス数に当てて (開始, 終了, 理由) を返す。

    範囲が実在しなければ開始=0で理由を返す。部分的に
    はみ出す場合は実在分へ丸め、理由にその旨を入れる。
    """
    if count <= 0:
        return (0, 0, "レスがありません")
    if start < 0:  # l50: 末尾から
        lo = max(1, count + start + 1)
        return (lo, count, "")
    if start <= 0:
        return (1, count, "")
    if start > count:
        return (0, 0, f">>{start} はありません（全{count}レス）")
    hi = count if end <= 0 else min(end, count)
    if hi < start:
        return (0, 0, f">>{start}-{end} はありません（全{count}レス）")
    note = ""
    if end > count:
        note = f"（{end}番までは無く、全{count}レスまで）"
    return (start, hi, note)


def _invalid(reason: str) -> UrlTarget:
    return UrlTarget(kind="invalid", reason=reason)


def _clean(text: str) -> str:
    """貼り付けの前後空白・囲み・後ろの文章を取り除く。"""
    text = (text or "").strip()
    m = re.search(r"https?://[^\s<>\"'　]+", text)
    if m:
        text = m.group(0)
    else:
        parts = text.split()
        text = parts[0] if parts else ""
    return text.strip("<>\"'「」『』()（）[]【】")


def parse_url_input(text: str) -> UrlTarget:
    """入力文字列を板／スレ／外部URL／不正に判別する。"""
    raw = _clean(text)
    if not raw:
        return _invalid("URLが入力されていません")
    url = raw
    if "://" not in url:
        host = url.split("/", 1)[0].split(":", 1)[0]
        if "." not in host and host != "localhost":
            return _invalid(
                "URLの形式が分かりません"
                "（例: https://hayabusa9.5ch.io/news4vip/）")
        scheme = "http" if host == "localhost" or \
            re.fullmatch(r"\d+\.\d+\.\d+\.\d+", host) else "https"
        url = f"{scheme}://{url}"
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return _invalid(
            f"{parsed.scheme}:// は開けません（http/https のみ）")
    host = parsed.hostname or ""
    if not parsed.netloc or ("." not in host and host != "localhost"):
        return _invalid("ホスト名が分かりません")
    origin = f"{parsed.scheme}://{parsed.netloc.lower()}"
    segments = [unquote(s) for s in parsed.path.split("/") if s]

    # スレURL: [prefix/]test/read.cgi/板/キー[/レス指定…]
    for i in range(len(segments) - 3):
        if segments[i] == "test" and segments[i + 1] == "read.cgi":
            board_key, key = segments[i + 2], segments[i + 3]
            if not key.isdigit():
                return _invalid("スレURLのキーが数字ではありません")
            prefix = "/".join(segments[:i])
            board_url = (f"{origin}/{prefix}/{board_key}/"
                         if prefix else f"{origin}/{board_key}/")
            thread_url = (f"{origin}/{prefix}/test/read.cgi/"
                          f"{board_key}/{key}/" if prefix else
                          f"{origin}/test/read.cgi/{board_key}/{key}/")
            res_start, res_end = (0, 0)
            if len(segments) > i + 4:
                res_start, res_end = parse_res_spec(segments[i + 4])
            return UrlTarget(kind="thread", url=thread_url,
                             board_url=board_url, board_key=board_key,
                             dat_name=key, res_start=res_start,
                             res_end=res_end)

    # dat直リンク: 板/dat/キー.dat、板/kako/…/キー.dat(.gz)
    dat_m = re.fullmatch(r"(\d+)\.dat(\.gz)?",
                         segments[-1]) if segments else None
    if dat_m:
        if "dat" in segments:
            board_segments = segments[:segments.index("dat")]
        elif "kako" in segments:
            board_segments = segments[:segments.index("kako")]
        else:
            board_segments = segments[:-1]
        if board_segments:
            board_url = origin + "/" + "/".join(board_segments) + "/"
            return UrlTarget(kind="thread", url=url,
                             board_url=board_url,
                             board_key=board_segments[-1],
                             dat_name=dat_m.group(1))

    # 板URL
    if segments and segments[-1].lower() in _BOARD_FILES:
        segments = segments[:-1]
    if not segments:
        # サイトのトップ等は板ではない。外部ブラウザで開く
        return UrlTarget(kind="external", url=url)
    last = segments[-1].lower()
    if last.endswith(_FILE_SUFFIXES) or len(segments) > 3:
        return UrlTarget(kind="external", url=url)
    board_url = origin + "/" + "/".join(segments) + "/"
    return UrlTarget(kind="board", url=board_url,
                     board_url=board_url, board_key=segments[-1])
