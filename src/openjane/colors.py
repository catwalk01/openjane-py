"""色・フォント設定（Jane Style「色・フォント」相当）。

領域ごとにフォント（種類・サイズ・色）と背景色を指定できる。
未指定の項目はテーマ（ライト/ダーク）と既存の領域別文字サイズ
設定（font_size_*）がそのまま効く。スレビューは Jane の仕様通り
文字色だけスキン優先で、フォント（種類・サイズ）と背景色は
設定がスキンより優先される（大きさは表示設定、が Jane の仕様）。

設定の保存形式（config.json の area_styles）:
    {"tree": {"font_family": "MS PGothic", "font_size": 14,
              "font_color": "#00ff00", "background": "#002020"}, ...}
空文字・0 は未指定。スレ一覧（list）だけは追加で
row_odd_background / row_even_background（奇数行・偶数行の背景色）と
gridline_color（カラム間の縦線などグリッド線の色）を持てる。
"""

from __future__ import annotations

import re

# (キー, 表示名, プレビュー文字)
AREAS = [
    ("tree", "板ツリー", "板覧"),
    ("list", "スレ一覧", "スレ覧"),
    ("extract", "抽出（絞込み）", "抽出"),
    ("thread_view", "スレビュー", "スレビュー"),
    ("thread_title", "スレタイトル", "スレタイトル"),
    ("write", "書き込み欄", "書き込み"),
    ("memo", "メモ欄・下書き", "メモ欄"),
    ("hint", "ヒント（ポップアップ）", "ヒント"),
    ("other", "その他", "その他"),
]
AREA_KEYS = [key for key, _label, _preview in AREAS]

# スレビューは文字色だけスキン優先（フォント種類・サイズと
# 背景色は設定で上書きできる）
SKIN_COLOR_AREAS = {"thread_view"}

_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
# スレ一覧だけの追加項目（行の偶奇色分けとグリッド線色）
LIST_EXTRA_FIELDS = ("row_odd_background", "row_even_background",
                     "gridline_color")
_FIELDS = ("font_family", "font_size", "font_color", "background",
           *LIST_EXTRA_FIELDS)
_COLOR_FIELDS = ("font_color", "background", *LIST_EXTRA_FIELDS)

# テーマ別の既定（グリッド線・選択行）。theme.py の QSS と揃える
_THEME_TABLE_DEFAULTS = {
    "light": {"gridline": "#d8dce3", "selected_bg": "#e3ebfd",
              "selected_fg": "#1c1e21"},
    "dark": {"gridline": "#33373f", "selected_bg": "#2c3a57",
             "selected_fg": "#ffffff"},
}


def empty_style() -> dict:
    return {"font_family": "", "font_size": 0,
            "font_color": "", "background": "",
            "row_odd_background": "", "row_even_background": "",
            "gridline_color": ""}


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
            # QSS へ埋めるので引用符・区切り文字・制御文字は除く
            # （改行が残ると QSS ルール全体が無効になる）
            style["font_family"] = re.sub(
                r'["\';{}<>\\\x00-\x1f\x7f]', "", family).strip()[:100]
        size = entry.get("font_size")
        if isinstance(size, int) and not isinstance(size, bool) \
                and 6 <= size <= 72:
            style["font_size"] = size
        for field in _COLOR_FIELDS:
            value = entry.get(field)
            if isinstance(value, str) and _COLOR_RE.match(value.strip()):
                style[field] = value.strip().lower()
        if key in SKIN_COLOR_AREAS:
            # 文字色はスキン優先。フォント種類・サイズは通す
            style["font_color"] = ""
        if key != "list":
            # 行色・グリッド線色はスレ一覧だけの項目
            for field in LIST_EXTRA_FIELDS:
                style[field] = ""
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
        set_widget_font(widget, style.get("font_family", ""),
                        style.get("font_size", 0))


