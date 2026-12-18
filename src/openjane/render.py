"""レス本文の整形 — アンカー・URL・絵文字。

絵文字の扱い:
- dat 本文中の数値文字参照（&#x1F600; / &#128512;）を Unicode 絵文字へ復元する
- そのまま HTML に流し、カラー絵文字フォントで描画する（スキンの CSS で指定）
- 旧 Jane のように画像へ置換しないので、拡大・コピー・検索がそのまま効く
"""

from __future__ import annotations

import html
import re
from html.entities import html5 as _HTML5_ENTITIES

from .video import (classify_video_url, video_thumbnail_resource,
                    video_title, video_urls, youtube_thumbnail_url)

_NCR_RE = re.compile(r"&#(x[0-9a-fA-F]+|\d+);?")
# 数値文字参照はセミコロン無し（&#127994）も5chのdatに現れる。
# 名前付き実体参照（&quot; 等）はセミコロン付きだけを対象にする。
_ENTITY_RE = re.compile(
    r"&(?:#(x[0-9a-fA-F]+|\d+);?|([a-zA-Z][a-zA-Z0-9]+);)")
_ANCHOR_RE = re.compile(r"&gt;&gt;(\d+(?:-\d+)?)")
# sssp:// は BE アイコン用スキーム（例 sssp://img.5ch.io/ico/4ou.gif）。
# 実体は https で取れるので、リンク先・取得先は https に読み替える。
_URL_RE = re.compile(r"(?:https?|sssp)://[^\s<>\"]+", re.IGNORECASE)
_IMAGE_URL_RE = re.compile(
    r"(?:https?|sssp)://[^\s<>\"]+\.(?:jpe?g|png|gif|webp)"
    r"(?:\?[^\s<>\"]*)?",
    re.IGNORECASE)


def https_url(url: str) -> str:
    """sssp:// を https:// に読み替える（それ以外はそのまま）。"""
    if url.lower().startswith("sssp://"):
        return "https://" + url[len("sssp://"):]
    return url


def is_be_icon_url(url: str) -> bool:
    """BE アイコン（sssp:// の画像URL）かどうか。"""
    return url.lower().startswith("sssp://") and \
        _IMAGE_URL_RE.fullmatch(url) is not None


def image_urls(body: str) -> list[str]:
    """本文中の画像URLを抜き出す（サムネイル取得用）。

    BE アイコンの sssp:// は取得できる https:// に読み替えて返す。
    """
    return [https_url(u)
            for u in _IMAGE_URL_RE.findall(decode_entities(body))]


def has_image_or_video(body: str) -> bool:
    """本文に画像・動画URLを含むか（画像・動画レス抽出用）。

    画像はサムネイル表示と同じ拡張子（jpg/png/gif/webp）で判定
    するので、抽出されたレスではサムネイル経路がそのまま効く。
    BEアイコン（sssp://）はほぼ全レスに付きうるので対象外。
    動画はファイル直リンクとYouTube（video_urls と同じ判定）。
    """
    for url in _IMAGE_URL_RE.findall(decode_entities(body)):
        if not is_be_icon_url(url):
            return True
    return bool(video_urls(body))


def be_icon_urls(body: str) -> list[str]:
    """本文中の BE アイコンURL（https 読み替え済み）を抜き出す。"""
    return [https_url(u)
            for u in _IMAGE_URL_RE.findall(decode_entities(body))
            if is_be_icon_url(u)]


def _chr_or_replacement(cp: int) -> str:
    # NUL・サロゲート・範囲外はそのまま渡すとQt/SQLite側で壊れる
    if cp <= 0 or cp > 0x10FFFF or 0xD800 <= cp <= 0xDFFF:
        return "\ufffd"
    return chr(cp)


def decode_ncr(text: str) -> str:
    """数値文字参照を実文字へ。絵文字はここで Unicode になる。"""
    def repl(m: re.Match) -> str:
        code = m.group(1)
        cp = int(code[1:], 16) if code[0] in "xX" else int(code)
        return _chr_or_replacement(cp)
    return _NCR_RE.sub(repl, text)


def decode_entities(text: str) -> str:
    """datのプレーン欄（名前・タイトル等）の実体参照を1回だけほどく。

    &quot; → "、&#127994; / &#127994 → 🏺。1パスで置換するので
    &amp;#127994;（文字として書かれた &#127994;）や &#38;quot; を
    二重にほどいて絵文字・引用符に化けさせない。
    """
    def repl(m: re.Match) -> str:
        code, name = m.group(1), m.group(2)
        if code is not None:
            cp = int(code[1:], 16) if code[0] in "xX" else int(code)
            return _chr_or_replacement(cp)
        return _HTML5_ENTITIES.get(name + ";", m.group(0))
    return _ENTITY_RE.sub(repl, text)


