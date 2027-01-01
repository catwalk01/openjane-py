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
    if not any(ch in name for ch in '&<>"\''):
        return name  # ほどく物も逃がす物も無い（索引構築用）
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


def decode_html_bytes(raw: bytes) -> str:
    """HTMLページのバイト列を文字列へ（charset宣言→UTF-8→CP932）。

    dat は CP932 前提だが、kako.5ch.io の閲覧ページや
    itest の板ページは UTF-8 のことがある。宣言があれば
    それを優先し、無ければ UTF-8 として読める場合だけ
    UTF-8、読めなければ CP932 で読む。
    """
    head = raw[:4096].decode("ascii", errors="ignore").lower()
    m = re.search(r"charset\s*=\s*[\"']?\s*([a-z0-9_-]+)", head)
    if m:
        charset = m.group(1)
        codec = {"shift_jis": "cp932", "shift-jis": "cp932",
                 "sjis": "cp932", "x-sjis": "cp932",
                 "euc-jp": "euc_jp", "utf8": "utf-8"}.get(
                     charset, charset)
        try:
            return raw.decode(codec, errors="replace")
        except LookupError:
            pass
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return decode(raw)


# kako 閲覧ページのレス番号の上限。異常な番号で
# あぼーん行を際限なく埋めないための歯止め
_KAKO_MAX_RES = 10000

# 終了タグを持たない要素（kako HTML変換で深さを増やさない）
_VOID_TAGS = frozenset(("area", "base", "br", "col", "embed",
                        "hr", "img", "input", "link", "meta",
                        "param", "source", "track", "wbr"))


def _dat_field(text: str) -> str:
    """dat の欄へ入れる文字列（区切り <> と改行を潰す）。"""
    return (text or "").replace("<>", "＜＞") \
        .replace("\r", " ").replace("\n", " ").strip()


