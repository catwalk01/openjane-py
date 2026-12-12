"""dat / subject.txt / bbsmenu のパーサ。

dat 形式（旧 OpenJane U2chThread.pas の仕様に準拠）:
    名前<>メール<>日付 ID<> 本文 <>スレッドタイトル   ← 1レス目
    名前<>メール<>日付 ID<> 本文 <>                    ← 2レス目以降
文字コードは Shift_JIS（CP932）。本文中の改行は <br>。
"""

from __future__ import annotations

import re

from .model import Board, Res, SubjectEntry

ENCODING = "cp932"


def decode(raw: bytes) -> str:
    """dat のバイト列を文字列へ。壊れたバイトは置換する。"""
    return raw.decode(ENCODING, errors="replace")


def parse_dat(raw: bytes) -> list[Res]:
    """dat 全体をレスのリストへ。"""
    text = decode(raw)
    res_list: list[Res] = []
    for i, line in enumerate(text.split("\n"), start=1):
        if not line:
            continue
        res = parse_dat_line(line, i)
        if res is not None:
            res_list.append(res)
    return res_list


def parse_dat_line(line: str, number: int) -> Res | None:
    parts = line.split("<>")
    if len(parts) < 4:
        return None
    name, mail, date_id, body = parts[0], parts[1], parts[2], parts[3]
    title = parts[4] if len(parts) > 4 else ""
    # 本文は前後に半角スペースが付く仕様（" 本文 "）
    if body.startswith(" "):
        body = body[1:]
    if body.endswith(" "):
        body = body[:-1]
    return Res(number=number, name=name, mail=mail, date_id=date_id,
               body=body, title=title)


_SUBJECT_RE = re.compile(r"^(\d+)\.dat<>(.*) \((\d+)\)$")


def parse_subject(raw: bytes) -> list[SubjectEntry]:
    """subject.txt をパースする。各行: 1234567890.dat<>タイトル (レス数)"""
    entries: list[SubjectEntry] = []
    for line in decode(raw).split("\n"):
        m = _SUBJECT_RE.match(line.strip())
        if m:
            entries.append(SubjectEntry(dat_name=m.group(1),
                                        title=m.group(2),
                                        res_count=int(m.group(3))))
    return entries


# bbsmenu.html: <B>カテゴリ</B> と <A HREF=https://server/board/>板名</A>
_BBSMENU_CAT_RE = re.compile(r"<B>([^<]+)</B>", re.IGNORECASE)
_BBSMENU_LINK_RE = re.compile(
    r'<A\s+HREF=(https?://[^>\s]+)>([^<]+)</A>', re.IGNORECASE)


def parse_bbsmenu(raw: bytes) -> list[Board]:
    """bbsmenu.html から板リストを作る。"""
    text = decode(raw)
    boards: list[Board] = []
    category = ""
    for line in text.split("\n"):
        m = _BBSMENU_CAT_RE.search(line)
        if m:
            category = m.group(1).strip()
            continue
        m = _BBSMENU_LINK_RE.search(line)
        if m:
            url = m.group(1)
            if not url.endswith("/"):
                url += "/"
            boards.append(Board(name=m.group(2).strip(), url=url,
                                category=category))
    return boards
