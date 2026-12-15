"""Jane スキン互換のテンプレートエンジン。

旧 OpenJane（UDat2HTML.pas）のスキン仕様に対応するプレースホルダ:
    <NUMBER/>      レス番号（メニュー付きリンク）
    <PLAINNUMBER/> レス番号（プレーン）
    <NAME/>        名前（太字）
    <MAILNAME/>    名前（メールリンク付き）
    <MAIL/>        メール欄
    <SAGE/>        sage のときだけ表示される印
    <SAGEONLY/>    sage のときだけメール欄を表示
    <DATE/>        日付・ID
    <MESSAGE/>     本文
    <SKINPATH/>    スキンフォルダのパス
    <THREADNAME/>  スレッドタイトル（Header.html 用、Jane Doe 互換の拡張）

Jane Style 系スキンの追加要素にも対応する:
    <!--MYPOSTBEGIN/>...<MYPOSTEND/-->   自分のレスのときだけ表示
    <!--REPLYBEGIN/>...<REPLYEND/-->     返信のときだけ表示
    <!--MARKBEGIN/>...<MARKEND/-->       重要マークのときだけ表示
    <!--NOMARKBEGIN/>...<NOMARKEND/-->   上記のいずれでもないとき表示
    <SA i=N>                             attrib.ini の TextAttribN で着色
    attrib.ini                           TextAttrib0..15 / TextViewColor

スキンフォルダ構成（旧 Jane と同じ）:
    Header.html / Res.html / NewRes.html / PopupRes.html / style.css（任意）
"""

from __future__ import annotations

import html
import re
from pathlib import Path

from .model import Res, Thread

_ID_RE = re.compile(r"ID:(\S+)")
_COLOR_RE = re.compile(r"^(#[0-9a-fA-F]{3,8}|[a-zA-Z]+)$")


def extract_id(date_id: str) -> str | None:
    """date_id から ID を取り出す。ID非表示（???）は同一人物として
    数えないよう None を返す。末尾の閉じ括弧等は ID の一部ではない。"""
    m = _ID_RE.search(date_id or "")
    if not m:
        return None
    ident = m.group(1).rstrip(")]}>,")
    if not ident or set(ident) == {"?"}:
        return None
    return ident


def count_ids(res_list) -> dict[str, int]:
    """IDごとの書き込み数。NG・人気レス抽出で表示を絞る前の
    スレ全体で数えるために、呼び出し側で全レスを渡すこと。"""
    counts: dict[str, int] = {}
    for res in res_list:
        ident = extract_id(res.date_id)
        if ident:
            counts[ident] = counts.get(ident, 0) + 1
    return counts


def id_ordinals(res_list) -> dict[int, int]:
    """レス番号 → そのIDの何回目の書き込みか（表示絞り込み前の全レスで）。"""
    seen: dict[str, int] = {}
    ordinals: dict[int, int] = {}
    for res in res_list:
        ident = extract_id(res.date_id)
        if ident:
            seen[ident] = seen.get(ident, 0) + 1
            ordinals[res.number] = seen[ident]
    return ordinals


def clamp_popup_pos(cursor_x: int, cursor_y: int, width: int, height: int,
                    avail_x: int, avail_y: int,
                    avail_w: int, avail_h: int) -> tuple[int, int]:
    """ポップアップ位置を画面内へ収める。

    基本はカーソルの右下。右・下にはみ出すときはカーソルの
    左・上に回し、それでも収まらなければ画面端へ寄せる。
    """
    x = cursor_x + 12
    if x + width > avail_x + avail_w:
        x = cursor_x - width - 12
    x = max(avail_x, min(x, avail_x + avail_w - width))
    y = cursor_y + 16
    if y + height > avail_y + avail_h:
        y = cursor_y - height - 8
    y = max(avail_y, min(y, avail_y + avail_h - height))
    return x, y


