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
    <SKINPATH/>    スキンフォルダの file URI（末尾に / 付き。
                    <SKINPATH/>img.png でも <SKINPATH/>/img.png でも可）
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
import os
from functools import lru_cache
import re
from pathlib import Path
from typing import NamedTuple
from urllib.parse import unquote, urlparse

from .model import Res, Thread
from .popupsize import (ID_POPUP_MAX_FONT_SIZE,
                        ID_POPUP_MIN_FONT_SIZE)

_ID_RE = re.compile(r"ID:(\S+)")
# 1回だけのIDの着色（JaneXenoの濃いめグレー R69 G69 B69）。
# 暗い背景（JaneXenoのスクリーンショット地色 #002020）でも
# 明るめへ寄せず、この色のままにする
ID_SINGLE_COLOR = "#454545"
ID_SINGLE_COLOR_DARK_BG = ID_SINGLE_COLOR
# 2〜4回目のIDの既定色（JaneXenoのスクリーンショットから抽出）。
# config.py の id_colors 既定1段階目と揃える
ID_SECOND_COLOR = "#ff7d7d"
_COLOR_RE = re.compile(r"^(#[0-9a-fA-F]{3,8}|[a-zA-Z]+)$")
_PLAINNUMBER_RE = re.compile(r'(id\s*=\s*["\']res)?<PLAINNUMBER/>')

# 既定スキン（skins/default）の style.css は色を __OJ_色名__ の
# トークンで書く。QTextBrowser のリッチテキストは CSS 変数
# var(--x) も @media (prefers-color-scheme) も解釈しないため、
# そのままでは色指定が無効になって無骨な表示になる。描画時に
# アプリのテーマ（ライト/ダーク/黒板）の実色へ置換することで、
# Qt が解釈できる CSS の範囲で各テーマに対応させる。
# トークンの無い Jane 系スキンは一切書き換えない。
THEME_CSS_PALETTES = {
    "light": {
        "BG": "#f4f5f7", "SURFACE": "#ffffff",
        "TEXT": "#20242b", "MUTED": "#626b78",
        "FAINT": "#98a0ab", "ACCENT": "#3563c9",
        # URLリンクはJaneXeno風にID2〜4回目と同じ薄赤
        "ACCENT_SOFT": "#edf2fb", "LINK": ID_SECOND_COLOR,
        "ANCHOR": "#b23a6d", "NAME": "#2e7d4f",
        "BORDER": "#dfe3e8", "BORDER_SOFT": "#e9ecf0",
        "NEW_BG": "#fff7e0", "NEW_BORDER": "#ecd9a0",
        "NEW_FG": "#8a5f00",
        "MY_BG": "#e3ecfd", "MY_FG": "#2f56a3",
        "REPLY_BG": "#fde8f1", "REPLY_FG": "#a8325f",
        "MARKED_BG": "#fff0d6", "MARKED_FG": "#8a5a08",
        "BOOKMARK_BG": "#edf2fb", "BOOKMARK_FG": "#4a6390",
    },
    "dark": {
        "BG": "#17191d", "SURFACE": "#1f2228",
        "TEXT": "#e8eaed", "MUTED": "#a7aeb9",
        "FAINT": "#7d8590", "ACCENT": "#8ab4f8",
        "ACCENT_SOFT": "#232d42", "LINK": ID_SECOND_COLOR,
        "ANCHOR": "#f08bb4", "NAME": "#7bc98f",
        "BORDER": "#343a44", "BORDER_SOFT": "#2b3038",
        "NEW_BG": "#2d2818", "NEW_BORDER": "#5c4d22",
        "NEW_FG": "#f2c94c",
        "MY_BG": "#26365c", "MY_FG": "#b9d2ff",
        "REPLY_BG": "#472336", "REPLY_FG": "#ffb3cd",
        "MARKED_BG": "#45351a", "MARKED_FG": "#ffd28a",
        "BOOKMARK_BG": "#232d42", "BOOKMARK_FG": "#b9c8e8",
    },
    # 黒板: 深い緑地にチョーク色（白・黄・桃・水色）
    "blackboard": {
        "BG": "#1d3329", "SURFACE": "#264237",
        "TEXT": "#f0ecd9", "MUTED": "#b7c2ae",
        "FAINT": "#8fa493", "ACCENT": "#a8c8e8",
        "ACCENT_SOFT": "#2f4d3e", "LINK": ID_SECOND_COLOR,
        "ANCHOR": "#f2b8c6", "NAME": "#b5d99a",
        "BORDER": "#3d5c4c", "BORDER_SOFT": "#335343",
        "NEW_BG": "#3d4a2e", "NEW_BORDER": "#8a7a3a",
        "NEW_FG": "#f2d492",
        "MY_BG": "#2e4a5c", "MY_FG": "#bcd8f0",
        "REPLY_BG": "#4d3340", "REPLY_FG": "#f2c4d4",
        "MARKED_BG": "#4a4028", "MARKED_FG": "#f2d492",
        "BOOKMARK_BG": "#2f4d3e", "BOOKMARK_FG": "#c9d8c0",
    },
}
_THEME_TOKEN_RE = re.compile(r"__OJ_([A-Z_]+)__")


def sanitize_theme(theme) -> str:
    return theme if theme in THEME_CSS_PALETTES else "light"


def resolve_theme_css(css: str, theme: str = "light",
                      background: str = "",
                      foreground: str = "") -> str:
    """style.css の __OJ_*__ トークンをテーマの実色へ置換する。

    attrib.ini の背景色・基本文字色があるスキンでは BG/TEXT は
    そちらを優先する（Jane スキンの色指定を壊さない）。
    未知のトークンは残さず、テーマの文字色へ寄せる。
    """
    if not css or "__OJ_" not in css:
        return css or ""
    palette = dict(THEME_CSS_PALETTES[sanitize_theme(theme)])
    if background and _COLOR_RE.match(background):
        palette["BG"] = background
    if foreground and _COLOR_RE.match(foreground):
        palette["TEXT"] = foreground
    return _THEME_TOKEN_RE.sub(
        lambda m: palette.get(m.group(1), palette["TEXT"]), css)


def extract_id(date_id: str) -> str | None:
    """date_id から ID を取り出す。ID非表示（???）は同一人物として
    数えないよう None を返す。末尾の閉じ括弧等は ID の一部ではない。"""
    if "ID:" not in (date_id or ""):
        return None
    m = _ID_RE.search(date_id or "")
    if not m:
        return None
    ident = m.group(1).rstrip(")]}>,")
    if not ident or set(ident) == {"?"}:
        return None
    return ident


# BE基礎番号は beprofile.valid_be_number と同じ上限（20桁）。
# 途中までだけ一致させると BE:123abc の 123 等、別人の
# プロフィールへリンクしてしまうため、壊れた表記は丸ごと
# リンクにしない。ID値の中の BE:123（ID:BE:123 等）や
# XBE:123 のような接頭辞付きも日付欄のBEではない
_BE_RE = re.compile(
    r"(?<![A-Za-z0-9_:])BE:(\d{1,20})"
    r"(?:-[A-Za-z0-9]+\(\d[\d,]*\)"
    r"|-[A-Za-z0-9]+(?![A-Za-z0-9(])"
    r"|(?![A-Za-z0-9-]))"
    r"(?![A-Za-z0-9])")


def extract_be(date_id: str) -> tuple[str, str] | None:
    """date_id から BE基礎番号と表示文字列を取り出す。

    dat の日付欄は ``BE:662593167-2BP(2000)`` の形（-BRZ(11000)
    等のランク表記もある）。番号だけの ``BE:123456789`` や
    ポイント無しの ``BE:123-2BP`` も拾う。番号の直後に英字が
    続く壊れた表記・21桁以上・ID値の中の BE: は拾わない
    （別人のプロフィールや押せないリンクにしないため）。
    戻り値は (基礎番号, 表示文字列全体)。
    """
    m = _be_match(date_id or "")
    if not m:
        return None
    return m.group(1), m.group(0)


def _be_match(text: str):
    """ID区間と重ならない最初のBE一致（無ければ None）。

    ID値の中の BE:（ID:abc/BE:123 等）は日付欄のBEではない
    ので飛ばし、その後ろの実BEを拾う。
    """
    if "BE:" not in (text or ""):
        return None
    ident = extract_id(text)
    id_span = None
    if ident:
        id_match = _ID_RE.search(text)
        id_span = (id_match.start(), id_match.start(1) + len(ident))
    pos = 0
    while True:
        m = _BE_RE.search(text, pos)
        if not m:
            return None
        if id_span is None or not (
                id_span[0] < m.end() and m.start() < id_span[1]):
            return m
        pos = m.end()


def be_link_color(rules) -> str:
    """BEリンクの色。ID2〜4回目の色（既定は薄赤 #ff7d7d）に追随する。

    ID色分けの閾値を変えていても「2回目に当たる段階」の色を使う。
    2回目に当たる段階が無ければ最初の段階、それも無ければ既定。
    """
    valid = _valid_rules(rules)
    color = ""
    for threshold, rule_color in valid:
        if 2 >= threshold:
            color = rule_color
    if color:
        return color
    return valid[0][1] if valid else ID_SECOND_COLOR


_NAME_TAG_RE = re.compile(r"</?[a-zA-Z][^>]*>")


