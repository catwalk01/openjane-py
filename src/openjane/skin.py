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

    def render_thread(self, thread: Thread, body_html: dict[int, str],
                      new_from: int | None = None,
                      bookmark_at: int | None = None,
                      view_mode: str = "normal") -> str:
        """スレッド全体を1枚のHTMLにする。

        body_html: レス番号 → 整形済み本文HTML（render.py が作る）
        new_from: この番号以降を NewRes.html で描く（新着レス）。
                  境目に NewMark.html を挟む。
        bookmark_at: この番号のレスの後に BookMark.html を挟む。
        """
        parts: list[str] = []
        header = self.header.replace("<THREADNAME/>",
                                     html.escape(thread.title))
        header = header.replace("<THREADURL/>", thread.thread_url)
        header = header.replace("<GETRESCOUNT/>",
                                str(len(thread.res_list)))
        header = header.replace("<SKINPATH/>", str(self.folder))
        if self.css and "</head>" in header:
            header = header.replace(
                "</head>", f"<style>{self.css}</style></head>", 1)
        parts.append(header)
        if view_mode in ("outline", "tree"):
            from .tree import tree_order
            for res, depth in tree_order(thread.res_list):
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
            parts.append("</body></html>")
            return "".join(parts)
        for res in thread.res_list:
            if new_from is not None and res.number == new_from:
                parts.append(self.new_mark)
            tmpl = self.new_res if (new_from is not None
                                    and res.number >= new_from) else self.res
            parts.append(self._render_res(tmpl, res,
                                          body_html.get(res.number, "")))
            if bookmark_at is not None and res.number == bookmark_at:
                parts.append(self.bookmark)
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
        out = out.replace("<DATE/>", html.escape(res.date_id))
        out = out.replace("<SKINPATH/>", str(self.folder))
        out = out.replace(
            "<MESSAGENOBR/>",
            re.sub(r"<br\s*/?>", " ", body_html, flags=re.I))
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