def _valid_rules(rules) -> list[tuple[int, str]]:
    """設定ファイルが壊れていても描画で落ちないよう、
    閾値が正の整数で色が安全な表記のルールだけを通す。"""
    out = []
    for rule in rules or []:
        try:
            threshold, color = rule
        except (TypeError, ValueError):
            continue
        if isinstance(threshold, bool) or not isinstance(threshold, int):
            continue
        if threshold < 1 or not isinstance(color, str) \
                or not _COLOR_RE.match(color):
            continue
        out.append((threshold, color))
    return sorted(out)


def colorize_date(date_id: str, counts: dict[str, int], rules,
                  ordinal: int | None = None) -> str:
    """DATE表示用にエスケープし、IDをリンク化して色付けする。

    IDの横に [何回目/総数] を表示し、ホバーでそのIDのレス一覧を
    ポップアップできるよう id: リンクにする。
    """
    date_text = html.escape(date_id)
    ident = extract_id(date_id)
    if not ident:
        return date_text
    count = counts.get(ident, 0)
    color = ""
    for threshold, rule_color in _valid_rules(rules):
        if count >= threshold:
            color = rule_color
    style = f' style="color:{color};font-weight:bold"' if color else ""
    label = f"ID:{html.escape(ident)}"
    if count:
        label += f" [{ordinal}/{count}]" if ordinal else f" [{count}]"
    return date_text.replace(
        f"ID:{html.escape(ident)}",
        f'<a href="id:{html.escape(ident)}"{style}>{label}</a>', 1)


def id_popup_html(res_list, ident: str, rules, is_ng=None,
                  limit: int = 20) -> str | None:
    """IDホバーポップアップのHTML。そのIDのレスが無ければ None。

    NGに当たるレスは本文を伏せて「あぼーん」と出す（メイン表示で
    伏せたものをポップアップで漏らさない）。件数・何回目かは
    表示絞り込み前の全レスで数える。
    """
    posts = [r for r in res_list if extract_id(r.date_id) == ident]
    if not posts:
        return None
    from .render import body_to_html
    counts = count_ids(res_list)
    ordinals = id_ordinals(res_list)
    parts = [f"<b>抽出ID:{html.escape(ident)} ({len(posts)}回)</b>"]
    for res in posts[:limit]:
        if is_ng is not None and is_ng(res):
            parts.append(f"<b>{res.number}</b> あぼーん")
            continue
        name = html.escape(re.sub(r"</?[a-zA-Z][^>]*>", "", res.name))
        date = colorize_date(res.date_id, counts, rules,
                             ordinal=ordinals.get(res.number))
        parts.append(f"<b>{res.number}</b> 名前:{name} {date}<br>"
                     f"{body_to_html(res.body)}")
    if len(posts) > limit:
        parts.append(f"…他 {len(posts) - limit} 件")
    return "<br>".join(parts)



# Jane Style の条件マーカー。開始は HTML コメント形式
# (<!--MYPOSTBEGIN/>)、終了は <MYPOSTEND/--> という変則表記。
_MARKER_RE = re.compile(
    r"<!--\s*(MYPOST|REPLY|MARK|NOMARK)BEGIN\s*/>(.*?)"
    r"<\1END\s*/-->", re.DOTALL | re.IGNORECASE)
# コメント形式でない表記にも備える
_MARKER_PLAIN_RE = re.compile(
    r"<(MYPOST|REPLY|MARK|NOMARK)BEGIN\s*/>(.*?)<\1END\s*/>",
    re.DOTALL | re.IGNORECASE)
_SA_RE = re.compile(r'<SA\s+i\s*=\s*"?(\d+)"?\s*/?>', re.IGNORECASE)
# <font =KleeAA> のような face= 抜けの不正な font タグ
_FONT_BARE_RE = re.compile(r'<font\s*=\s*"?([^\s">]+)"?\s*>',
                           re.IGNORECASE)