def name_to_html(raw_name: str) -> str:
    """名前欄を太字／通常文字の区切り付きHTMLにする。

    名前欄は太字が既定だが、サーバーが付けるワッチョイ等は
    dat 上で ``名前 </b>(ﾜｯﾁｮｲ xxxx-xxxx)<b>`` のように
    </b>…<b> で挟まれ、通常文字で表示される（Jane仕様）。
    名前欄に書き込んで偽装したワッチョイ風文字列にはこの
    区切りが無いので太字のままとなり、本物と区別できる。
    そのため文字列のパターンではなく <b>/</b> の区切りで
    判定する。<b> 以外のタグ（<font>・<small> 等）は従来
    通り除去し、テキストはエスケープする。通常文字の区間は
    スキン側の太字指定（.name の font-weight や <NAME/> を
    包む <b>・SA の太字）に負けないよう font-weight:normal
    を明示する。
    """
    if "<" not in (raw_name or "") and "&" not in (raw_name or ""):
        # 大半の名前はタグも実体参照も無い素の文字列
        return f"<b>{html.escape(raw_name or '')}</b>" \
            if raw_name else ""
    bold = True
    segments: list[tuple[bool, str]] = []

    def add(text: str) -> None:
        if not text:
            return
        if segments and segments[-1][0] == bold:
            segments[-1] = (bold, segments[-1][1] + text)
        else:
            segments.append((bold, text))

    pos = 0
    for m in _NAME_TAG_RE.finditer(raw_name or ""):
        add((raw_name or "")[pos:m.start()])
        tag = m.group(0)
        name = re.match(r"</?\s*([a-zA-Z]+)", tag).group(1).lower()
        if name in ("b", "strong"):
            bold = not tag.startswith("</")
        pos = m.end()
    add((raw_name or "")[pos:])
    parts = []
    for is_bold, text in segments:
        # dat 由来の名前は実体参照をほどいた上で再エスケープ
        # 済み（dat.decode_name_field）。1回だけ戻してから
        # escape し直すことで、&lt;/b&gt; と書かれた偽装は
        # 文字のまま太字で出て、生タグの本物と区別できる
        escaped = html.escape(html.unescape(text))
        if is_bold:
            parts.append(f"<b>{escaped}</b>")
        else:
            parts.append(
                f'<span style="font-weight:normal">{escaped}</span>')
    return "".join(parts)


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


_valid_rules_cache: dict = {}


def _rules_tuple(rules):
    """ルール列を検証キャッシュのキーにできる tuple へ。

    壊れた形（反復不能な要素等）はそのまま返し、
    _valid_rules 側の防御に任せる。
    """
    try:
        return tuple(tuple(rule) for rule in rules or [])
    except TypeError:
        return rules or []


def _valid_rules(rules) -> list[tuple[int, str]]:
    """設定ファイルが壊れていても描画で落ちないよう、
    閾値が正の整数で色が安全な表記のルールだけを通す。

    レスごとに呼ばれるので、同じルール列の検証結果は
    キャッシュする（1000レス×ID色・被アンカー色の2回分）。
    """
    try:
        # render_thread は tuple 化して渡すので、その場合は
        # キー構築自体を省く
        key = rules if isinstance(rules, tuple) else \
            tuple(tuple(rule) for rule in rules or [])
        hash(key)
    except TypeError:
        key = None
    if key is not None and key in _valid_rules_cache:
        return _valid_rules_cache[key]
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
    out = sorted(out)
    if key is not None:
        if len(_valid_rules_cache) > 32:
            _valid_rules_cache.clear()
        _valid_rules_cache[key] = out
    return out


_NAMED_LUMINANCE = {"white": 1.0, "black": 0.0, "pink": 0.75,
                    "red": 0.3, "yellow": 0.9}


def color_luminance(color: str) -> float | None:
    """色の相対輝度（0〜1）。読めない表記は None。"""
    color = (color or "").strip().lower()
    if color in _NAMED_LUMINANCE:
        return _NAMED_LUMINANCE[color]
    m = re.match(r"^#([0-9a-f]{3}|[0-9a-f]{6})$", color)
    if not m:
        return None
    hexpart = m.group(1)
    if len(hexpart) == 3:
        hexpart = "".join(c * 2 for c in hexpart)
    r, g, b = (int(hexpart[i:i + 2], 16) for i in (0, 2, 4))
    return (r * 299 + g * 587 + b * 114) / 255000


def anchor_color_for(count: int, rules) -> str:
    """被アンカー数に対する色（閾値を満たす最高段階）。無ければ空。

    数え方は人気レス抽出と同じ anchor_counts（同じレスからの
    複数アンカーは1回）を使う前提。
    """
    color = ""
    for threshold, rule_color in _valid_rules(rules):
        if count >= threshold:
            color = rule_color
    return color


def number_style(color: str, background: str = "") -> str:
    """レス番号の style。白等の明るい色は明るい背景で見えないので
    暗い地のチップにする（暗い背景スキンではそのまま白太字）。"""
    if not color or not _COLOR_RE.match(color):
        return ""
    lum = color_luminance(color)
    bg_lum = color_luminance(background)
    if lum is not None and lum > 0.85 \
            and (bg_lum is None or bg_lum > 0.5):
        return (f"color:{color};background-color:#333333;"
                "font-weight:bold;padding:0 4px;border-radius:3px")
    return f"color:{color};font-weight:bold"


def single_id_color(background: str = "") -> str:
    """1回だけのIDの「ID:」グレー。

    JaneXenoでは暗い背景でも #454545 のままなので、背景に
    よらず明るめへ寄せない（background は呼び出し側の
    互換のため受けるだけ）。
    """
    return ID_SINGLE_COLOR


def colorize_date(date_id: str, counts: dict[str, int], rules,
                  ordinal: int | None = None,
                  base_color: str = "",
                  single_color: str = ID_SINGLE_COLOR,
                  date_color: str = "") -> str:
    """DATE表示用にエスケープし、IDをリンク化して色付けする。

    2回以上書いているIDは横に [何回目/総数] を表示し（1回だけ
    なら出さない）、ホバーでそのIDのレス一覧をポップアップ
    できるよう id: リンクにする。着色は「ID:」の部分だけで、
    ID本体と回数表示は通常色。1回だけのIDはJane風に濃いめの
    グレーで「ID:」だけを着色する（書き込み数色分けの閾値を1に
    していても、ID基本色を設定していても同じ。2回以上から
    色分け・基本色が効く）。
    """
    # ID・BEの出現位置で区切って組み立てる。文字列置換だと
    # ID値の中に同じ BE:123 等がある場合に href 属性の中を
    # 置換してHTMLが壊れる（ID:xBE:123 BE:123 等）
    segments: list[tuple[int, int, str]] = []
    ident = extract_id(date_id)
    if ident:
        m = _ID_RE.search(date_id)
        id_start, id_end = m.start(), m.start(1) + len(ident)
        count = counts.get(ident, 0)
        color = ""
        if count >= 2:
            for threshold, rule_color in _valid_rules(rules):
                if count >= threshold:
                    color = rule_color
        # IDリンクはホバー／クリック用で、通常リンクと違って
        # 下線は付けない。インライン指定にすることで、既定
        # スキンでも Jane 系スキンの a 規則や <u> 等の装飾でも
        # 下線が出ないようにする（色分けはそのまま）
        # 着色は常に「ID:」だけ。ID本体（ddColq1C 等）と回数表示は
        # 回数によらず常に投稿日日時の色。color:inherit は
        # QTextBrowser が解釈せず黒に落ちるため、呼び出し側が
        # 実効日時色（既定スキンの銀色グレー等）を date_color で
        # 明示する。未指定の直接呼び出しだけ inherit に残す
        # 下線なしは <a> だけでなく内側の span にも明示する。
        # Jane系スキンの a 規則や <u> 包み、Qt のリンク既定装飾の
        # どれが勝っても、ID表示全体に下線が出ないようにする
        # （JaneXeno側は下線ありだが、こちらは下線なしが仕様）
        prefix = "ID:"
        if color:
            prefix = (f'<span style="color:{color};font-weight:bold;'
                      'text-decoration:none">ID:</span>')
        elif count >= 2 and base_color and _COLOR_RE.match(base_color):
            # 書き込み数色分けに当たらない通常IDの基本色
            prefix = (f'<span style="color:{base_color};'
                      'text-decoration:none">ID:</span>')
        elif count < 2:
            # 1回だけのIDは濃いめグレー（JaneXeno風 #454545）。
            # 色分け閾値1やID基本色よりこちらを優先する
            gray = single_color if single_color \
                and _COLOR_RE.match(single_color) else ID_SINGLE_COLOR
            prefix = (f'<span style="color:{gray};'
                      'text-decoration:none">ID:</span>')
        label = prefix + html.escape(ident)
        if count >= 2:
            label += f" [{ordinal}/{count}]" if ordinal \
                else f" [{count}]"
        label = f'<span style="text-decoration:none">{label}</span>'
        body_color = date_color if date_color \
            and _COLOR_RE.match(date_color) else "inherit"
        segments.append((
            id_start, id_end,
            f'<a href="id:{html.escape(ident)}" '
            f'style="color:{body_color};text-decoration:none">'
            f"{label}</a>"))
    be_match = _be_match(date_id or "")
    if be_match:
        # 日付欄の BE:番号-2BP(2000) をBEプロフィールへの
        # リンクにする。色はID2〜4回目と同じ薄赤（ID色分け
        # 設定に追随）。ホバーでBEの中身をポップアップし、
        # クリックでプロフィールを開く（href は be:基礎番号）。
        # 下線はID表示と揃えて付けない。ID区間と重なるBE
        # （ID値の中の文字列）はリンクにしない
        segments.append((
            be_match.start(), be_match.end(),
            f'<a href="be:{be_match.group(1)}" '
            f'style="color:{be_link_color(rules)};'
            'text-decoration:none">'
            f"{html.escape(be_match.group(0))}</a>"))
    if not segments:
        return html.escape(date_id)
    parts = []
    pos = 0
    for start, end, segment_html in sorted(segments):
        parts.append(html.escape(date_id[pos:start]))
        parts.append(segment_html)
        pos = end
    parts.append(html.escape(date_id[pos:]))
    return "".join(parts)


def wrap_date_font(date_html: str, family: str = "",
                   size: int = 0) -> str:
    """日時・ID欄へ設定フォント（種類・サイズ）を当てる。

    未指定ならそのまま（従来通り）。指定時はインライン指定に
    することで、既定スキンの .res-head サイズや Jane 系
    スキンの <font face=/size=>・.date 規則より優先させる。
    色は指定しないので日時色・ID着色・下線なしはそのまま。
    指定フォントが無い環境では代替フォントで描かれる。
    前後の空アンカーは日時欄だけへ縦ヒンティングを当てる
    ための境界マーカー（datehint。表示・コピーには出ない）。
    """
    if not isinstance(family, str):
        family = ""
    if not isinstance(size, (int, float, str, type(None))):
        try:
            size = int(size)
        except (TypeError, ValueError, OverflowError):
            size = 0
    prefix, suffix = _date_font_wrap(family, size)
    return prefix + date_html + suffix