def kako_html_to_dat(raw: bytes) -> bytes:
    """kako.5ch.io 閲覧ページHTMLを dat バイト列へ変換する。

    レスは <div id="番号" class="clear post"> の塊で、名前は
    .postusername 内の <b>（mailto リンクがあればメール）、
    日付は <time class="date">、ID は .uid ボタン、本文は
    .post-content。本文リンクは文字だけにし、<br> は残す。
    抜けた番号はあぼーん行で埋めて番号をずらさない。
    読めなければ空バイト列（呼び出し側は保存しない）。
    """
    from html.parser import HTMLParser

    text = decode_html_bytes(raw)
    title_m = re.search(r"<title[^>]*>(.*?)</title>", text,
                        re.IGNORECASE | re.DOTALL)
    title = _dat_field(html.unescape(re.sub(
        r"<[^>]+>", "", title_m.group(1)))) if title_m else ""

    class _KakoParser(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=False)
            self.posts: dict[int, dict] = {}
            self.current: dict | None = None
            self.depth = 0          # 現在のレス div の入れ子深さ
            self.capture: str | None = None  # name/date/id/body
            self.capture_depth = 0
            self.buf: list[str] = []

        def _classes(self, attrs) -> set:
            return set((dict(attrs).get("class") or "").split())

        def handle_starttag(self, tag, attrs):
            attr = dict(attrs)
            classes = self._classes(attrs)
            if tag == "div" and self.current is None \
                    and "post" in classes \
                    and (attr.get("id") or "").isdigit():
                number = int(attr["id"])
                if 1 <= number <= _KAKO_MAX_RES \
                        and number not in self.posts:
                    self.current = {"number": number, "name": "",
                                    "mail": "", "date": "",
                                    "id": "", "body": ""}
                    self.depth = 1
                return
            if self.current is None:
                return
            if tag == "div":
                self.depth += 1
            if self.capture is not None:
                if tag == "a":
                    # リンクは文字だけ残す。深さは増減させない
                    # （date/id captureでも終了タグと釣り合う）
                    if self.capture == "username":
                        href = attr.get("href") or ""
                        if href.lower().startswith("mailto:"):
                            self.current["mail"] = html.unescape(
                                href[7:].split("?", 1)[0])
                elif tag == "br":
                    if self.capture == "body":
                        self.buf.append("<br>")
                elif tag in _VOID_TAGS:
                    # img/hr/input等は終了タグが無く、深さを
                    # 増やすとcaptureが閉じず本文・日時・IDが
                    # 消えたまま保存される（絵文字img等）
                    pass
                elif tag == "b" and self.capture == "username":
                    self.buf.append("\x01")
                    self.capture_depth += 1
                else:
                    self.capture_depth += 1
                return
            if tag == "span" and "postusername" in classes:
                self.capture, self.buf = "username", []
                self.capture_depth = 1
            elif tag == "time" and "date" in classes:
                self.capture, self.buf = "date", []
                self.capture_depth = 1
            elif tag == "button" and "uid" in classes:
                self.capture, self.buf = "id", []
                self.capture_depth = 1
            elif tag == "div" and "post-content" in classes:
                self.capture, self.buf = "body", []
                self.capture_depth = 1
            if self.capture == "username" and tag == "a":
                href = attr.get("href") or ""
                if href.lower().startswith("mailto:"):
                    self.current["mail"] = html.unescape(
                        href[7:].split("?", 1)[0])

        def handle_startendtag(self, tag, attrs):
            if tag == "br" and self.capture == "body":
                self.buf.append("<br>")

        def handle_endtag(self, tag):
            if self.current is None:
                return
            if self.capture is not None:
                if tag == "a" or tag in _VOID_TAGS:
                    pass  # リンクは文字だけ残す。void要素は深さ不変
                elif tag == "b" and self.capture == "username":
                    self.buf.append("\x02")
                    self.capture_depth -= 1
                else:
                    self.capture_depth -= 1
                    if self.capture_depth <= 0:
                        value = "".join(self.buf)
                        if self.capture == "username":
                            # \x01…\x02 が名前の <b>…</b> 部分
                            outside = ""
                            if "\x01" in value:
                                before, _, rest = value.partition(
                                    "\x01")
                                value, _, after = rest.partition(
                                    "\x02")
                                outside = before + after
                            name = html.unescape(re.sub(
                                r"<[^>]+>", "", value))
                            # <b>の外にあるワッチョイ／トリップ
                            # だけ dat 形式 名前</b>…<b> へ戻す。
                            # BEリンク文字等を名前へ混ぜないよう
                            # 該当する形だけ拾う
                            outside = html.unescape(re.sub(
                                r"<[^>]+>", "", outside))
                            m = re.search(
                                r"\([^)]*ﾜｯﾁｮｲ[^)]*\)"
                                r"|◆\S+|★\S*", outside)
                            if m:
                                name = (f"{name}</b>{m.group(0)}"
                                        "<b>")
                            self.current["name"] = name
                        elif self.capture == "body":
                            self.current["body"] = value
                        else:
                            self.current[self.capture] = \
                                html.unescape(re.sub(
                                    r"<[^>]+>", "", value))
                        self.capture = None
                        self.buf = []
            if tag == "div":
                self.depth -= 1
                if self.depth <= 0:
                    self.posts[self.current["number"]] = \
                        self.current
                    self.current = None
                    self.capture = None

        def handle_data(self, data):
            if self.capture is not None:
                if self.capture == "username":
                    # 名前の <b>…</b> を後で切り出すため印を残す
                    self.buf.append(data)
                else:
                    self.buf.append(data)

        def handle_entityref(self, name):
            if self.capture is not None:
                self.buf.append(f"&{name};")

        def handle_charref(self, name):
            if self.capture is not None:
                self.buf.append(f"&#{name};")

    parser = _KakoParser()
    try:
        parser.feed(text)
        parser.close()
    except Exception:  # noqa: BLE001 — 壊れたHTMLは読めない扱い
        return b""
    if parser.current is not None:
        parser.posts[parser.current["number"]] = parser.current
    if not parser.posts:
        return b""
    lines: list[str] = []
    for number in range(1, max(parser.posts) + 1):
        post = parser.posts.get(number)
        if post is None:
            # 1レス目が欠けていてもスレタイは先頭行へ付ける
            # （付けないとタイトル空のままdat保存される）
            line_title = title if number == 1 else ""
            lines.append(
                f"あぼーん<>あぼーん<>あぼーん<> あぼーん "
                f"<>{line_title}")
            continue
        name = _dat_field(post["name"])
        mail = _dat_field(post["mail"])
        date_id = _dat_field(" ".join(
            part for part in (post["date"].strip(),
                              post["id"].strip()) if part))
        body = post["body"].strip()
        body = re.sub(r"\s*<br>\s*", " <br> ", body).strip()
        body = body.replace("<>", "＜＞") \
            .replace("\r", " ").replace("\n", " ")
        line_title = title if number == 1 else ""
        lines.append(f"{name}<>{mail}<>{date_id}<> {body} "
                     f"<>{line_title}")
    return ("\n".join(lines) + "\n").encode(
        ENCODING, errors="xmlcharrefreplace")