_FALLBACK_HEADER = "<html><body>"
_FALLBACK_RES = ("<div><NUMBER/> <NAME/> [<MAIL/>] <DATE/>"
                 "<div><MESSAGE/></div></div>")


def _has_res_html(folder: Path) -> bool:
    try:
        return any(child.is_file()
                   and child.name.lower() == "res.html"
                   for child in folder.iterdir())
    except OSError:
        return False


def find_skin_dir(path: str | Path) -> tuple[Path | None, str]:
    """スキンフォルダを探す。(見つけたフォルダ, 理由) を返す。

    指定フォルダ直下に Res.html が無ければサブフォルダ
    （2階層まで）も探す。Jane のスキン配布は
    「スキン名/Res.html」の形や、その親を指定されることが多い。
    ファイルが指定された場合はその親フォルダから探す。
    """
    folder = Path(str(path).strip()).expanduser()
    if folder.is_file():
        folder = folder.parent
    if not folder.is_dir():
        return None, f"スキンフォルダが見つかりません: {path}"
    if _has_res_html(folder):
        return folder, ""
    candidates: list[Path] = []
    try:
        level1 = sorted(child for child in folder.iterdir()
                        if child.is_dir())
    except OSError:
        level1 = []
    for child in level1:
        if _has_res_html(child):
            candidates.append(child)
    if not candidates:
        for child in level1:
            try:
                level2 = sorted(grand for grand in child.iterdir()
                                if grand.is_dir())
            except OSError:
                continue
            candidates.extend(grand for grand in level2
                              if _has_res_html(grand))
    if candidates:
        return candidates[0], ""
    return None, (f"Res.html が見つかりません: {folder}"
                  "（サブフォルダも探しました）")


def _colorref_to_css(value: str) -> str:
    """attrib.ini の色（00BBGGRR 形式の COLORREF）を #RRGGBB に。"""
    text = value.strip().lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6,8}", text):
        return ""
    text = text[-6:]
    bb, gg, rr = text[0:2], text[2:4], text[4:6]
    return f"#{rr}{gg}{bb}".lower()


def parse_attrib(text: str) -> tuple[dict[int, tuple[str, int]], str]:
    """attrib.ini を読む。({番号: (色, スタイル)}, 背景色) を返す。

    実物には末尾に </style> <dl> のような余分な行が付くことが
    あるので、configparser ではなく行単位で拾う。
    """
    attribs: dict[int, tuple[str, int]] = {}
    background = ""
    for line in (text or "").splitlines():
        m = re.match(r"\s*TextAttrib(\d+)\s*=\s*([0-9a-fA-F]{6,8})"
                     r"\s*(?:,\s*(\d+))?", line)
        if m:
            color = _colorref_to_css(m.group(2))
            if color:
                attribs[int(m.group(1))] = (
                    color, int(m.group(3) or 0))
            continue
        m = re.match(r"\s*TextViewColor\s*=\s*([0-9a-fA-F]{6,8})",
                     line)
        if m:
            background = _colorref_to_css(m.group(1))
    return attribs, background


def _attrib_style(attribs: dict[int, tuple[str, int]], index: int) -> str:
    color, style = attribs.get(index, ("", 0))
    rules = []
    if color:
        rules.append(f"color:{color}")
    if style & 1:
        rules.append("font-weight:bold")
    if style & 2:
        rules.append("font-style:italic")
    if style & 4:
        rules.append("text-decoration:underline")
    return ";".join(rules)


def normalize_template(text: str,
                       attribs: dict[int, tuple[str, int]]) -> str:
    """Jane スキンの <SA i=N> と不正な <font =...> を通常の
    HTML に読み替える（表示を壊さないための前処理）。"""
    if not text:
        return text
    text = _FONT_BARE_RE.sub(r'<font face="\1">', text)
    if "<SA" not in text.upper():
        return text
    parts: list[str] = []
    pos = 0
    open_span = False
    for m in _SA_RE.finditer(text):
        parts.append(text[pos:m.start()])
        if open_span:
            parts.append("</span>")
            open_span = False
        style = _attrib_style(attribs, int(m.group(1)))
        if style:
            parts.append(f'<span style="{style}">')
            open_span = True
        pos = m.end()
    parts.append(text[pos:])
    if open_span:
        parts.append("</span>")
    return "".join(parts)