@lru_cache(maxsize=32)
def _date_font_wrap(family: str = "", size=0) -> tuple[str, str]:
    """wrap_date_font の前後文字列（設定が同じ間は使い回す）。

    レスごとに import と正規表現とマーカー組み立てを
    繰り返していたため、(family, size) でキャッシュする。
    size がハッシュ不能な型でも落ちないよう呼び出し側で
    正規化してから渡すこと（wrap_date_font 経由では
    文字列・数値・None のみ来る想定だが、念のため
    ここでも型を寄せる）。
    """
    from .colors import date_font_family_css
    from .datehint import DATE_END_MARKER, DATE_START_MARKER
    rules = []
    css_family = date_font_family_css(
        family if isinstance(family, str) else "")
    if css_family:
        rules.append(f"font-family:{css_family}")
    if isinstance(size, bool):
        size = 0
    try:
        size = int(size or 0)
    except (TypeError, ValueError, OverflowError):
        size = 0
    if size:
        rules.append(f"font-size:{max(6, min(72, size))}px")
    if not rules:
        return DATE_START_MARKER, DATE_END_MARKER
    return (DATE_START_MARKER
            + f'<span style="{";".join(rules)}">',
            "</span>" + DATE_END_MARKER)


def aboon_label(number: int, *, my_post: bool = False,
                reply: bool = False, marked: bool = False) -> str:
    """NGあぼーん表示のラベル。

    本文・名前・IDは伏せるが、自分／返信／重要の印は
    本表示（MYPOST/REPLY/MARK）と同じく番号基準で出す。
    ポップアップだけ印が欠けると本表示と食い違う。
    """
    marks = [label for flag, label in (
        (my_post, "自分の書き込み"), (reply, "返信"),
        (marked, "重要")) if flag]
    suffix = f"（{'・'.join(marks)}）" if marks else ""
    # 「このレスを全部選択」の境界マーカー（文字なし）。
    # あぼーん表示だけが選択対象になり、元の内容は漏れない
    from .resselect import RES_END_MARKER, RES_START_MARKER
    return (RES_START_MARKER.format(number=number)
            + f"<b>{number}</b> あぼーん{suffix}"
            + RES_END_MARKER.format(number=number))


def id_popup_html(res_list, ident: str, rules, is_ng=None,
                  limit: int = 7, skin=None, compact: bool = False,
                  anchor_counts: dict | None = None,
                  anchor_color_rules: list | None = None,
                  link_color: str = "", anchor_link_color: str = "",
                  id_base_color: str = "",
                  body_html_of=None,
                  my_post_numbers=None, reply_numbers=None,
                  marked_numbers=None,
                  background_override: str = "",
                  foreground_override: str = "",
                  date_font_family: str = "",
                  date_font_size: int = 0,
                  compact_font_size: int = ID_POPUP_MAX_FONT_SIZE) -> str | None:
    """IDホバーポップアップのHTML。そのIDのレスが無ければ None。

    NGに当たるレスは本文を伏せて「あぼーん」と出す（メイン表示で
    伏せたものをポップアップで漏らさない）。件数・何回目かは
    表示絞り込み前の全レスで数える。skin が渡されれば各レスを
    PopupRes.html テンプレートで描き、スキンの背景色・基本文字色
    （attrib.ini）を全体に付ける。body_html_of があれば本文HTMLは
    それで作る（ReplaceStr を本表示と揃えるため）。
    """
    posts = [r for r in res_list if extract_id(r.date_id) == ident]
    if not posts:
        return None
    from .render import body_to_html

    def make_body(body: str) -> str:
        if body_html_of is not None:
            return body_html_of(body)
        return body_to_html(body, link_color=link_color,
                            anchor_link_color=anchor_link_color)
    counts = count_ids(res_list)
    ordinals = id_ordinals(res_list)
    parts = [f"<b>抽出ID:{html.escape(ident)} ({len(posts)}回)</b>"]
    for res in posts[:limit]:
        if is_ng is not None and is_ng(res):
            parts.append(aboon_label(
                res.number,
                my_post=res.number in set(my_post_numbers or ()),
                reply=res.number in set(reply_numbers or ()),
                marked=res.number in set(marked_numbers or ())))
            continue
        if skin is not None:
            parts.append(skin.render_popup_res(
                res, make_body(res.body),
                id_color_rules=rules,
                id_counts=counts, id_ordinals=ordinals,
                anchor_counts=anchor_counts,
                anchor_color_rules=anchor_color_rules,
                link_color=link_color, id_base_color=id_base_color,
                my_post=res.number in set(my_post_numbers or ()),
                reply=res.number in set(reply_numbers or ()),
                marked=res.number in set(marked_numbers or ()),
                background_override=background_override,
                foreground_override=foreground_override,
                date_font_family=date_font_family,
                date_font_size=date_font_size))
            continue
        name = name_to_html(res.name)
        # スキン無しフォールバックは日時自体も銀色グレーで描き、
        # ID本体・回数表示を完全に同じ色にする（ヒント文字色の
        # 明示があればそちらが日時色）
        fallback_date_color = foreground_override \
            if foreground_override \
            and _COLOR_RE.match(foreground_override) else (
                THEME_CSS_PALETTES["dark"]["MUTED"]
                if (color_luminance(background_override) or 1) < 0.5
                else THEME_CSS_PALETTES["light"]["MUTED"])
        date = colorize_date(
            res.date_id, counts, rules,
            ordinal=ordinals.get(res.number),
            base_color=id_base_color,
            single_color=single_id_color(background_override),
            date_color=fallback_date_color)
        date = wrap_date_font(
            f'<span style="color:{fallback_date_color}">{date}</span>',
            date_font_family, date_font_size)
        num_color = anchor_color_for(
            (anchor_counts or {}).get(res.number, 0),
            anchor_color_rules)
        num_style = number_style(num_color, background_override)
        num_html = (f'<span style="{num_style}">{res.number}</span>'
                    if num_style else str(res.number))
        from .resselect import RES_END_MARKER, RES_START_MARKER
        parts.append(
            RES_START_MARKER.format(number=res.number)
            + f"<b>{num_html}</b> 名前:{name} {date}<br>"
            f"{make_body(res.body)}"
            + RES_END_MARKER.format(number=res.number))
    if len(posts) > limit:
        note = f"…他 {len(posts) - limit} 件"
        small = max(ID_POPUP_MIN_FONT_SIZE - 1,
                    min(ID_POPUP_MAX_FONT_SIZE,
                        int(compact_font_size
                            or ID_POPUP_MAX_FONT_SIZE)) - 1)
        parts.append(
            f'<div style="font-size:{small}px;line-height:1.25;'
            f'padding:2px 5px">{note}</div>'
            if compact else note)
    if compact:
        # 見出しを小さくし、スキンのブロック要素の間に
        # <br> の空行を入れない（7レスを小さい領域へ収める）
        small = max(ID_POPUP_MIN_FONT_SIZE - 1,
                    min(ID_POPUP_MAX_FONT_SIZE,
                        int(compact_font_size
                            or ID_POPUP_MAX_FONT_SIZE)) - 1)
        header = (f'<div style="font-size:{small}px;'
                  f'line-height:1.25;margin-bottom:2px">'
                  f"{parts[0]}</div>")
        body = "".join(parts[1:]) if skin is not None \
            else "<br>".join(parts[1:])
        text = header + body
    else:
        text = "<br>".join(parts)
    return skin.popup_wrap(
        text, compact=compact,
        compact_font_size=compact_font_size) \
        if skin is not None else text


def skin_for_thread(tab_items, thread, default_skin):
    """タブ一覧から、そのスレの描画に使ったスキンを選ぶ。

    tab_items は (Thread, view) の並びで、view.skin に描画時の
    スキン（板別スキン含む）が保持されている前提。同一
    オブジェクトのタブを最優先し、無ければ同じ板・同じ dat の
    タブ、それも無ければ default_skin。
    """
    fallback = None
    for tab_thread, view in tab_items or []:
        skin = getattr(view, "skin", None)
        if skin is None:
            continue
        if tab_thread is thread:
            return skin
        if (tab_thread.board_url, tab_thread.dat_name) == \
                (thread.board_url, thread.dat_name):
            fallback = skin
    return fallback if fallback is not None else default_skin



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


def has_res_html(folder: str | Path) -> bool:
    """フォルダ直下に Res.html（大文字小文字違い可）があるか。"""
    try:
        return any(child.is_file()
                   and child.name.lower() == "res.html"
                   for child in Path(folder).iterdir())
    except OSError:
        return False


# 旧名（互換用）
_has_res_html = has_res_html


def find_child_dir(parent: str | Path, name: str) -> Path | None:
    """parent 直下の name フォルダを探す（大文字小文字違い可）。

    name にパス区切りが含まれる場合はフォルダ名ではないので
    None（スキン名から外へ出る指定を受け付けない）。
    """
    name = (name or "").strip()
    if not name or "/" in name or "\\" in name \
            or name in (".", ".."):
        return None
    parent = Path(parent)
    exact = parent / name
    if exact.is_dir():
        return exact
    try:
        children = sorted(child for child in parent.iterdir()
                          if child.is_dir())
    except OSError:
        return None
    for child in children:
        if child.name.lower() == name.lower():
            return child
    return None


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


class SkinResolution(NamedTuple):
    """resolve_skin_dir の結果。

    folder: 使うスキンフォルダ（フォールバック先を含む）。
    reason: 理由・注意（空なら問題なし）。フォールバックした
            場合も理由を入れて呼び出し側で表示できるようにする。
    fatal: 設定のスキンフォルダ自体が使えない場合 True。
           設定画面からの反映では現在のスキンを維持し、
           起動時は folder（従来フォールバック）で起動して
           reason を表示する、という従来挙動の出し分け用。
    """

    folder: Path | None
    reason: str = ""
    fatal: bool = False


