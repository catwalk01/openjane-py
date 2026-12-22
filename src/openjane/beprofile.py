"""BEプロフィール（be.5ch.io/user/基礎番号）の取得とポップアップ。

日付欄の ``BE:662593167-2BP(2000)`` リンクにホバーすると、
BEの中身（名前・BEポイント・自己紹介等）をポップアップする。
取得はホバーしたときだけ（表示しただけではサーバーへ行かない）。
通過ホバーで取得しないよう少し待ってから取りに行き、結果は
短時間キャッシュする。クリックではプロフィールを外部ブラウザで
開く（popupops / dialogs 側）。
"""

from __future__ import annotations

import html
import re
import time
from html.parser import HTMLParser

from PySide6.QtCore import QTimer

from .asyncutil import _fail_reason, run_async
from .net import fetch

BE_PROFILE_URL = "https://be.5ch.io/user/{number}"
# プロフィール本文として出す上限（長すぎる自己紹介で画面を覆わない）
BE_PROFILE_TEXT_LIMIT = 1500
_CACHE_TTL = 600.0
_FAIL_TTL = 30.0
_HOVER_DELAY_MS = 250


def be_profile_url(number: str) -> str:
    return BE_PROFILE_URL.format(number=number)


def valid_be_number(text: str) -> str:
    """be: リンクの基礎番号として妥当なら数字文字列、でなければ空。"""
    number = (text or "").strip()
    return number if number.isdigit() and len(number) <= 20 else ""


def _is_external_profile_link(href: str) -> bool:
    """自己紹介中の外部リンクか（5ch内ナビは対象外）。"""
    from urllib.parse import urlparse
    try:
        parsed = urlparse(href or "")
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    return parsed.scheme.lower() in ("http", "https") and bool(host) \
        and not host.endswith((".5ch.io", ".5ch.net")) \
        and host not in ("5ch.io", "5ch.net")


class _ProfileTextParser(HTMLParser):
    """プロフィールHTMLから表示テキストだけを抜く。

    script/style/head は捨て、ブロック要素の区切りで改行する。
    自己紹介中の外部リンクはリンク先URLも残す（表示文字だけ
    だと辿れないため。5ch内ナビゲーションのURLは付けない）。
    """

    _SKIP = {"script", "style", "noscript", "svg", "head", "title"}
    _BREAK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3",
              "h4", "section", "article", "header", "footer"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0
        self._anchor_hrefs: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "body":
            # head が閉じていない壊れたHTMLでも本文を捨てない
            self._skip_depth = 0
        elif tag in self._SKIP:
            self._skip_depth += 1
        elif tag == "a" and not self._skip_depth:
            href = dict(attrs).get("href") or ""
            self._anchor_hrefs.append(href)
        elif tag in self._BREAK and not self._skip_depth:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self._SKIP and self._skip_depth:
            self._skip_depth -= 1
        elif tag == "a" and self._anchor_hrefs:
            href = self._anchor_hrefs.pop()
            if _is_external_profile_link(href) and not \
                    "".join(self.parts).rstrip().endswith(href):
                self.parts.append(f" ({href})")
        elif tag in self._BREAK and not self._skip_depth:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip_depth:
            self.parts.append(data)


# ページ共通の案内文（プロフィールの中身ではないので落とす）
_BOILERPLATE = (
    "5ちゃんねる BE2.1", "5ちゃんねるBE", "ログイン", "新規登録",
    "フォロー", "フォロワー",
)


def parse_be_profile(body: bytes) -> str:
    """プロフィールHTML（bytes）から表示用テキストを作る。

    読めなければ空文字（呼び出し側が理由表示にする）。
    """
    if not body:
        return ""
    text = None
    for encoding in ("utf-8", "shift_jis", "euc_jp"):
        try:
            text = body.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        text = body.decode("utf-8", errors="replace")
    parser = _ProfileTextParser()
    try:
        parser.feed(text)
    except Exception:  # noqa: BLE001 - 壊れたHTMLでも落とさない
        return ""
    lines = []
    for raw in "".join(parser.parts).splitlines():
        line = re.sub(r"\s+", " ", raw).strip()
        if not line or line in _BOILERPLATE:
            continue
        if lines and lines[-1] == line:
            continue
        lines.append(line)
    joined = "\n".join(lines).strip()
    if len(joined) > BE_PROFILE_TEXT_LIMIT:
        joined = joined[:BE_PROFILE_TEXT_LIMIT].rstrip() + "…"
    return joined


_SAFE_COLOR_RE = re.compile(r"^(#[0-9a-fA-F]{3,8}|[a-zA-Z]+)$")


def be_profile_html(number: str, text: str,
                    link_color: str = "") -> str:
    """ポップアップ用HTML。プロフィールURLへのリンクも付ける。

    URLは本文のURLリンクと同じ色にする（設定色があればそれ、
    無ければ既定スキンの薄赤。呼び出し側が決める）。
    """
    url = be_profile_url(number)
    parts = [f"<b>BE:{html.escape(number)}</b>"]
    if text:
        parts.append(html.escape(text).replace("\n", "<br>"))
    style = f' style="color:{link_color};text-decoration:none"' \
        if link_color and _SAFE_COLOR_RE.match(link_color) else ""
    parts.append(
        f'<a href="{html.escape(url, quote=True)}"{style}>'
        f"{html.escape(url)}</a>")
    return "<br>".join(parts)