def apply_markers(text: str, *, my_post: bool = False,
                  reply: bool = False, marked: bool = False) -> str:
    """MYPOST/REPLY/MARK/NOMARK マーカーを条件で出し分ける。

    通常レス（どれでもない）では NOMARK の中身だけを表示し、
    自分/返信/重要の印は出さない。
    """
    shown = {"MYPOST": my_post, "REPLY": reply, "MARK": marked,
             "NOMARK": not (my_post or reply or marked)}

    def repl(m: re.Match) -> str:
        return m.group(2) if shown[m.group(1).upper()] else ""

    text = _MARKER_RE.sub(repl, text)
    return _MARKER_PLAIN_RE.sub(repl, text)


class Skin:
    def __init__(self, folder: str | Path):
        # 指定フォルダ直下に Res.html が無ければサブフォルダを探す
        resolved, reason = find_skin_dir(folder)
        self.folder = resolved if resolved is not None else Path(folder)
        self.load_error = reason if resolved is None else ""
        self._files: dict[str, Path] = {}
        try:
            for child in self.folder.iterdir():
                if child.is_file():
                    self._files.setdefault(child.name.lower(), child)
        except OSError:
            pass
        self.attribs, self.background = parse_attrib(
            self._read("attrib.ini"))
        self.header = self._read("Header.html") or _FALLBACK_HEADER
        self.res = self._read("Res.html")
        if not self.res.strip():
            # 真っ白にしない。理由は load_error で呼び出し側に出す
            if not self.load_error:
                self.load_error = \
                    f"Res.html が空か読めません: {self.folder}"
            self.res = _FALLBACK_RES
        self.new_res = self._read("NewRes.html") or self.res
        self.popup_res = self._read("PopupRes.html") or self.res
        # BookMark.html: 「ここまで読んだ」しおり / NewMark.html: 新着区切り
        self.bookmark = self._read("BookMark.html") or \
            '<div class="bookmark">ここまで読んだ</div>'
        self.new_mark = self._read("NewMark.html") or \
            '<div class="new-mark-line">新着レス</div>'
        self.css = self._read("style.css")
        self._normalize_templates()

    @property
    def is_valid(self) -> bool:
        return not self.load_error

    def _normalize_templates(self) -> None:
        """<SA>・不正 font を読み替える。CustomSkin.ini で
        テンプレートを差し替えた後にも呼ぶこと。"""
        for attr in ("header", "res", "new_res", "popup_res",
                     "bookmark", "new_mark"):
            setattr(self, attr,
                    normalize_template(getattr(self, attr),
                                       self.attribs))

    def _read(self, name: str) -> str:
        # Res.html / res.html 等の大文字小文字の違いを吸収する
        p = self._files.get(name.lower(), self.folder / name)
        if not p.exists():
            return ""
        try:
            raw = p.read_bytes()
        except OSError:
            return ""
        for enc in ("utf-8", "cp932"):
            try:
                return raw.decode(enc)
            except UnicodeDecodeError:
                continue
        return raw.decode("utf-8", errors="replace")

    def _style_block(self) -> str:
        """style.css と attrib.ini の背景色・基本文字色の style。"""
        rules = []
        if self.background:
            rules.append(f"background-color:{self.background}")
            base = self.attribs.get(0, ("", 0))[0]
            if base:
                rules.append(f"color:{base}")
            else:
                # 暗い背景で黒文字のまま読めなくならないように
                r = int(self.background[1:3], 16)
                g = int(self.background[3:5], 16)
                b = int(self.background[5:7], 16)
                if (r * 299 + g * 587 + b * 114) / 1000 < 128:
                    rules.append("color:#ffffff")
        css = self.css or ""
        if rules:
            css = "body{" + ";".join(rules) + "}" + css
        return f"<style>{css}</style>" if css else ""

    def _common(self, text: str, thread: Thread, total: int) -> str:
        """Header/BookMark/NewMark 共通キーワードを置換する。"""
        text = text.replace("<THREADNAME/>", html.escape(thread.title))
        text = text.replace("<THREADURL/>", thread.thread_url)
        text = text.replace("<GETRESCOUNT/>", str(total))
        text = text.replace("<SKINPATH/>", str(self.folder))
        return text

    def render_thread(self, thread: Thread, body_html: dict[int, str],
                      new_from: int | None = None,
                      bookmark_at: int | None = None,
                      view_mode: str = "normal",
                      total_count: int | None = None,
                      id_color_rules: list | None = None,
                      id_counts: dict | None = None,
                      id_ordinals: dict | None = None,
                      my_post_numbers=None, reply_numbers=None,
                      marked_numbers=None) -> str:
        """スレッド全体を1枚のHTMLにする。

        body_html: レス番号 → 整形済み本文HTML（render.py が作る）
        new_from: この番号以降を NewRes.html で描く（新着レス）。
                  境目に NewMark.html を挟む。
        bookmark_at: この番号のレスの後に BookMark.html を挟む。
        total_count: <GETRESCOUNT/> 用の取得済みレス数。NG・人気レス
                     抽出で表示を絞っても既読数は変わらないので、
                     絞り込み前の数を渡す（省略時は表示レス数）。
        """
        total = len(thread.res_list) if total_count is None \
            else total_count
        # IDごとの書き込み数（色分け用）。表示を絞る前の全レスで
        # 数えた id_counts が渡されればそちらを使う（NG・人気レス
        # 抽出で数が減って色が下がらないように）。
        self._id_color_rules = id_color_rules or []
        self._id_counts = dict(id_counts) if id_counts is not None \
            else count_ids(thread.res_list)
        self._id_ordinals = id_ordinals or {}
        # MYPOST/REPLY/MARK マーカー判定用（将来の自分/返信判定）。
        # 未指定なら通常レス扱いで NOMARK の中身だけ出す
        self._my_posts = set(my_post_numbers or ())
        self._replies = set(reply_numbers or ())
        self._marked = set(marked_numbers or ())
        bookmark = self._common(self.bookmark, thread, total)
        new_mark = self._common(self.new_mark, thread, total)
        parts: list[str] = []
        header = self._common(self.header, thread, total)
        style = self._style_block()
        if style:
            if "</head>" in header:
                header = header.replace("</head>", style + "</head>", 1)
            else:
                # Header.html に </head> が無いスキン（Jane 系に多い）
                m = re.search(r"<body[^>]*>", header, re.IGNORECASE)
                if m:
                    header = header[:m.end()] + style + header[m.end():]
                else:
                    header = style + header
        parts.append(header)
        if view_mode in ("outline", "tree"):
            from .tree import tree_order
            mark_shown = False
            for res, depth in tree_order(thread.res_list):
                if (not mark_shown and new_from is not None
                        and res.number >= new_from):
                    parts.append(new_mark)
                    mark_shown = True
                tmpl = self.new_res if (new_from is not None
                                        and res.number >= new_from) \
                    else self.res
                rendered = self._render_res(
                    tmpl, res, body_html.get(res.number, ""))
                indent = depth * 24
                if view_mode == "tree":
                    guide = "│　" * depth + ("├ " if depth else "")
                    rendered = (f'<div style="margin-left:{indent}px">'
                                f"{guide}{rendered}</div>")
                else:
                    rendered = (f'<div style="margin-left:{indent}px;'
                                f'border-left:2px solid #ccc;'
                                f'padding-left:8px">{rendered}</div>')
                parts.append(rendered)
                if bookmark_at is not None and res.number == bookmark_at:
                    parts.append(bookmark)
            parts.append("</body></html>")
            return "".join(parts)
        for res in thread.res_list:
            if new_from is not None and res.number == new_from:
                parts.append(new_mark)
            tmpl = self.new_res if (new_from is not None
                                    and res.number >= new_from) else self.res
            parts.append(self._render_res(tmpl, res,
                                          body_html.get(res.number, "")))
            if bookmark_at is not None and res.number == bookmark_at:
                parts.append(bookmark)
        parts.append("</body></html>")
        return "".join(parts)

    def _render_res(self, tmpl: str, res: Res, body_html: str) -> str:
        name = html.escape(re.sub(r"</?[a-zA-Z][^>]*>", "", res.name))
        mail = html.escape(res.mail)
        if res.mail and not res.is_sage:
            mailname = f'<a href="mailto:{mail}"><b>{name}</b></a>'
        else:
            mailname = f"<b>{name}</b>"
        sage_mark = "sage" if res.is_sage else ""
        out = apply_markers(
            tmpl,
            my_post=res.number in getattr(self, "_my_posts", ()),
            reply=res.number in getattr(self, "_replies", ()),
            marked=res.number in getattr(self, "_marked", ()))
        out = out.replace("<PLAINNUMBER/>", str(res.number))
        out = out.replace(
            "<NUMBER/>",
            f'<a name="res{res.number}" href="#res{res.number}">'
            f"{res.number}</a>")
        out = out.replace("<MAILNAME/>", mailname)
        out = out.replace("<NAME/>", f"<b>{name}</b>")
        out = out.replace("<SAGEONLY/>", mail if res.is_sage else "")
        out = out.replace("<SAGE/>", sage_mark)
        out = out.replace("<MAIL/>", mail)
        date_text = colorize_date(
            res.date_id, getattr(self, "_id_counts", {}),
            getattr(self, "_id_color_rules", []),
            ordinal=getattr(self, "_id_ordinals", {}).get(res.number))
        out = out.replace("<DATE/>", date_text)
        out = out.replace("<SKINPATH/>", str(self.folder))
        # 一行スキンは <MESSAGENOBR>（スラッシュ無し）表記もある
        nobr = re.sub(r"<br\s*/?>", " ", body_html, flags=re.I)
        out = out.replace("<MESSAGENOBR/>", nobr)
        out = out.replace("<MESSAGENOBR>", nobr)
        out = out.replace("<MESSAGE/>", body_html)
        return out


