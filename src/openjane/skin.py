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


class Skin:
    def __init__(self, folder: str | Path):
        self.folder = Path(folder)
        self.header = self._read("Header.html")
        self.res = self._read("Res.html")
        self.new_res = self._read("NewRes.html") or self.res
        self.popup_res = self._read("PopupRes.html") or self.res
        # BookMark.html: 「ここまで読んだ」しおり / NewMark.html: 新着区切り
        self.bookmark = self._read("BookMark.html") or \
            '<div class="bookmark">ここまで読んだ</div>'
        self.new_mark = self._read("NewMark.html") or \
            '<div class="new-mark-line">新着レス</div>'
        self.css = self._read("style.css")

    def _read(self, name: str) -> str:
        p = self.folder / name
        if not p.exists():
            return ""
        raw = p.read_bytes()
        for enc in ("utf-8", "cp932"):
            try:
                return raw.decode(enc)
            except UnicodeDecodeError:
                continue
        return raw.decode("utf-8", errors="replace")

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
                      id_ordinals: dict | None = None) -> str:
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
        bookmark = self._common(self.bookmark, thread, total)
        new_mark = self._common(self.new_mark, thread, total)
        parts: list[str] = []
        header = self._common(self.header, thread, total)
        if self.css and "</head>" in header:
            header = header.replace(
                "</head>", f"<style>{self.css}</style></head>", 1)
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
        out = tmpl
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
        skins[section] = skin
    return skins