def resolve_skin_dir(skin_path: str | Path | None = "",
                     skin_name: str | None = "default", *,
                     exe_dir: str | Path | None = None,
                     default_skin: str | Path | None = None,
                     config_dir: str | Path | None = None,
                     ) -> SkinResolution:
    """設定（スキンフォルダ＋スキン名）から使うフォルダを決める。

    - skin_name が "default"（または空）なら従来通り:
      skin_path 指定があればそのフォルダ（サブフォルダ探索あり）、
      空なら実行ファイル直下 skin フォルダ、無ければ既定スキン。
    - skin_name 指定時は、skin_path フォルダ内の同名サブフォルダ
      （Res.html あり）を優先する。skin_path が空なら実行ファイル
      直下の skin/<スキン名>、次に <スキン名> フォルダを探す。
    - スキン名が見つからなければ従来の解決へフォールバックし、
      reason にその旨を入れる（黙って別のスキンにしない）。
    - skin_path 自体が使えなければ fatal=True で、folder には
      従来フォールバック先を入れる。
    """
    name = (skin_name or "").strip()
    named = bool(name) and name.lower() != "default"
    name_invalid = named and ("/" in name or "\\" in name
                              or name in (".", ".."))
    # 作業フォルダ（cwd）は見ない。相対指定は exe直下基準
    from .paths import default_app_dir, resolve_configured_path
    exe_base = (resolve_configured_path(exe_dir) if exe_dir
                else default_app_dir())
    config_base = (resolve_configured_path(config_dir, exe_base)
                   if config_dir else exe_base / "config")

    def conventional() -> Path | None:
        # config/skin（新配置）を exe直下 skin（旧配置）より優先
        for base in (config_base / "skin", exe_base / "skin"):
            found, _reason = find_skin_dir(base)
            if found is not None:
                return found
        # 実行ファイル直下に任意名のスキンフォルダを置いた場合も
        # 拾う（skin という名前でないと見つからず「反映されない」
        # になるため）。候補が1つだけのとき限定で、Log や
        # PyInstaller の _internal は対象外。複数あれば曖昧なので
        # 既定へ落とし、設定で指定してもらう。
        try:
            children = sorted(
                child for child in exe_base.iterdir()
                if child.is_dir()
                and child.name.lower()
                not in ("log", "_internal", "config", "profiles"))
        except OSError:
            children = []
        candidates = [child for child in children
                      if has_res_html(child)]
        if len(candidates) == 1:
            return candidates[0]
        return Path(default_skin) if default_skin else None

    configured = str(skin_path or "").strip()
    if configured:
        base = resolve_configured_path(configured, exe_base)
        configured = str(base)
        search_base = base.parent if base.is_file() else base
        if named and not name_invalid:
            child = find_child_dir(search_base, name)
            if child is not None and has_res_html(child):
                return SkinResolution(child)
        found, reason = find_skin_dir(configured)
        if found is None:
            if name_invalid:
                reason += f"（スキン名「{name}」もフォルダ名として" \
                          "使えません）"
            elif named:
                reason += f"（Res.html のあるスキン名「{name}」の" \
                          "フォルダも見つかりません）"
            return SkinResolution(conventional(), reason, fatal=True)
        if named and found.name.lower() != name.lower():
            if name_invalid:
                reason = (f"スキン名「{name}」はフォルダ名として"
                          f"使えません（{found} を使います）")
            else:
                reason = (f"Res.html のあるスキン名「{name}」の"
                          f"フォルダが {search_base} 内に"
                          f"見つかりません（{found} を使います）")
            return SkinResolution(found, reason)
        return SkinResolution(found)
    if named and not name_invalid:
        for parent in (config_base / "skin", config_base,
                       exe_base / "skin", exe_base):
            child = find_child_dir(parent, name)
            if child is not None and has_res_html(child):
                return SkinResolution(child)
    fallback = conventional()
    if named:
        if name_invalid:
            reason = (f"スキン名「{name}」はフォルダ名として"
                      "使えません（従来のスキンを使います）")
        else:
            reason = (f"Res.html のあるスキン名「{name}」の"
                      "フォルダが見つかりません"
                      f"（{config_base / 'skin'}、"
                      f"{exe_base / 'skin'}、{exe_base} を"
                      "探しました。従来のスキンを使います）")
        return SkinResolution(fallback, reason)
    return SkinResolution(fallback)


_HEAD_CLOSE_RE = re.compile(r"</head\s*>", re.IGNORECASE)
_HEAD_OPEN_RE = re.compile(r"<head[^>]*>", re.IGNORECASE)
_BODY_OPEN_RE = re.compile(r"<body([^>]*)>", re.IGNORECASE)
_HTML_OPEN_RE = re.compile(r"<html[^>]*>", re.IGNORECASE)
_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def inject_style_block(html_text: str, style_block: str) -> str:
    """<style> を HTML へ差し込む。

    Qt のリッチテキストは <style> を文書スタイルとして読むのが
    <head> 内にある場合で、<body> 内に置くと効かないことがある。
    そのため </head> があればその直前、<head> だけあればその
    直後、どちらも無ければ <html> 直後に <head> を作って入れる
    （Jane 系 Header.html は </head> が無いことが多い）。
    背景色注入と文字サイズ注入で共通に使う。
    """
    if not style_block:
        return html_text
    m = _HEAD_CLOSE_RE.search(html_text)
    if m:
        return html_text[:m.start()] + style_block + html_text[m.start():]
    m = _HEAD_OPEN_RE.search(html_text)
    if m:
        return html_text[:m.end()] + style_block + html_text[m.end():]
    m = _HTML_OPEN_RE.search(html_text)
    if m:
        return (html_text[:m.end()] + "<head>" + style_block
                + "</head>" + html_text[m.end():])
    return "<head>" + style_block + "</head>" + html_text


def apply_body_colors(html_text: str, background: str = "",
                      foreground: str = "") -> str:
    """<body> へ bgcolor / text 属性を付ける。

    Qt のリッチテキストで body に効くのは CSS の
    body{background-color:...} ではなく bgcolor 属性
    （Supported HTML Subset）。attrib.ini の背景色・基本文字色を
    CSS だけに頼ると、スキンを読み込めても背景が付かず
    「反映されていない」ように見える。既存の bgcolor / text は
    スキン側の色で上書きし、他の属性は残す。<body> が無ければ
    先頭に作る。
    """
    attrs = []
    if background and _HEX_COLOR_RE.match(background):
        attrs.append(("bgcolor", background))
    if foreground and _HEX_COLOR_RE.match(foreground):
        attrs.append(("text", foreground))
    if not attrs:
        return html_text
    m = _BODY_OPEN_RE.search(html_text)
    if m is None:
        tag = "<body" + "".join(
            f' {name}="{value}"' for name, value in attrs) + ">"
        return tag + html_text
    rest = m.group(1)
    for name, _value in attrs:
        rest = re.sub(
            rf'\s{name}\s*=\s*(?:"[^"]*"|\'[^\']*\'|[^\s>]+)',
            "", rest, flags=re.IGNORECASE)
    tag = "<body" + rest + "".join(
        f' {name}="{value}"' for name, value in attrs) + ">"
    return html_text[:m.start()] + tag + html_text[m.end():]


# スキン内ローカルリソースとして読んでよい拡張子（画像と CSS）
_RESOURCE_EXTS = {".png", ".jpg", ".jpeg", ".jfif", ".gif", ".bmp",
                  ".webp", ".svg", ".ico", ".cur", ".css"}


def _case_insensitive_child(base: Path, parts) -> Path | None:
    """base 配下を parts の順に、大文字小文字違いを吸収して辿る。"""
    current = base
    for part in parts:
        if part in ("", "."):
            continue
        exact = current / part
        if exact.exists():
            current = exact
            continue
        try:
            children = sorted(current.iterdir())
        except OSError:
            return None
        match = next((c for c in children
                      if c.name.lower() == part.lower()), None)
        if match is None:
            return None
        current = match
    return current


def resolve_skin_resource(url_text: str, skin_dirs) -> Path | None:
    """スキン内ローカルファイル（画像/CSS）の実パスを解決する。

    読めるのは skin_dirs（現在のスキン＋板別スキンのフォルダ）
    配下のファイルだけ。外部 URL（http 等）は None、相対パスは
    スキンフォルダ基準、file URI（<SKINPATH/> 置換結果）はその
    まま、ただし最終的にスキンフォルダ外へ出るもの（../ や
    シンボリックリンク経由を含む）は None。
    """
    text = str(url_text or "").strip()
    if not text:
        return None
    windows_drive = re.match(r"^[a-zA-Z]:[\\/]", text)
    if windows_drive:
        candidate = Path(text.split("?")[0].split("#")[0])
    else:
        parsed = urlparse(text)
        scheme = parsed.scheme.lower()
        if scheme and scheme != "file":
            return None
        if scheme == "file":
            if parsed.netloc and parsed.netloc.lower() != "localhost":
                return None  # file://host/... は外部扱い
            raw = unquote(parsed.path)
            if re.match(r"^/[a-zA-Z]:/", raw):
                raw = raw[1:]  # file:///C:/... → C:/...
            candidate = Path(raw)
        else:
            raw = unquote(parsed.path)
            if not raw:
                return None
            candidate = Path(raw.replace("\\", "/"))
    if candidate.suffix.lower() not in _RESOURCE_EXTS:
        return None
    roots: list[Path] = []
    for folder in skin_dirs or []:
        if not folder:
            continue
        try:
            root = Path(folder).expanduser().resolve()
        except OSError:
            continue
        if root not in roots:
            roots.append(root)
    if not roots:
        return None
    candidates = [candidate] if candidate.is_absolute() else \
        [root / candidate for root in roots]
    for cand in candidates:
        try:
            resolved = Path(os.path.normpath(cand)).resolve()
        except OSError:
            continue
        for root in roots:
            try:
                rel = resolved.relative_to(root)
            except ValueError:
                continue
            actual = _case_insensitive_child(root, rel.parts)
            if actual is None:
                continue
            try:
                final = actual.resolve()
            except OSError:
                continue
            # シンボリックリンクでスキンフォルダ外へ出るものは不可
            if not any(final.is_relative_to(r) for r in roots):
                continue
            if final.is_file():
                return final
    return None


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


@lru_cache(maxsize=64)
def apply_markers(text: str, *, my_post: bool = False,
                  reply: bool = False, marked: bool = False) -> str:
    """MYPOST/REPLY/MARK/NOMARK マーカーを条件で出し分ける。

    通常レス（どれでもない）では NOMARK の中身だけを表示し、
    自分/返信/重要の印は出さない。

    テンプレート×印の組み合わせは最大8通りしかないので
    結果をキャッシュする（1000レス描画で毎回正規表現を
    回さない。テンプレート文字列自体がキーになる）。
    """
    shown = {"MYPOST": my_post, "REPLY": reply, "MARK": marked,
             "NOMARK": not (my_post or reply or marked)}

    def repl(m: re.Match) -> str:
        return m.group(2) if shown[m.group(1).upper()] else ""

    text = _MARKER_RE.sub(repl, text)
    return _MARKER_PLAIN_RE.sub(repl, text)



