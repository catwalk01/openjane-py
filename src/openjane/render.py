"""レス本文の整形 — アンカー・URL・絵文字。

絵文字の扱い:
- dat 本文中の数値文字参照（&#x1F600; / &#128512;）を Unicode 絵文字へ復元する
- そのまま HTML に流し、カラー絵文字フォントで描画する（スキンの CSS で指定）
- 旧 Jane のように画像へ置換しないので、拡大・コピー・検索がそのまま効く
"""

from __future__ import annotations

import html
import re

_NCR_RE = re.compile(r"&#(x[0-9a-fA-F]+|\d+);?")
_ANCHOR_RE = re.compile(r"&gt;&gt;(\d+(?:-\d+)?)")
_URL_RE = re.compile(r"https?://[^\s<>\"]+")
_IMAGE_URL_RE = re.compile(
    r"https?://[^\s<>\"]+\.(?:jpe?g|png|gif|webp)(?:\?[^\s<>\"]*)?",
    re.IGNORECASE)


def image_urls(body: str) -> list[str]:
    """本文中の画像URLを抜き出す（画像ビューア用）。"""
    return _IMAGE_URL_RE.findall(html.unescape(decode_ncr(body)))


def decode_ncr(text: str) -> str:
    """数値文字参照を実文字へ。絵文字はここで Unicode になる。"""
    def repl(m: re.Match) -> str:
        code = m.group(1)
        try:
            cp = int(code[1:], 16) if code[0] in "xX" else int(code)
            return chr(cp)
        except (ValueError, OverflowError):
            return m.group(0)
    return _NCR_RE.sub(repl, text)


def body_to_html(body: str, embed_images: bool = False) -> str:
    """dat 本文（<br> 含む生テキスト）を表示用HTMLへ。

    embed_images=True のとき画像URLの下にサムネイルを埋め込む。
    クリックで画像ビューアを開けるよう class="image-link" を付ける。
    """
    # まず数値文字参照（絵文字）を復元し、dat 内の実体参照（&gt; 等）を
    # 一度ほどいてから、表示用にエスケープし直す。
    # 本文中の <br> は改行として残す。
    text = decode_ncr(body)
    # dat内のアンカーリンク <a href="../test/read.cgi/.../42">>>42</a>
    # は >>42 のテキストに戻してからリンク化する
    text = re.sub(r'<a\s[^>]*>(.*?)</a>', r'\1', text, flags=re.IGNORECASE)
    text = text.replace("<br>", "\n")
    # 残りのHTMLタグ（<b>等）は除去
    text = re.sub(r'</?[a-zA-Z][^>]*>', '', text)
    text = html.unescape(text)
    text = html.escape(text)
    text = text.replace("\n", "<br>")
    # アンカー >>123 をリンク化
    text = _ANCHOR_RE.sub(
        lambda m: f'<a class="anchor" href="#res{m.group(1).split("-")[0]}">'
                  f"&gt;&gt;{m.group(1)}</a>", text)
    # URL をリンク化（画像URLはサムネイル埋め込みも）
    def url_repl(m: re.Match) -> str:
        url = m.group(0)
        if embed_images and _IMAGE_URL_RE.fullmatch(url):
            return (f'<a class="image-link" href="{url}">{url}</a><br>'
                    f'<a class="image-link" href="{url}">'
                    f'<img class="thumb" src="{url}" loading="lazy"></a>')
        return f'<a class="url" href="{url}">{url}</a>'
    text = _URL_RE.sub(url_repl, text)
    return text


def body_to_text(body: str) -> str:
    """検索インデックス用のプレーンテキスト。"""
    text = decode_ncr(body)
    # dat内のアンカーリンク <a href="../test/read.cgi/.../42">>>42</a>
    # は >>42 のテキストに戻してからリンク化する
    text = re.sub(r'<a\s[^>]*>(.*?)</a>', r'\1', text, flags=re.IGNORECASE)
    text = text.replace("<br>", "\n")
    # 残りのHTMLタグ（<b>等）は除去
    text = re.sub(r'</?[a-zA-Z][^>]*>', '', text)
    return html.unescape(text)