def set_widget_font(widget, family: str = "", size: int = 0) -> None:
    """ウィジェットとその viewport へフォントを当てる。

    アイテムビュー（板一覧・スレ一覧）は描画が viewport 側で
    行われるため、本体だけ setFont しても項目の文字に効かない
    ことがある。両方へ同じフォントを当てる。
    """
    from PySide6.QtGui import QFont
    font = QFont(widget.font())
    if family:
        font.setFamily(family)
    try:
        size = int(size or 0)
    except (TypeError, ValueError):
        size = 0
    if size:
        font.setPixelSize(max(6, min(72, size)))
    widget.setFont(font)
    # アイテムビューの viewport、コンボボックスの入力欄と
    # ドロップダウン一覧は本体と別ウィジェットで、本体だけ
    # setFont しても文字に効かないことがある
    for getter_name in ("viewport", "lineEdit", "view"):
        getter = getattr(widget, getter_name, None)
        if callable(getter):
            try:
                child = getter()
                if child is not None:
                    child.setFont(font)
            except Exception:  # noqa: BLE001 - 無い形もある
                pass


def list_row_colors(style: dict) -> tuple[str, str, str]:
    """スレ一覧の (奇数行背景, 偶数行背景, グリッド線色)。

    奇数行が未指定なら従来の背景色（background）を奇数行の色として
    使う。偶数行・グリッド線は未指定なら空（テーマ任せ）。
    """
    odd = style.get("row_odd_background") or style.get("background", "")
    return odd, style.get("row_even_background", ""), \
        style.get("gridline_color", "")


def row_background(style: dict, visible_index: int) -> str:
    """表示順 visible_index（0始まり）の行背景色。未指定は空。

    1行目・3行目…が奇数行、2行目・4行目…が偶数行。ソートや
    絞り込みで表示順が変わっても、見えている順で偶奇が保たれる
    よう、呼び出し側は隠れた行を数えずに渡すこと。
    """
    odd, even, _grid = list_row_colors(style)
    return odd if visible_index % 2 == 0 else even


def thread_table_qss(style: dict, theme: str = "light") -> str:
    """スレ一覧（QTableWidget）用 QSS。

    背景は QTableWidget 自体（奇数行）と alternate-background-color
    （偶数行）へ入れ、::item には背景を入れない。::item に背景を
    入れると偶奇色分けと選択ハイライトの両方を潰してしまうため。
    選択行はテーマ色を明示して、行背景より優先させる。
    グリッド線は指定時のみ出す（未指定はテーマ QSS の既定色）。
    何も指定がなければ空（テーマ任せ）。
    """
    odd, even, grid = list_row_colors(style)
    table_rules = []
    if odd:
        table_rules.append(f"background-color:{odd}")
    if even:
        table_rules.append(f"alternate-background-color:{even}")
    if grid:
        table_rules.append(f"gridline-color:{grid}")
    item_rules = [r for r in qss_rules(style)
                  if not r.startswith("background-color:")]
    if not table_rules and not item_rules:
        return ""
    defaults = _THEME_TABLE_DEFAULTS.get(
        theme, _THEME_TABLE_DEFAULTS["light"])
    parts = []
    if table_rules:
        parts.append("QTableWidget{" + ";".join(table_rules) + "}")
    if item_rules:
        parts.append("QTableWidget::item{" + ";".join(item_rules) + "}")
    parts.append(
        "QTableWidget::item:selected{"
        f"background:{defaults['selected_bg']};"
        f"color:{defaults['selected_fg']}" + "}")
    return "".join(parts)


def apply_thread_table_style(widget, style: dict,
                             theme: str = "light") -> None:
    """スレ一覧へ領域スタイルを当てる（未指定なら解除してテーマへ）。

    グリッド線（縦線）が消えないよう showGrid と偶奇色分けは
    常に有効にする。表示順基準の偶奇はセル背景でも当てるので、
    呼び出し側で _refresh_thread_row_colors を呼ぶこと。
    """
    widget.setShowGrid(True)
    widget.setAlternatingRowColors(True)
    widget.setStyleSheet(thread_table_qss(style, theme))
    if style.get("font_family") or style.get("font_size"):
        set_widget_font(widget, style.get("font_family", ""),
                        style.get("font_size", 0))