_MESSAGE_PLACEHOLDER_RE = re.compile(
    r"<MESSAGE/>|<MESSAGENOBR/?>", re.IGNORECASE)
_FONT_ATTR_RE = re.compile(
    r"""([\w-]+)\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)""")


def _message_font_wrapper(tmpl: str):
    """<MESSAGE/> 直前の <font ...> の (開始, 終了, 属性文字列)。

    Jane スキンでは Res.html の本文だけ <font face="..."> で
    包み、NewRes.html は素の <MESSAGE/> という作りが多い。
    そのまま描くと通常レスと新着レスで本文フォントが変わる
    （新着だけ Header のフォントになる）ため、揃える材料にする。
    """
    m = _MESSAGE_PLACEHOLDER_RE.search(tmpl or "")
    if m is None:
        return None
    before = tmpl[:m.start()]
    fm = re.search(r"<font\b([^>]*)>\s*$", before, re.IGNORECASE)
    if fm is None:
        return None
    return fm.start(), fm.end(), fm.group(1)


def _font_face_size(attrs: str) -> dict:
    found = {}
    for name, value in _FONT_ATTR_RE.findall(attrs or ""):
        if name.lower() in ("face", "size"):
            found[name.lower()] = value.strip("\"'")
    return found


def unify_new_res_message_font(res: str, new_res: str) -> str:
    """NewRes の本文フォントを Res（通常レス）に揃える。

    Res が <font face/size> で本文を包んでいて NewRes が素なら
    同じ指定を足し、逆に NewRes だけ指定があれば外す。
    color 等フォント以外の属性は NewRes 側のものを残す。
    """
    if not res or not new_res or res == new_res:
        return new_res
    res_wrap = _message_font_wrapper(res)
    desired = _font_face_size(res_wrap[2]) if res_wrap else {}
    new_wrap = _message_font_wrapper(new_res)
    if new_wrap is not None:
        start, end, attrs = new_wrap
        kept = [f'{name}={value}'
                for name, value in _FONT_ATTR_RE.findall(attrs)
                if name.lower() not in ("face", "size")]
        for name in ("face", "size"):
            if name in desired:
                kept.append(f'{name}="{desired[name]}"')
        rebuilt = "<font" + (" " + " ".join(kept) if kept else "") + ">"
        return new_res[:start] + rebuilt + new_res[end:]
    if not desired:
        return new_res
    m = _MESSAGE_PLACEHOLDER_RE.search(new_res)
    if m is None:
        return new_res
    attrs = " ".join(f'{name}="{desired[name]}"'
                     for name in ("face", "size") if name in desired)
    return (new_res[:m.start()] + f"<font {attrs}>"
            + new_res[m.start():m.end()] + "</font>"
            + new_res[m.end():])



# --- 日時色の実効値（ID本体を日時と完全に同じ色にするため） ---
# QTextBrowser は color:inherit を解釈せず、IDリンクが黒に
# 落ちる。既定スキンの日時（銀色グレー __OJ_MUTED__）や
# Jane 系スキンの <font color>・class・style.css の指定を
# 読み取り、IDリンクへ実色で明示する。

def _css_color(declarations: str) -> str:
    """宣言列から color の値を取り出す（rgb() は #rrggbb 化）。"""
    color = ""
    for decl in (declarations or "").split(";"):
        name, sep, value = decl.partition(":")
        if not sep or name.strip().lower() != "color":
            continue
        value = value.strip().removesuffix("!important").strip()
        m = re.fullmatch(
            r"rgb\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)",
            value, re.IGNORECASE)
        if m:
            color = "#%02x%02x%02x" % tuple(
                min(255, int(v)) for v in m.groups())
        elif _COLOR_RE.match(value):
            color = value
    return color


def _strip_at_rules(css: str) -> str:
    """@media / @supports 等の @規則を丸ごと除く。

    QTextBrowser は @media を解釈しないので、中の規則を
    無条件の規則として拾うと、実際には付かない日時色を
    ID本体だけに付けてしまう。入れ子の波括弧まで数えて
    除き、@import 等の ; 終わりの @規則も落とす。
    """
    out = []
    i = 0
    while i < len(css):
        if css[i] == "@" and "".join(out).rstrip()[-1:] \
                not in ("", "}", ";"):
            # 規則の途中にある @ はそのまま残す
            out.append(css[i])
            i += 1
            continue
        if css[i] != "@":
            out.append(css[i])
            i += 1
            continue
        # @規則: ; か { の早い方までが前置き
        j = i
        while j < len(css) and css[j] not in ";{":
            j += 1
        if j >= len(css):
            break
        if css[j] == ";":
            i = j + 1
            continue
        depth = 0
        while j < len(css):
            if css[j] == "{":
                depth += 1
            elif css[j] == "}":
                depth -= 1
                if depth == 0:
                    j += 1
                    break
            j += 1
        i = j
    return "".join(out)


def _parse_css_rules(css: str) -> list[tuple[str, str]]:
    """(セレクタ, color) の並び。color の無い規則は落とす。"""
    css = re.sub(r"/\*.*?\*/", "", css or "", flags=re.DOTALL)
    css = _strip_at_rules(css)
    rules = []
    for selectors, decls in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        color = _css_color(decls)
        if not color:
            continue
        for selector in selectors.split(","):
            selector = selector.strip()
            # @media 等の入れ子・疑似クラス（:hover 等）は
            # 日時の通常色ではないので対象外
            if selector and not selector.startswith("@") \
                    and ":" not in selector:
                rules.append((selector, color))
    return rules


def _compound_matches(compound: str, element: dict) -> bool:
    if compound == "*":
        return True
    pos = 0
    m = re.match(r"[a-zA-Z][\w-]*", compound)
    if m:
        if element["tag"] != m.group(0).lower():
            return False
        pos = m.end()
    rest = compound[pos:]
    if not rest:
        return pos > 0
    for kind, name in re.findall(r"([.#])([\w-]+)", rest):
        if kind == "." and name not in element["classes"]:
            return False
        if kind == "#" and element["id"] != name:
            return False
    # 属性セレクタ等、解釈できない残りがあるものは当てない
    return re.sub(r"[.#][\w-]+", "", rest) == ""


def _selector_specificity(selector: str) -> tuple[int, int, int]:
    return (selector.count("#"), selector.count("."),
            len(re.findall(r"(?:^|[\s>])([a-zA-Z][\w-]*)", selector)))


def _selector_matches(selector: str, stack: list[dict]) -> bool:
    """末尾の複合セレクタが stack[-1] に、祖先指定がその上の
    要素に当たるか。空白は子孫、> は直下の子だけに当てる
    （> を子孫として扱うと、実際には付かない日時色を
    ID本体だけに付けてしまう）。"""
    parts: list[str] = []
    combinators: list[str] = []  # parts[i] と parts[i+1] の間
    for child, part in re.findall(
            r"\s*(>)\s*|\s+|([^\s>]+)", selector or ""):
        if part:
            if parts and len(combinators) < len(parts):
                combinators.append(" ")
            parts.append(part)
        elif child and parts:
            if len(combinators) < len(parts):
                combinators.append(">")
            else:
                combinators[-1] = ">"
    if not parts or not stack:
        return False

    def matches_from(index: int, pos: int) -> bool:
        if pos < 0 or not _compound_matches(parts[index],
                                            stack[pos]):
            return False
        if index == 0:
            return True
        if combinators[index - 1] == ">":
            return matches_from(index - 1, pos - 1)
        return any(matches_from(index - 1, ancestor)
                   for ancestor in range(pos - 1, -1, -1))

    return matches_from(len(parts) - 1, len(stack) - 1)


_TAG_SCAN_RE = re.compile(
    r"<(/?)([a-zA-Z][\w-]*)([^>]*?)(/?)>", re.DOTALL)
_VOID_TAGS = {"br", "img", "hr", "meta", "link", "input"}


def _element_stack_before(template: str) -> list[dict]:
    """<DATE/> を包む要素の並び（外側→内側）。"""
    idx = (template or "").find("<DATE/>")
    before = template[:idx] if idx >= 0 else ""
    # <NUMBER/> 等のプレースホルダは要素ではないので除く
    # （閉じタグの無い要素として祖先に残ると誤判定する）
    before = re.sub(r"<[A-Z][A-Z0-9]*/>", "", before)
    stack: list[dict] = []
    for closing, tag, attrs, self_closing in \
            _TAG_SCAN_RE.findall(before):
        tag = tag.lower()
        if closing:
            for i in range(len(stack) - 1, -1, -1):
                if stack[i]["tag"] == tag:
                    del stack[i:]
                    break
            continue
        attr = {name.lower(): value.strip("\"'")
                for name, value in _FONT_ATTR_RE.findall(attrs)}
        element = {
            "tag": tag,
            "classes": attr.get("class", "").split(),
            "id": attr.get("id", ""),
            "style": attr.get("style", ""),
            "color": attr.get("color", "") or attr.get("text", ""),
        }
        if self_closing or tag in _VOID_TAGS:
            continue
        stack.append(element)
    return stack