_SAFE_COLOR_RE = re.compile(r"^(#[0-9a-fA-F]{3,8}|[a-zA-Z]+)$")


def _style_attr(color: str) -> str:
    """安全な色表記だけ style 属性にする（設定の手編集対策）。"""
    color = (color or "").strip()
    return f' style="color:{color}"' if _SAFE_COLOR_RE.match(color) \
        else ""


def body_to_html(body: str, embed_images: bool = False,
                 link_color: str = "",
                 anchor_link_color: str = "") -> str:
    """dat 本文（<br> 含む生テキスト）を表示用HTMLへ。

    embed_images=True のとき画像URLの下にサムネイルを埋め込む。
    動画URL（.mp4等・YouTube）も同じ設定でサムネイルを埋め込み、
    クリックで内部動画プレイヤーを開けるよう class="video-link"
    を付ける（ポップアップ等の embed_images=False では埋め込まず、
    リンクだけ残すので勝手に再生・取得はしない）。
    link_color はURLリンク色、anchor_link_color は >>N リンク色
    （空なら link_color、それも空ならスキン/既定のまま）。
    インライン style で付けるのでスキンのCSSより優先される。
    """
    # 本文中の <br> は改行として残す。実体参照はタグ除去の後に
    # 1回だけほどく（&lt;b&gt; をタグと誤認して消さないため）。
    text = body
    # dat内のアンカーリンク <a href="../test/read.cgi/.../42">>>42</a>
    # は >>42 のテキストに戻してからリンク化する
    text = re.sub(r'<a\s[^>]*>(.*?)</a>', r'\1', text, flags=re.IGNORECASE)
    text = text.replace("<br>", "\n")
    # 残りのHTMLタグ（<b>等）は除去
    text = re.sub(r'</?[a-zA-Z][^>]*>', '', text)
    text = html.escape(decode_entities(text))
    text = text.replace("\n", "<br>")
    # アンカー >>123 をリンク化
    anchor_style = _style_attr(anchor_link_color or link_color)
    text = _ANCHOR_RE.sub(
        lambda m: f'<a class="anchor" href="#res{m.group(1).split("-")[0]}"'
                  f"{anchor_style}>"
                  f"&gt;&gt;{m.group(1)}</a>", text)
    link_style = _style_attr(link_color)
    # URL をリンク化（画像URLはサムネイル埋め込みも）。
    # BE アイコン（sssp://）は表示テキストを元のまま残しつつ
    # リンク先・取得先だけ https に読み替える。埋め込み時は
    # 長いURL文字列の代わりにアイコン画像そのものを出す
    # （alt に元の sssp:// を残すのでコピー・失敗時も辿れる）。
    def url_repl(m: re.Match) -> str:
        url = m.group(0)
        href = https_url(url)
        if embed_images and is_be_icon_url(url):
            return (f'<a class="image-link be-icon-link" href="{href}"'
                    f"{link_style}>"
                    f'<img class="be-icon" src="{href}" alt="{url}" '
                    f'title="{url}"></a>')
        if embed_images and _IMAGE_URL_RE.fullmatch(url):
            return (f'<a class="image-link" href="{href}"'
                    f"{link_style}>{url}</a><br>"
                    f'<a class="image-link" href="{href}">'
                    f'<img class="thumb" src="{href}" loading="lazy"></a>')
        kind, video_id = classify_video_url(href)
        if kind:
            if not embed_images:
                return (f'<a class="video-link" href="{href}"'
                        f"{link_style}>{url}</a>")
            # YouTube は公式サムネイル画像、動画ファイルは
            # フレーム取得済みピクスマップを当てる専用資源キー
            thumb_src = youtube_thumbnail_url(video_id) \
                if kind == "youtube" \
                else video_thumbnail_resource(href)
            return (f'<a class="video-link" href="{href}"'
                    f"{link_style}>{url}</a><br>"
                    f'<a class="video-link" href="{href}">'
                    f'<img class="thumb video-thumb" src="{thumb_src}" '
                    f'alt="{video_title(href)}" '
                    f'title="クリックで再生: {href}"></a>')
        cls = "image-link" if _IMAGE_URL_RE.fullmatch(url) else "url"
        return f'<a class="{cls}" href="{href}"{link_style}>{url}</a>'
    text = _URL_RE.sub(url_repl, text)
    return text


def body_to_text(body: str) -> str:
    """検索インデックス用のプレーンテキスト。"""
    text = body
    # dat内のアンカーリンク <a href="../test/read.cgi/.../42">>>42</a>
    # は >>42 のテキストに戻してからリンク化する
    text = re.sub(r'<a\s[^>]*>(.*?)</a>', r'\1', text, flags=re.IGNORECASE)
    text = text.replace("<br>", "\n")
    # 残りのHTMLタグ（<b>等）は除去
    text = re.sub(r'</?[a-zA-Z][^>]*>', '', text)
    return decode_entities(text)