def load_custom_skins(folder: str | Path) -> dict[str, "Skin"]:
    """CustomSkin.ini（板別スキン）を読み込む。

    [スキンの名前]
    Header=... / Res=... / NewRes=... / PopupRes=... /
    NewMark=... / BookMark=...（各1行、無い項目は既定スキン）
    """
    import configparser
    folder = Path(folder)
    ini = folder / "CustomSkin.ini"
    if not ini.exists():
        return {}
    parser = configparser.ConfigParser(interpolation=None)
    raw = ini.read_bytes()
    for enc in ("utf-8", "cp932"):
        try:
            parser.read_string(raw.decode(enc))
            break
        except (UnicodeDecodeError, configparser.Error):
            continue
    skins: dict[str, Skin] = {}
    base = Skin(folder)
    for section in parser.sections():
        skin = Skin(folder)
        skin.header = parser.get(section, "Header", fallback=base.header)
        skin.res = parser.get(section, "Res", fallback=base.res)
        skin.new_res = parser.get(section, "NewRes", fallback=base.new_res)
        skin.popup_res = parser.get(section, "PopupRes",
                                    fallback=base.popup_res)
        skin.new_mark = parser.get(section, "NewMark",
                                   fallback=base.new_mark)
        skin.bookmark = parser.get(section, "BookMark",
                                   fallback=base.bookmark)
        skin._normalize_templates()
        skins[section] = skin
    return skins