class Skin:
    def __init__(self, folder: str | Path, theme: str = "light"):
        # 既定スキンの色トークンを解決するテーマ。Jane 系
        # スキン（トークン無し）では表示に影響しない
        self.theme = sanitize_theme(theme)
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
        self._skinpath_uri: str | None = None
        self._normalize_templates()

    def set_theme(self, theme: str) -> bool:
        """色トークン解決用テーマを切り替える。変わったら True。"""
        theme = sanitize_theme(theme)
        changed = theme != self.theme
        self.theme = theme
        return changed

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
        # 新着レスだけ本文フォントが変わらないよう Res に揃える
        self.new_res = unify_new_res_message_font(
            self.res, self.new_res)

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

    @property
    def skinpath_uri(self) -> str:
        """<SKINPATH/> の置換先。file URI（末尾 / 付き）。

        生パスだと <img src="C:\\...\\img.png"> の形になって
        QTextBrowser が読めない。末尾に / を付けることで
        <SKINPATH/>img.png と <SKINPATH/>/img.png の両方に対応
        する（後者は // になるが解決側で正規化する）。
        """
        # フォルダは生成後に変わらないので1回だけ解決する。
        # resolve() は stat を伴い、レスごとに呼ぶと
        # 1000レス描画の半分近くを占めていた
        cached = getattr(self, "_skinpath_uri", None)
        if cached is not None:
            return cached
        try:
            uri = self.folder.resolve().as_uri()
        except (OSError, ValueError):
            uri = Path(self.folder).absolute().as_uri()
        self._skinpath_uri = uri.rstrip("/") + "/"
        return self._skinpath_uri

    def base_colors(self) -> tuple[str, str]:
        """attrib.ini の (背景色, 基本文字色)。無ければ空文字。

        背景だけあって基本文字色が無いときは、暗い背景なら白、
        明るい背景なら黒を補う（白地に白文字等で読めなく
        ならないように）。
        """
        # レスごとに呼ばれる。css 全体の "__OJ_" 走査を
        # 毎回やらないよう、材料が同じ間は結果を使い回す
        cache_key = (self.theme, self.background,
                     self.attribs.get(0, ("", 0))[0], self.css)
        cached = getattr(self, "_base_colors_cache", None)
        if cached is not None and cached[0] == cache_key:
            return cached[1]
        background = self.background or ""
        base = self.attribs.get(0, ("", 0))[0]
        if "__OJ_" in (self.css or ""):
            # 既定スキン等、色トークンを使うスキンはテーマの
            # 背景・文字色をビューポート／body 属性／ポップ
            # アップ枠にも当て、余白だけ別色にならないように
            palette = THEME_CSS_PALETTES[self.theme]
            background = background or palette["BG"]
            base = base or palette["TEXT"]
        if background and not base:
            r = int(background[1:3], 16)
            g = int(background[3:5], 16)
            b = int(background[5:7], 16)
            base = "#ffffff" if (r * 299 + g * 587 + b * 114) \
                / 1000 < 128 else "#000000"
        result = (background, base)
        self._base_colors_cache = (cache_key, result)
        return result

    def effective_background(self, override: str = "") -> str:
        """単発IDグレー等の明暗判定に使う実効背景色。

        override（色・フォント設定の背景上書き／ヒント背景）が
        最優先。次に attrib.ini・テーマトークンの背景、Jane 系
        スキンの CSS／Header の background 指定、どれも無ければ
        アプリテーマの背景（色指定の無いスキンはテーマの
        ビューポート色で描かれるため、ダークでは暗い地になる）。
        """
        if override and _COLOR_RE.match(override):
            return override
        background, _base = self.base_colors()
        if background:
            return background
        # css+header の連結と正規表現走査をレスごとに
        # 繰り返さない（材料が同じ間は結果を使い回す）
        cache_key = (self.theme, self.css, self.header)
        cached = getattr(self, "_effective_bg_cache", None)
        if cached is not None and cached[0] == cache_key:
            return cached[1]
        m = re.search(
            r"background(?:-color)?\s*:\s*(#[0-9a-fA-F]{3,6})\b",
            (self.css or "") + (self.header or ""))
        result = m.group(1) if m else \
            THEME_CSS_PALETTES[self.theme]["BG"]
        self._effective_bg_cache = (cache_key, result)
        return result


    def _date_css_rules(self) -> list[tuple[str, str, str]]:
        """日時色判定用の CSS 規則（Header の style → style.css）。

        (セレクタ, color, 出所) の並び。出所は "header" /
        "style"。描画時は style.css を含む style ブロックが
        Header の <style> より後（</head> 直前）へ差し込まれる
        ため、同順位の規則では style.css 側が勝つ。並びを
        逆にすると ID本体だけ Header 側の色になる。
        既定スキンの色トークンはテーマ実色へ解決してから読む。
        テーマ・attrib 色が変われば作り直す。
        """
        background, base = self.base_colors()
        key = (self.theme, background, base, self.css, self.header)
        cached = getattr(self, "_date_css_cache", None)
        if cached is not None and cached[0] == key:
            return cached[1]
        css = resolve_theme_css(self.css or "", self.theme,
                                background, base)
        header_styles = "\n".join(re.findall(
            r"<style[^>]*>(.*?)</style>", self.header or "",
            flags=re.DOTALL | re.IGNORECASE))
        rules = [(selector, color, "header")
                 for selector, color
                 in _parse_css_rules(header_styles)]
        rules += [(selector, color, "style")
                  for selector, color in _parse_css_rules(css)]
        self._date_css_cache = (key, rules)
        return rules

    def _header_ancestor_elements(self) -> list[dict]:
        """Header.html の html / body 要素（祖先判定用）。

        <body class="dark"> のような指定があると
        .dark .date 等の規則が日時に効くため、テンプレート
        内の要素だけでなく祖先として数える。html / body
        自体の色は date_color の継承順で別に扱う。
        """
        elements = []
        for tag, pattern in (
                ("html", re.compile(r"<html([^>]*)>",
                                    re.IGNORECASE)),
                ("body", _BODY_OPEN_RE)):
            m = pattern.search(self.header or "")
            if not m:
                continue
            attr = {name.lower(): value.strip("\"'")
                    for name, value
                    in _FONT_ATTR_RE.findall(m.group(1))}
            elements.append({
                "tag": tag,
                "classes": attr.get("class", "").split(),
                "id": attr.get("id", ""),
                "style": attr.get("style", ""),
                "color": attr.get("color", "")
                or attr.get("text", ""),
            })
        return elements

    def date_color(self, template: str,
                   foreground_override: str = "") -> str:
        """テンプレートで <DATE/> が描かれる実効色。

        ID本体・回数表示を投稿日日時と完全に同じ色にするため、
        <DATE/> を包む要素のインライン style・<font color>・
        class 等への CSS 指定を内側から辿る。指定が無ければ
        ポップアップのヒント文字色（foreground_override）、
        style.css の body 指定（attrib 基本色の body 指定より
        後ろに差し込まれる）、attrib.ini の基本文字色、
        Header の body 指定、テーマ文字色の順に、日時が
        継承するはずの色へ落とす。
        """
        cache = getattr(self, "_date_color_cache", None)
        if cache is None:
            cache = self._date_color_cache = {}
        key = (template, foreground_override, self.theme,
               self.base_colors(), self.css, self.header)
        if key in cache:
            return cache[key]
        rules = self._date_css_rules()
        header_stack = self._header_ancestor_elements()
        stack = header_stack + _element_stack_before(template)
        color = ""
        # テンプレート内の要素だけを内側から辿る（html / body
        # は祖先判定には使うが、色の継承順は下で別に扱う）
        for i in range(len(stack) - 1, len(header_stack) - 1, -1):
            element = stack[i]
            color = _css_color(element["style"])
            if not color and element["color"] \
                    and _COLOR_RE.match(element["color"]):
                color = element["color"]
            if not color:
                matched = [(_selector_specificity(selector), order,
                            rule_color)
                           for order, (selector, rule_color, _src)
                           in enumerate(rules)
                           if _selector_matches(selector, stack[:i + 1])]
                if matched:
                    color = max(matched)[2]
            if color:
                break
        if not color and foreground_override \
                and _COLOR_RE.match(foreground_override):
            color = foreground_override
        # html / body への指定（継承）。body が無ければ暗黙の
        # body を補う。内側（body）の指定が外側（html）より
        # 優先され、同順位では後の規則が勝つ
        fallback_stack = list(header_stack)
        if not any(e["tag"] == "body" for e in fallback_stack):
            fallback_stack.append(
                {"tag": "body", "classes": [], "id": "",
                 "style": "", "color": ""})
        if not any(e["tag"] == "html" for e in fallback_stack):
            fallback_stack.insert(
                0, {"tag": "html", "classes": [], "id": "",
                    "style": "", "color": ""})

        def inherited_rule_color(source: str) -> str:
            for level in range(len(fallback_stack) - 1, -1, -1):
                matched = [
                    (_selector_specificity(selector), order,
                     rule_color)
                    for order, (selector, rule_color, src)
                    in enumerate(rules)
                    if src == source and _selector_matches(
                        selector, fallback_stack[:level + 1])]
                if matched:
                    return max(matched)[2]
            return ""

        def element_color(tag: str) -> str:
            for element in fallback_stack:
                if element["tag"] != tag:
                    continue
                inline = _css_color(element["style"])
                if inline:
                    return inline
                if element["color"] \
                        and _COLOR_RE.match(element["color"]):
                    return element["color"]
            return ""

        if not color:
            # body のインライン style は style.css の body
            # 規則や attrib 基本色より優先される
            body_inline = ""
            for element in fallback_stack:
                if element["tag"] == "body":
                    body_inline = _css_color(element["style"])
            color = body_inline or inherited_rule_color("style")
        if not color:
            _background, base = self.base_colors()
            color = base
        if not color:
            color = inherited_rule_color("header")
        if not color:
            color = element_color("body")
        if not color:
            color = element_color("html")
        if not color:
            color = THEME_CSS_PALETTES[self.theme]["TEXT"]
        if len(cache) > 32:
            cache.clear()
        cache[key] = color
        return color

    def popup_wrap(self, fragment: str,
                   compact: bool = False,
                   compact_font_size: int = ID_POPUP_MAX_FONT_SIZE) -> str:
        """ポップアップHTMLへスキンの背景色・基本文字色を付ける。

        色トークンを使うスキン（既定スキン）では style.css も
        含める。ポップアップは QLabel 描画で文書側の <style> が
        無いため、含めないと PopupRes.html のクラス指定が
        一切効かず本表示と見た目が食い違う。トークンの無い
        Jane 系スキンでは従来通り CSS を含めない（body 規則等で
        ポップアップが崩れるのを避ける）。
        """
        background, base = self.base_colors()
        rules = []
        if background:
            rules.append(f"background-color:{background}")
        if base:
            rules.append(f"color:{base}")
        style = ""
        if "__OJ_" in (self.css or ""):
            css = resolve_theme_css(
                self.css, self.theme, background, base)
            style = "<style>" + css + "</style>"
        if compact:
            # レス系ポップアップ専用に余白と行間を詰める。
            # 本表示の .res は変えない。既定
            # スキンだけでなく Jane 系スキン（dt/dd 等）にも
            # 当てる。当てないと dt/dd の既定余白で1レスが
            # 高くなり、最大7レスが高さ上限に収まらず件数が
            # 減ってしまう（2026-12-22 実機報告）。色は触らない
            # 自動縮小の下限は11px（popupsize と揃える）。
            # 縮めるほど行間も詰め、7レスが最初から収まる
            # ようにする（JaneXeno式。スクロール頼みにしない）
            csize = max(
                ID_POPUP_MIN_FONT_SIZE,
                min(ID_POPUP_MAX_FONT_SIZE,
                    int(compact_font_size
                        or ID_POPUP_MAX_FONT_SIZE)))
            shrink = ID_POPUP_MAX_FONT_SIZE - csize
            line = 1.3 - shrink * 0.03
            head_line = 1.25 - shrink * 0.03
            # 本文サイズはクラス・要素の両方へ明示する。
            # 既定スキンの .res-body サイズや Jane 系の
            # dt/dd 既定に引きずられると、スレ欄フォントが
            # 大きい環境で7レスが領域に収まらない
            compact_css = (
                f".res.popup{{padding:2px 5px 3px 5px;"
                f"font-size:{csize}px;line-height:{line:g}}}"
                f".res{{margin:0;padding:2px 5px 3px 5px;"
                f"font-size:{csize}px;line-height:{line:g}}}"
                f".res-head{{font-size:{csize - 1}px;"
                f"line-height:{head_line:g};margin:0}}"
                f".res-body{{font-size:{csize}px;"
                f"line-height:{line:g};margin:0}}"
                f"dt{{margin:0;font-size:{csize - 1}px;"
                f"line-height:{head_line:g}}}"
                f"dd{{margin:0 0 3px 14px;font-size:{csize}px;"
                f"line-height:{line:g}}}"
                "dl{margin:0}"
                f"div{{margin:0;font-size:{csize}px;"
                f"line-height:{line:g}}}"
                f"p{{margin:0;font-size:{csize}px;"
                f"line-height:{line:g}}}")
            if style:
                style = style.replace(
                    "</style>", compact_css + "</style>", 1)
            else:
                style = "<style>" + compact_css + "</style>"
        if compact:
            rules.append("line-height:1.35")
        if not rules and not style:
            return fragment
        padding = "3px 5px" if compact else "6px"
        return (style
                + f'<div style="{";".join(rules)};padding:{padding}">'
                f"{fragment}</div>")

    def popup_stylesheet(self, compact: bool = False) -> str:
        """ポップアップ用 QLabel のスタイルシート。

        背景色・基本文字色が無ければ空文字（既定のツールチップ
        配色に戻す）。本文側の popup_wrap と合わせて、暗い背景
        スキンで白地に白文字等にならないようにする。
        """
        background, base = self.base_colors()
        if not background and not base:
            return ""
        rules = []
        if background:
            rules.append(f"background:{background}")
        if base:
            rules.append(f"color:{base}")
        border = (THEME_CSS_PALETTES[self.theme]["BORDER"]
                  if "__OJ_" in (self.css or "") else "#888888")
        rules.append(f"border:1px solid {border}")
        rules.append("padding:3px 5px" if compact else "padding:6px")
        return ";".join(rules) + ";"

    def _style_block(self) -> str:
        """style.css と attrib.ini の背景色・基本文字色の style。"""
        background, base = self.base_colors()
        rules = []
        if background:
            rules.append(f"background-color:{background}")
        if base:
            rules.append(f"color:{base}")
        css = resolve_theme_css(self.css or "", self.theme,
                                background, base)
        if rules:
            css = "body{" + ";".join(rules) + "}" + css
        return f"<style>{css}</style>" if css else ""

    def _common(self, text: str, thread: Thread, total: int) -> str:
        """Header/BookMark/NewMark 共通キーワードを置換する。"""
        text = text.replace("<THREADNAME/>", html.escape(thread.title))
        text = text.replace("<THREADURL/>", thread.thread_url)
        text = text.replace("<GETRESCOUNT/>", str(total))
        text = text.replace("<SKINPATH/>", self.skinpath_uri)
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
                      marked_numbers=None,
                      anchor_counts: dict | None = None,
                      anchor_color_rules: list | None = None,
                      link_color: str = "",
                      id_base_color: str = "",
                      background_override: str = "",
                      collapsed_numbers=None,
                      date_font_family: str = "",
                      date_font_size: int = 0) -> str:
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
        self._id_color_rules = _rules_tuple(id_color_rules)
        self._id_counts = dict(id_counts) if id_counts is not None \
            else count_ids(thread.res_list)
        self._id_ordinals = id_ordinals or {}
        # 被アンカー色分け。数は人気レス抽出と同じ anchor_counts
        # （表示絞り込み前の全レスで数えたもの）を渡すこと。
        # background_override は色・フォント設定のスレビュー背景
        # 上書きで、白番号チップ判定の実背景に使う
        self._anchor_counts = dict(anchor_counts) \
            if anchor_counts is not None else {}
        self._anchor_color_rules = _rules_tuple(
            anchor_color_rules)
        self._link_color = link_color or ""
        self._id_base_color = id_base_color or ""
        self._background_override = background_override or ""
        # 投稿日時・ID欄の設定フォント（未指定は従来通り）
        self._date_font_family = date_font_family or ""
        self._date_font_size = date_font_size or 0
        # MYPOST/REPLY/MARK マーカー判定用（自分/返信/重要レス）。
        # 未指定なら通常レス扱いで NOMARK の中身だけ出す
        self._my_posts = set(my_post_numbers or ())
        self._replies = set(reply_numbers or ())
        self._marked = set(marked_numbers or ())
        bookmark = self._common(self.bookmark, thread, total)
        new_mark = self._common(self.new_mark, thread, total)
        parts: list[str] = []
        header = self._common(self.header, thread, total)
        # </head> が無い Header.html（Jane 系に多い）でも
        # <head> を作って style を入れる。背景色・基本文字色は
        # CSS だけでは Qt の body に効かないため bgcolor / text
        # 属性でも付ける
        header = inject_style_block(header, self._style_block())
        background, base = self.base_colors()
        header = apply_body_colors(header, background, base)
        parts.append(header)
        if view_mode in ("outline", "tree"):
            from .tree import tree_rows
            mark_shown = False
            # アウトライン=返信インデントのみ、ツリー=罫線ガイド＋
            # 折りたたみ（Jane式）。どちらも親→子の深さ優先順。
            # 折りたたみはツリーだけの状態。アウトラインに渡すと
            # ▼▶も注記も無いまま子孫が消えて戻せなくなる
            rows = tree_rows(
                    thread.res_list,
                    set(collapsed_numbers or ())
                    if view_mode == "tree" else set())
            # しおり先レスが抽出・透明あぼーんで表示に無いとき
            # 無言で消さない。表示順で境界（しおりより後の
            # 最初の表示レスの前、無ければ末尾）に挟む。
            # 折りたたみの中にある場合は注記が出るので挟まない
            bookmark_in_collapsed = any(
                row["collapsed"] and bookmark_at is not None
                and bookmark_at in row["descendant_numbers"]
                for row in rows)
            bookmark_exact_visible = bookmark_at is not None \
                and any(row["res"].number == bookmark_at
                        for row in rows)
            bookmark_shown = bookmark_at is None or \
                bookmark_in_collapsed
            for row in rows:
                res, depth = row["res"], row["depth"]
                if (not mark_shown and new_from is not None
                        and res.number >= new_from):
                    parts.append(new_mark)
                    mark_shown = True
                tmpl = self.new_res if (new_from is not None
                                        and res.number >= new_from) \
                    else self.res
                rendered = self._render_res(
                    tmpl, res, body_html.get(res.number, ""))
                if view_mode == "tree":
                    toggle = ""
                    if row["children"]:
                        mark = "▶" if row["collapsed"] else "▼"
                        toggle = (
                            f'<a href="treetoggle:{res.number}" '
                            f'style="text-decoration:none">{mark}</a> ')
                    # 折りたたみの中に新着・既読境界が隠れていたら
                    # 分かるようにする（新着／既読マークもその分は
                    # 出ないため）
                    has_new = (new_from is not None
                               and row["max_descendant"] >= new_from)
                    has_bookmark = (
                        bookmark_at is not None
                        and bookmark_at in row["descendant_numbers"])
                    extra = ("・新着あり" if has_new else "") + \
                        ("・しおり（ここまで読んだ）含む" if has_bookmark else "")
                    muted = (THEME_CSS_PALETTES[self.theme]["MUTED"]
                             if "__OJ_" in (self.css or "")
                             else "#888888")
                    note = (f' <span style="color:{muted}">'
                            f'（返信{row["descendants"]}件を'
                            f'折りたたみ中{extra}）</span>'
                            if row["collapsed"] else "")
                    guide = row["guide"]
                    rendered = (
                        '<table cellspacing="0" cellpadding="0"><tr>'
                        f'<td valign="top" style="white-space:nowrap;'
                        f'color:{muted};font-family:monospace">'
                        f'{guide}{toggle}</td>'
                        f'<td valign="top">{rendered}{note}</td>'
                        '</tr></table>')
                else:
                    indent = depth * 24
                    guide = (THEME_CSS_PALETTES[self.theme]["BORDER"]
                             if "__OJ_" in (self.css or "")
                             else "#cccccc")
                    border = (f'border-left:2px solid {guide};'
                              'padding-left:8px' if depth else '')
                    rendered = (f'<div style="margin-left:{indent}px;'
                                f'{border}">{rendered}</div>')
                if not bookmark_shown \
                        and not bookmark_exact_visible \
                        and res.number > bookmark_at:
                    # 境界を越えた。直前の表示レスの後＝ここ
                    parts.append(bookmark)
                    bookmark_shown = True
                parts.append(rendered)
                if bookmark_at is not None \
                        and res.number == bookmark_at:
                    parts.append(bookmark)
                    bookmark_shown = True
            if not bookmark_shown:
                parts.append(bookmark)
            parts.append("</body></html>")
            return "".join(parts)
        # 新着区切り・しおりは、境目のレス自体が抽出・透明
        # あぼーんで表示に無くても境界位置に出す（ツリー表示
        # と同じ扱い。無言で消えると読んだ境界が分からない）
        mark_shown = new_from is None
        bookmark_shown = bookmark_at is None
        for res in thread.res_list:
            if not bookmark_shown and res.number > bookmark_at:
                parts.append(bookmark)
                bookmark_shown = True
            if not mark_shown and res.number >= new_from:
                parts.append(new_mark)
                mark_shown = True
            tmpl = self.new_res if (new_from is not None
                                    and res.number >= new_from) else self.res
            parts.append(self._render_res(tmpl, res,
                                          body_html.get(res.number, "")))
            if bookmark_at is not None and res.number == bookmark_at:
                parts.append(bookmark)
                bookmark_shown = True
        if not bookmark_shown:
            parts.append(bookmark)
        parts.append("</body></html>")
        return "".join(parts)

    def render_popup_res(self, res: Res, body_html: str, *,
                         id_color_rules: list | None = None,
                         id_counts: dict | None = None,
                         id_ordinals: dict | None = None,
                         anchor_counts: dict | None = None,
                         anchor_color_rules: list | None = None,
                         link_color: str = "",
                         id_base_color: str = "",
                         my_post: bool = False, reply: bool = False,
                         marked: bool = False,
                         background_override: str = "",
                         foreground_override: str = "",
                         date_font_family: str = "",
                         date_font_size: int = 0) -> str:
        """1レスを PopupRes.html テンプレートで描く（包み無し）。

        ID色分けと [何回目/総数] は呼び出し側がスレ全体で数えた
        id_counts / id_ordinals を渡すこと。背景はポップアップ
        自体のもの（スキン背景／ヒント背景）で判定し、本表示の
        背景上書き（render_thread が控えた値）は引き継がない。
        """
        return self._render_res(
            self.popup_res, res, body_html,
            id_color_rules=id_color_rules, id_counts=id_counts,
            id_ordinals=id_ordinals, anchor_counts=anchor_counts,
            anchor_color_rules=anchor_color_rules,
            link_color=link_color, id_base_color=id_base_color,
            my_post=my_post, reply=reply, marked=marked,
            background_override=background_override,
            foreground_override=foreground_override,
            date_font_family=date_font_family,
            date_font_size=date_font_size)

    def render_popup(self, res: Res, body_html: str, *,
                     id_color_rules: list | None = None,
                     id_counts: dict | None = None,
                     id_ordinals: dict | None = None,
                     anchor_counts: dict | None = None,
                     anchor_color_rules: list | None = None,
                     link_color: str = "",
                     id_base_color: str = "",
                     my_post: bool = False, reply: bool = False,
                     marked: bool = False,
                     background_override: str = "",
                     foreground_override: str = "",
                     date_font_family: str = "",
                     date_font_size: int = 0,
                     compact: bool = False,
                     compact_font_size: int = ID_POPUP_MAX_FONT_SIZE) -> str:
        """アンカー/数字キー用ポップアップHTML。

        PopupRes.html で描き、スキンの背景色・基本文字色を付ける。
        NGあぼーんの判定は呼び出し側（伏せる場合は本文を渡さない）。
        """
        return self.popup_wrap(self.render_popup_res(
            res, body_html, id_color_rules=id_color_rules,
            id_counts=id_counts, id_ordinals=id_ordinals,
            anchor_counts=anchor_counts,
            anchor_color_rules=anchor_color_rules,
            link_color=link_color, id_base_color=id_base_color,
            my_post=my_post, reply=reply, marked=marked,
            background_override=background_override,
            foreground_override=foreground_override,
            date_font_family=date_font_family,
            date_font_size=date_font_size),
            compact=compact, compact_font_size=compact_font_size)

    def _render_res(self, tmpl: str, res: Res, body_html: str, *,
                    id_color_rules: list | None = None,
                    id_counts: dict | None = None,
                    id_ordinals: dict | None = None,
                    anchor_counts: dict | None = None,
                    anchor_color_rules: list | None = None,
                    link_color: str | None = None,
                    id_base_color: str | None = None,
                    my_post: bool | None = None,
                    reply: bool | None = None,
                    marked: bool | None = None,
                    background_override: str | None = None,
                    foreground_override: str = "",
                    date_font_family: str | None = None,
                    date_font_size: int | None = None) -> str:
        name = name_to_html(res.name)
        mail = html.escape(res.mail)
        link = link_color if link_color is not None \
            else getattr(self, "_link_color", "")
        link_style = f' style="color:{link}"' \
            if link and _COLOR_RE.match(link) else ""
        if res.mail and not res.is_sage:
            mailname = (f'<a href="mailto:{mail}"{link_style}>'
                        f"{name}</a>")
        else:
            mailname = name
        sage_mark = "sage" if res.is_sage else ""
        # ポップアップは単体描画なので判定を引数で受け、本表示
        # （render_thread が控えた集合）と食い違わせない。
        # 日時色もマーカー適用後のテンプレートで判定する
        # （MYPOST 等で出し分ける <font color> ラッパーを、
        # 出ていないレスでも ID本体の色に使わないため）
        marked_tmpl = apply_markers(
            tmpl,
            my_post=(res.number in getattr(self, "_my_posts", ())
                     if my_post is None else my_post),
            reply=(res.number in getattr(self, "_replies", ())
                   if reply is None else reply),
            marked=(res.number in getattr(self, "_marked", ())
                    if marked is None else marked))
        out = marked_tmpl
        # 被アンカー色分けでレス番号を色付けする（人気レス抽出と
        # 同じ数え方の anchor_counts を使う）。被アンカーが無い
        # 番号リンクはリンク色設定があればそちら。
        a_counts = anchor_counts if anchor_counts is not None \
            else getattr(self, "_anchor_counts", {})
        a_rules = anchor_color_rules \
            if anchor_color_rules is not None \
            else getattr(self, "_anchor_color_rules", [])
        a_count = a_counts.get(res.number, 0)
        num_color = anchor_color_for(a_count, a_rules)
        # background_override=None は本表示（render_thread が
        # 控えた背景上書き）。ポップアップは "" かヒント背景を
        # 明示し、本表示の上書きに引きずられない
        background = self.effective_background(
            getattr(self, "_background_override", "")
            if background_override is None else background_override)
        num_style = number_style(num_color, background)
        title_attr = f' title="被アンカー{a_count}件"' if a_count else ""
        if num_style:
            plain = (f'<a href="resnum:{res.number}" '
                     f'style="{num_style}"{title_attr}>'
                     f"{res.number}</a>")
            number_html = (
                f'<a name="res{res.number}" href="resnum:{res.number}"'
                f' style="{num_style}"{title_attr}>{res.number}</a>')
        else:
            plain = (
                f'<a href="resnum:{res.number}"'
                f"{link_style}{title_attr}>{res.number}</a>")
            number_html = (
                f'<a name="res{res.number}" href="resnum:{res.number}"'
                f"{link_style}{title_attr}>{res.number}</a>")
        # id="res<PLAINNUMBER/>" のような属性内の置換は素の数字の
        # ままにする（span を入れると属性が壊れる）
        if "<PLAINNUMBER/>" in out:
            out = _PLAINNUMBER_RE.sub(
                lambda m: (m.group(1) + str(res.number))
                if m.group(1) else plain, out)
        out = out.replace("<NUMBER/>", number_html)
        out = out.replace("<MAILNAME/>", mailname)
        out = out.replace("<NAME/>", name)
        out = out.replace("<SAGEONLY/>", mail if res.is_sage else "")
        out = out.replace("<SAGE/>", sage_mark)
        out = out.replace("<MAIL/>", mail)
        counts = id_counts if id_counts is not None \
            else getattr(self, "_id_counts", {})
        rules = id_color_rules if id_color_rules is not None \
            else getattr(self, "_id_color_rules", [])
        ordinals = id_ordinals if id_ordinals is not None \
            else getattr(self, "_id_ordinals", {})
        base = id_base_color if id_base_color is not None \
            else getattr(self, "_id_base_color", "")
        date_text = colorize_date(
            res.date_id, counts, rules,
            ordinal=ordinals.get(res.number), base_color=base or "",
            single_color=single_id_color(background),
            date_color=self.date_color(marked_tmpl, foreground_override))
        # 日時・ID欄の設定フォント。ポップアップは引数、本表示は
        # render_thread が控えた値（未指定は従来通り）
        out = out.replace("<DATE/>", wrap_date_font(
            date_text,
            getattr(self, "_date_font_family", "")
            if date_font_family is None else date_font_family,
            getattr(self, "_date_font_size", 0)
            if date_font_size is None else date_font_size))
        out = out.replace("<SKINPATH/>", self.skinpath_uri)
        # 一行スキンは <MESSAGENOBR>（スラッシュ無し）表記もある。
        # プレースホルダが無い通常スキンでは本文全体への
        # 正規表現置換をレスごとにやらない
        if "<MESSAGENOBR" in out:
            nobr = re.sub(r"<br\s*/?>", " ", body_html, flags=re.I)
            out = out.replace("<MESSAGENOBR/>", nobr)
            out = out.replace("<MESSAGENOBR>", nobr)
        out = out.replace("<MESSAGE/>", body_html)
        # 「このレスを全部選択」の境界マーカー（文字なしの
        # 空アンカー）。表示・コピー・検索には出ず、選択範囲
        # の開始／終了だけを示す。本表示・ポップアップ共通
        from .resselect import RES_END_MARKER, RES_START_MARKER
        return (RES_START_MARKER.format(number=res.number) + out
                + RES_END_MARKER.format(number=res.number))


def load_custom_skins(folder: str | Path,
                      theme: str = "light") -> dict[str, "Skin"]:
    """CustomSkin.ini（板別スキン）を読み込む。

    [スキンの名前]
    Header=... / Res=... / NewRes=... / PopupRes=... /
    NewMark=... / BookMark=...（各1行、無い項目は既定スキン）
    """
    import configparser
    folder = Path(folder)
    # customskin.ini / CUSTOMSKIN.INI 等の大文字小文字違いも拾う
    ini = None
    try:
        ini = next((child for child in sorted(folder.iterdir())
                    if child.is_file()
                    and child.name.lower() == "customskin.ini"), None)
    except OSError:
        ini = None
    if ini is None:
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
    base = Skin(folder, theme=theme)
    for section in parser.sections():
        skin = Skin(folder, theme=theme)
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