class BeProfileOpsMixin:
    """BEリンクホバーでプロフィールをポップアップする。"""

    def show_be_popup(self, thread, number: str, level: int,
                      key) -> bool:
        number = valid_be_number(number)
        if not number:
            self._close_popups_from(level)
            return False
        cache = getattr(self, "_be_profile_cache", None)
        if cache is None:
            cache = self._be_profile_cache = {}
        hit = cache.get(number)
        if hit is not None and \
                time.monotonic() - hit[1] < _CACHE_TTL:
            self._show_be_text(thread, number, hit[0], level, key)
            return True
        # 失敗を覚えている間は「取得中…」を挟まず理由を即出す
        # （取りに行かないのに取得中と見せない）
        fails = getattr(self, "_be_profile_fails", None) or {}
        failed = fails.get(number)
        if failed is not None and \
                time.monotonic() - failed[1] < _FAIL_TTL:
            self._show_be_text(thread, number, failed[0], level, key)
            return True
        # まず取得中を出し、ホバーが続いたときだけ取りに行く
        # （通過ホバー・表示だけではサーバーへ行かない）
        self._show_be_text(thread, number, "取得中…", level, key)
        QTimer.singleShot(
            _HOVER_DELAY_MS,
            lambda: self._start_be_fetch(thread, number, level, key))
        return True

    def _show_be_text(self, thread, number, text, level, key,
                      update: bool = False):
        skin = self._skin_for_thread(thread) \
            if thread is not None else self.skin
        # URLリンク色は設定優先、未指定は既定スキン（OJトークン
        # スキン）の薄赤。Jane系スキンでは指定しない
        link_color = getattr(self.settings, "link_color", "") \
            if getattr(self, "settings", None) is not None else ""
        if not link_color and "__OJ_" in (skin.css or ""):
            from .skin import THEME_CSS_PALETTES, sanitize_theme
            link_color = THEME_CSS_PALETTES[
                sanitize_theme(skin.theme)]["LINK"]
        avail = self._popup_avail() \
            if hasattr(self, "_popup_avail") else None
        shown = text
        while True:
            widget = self._show_popup(
                skin.popup_wrap(be_profile_html(
                    number, shown, link_color=link_color)),
                560, skin=skin, level=level, thread=thread, key=key,
                keep_position=update)
            # 長い自己紹介でポップアップが画面高を超えると末尾の
            # プロフィールURLが切れて押せない。収まるまで本文を
            # 削る（URLは be_profile_html が末尾に付けるので残る）
            if avail is None or widget is None or len(shown) <= 80:
                return
            desired = getattr(widget, "_popup_desired_height", 0)
            if not desired or desired <= avail.height():
                return
            cut = shown[:max(80, int(len(shown) * 0.7))].rstrip() \
                + "…"
            if len(cut) >= len(shown):
                return
            shown = cut

    def _be_popup_still_wanted(self, level, key) -> bool:
        stack = self._popup_stack_list()
        return level < len(stack) and stack[level]["key"] == key \
            and stack[level]["widget"].isVisible()

    def _start_be_fetch(self, thread, number, level, key) -> None:
        if not self._be_popup_still_wanted(level, key):
            return  # もうホバーしていない（通過だった）
        fails = getattr(self, "_be_profile_fails", None)
        if fails is None:
            fails = self._be_profile_fails = {}
        failed = fails.get(number)
        if failed is not None and \
                time.monotonic() - failed[1] < _FAIL_TTL:
            self._show_be_text(thread, number, failed[0], level, key,
                               update=True)
            return
        inflight = getattr(self, "_be_profile_inflight", None)
        if inflight is None:
            inflight = self._be_profile_inflight = {}
        waiters = inflight.get(number)
        if waiters is not None:
            # 閉じて同じBEを開き直すと遅延タイマーが重なり、
            # 同じ段・キーのwaiterが二重に積まれる。完了時に
            # 二度描き直して選択や位置を壊さないよう重ねない
            if not any(w_thread is thread and w_level == level
                       and w_key == key
                       for w_thread, w_level, w_key in waiters):
                waiters.append((thread, level, key))
            return
        inflight[number] = [(thread, level, key)]
        proxy = getattr(self.settings, "proxy_url", "")

        def job():
            result = fetch(be_profile_url(number), proxy=proxy,
                           timeout=15.0, max_bytes=1024 * 1024)
            if result.status == 200 and result.body:
                text = parse_be_profile(result.body)
                if text:
                    return text, ""
                return "", "BEプロフィールの中身を読み取れませんでした"
            return "", (f"BEプロフィールを取得できませんでした"
                        f"（{_fail_reason(result)}）")

        run_async(
            self, job,
            lambda r: self._on_be_fetch(number, r),
            on_error=lambda m: self._on_be_fetch(
                number,
                ("", f"BEプロフィールを取得できませんでした（{m}）")))

    def _on_be_fetch(self, number, packed) -> None:
        inflight = getattr(self, "_be_profile_inflight", {})
        waiters = inflight.pop(number, [])
        text, reason = packed
        if text:
            cache = getattr(self, "_be_profile_cache", None)
            if cache is None:
                cache = self._be_profile_cache = {}
            if len(cache) > 64:
                cache.clear()
            cache[number] = (text, time.monotonic())
        else:
            fails = getattr(self, "_be_profile_fails", None)
            if fails is None:
                fails = self._be_profile_fails = {}
            if len(fails) > 64:
                fails.clear()
            fails[number] = (reason, time.monotonic())
            text = reason
        seen = set()
        for thread, level, key in waiters:
            marker = (id(thread), level, key)
            if marker in seen:
                continue
            seen.add(marker)
            if self._be_popup_still_wanted(level, key):
                # 取得中にポップアップへ入って読んでいても、
                # 完了でカーソル位置へ飛ばさない
                self._show_be_text(thread, number, text, level, key,
                                   update=True)
