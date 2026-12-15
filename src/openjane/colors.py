"""色・フォント設定（Jane Style「色・フォント」相当）。

領域ごとにフォント（種類・サイズ・色）と背景色を指定できる。
未指定の項目はテーマ（ライト/ダーク）と既存の領域別文字サイズ
設定（font_size_*）がそのまま効く。スレビューの文字色・フォントは
Jane の仕様通りスキン優先で、背景色だけ設定で上書きできる。

設定の保存形式（config.json の area_styles）:
    {"tree": {"font_family": "MS PGothic", "font_size": 14,
              "font_color": "#00ff00", "background": "#002020"}, ...}
空文字・0 は未指定。
"""

from __future__ import annotations

import re

# (キー, 表示名, プレビュー文字)
AREAS = [
    ("tree", "板ツリー", "板覧"),
    ("list", "スレ一覧", "スレ覧"),
    ("extract", "抽出（絞込み）", "抽出"),
    ("thread_view", "スレビュー（背景のみ）", "スレビュー"),
    ("thread_title", "スレタイトル", "スレタイトル"),
    ("write", "書き込み欄", "書き込み"),
    ("memo", "メモ欄・下書き", "メモ欄"),
    ("hint", "ヒント（ポップアップ）", "ヒント"),
    ("other", "その他", "その他"),
]
AREA_KEYS = [key for key, _label, _preview in AREAS]

# スレビューは文字色・フォントがスキン優先なので背景色だけ設定可
BACKGROUND_ONLY_AREAS = {"thread_view"}

_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_FIELDS = ("font_family", "font_size", "font_color", "background")


def empty_style() -> dict:
    return {"font_family": "", "font_size": 0,
            "font_color": "", "background": ""}


def sanitize_area_styles(raw) -> dict:
    """手編集等で壊れた area_styles を安全な形へ寄せる。

    未知の領域・項目は落とし、色は #rrggbb のみ、サイズは
    0（未指定）または 6〜72px、フォント名は文字列のみ通す。
    全項目未指定の領域は残さない（既定に戻した状態と同じ）。
    """
    if not isinstance(raw, dict):
        return {}
    out: dict[str, dict] = {}
    for key in AREA_KEYS:
        entry = raw.get(key)
        if not isinstance(entry, dict):
            continue
        style = empty_style()
        family = entry.get("font_family")
        if isinstance(family, str):
            # QSS へ埋めるので引用符・区切り文字は除く
            style["font_family"] = re.sub(
                r'["\';{}<>\\]', "", family).strip()[:100]
        size = entry.get("font_size")
        if isinstance(size, int) and not isinstance(size, bool) \
                and 6 <= size <= 72:
            style["font_size"] = size
        for field in ("font_color", "background"):
            value = entry.get(field)
            if isinstance(value, str) and _COLOR_RE.match(value.strip()):
                style[field] = value.strip().lower()
        if key in BACKGROUND_ONLY_AREAS:
            style["font_family"] = ""
            style["font_size"] = 0
            style["font_color"] = ""
        if any(style[field] for field in _FIELDS):
            out[key] = style
    return out


def area_style(styles: dict, key: str) -> dict:
    """領域のスタイル（未指定は空スタイル）。"""
    style = (styles or {}).get(key)
    if not isinstance(style, dict):
        return empty_style()
    merged = empty_style()
    merged.update({f: style[f] for f in _FIELDS if f in style})
    return merged


def qss_rules(style: dict) -> list[str]:
    """スタイルから QSS ルール一覧を作る（未指定項目は出さない）。"""
    rules = []
    if style.get("background"):
        rules.append(f"background-color:{style['background']}")
    if style.get("font_color"):
        rules.append(f"color:{style['font_color']}")
    if style.get("font_family"):
        rules.append(f'font-family:"{style["font_family"]}"')
    if style.get("font_size"):
        rules.append(f"font-size:{style['font_size']}px")
    return rules


def widget_qss(selector: str, style: dict,
               extra_selectors: tuple = ()) -> str:
    """ウィジェット単位のスタイルシート文字列（未指定なら空）。"""
    rules = qss_rules(style)
    if not rules:
        return ""
    selectors = ", ".join((selector, *extra_selectors))
    return selectors + "{" + ";".join(rules) + "}"


def apply_style_to_widget(widget, style: dict, selector: str,
                          extra_selectors: tuple = ()) -> None:
    """ウィジェットへ領域スタイルを当てる（未指定なら解除）。

    フォントは setFont でも当てる（QSS の font-family は
    アイテム描画等で効かないことがあるため）。サイズ未指定時は
    現在のフォントサイズ（既存の文字サイズ設定）を維持する。
    """
    widget.setStyleSheet(widget_qss(selector, style, extra_selectors))
    if style.get("font_family") or style.get("font_size"):
        from PySide6.QtGui import QFont
        font = QFont(widget.font())
        if style.get("font_family"):
            font.setFamily(style["font_family"])
        if style.get("font_size"):
            font.setPixelSize(style["font_size"])
        widget.setFont(font)


def thread_view_background(styles: dict) -> str:
    """スレビュー背景色の上書き（未指定は空＝スキン通り）。"""
    return area_style(styles, "thread_view")["background"]