def thread_view_background(styles: dict) -> str:
    """スレビュー背景色の上書き（未指定は空＝スキン通り）。"""
    return area_style(styles, "thread_view")["background"]


def thread_view_font(styles: dict, base_size: int) -> tuple[str, int]:
    """スレビューの実効フォント（種類, サイズpx）。

    色・フォント設定のスレビュー行で種類/サイズが指定されていれば
    そちら、サイズ未指定なら表示設定のスレ欄フォントサイズ
    （settings.font_size）を使う。種類未指定は空（スキン/既定）。
    """
    style = area_style(styles, "thread_view")
    size = style["font_size"] or base_size or 15
    try:
        size = int(size)
    except (TypeError, ValueError):
        size = 15
    family = style["font_family"]
    if not isinstance(family, str):
        family = ""
    return family, max(6, min(72, size or 15))


def thread_font_style_block(family: str, size: int) -> str:
    """スレビューへフォントを効かせる <style> ブロック。

    Qt のリッチテキストでは body{font-size:...} だけでは dt/dd/div
    等の中身に効かないことがある（背景色が body CSS で付かず
    bgcolor 属性が必要だったのと同じ）。本文を包む要素へ直接
    指定し、スキンの style.css より後に差し込むことで、スキンの
    font-family/font-size 指定より設定を優先させる。名前行等の
    小さい文字は既定スキンの比率（13/15 等）で追随させる。
    """
    try:
        size = int(size or 15)
    except (TypeError, ValueError):
        size = 15
    size = max(6, min(72, size))
    family = re.sub(r'["\';{}<>\\\x00-\x1f\x7f]', "",
                    family if isinstance(family, str) else "").strip()
    rules = [f"font-size:{size}px"]
    if family:
        rules.append(f'font-family:"{family}"')
    main = ";".join(rules)
    head = max(6, round(size * 13 / 15))
    small = max(6, round(size * 12 / 15))
    tiny = max(6, round(size * 10 / 15))
    return ("<style>"
            f"body,div,p,dt,dd,li,td,th,blockquote{{{main}}}"
            f".res-head{{font-size:{head}px}}"
            f".bookmark,.new-mark-line{{font-size:{small}px}}"
            f".new-mark{{font-size:{tiny}px}}"
            "</style>")

_FONT_TAG_RE = re.compile(r"<font\b([^>]*)>", re.IGNORECASE)


def strip_skin_font_attrs(html_text: str, *, strip_family: bool,
                          strip_size: bool) -> str:
    """スキンの <font face=/size=> を外して設定フォントを優先させる。

    ポップアップはラベルの setFont でヒント／スレビューの
    フォントを当てるが、PopupRes.html の <font face="..."> や
    <font size="2"> はその内側の文字へ直接効いて setFont を
    上書きしてしまう（設定した種類・サイズが効かない）。
    color 等の他の属性は残す。スレビュー本文ではスキンの
    個別指定を残す仕様なので、こちらはポップアップ専用。
    """
    if not html_text or not (strip_family or strip_size):
        return html_text or ""
    attrs = []
    if strip_family:
        attrs.append("face")
    if strip_size:
        attrs.append("size")
    attr_re = re.compile(
        r"\s+(?:" + "|".join(attrs) + r")\s*=\s*"
        r"(?:\"[^\"]*\"|'[^']*'|[^\s>]+)", re.IGNORECASE)

    def repl(match: re.Match) -> str:
        return "<font" + attr_re.sub("", match.group(1)) + ">"

    return _FONT_TAG_RE.sub(repl, html_text)
