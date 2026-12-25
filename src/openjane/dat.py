"""dat / subject.txt / bbsmenu のパーサ。

dat 形式（旧 OpenJane U2chThread.pas の仕様に準拠）:
    名前<>メール<>日付 ID<> 本文 <>スレッドタイトル   ← 1レス目
    名前<>メール<>日付 ID<> 本文 <>                    ← 2レス目以降
文字コードは Shift_JIS（CP932）。本文中の改行は <br>。
"""

from __future__ import annotations

import html
import re

from .model import Board, Res, SubjectEntry
from .render import decode_entities

ENCODING = "cp932"


def decode(raw: bytes) -> str:
    """dat のバイト列を文字列へ。壊れたバイトは置換する。"""
    return raw.decode(ENCODING, errors="replace")


def split_incomplete_dat_tail(raw: bytes) -> tuple[bytes, bool]:
    """末尾の不完全なレス行を切り分ける。(完全な部分, 不完全か)

    dat の各行は「名前<>メール<>日時<> 本文 <>タイトル\\n」。
    投稿直後などに取得すると、サーバー側で書き込み途中の
    最終行（ヘッダだけ・本文の途中までで、末尾の <> と
    改行がまだ無い）を受け取ることがある。そのまま表示・
    保存・既読化すると、ヘッダだけのレスが残り、次回も
    If-Modified-Since の 304 で本文が来ないままになる。
    末尾改行が無く、最終行の欄が5つに満たない場合だけを
    不完全とみなす（改行なしでも欄がそろった最終行や、
    改行で終わる行は従来どおり完全として扱う）。
    """
    if not raw or raw.endswith(b"\n"):
        return raw, False
    cut = raw.rfind(b"\n") + 1
    tail = raw[cut:]
    if tail.count(b"<>") >= 4:
        return raw, False
    return raw[:cut], True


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


_RAW_TAG_SPLIT_RE = re.compile(r"(</?[a-zA-Z][^>]*>)")


def decode_name_field(name: str) -> str:
    """名前欄の実体参照をほどく。ただし生タグと区別を保つ。

    サーバーが付けるワッチョイは生の ``</b>…<b>`` で、名前欄に
    書き込んだ偽装は ``&lt;/b&gt;…&lt;b&gt;`` のように
    エスケープされて dat に入る（推定）。全体をそのまま
    decode_entities すると偽装側も生タグに化けて、本物と
    区別できなくなる。そのため生タグはそのまま残し、タグの
    外のテキストだけほどいてから &<>" を再エスケープする。
    表示側（skin.name_to_html）はテキスト区間を1回だけ
    unescape してから escape するので二重にはならない。
    """
    parts = []
    for part in _RAW_TAG_SPLIT_RE.split(name or ""):
        if _RAW_TAG_SPLIT_RE.fullmatch(part):
            parts.append(part)
        else:
            parts.append(html.escape(decode_entities(part)))
    return "".join(parts)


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
    # 名前・メール・日付・タイトルはプレーン欄なので、&quot; や
    # &#127994; 等の実体参照をここでほどく。名前だけは生タグ
    # （ワッチョイ区切り）とエスケープ済み偽装の区別を保つ。
    # 本文は <br> 等のマークアップを含むため render 側で処理する。
    return Res(number=number, name=decode_name_field(name),
               mail=decode_entities(mail),
               date_id=decode_entities(date_id),
               body=body, title=decode_entities(title))


# 桁数上限が無いと異常な行（レス数5000桁等）で int 変換が
# 例外になり、巡回・一覧表示ごと止まる
_SUBJECT_RE = re.compile(r"^(\d{1,20})\.dat<>(.*) \((\d{1,9})\)$")


def parse_subject(raw: bytes) -> list[SubjectEntry]:
    """subject.txt をパースする。各行: 1234567890.dat<>タイトル (レス数)"""
    entries: list[SubjectEntry] = []
    for line in decode(raw).split("\n"):
        m = _SUBJECT_RE.match(line.strip())
        if m:
            entries.append(SubjectEntry(dat_name=m.group(1),
                                        title=decode_entities(m.group(2)),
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
            category = decode_entities(m.group(1).strip())
            continue
        m = _BBSMENU_LINK_RE.search(line)
        if m and category:
            url = m.group(1)
            if not url.endswith("/"):
                url += "/"
            # 板URLは https://host/boardkey/ 形式のみ（案内リンク等を除く）
            path = url.split("://", 1)[-1].split("/", 1)[-1]
            if path.count("/") != 1 or not path.strip("/") \
                    or "?" in path or "#" in path:
                continue
            boards.append(Board(name=decode_entities(m.group(2).strip()),
                                url=url,
                                category=category))
    return boards


def parse_setting_txt(raw: bytes) -> dict[str, str]:
    """SETTING.TXT（板の設定）を辞書にする。各行 KEY=value。"""
    settings: dict[str, str] = {}
    for line in decode(raw).split("\n"):
        if "=" in line:
            key, _, value = line.partition("=")
            settings[key.strip()] = value.strip()
    return settings


_TITLE_RE = re.compile(r"<title>([^<]*)</title>", re.IGNORECASE)
_FIRST_LINK_RE = re.compile(r'<a\s+href="?(https?://[^">\s]+)', re.IGNORECASE)


def parse_relocation(raw: bytes) -> str | None:
    """板移転ページから移転先URLを取り出す。

    仕様メモ: <title> が「2chbbs..」なら確実に移転で、
    最初にくる <a> の中に移転先が書いてある。
    """
    text = decode(raw)
    m = _TITLE_RE.search(text)
    # 旧2ch時代は「2chbbs..」、現在は5ch.ioなので両方見る
    if not m or not any(tag in m.group(1) for tag in ("2chbbs", "5chbbs")):
        return None
    link = _FIRST_LINK_RE.search(text)
    if not link:
        return None
    url = link.group(1)
    if not url.endswith("/"):
        url += "/"
    return url
