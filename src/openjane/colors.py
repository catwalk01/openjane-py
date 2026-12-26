"""色・フォント設定（Jane Style「色・フォント」相当）。

領域ごとにフォント（種類・サイズ・色）と背景色を指定できる。
未指定の項目はテーマ（ライト/ダーク/黒板）と既存の領域別文字サイズ
設定（font_size_*）がそのまま効く。スレビューは Jane の仕様通り
文字色だけスキン優先で、フォント（種類・サイズ）と背景色は
設定がスキンより優先される（大きさは表示設定、が Jane の仕様）。

設定の保存形式（config.json の area_styles）:
    {"tree": {"font_family": "MS PGothic", "font_size": 14,
              "font_color": "#00ff00", "background": "#002020"}, ...}
空文字・0 は未指定。スレ一覧（list）だけは追加で
row_odd_background / row_even_background（奇数行・偶数行の背景色）、
gridline_color（カラム間の縦線などグリッド線の色）、
selected_background / selected_color（選択行の背景色・文字色）、
filter_match_background / filter_match_color（検索で絞り込んだときの
一致タイトルの背景色・文字色）を持てる。いずれも未指定はテーマ既定。
表示の優先順位は 選択行 ＞ 絞り込み一致 ＞ 勢い着色（勢い列）＞
行の偶奇色 で、新着・勢いの太字はどの状態でも保たれる。
"""

from __future__ import annotations

import re

# (キー, 表示名, プレビュー文字)
AREAS = [
    ("tree", "板ツリー", "板覧"),
    ("list", "スレ一覧", "スレ覧"),
    ("extract", "抽出（絞込み）", "抽出"),
    ("thread_view", "スレビュー", "スレビュー"),
    ("date_id", "投稿日時・ID", "2026/12/22 ID:abcd1234"),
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

# 投稿日時・IDはフォント（種類・サイズ）だけの設定領域。
# 文字色は日時色・ID着色（1回目グレー／2回目以降の色分け／
# BEリンク色）をそのまま使い、背景色も付けない
FONT_ONLY_AREAS = {"date_id"}

_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
# スレ一覧だけの追加項目（行の偶奇色分けとグリッド線色）
LIST_EXTRA_FIELDS = ("row_odd_background", "row_even_background",
                     "gridline_color", "selected_background",
                     "selected_color", "filter_match_background",
                     "filter_match_color")
_FIELDS = ("font_family", "font_size", "font_color", "background",
           *LIST_EXTRA_FIELDS)
_COLOR_FIELDS = ("font_color", "background", *LIST_EXTRA_FIELDS)

# テーマ別の既定（グリッド線・選択行）。theme.py の QSS と揃える
_THEME_TABLE_DEFAULTS = {
    "light": {"gridline": "#d8dce3", "selected_bg": "#e3ebfd",
              "selected_fg": "#1c1e21",
              "filter_match_bg": "#ffe58a",
              "filter_match_fg": "#1c1e21",
              "row_odd": "#ffffff", "row_even": "#f8f9fb",
              "header_bg": "#f0f2f5", "header_fg": "#5a6068",
              "foreground": "#1c1e21"},
    "dark": {"gridline": "#33373f", "selected_bg": "#2c3a57",
             "selected_fg": "#ffffff",
             # 淡い黄色地＋暗い文字はダークでもそのまま読める
             "filter_match_bg": "#ffe58a",
             "filter_match_fg": "#1c1e21",
             "row_odd": "#1f2126", "row_even": "#23262c",
             "header_bg": "#23262c", "header_fg": "#9aa1ab",
             "foreground": "#e6e8eb"},
    "blackboard": {"gridline": "#3d5c4c", "selected_bg": "#3a5f4a",
              "selected_fg": "#f5f2e2",
              # チョーク黄色地＋暗い文字で絞り込み一致を示す
              "filter_match_bg": "#f2d492",
              "filter_match_fg": "#2b2b1f",
              "row_odd": "#213a2f", "row_even": "#264237",
              "header_bg": "#264237", "header_fg": "#c9d2bd",
              "foreground": "#f0ecd9"},
}


def empty_style() -> dict:
    return {"font_family": "", "font_size": 0,
            "font_color": "", "background": "",
            "row_odd_background": "", "row_even_background": "",
            "gridline_color": "", "selected_background": "",
            "selected_color": "", "filter_match_background": "",
            "filter_match_color": ""}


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
        if key in FONT_ONLY_AREAS:
            # 日時色・ID着色を潰さないよう色は持たせない
            style["font_color"] = ""
            style["background"] = ""
        if key != "list":
            # 行色・グリッド線色はスレ一覧だけの項目
            for field in LIST_EXTRA_FIELDS:
                style[field] = ""
        if any(style[field] for field in _FIELDS):
            out[key] = style
    return out


def _font_size_int(value, default: int = 0) -> int:
    """壊れたサイズ値（bool・NaN・inf・文字列等）を既定へ寄せる。

    sanitize_area_styles を通った値では起きないが、解決関数へ
    未サニタイズの dict が渡っても int(inf) の OverflowError や
    int(True)=1→6px化で描画が落ちたり極小になったりしない。
    """
    if isinstance(value, bool) or value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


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
               extra_selectors: tuple = (),
               theme: str = "light") -> str:
    """ウィジェット単位のスタイルシート文字列（未指定なら空）。

    ::item へ背景・文字色を当てる一覧（板一覧・お気に入り・
    検索結果・下書き一覧）では、選択行の規則も後ろへ足す。
    足さないと ::item の背景がテーマの選択ハイライトを潰して
    選択が見えなくなることがある。
    """
    rules = qss_rules(style)
    if not rules:
        return ""
    selectors = ", ".join((selector, *extra_selectors))
    qss = selectors + "{" + ";".join(rules) + "}"
    item_selectors = [s for s in extra_selectors
                      if s.endswith("::item")]
    if item_selectors and (style.get("background")
                           or style.get("font_color")):
        defaults = table_theme_defaults(theme)
        selected = ", ".join(
            f"{s}:selected, {s}:selected:!active"
            for s in item_selectors)
        qss += (selected + "{background:" + defaults["selected_bg"]
                + ";color:" + defaults["selected_fg"] + "}")
    return qss


def smooth_text_font(font):
    """本文等の既定描画へ戻す（日時欄だけ別途滑らかにする）。

    縦方向だけのヒンティング（PreferVerticalHinting）＋
    アンチエイリアス優先を全体へ当てたら、小さい英数字
    （投稿日時・ID）は滑らかになった一方、スキンの本文
    （日本語・AA用フォント・暗い背景）が細くギザギザに
    見えた（実機報告）。設定競合の本体はこの全体適用で、
    文書既定フォント経由でスキンCSSの本文にも継がれていた。
    本文・一覧・ポップアップ本文は Qt 既定の描画
    （PreferDefaultHinting、サブピクセルAA含む）に戻し、
    日時欄だけ datehint.apply_date_hinting が文字単位で
    縦ヒンティングを当てる。種類・サイズ・太字等は変えない。
    """
    from PySide6.QtGui import QFont
    result = QFont(font)
    try:
        result.setHintingPreference(
            QFont.HintingPreference.PreferDefaultHinting)
    except Exception:  # noqa: BLE001 - 古い Qt では既定のまま
        pass
    try:
        strategy = result.styleStrategy()
        # 前回までの全体適用（PreferAntialias）や明示的な
        # NoAntialias を残さず、既定のAA判定へ戻す
        for flag in (QFont.StyleStrategy.PreferAntialias,
                     QFont.StyleStrategy.NoAntialias):
            if flag in strategy:
                strategy ^= flag
        result.setStyleStrategy(strategy)
    except Exception:  # noqa: BLE001 - 指定できなくても描画は続ける
        pass
    return result


def _set_font_recursive(widget, font) -> None:
    """ウィジェットと viewport 等の子へ同じフォントを当てる。"""
    from PySide6.QtGui import QFont
    font = smooth_text_font(font)
    widget.setFont(QFont(font))
    for getter_name in ("viewport", "lineEdit", "view"):
        getter = getattr(widget, getter_name, None)
        if callable(getter):
            try:
                child = getter()
                if child is not None:
                    child.setFont(QFont(font))
            except Exception:  # noqa: BLE001 - 無い形もある
                pass


def _font_after_qss(widget, style: dict, captured):
    """QSS 適用後の実効フォント（領域指定＞適用前のフォント）。

    setStyleSheet は polish の過程でウィジェットのフォントを
    スタイルシート／アプリ既定へ戻すことがある。起動時は
    apply_font_sizes（setFont）の後に領域 QSS やタブサイズ QSS
    を当てる順序のため、設定保存直後は効いていた文字サイズが
    再起動後に既定へ戻って見えた。QSS の後で必ず setFont し直す。
    サイズ未指定の領域では適用前のサイズ（既存の文字サイズ
    設定）を、種類未指定では適用前の種類を維持する。
    """
    from PySide6.QtGui import QFont
    font = QFont(captured)
    if style.get("font_family"):
        font.setFamily(style["font_family"])
    size = _font_size_int(style.get("font_size"))
    if size:
        font.setPixelSize(max(6, min(72, size)))
    return font


def apply_style_to_widget(widget, style: dict, selector: str,
                          extra_selectors: tuple = (),
                          theme: str = "light") -> None:
    """ウィジェットへ領域スタイルを当てる（未指定なら解除）。

    フォントは setFont でも当てる（QSS の font-family は
    アイテム描画等で効かないことがあるため）。サイズ未指定時は
    現在のフォントサイズ（既存の文字サイズ設定）を維持する。
    QSS 適用でフォントが既定へ戻らないよう、適用前のフォントを
    基準に領域指定を重ねて当て直す。
    """
    from PySide6.QtGui import QFont
    captured = QFont(widget.font())
    widget.setStyleSheet(
        widget_qss(selector, style, extra_selectors, theme))
    _set_font_recursive(widget, _font_after_qss(widget, style, captured))


def header_qss(style: dict, theme: str = "light",
               base_font_size: int = 13) -> str:
    """スレ一覧見出し用 QSS（タイトな余白・少し小さい文字）。

    QHeaderView 自体にも背景を入れる。::section だけだと
    最後の列の右の余白がテーマ色のまま残り、見出しの色と
    下の行が揃わなくなるため。領域背景が指定されていれば
    見出し全体をその色にし、未指定はテーマの見出し色。
    """
    from .listcolumns import header_font_size
    defaults = table_theme_defaults(theme)
    bg = style.get("background") or defaults["header_bg"]
    fg = style.get("font_color") or defaults["header_fg"]
    # border:none だけだとテーマ側の見出し下線と太字まで
    # ウィジェットQSSに上書きされて消えるため、ここでも明示する
    border = style.get("gridline_color") or defaults["gridline"]
    rules = [f"background-color:{bg}", f"color:{fg}",
             "padding:2px 4px", "border:none",
             f"border-bottom:1px solid {border}",
             "font-weight:600",
             f"font-size:{header_font_size(style.get('font_size') or base_font_size)}px"]
    if style.get("font_family"):
        rules.append(f'font-family:"{style["font_family"]}"')
    return ("QHeaderView{background-color:" + bg + "}"
            "QHeaderView::section{" + ";".join(rules) + "}")


def apply_header_style(widget, style: dict, theme: str = "light",
                       base_font_size: int = 13) -> None:
    """見出しへ領域スタイルをタイトに当てる（フォントも小さく）。"""
    from PySide6.QtGui import QFont
    from .listcolumns import header_font_size
    captured = QFont(widget.font())
    widget.setStyleSheet(header_qss(style, theme, base_font_size))
    font = _font_after_qss(widget, style, captured)
    effective = style.get("font_size") or base_font_size \
        or font.pixelSize()
    font.setPixelSize(header_font_size(effective))
    _set_font_recursive(widget, font)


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
    font = smooth_text_font(font)
    size = _font_size_int(size)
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


def resolved_row_background(style: dict, visible_index: int,
                            theme: str = "light") -> str:
    """表示順の行背景色（未指定パリティはテーマ既定で確定）。

    片方だけ指定／両方未指定で空ブラシに任せると、Qt の
    alternate 背景（物理行番号基準）が表示順パリティと
    ずれて縞が潰れる。常に確定色を塗ることで防ぐ。
    """
    color = row_background(style, visible_index)
    if color:
        return color
    defaults = table_theme_defaults(theme)
    return defaults["row_odd"] if visible_index % 2 == 0 \
        else defaults["row_even"]


def table_theme_defaults(theme: str = "light") -> dict:
    """スレ一覧のテーマ既定色（グリッド線・選択・絞り込み一致）。"""
    return dict(_THEME_TABLE_DEFAULTS.get(
        theme, _THEME_TABLE_DEFAULTS["light"]))


def _relative_luminance(color: str) -> float:
    def channel(value: int) -> float:
        srgb = value / 255
        return srgb / 12.92 if srgb <= 0.04045 \
            else ((srgb + 0.055) / 1.055) ** 2.4
    r = channel(int(color[1:3], 16))
    g = channel(int(color[3:5], 16))
    b = channel(int(color[5:7], 16))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _readable_foreground(background: str) -> str:
    """背景色に対して読める文字色（コントラスト比が高い方）。

    単純な輝度しきい値だと中間色（#999999 等）で白文字が
    選ばれて読みにくくなるため、白と暗色の両方と比べる。
    """
    try:
        bg = _relative_luminance(background)
        dark = _relative_luminance("#1c1e21")
    except (TypeError, ValueError, IndexError):
        return "#1c1e21"
    contrast_white = 1.05 / (bg + 0.05)
    contrast_dark = (bg + 0.05) / (dark + 0.05)
    return "#ffffff" if contrast_white > contrast_dark else "#1c1e21"


def _resolve_pair(style: dict, bg_field: str, fg_field: str,
                  default_bg: str, default_fg: str) -> tuple[str, str]:
    """背景・文字の組を解決する。

    両方未指定はテーマ既定。背景だけ指定されたら文字色は
    その背景で読める色を自動で選ぶ（テーマ既定の文字色のままだと
    暗い背景を選んだときに読めなくなるため）。文字だけ指定されたら
    背景はテーマ既定。
    """
    bg = style.get(bg_field, "")
    fg = style.get(fg_field, "")
    if bg and fg:
        return bg, fg
    if bg:
        return bg, _readable_foreground(bg)
    if fg:
        return default_bg, fg
    return default_bg, default_fg


def list_selected_colors(style: dict,
                         theme: str = "light") -> tuple[str, str]:
    """選択行の (背景色, 文字色)。未指定はテーマ既定。"""
    defaults = table_theme_defaults(theme)
    return _resolve_pair(style, "selected_background", "selected_color",
                         defaults["selected_bg"], defaults["selected_fg"])


def list_filter_match_colors(style: dict,
                             theme: str = "light") -> tuple[str, str]:
    """絞り込み一致タイトルの (背景色, 文字色)。未指定はテーマ既定。"""
    defaults = table_theme_defaults(theme)
    return _resolve_pair(style, "filter_match_background",
                         "filter_match_color",
                         defaults["filter_match_bg"],
                         defaults["filter_match_fg"])


def list_text_color(style: dict, theme: str = "light") -> str:
    """スレ一覧の通常文字色（領域指定、未指定・壊れた値はテーマ既定）。

    ::item の QSS color でなくパレット（Text）で当てるための解決。
    QSS の ::item color はセルの前景ブラシ（勢い着色・新着列
    アクセント・絞り込み一致の文字色）より優先されてしまうため、
    通常文字色はパレット側に置き、セル側の色が勝てるようにする。
    """
    color = style.get("font_color", "")
    if isinstance(color, str) and _COLOR_RE.match(color.strip()):
        return color.strip().lower()
    return table_theme_defaults(theme)["foreground"]


def thread_table_qss(style: dict, theme: str = "light") -> str:
    """スレ一覧（QTableView、設定プレビューはQTableWidget）用 QSS。

    背景は表自体（奇数行）と alternate-background-color
    （偶数行）へ入れ、::item には背景・文字色・フォントを入れない。
    ::item に入れると偶奇色分け・選択ハイライトに加え、セルの
    前景ブラシ（勢い着色・新着列アクセント・絞り込み一致の文字色）
    と太字フォントまで潰してしまうため。通常文字色はパレット
    （list_text_color）、フォントは setFont 側で当てる
    （apply_thread_table_style）。
    選択行は設定色（未指定はテーマ色）を明示して、行背景と
    絞り込み一致ハイライト（セル背景）より優先させる。フォーカスが
    無いとき（:!active）も同じ色にして、複数選択・非フォーカスでも
    選択が見えるようにする。絞り込み一致色はセル背景側で当てる
    （boardops._refresh_thread_row_colors）ので QSS には出さない。
    グリッド線は指定時のみ出す（未指定はテーマ QSS の既定色）。
    行色・グリッド線・選択色の指定がなければ空（テーマ任せ。
    文字色・フォントだけの指定はパレット／setFont 側で効く）。
    """
    odd, even, grid = list_row_colors(style)
    table_rules = []
    if odd:
        table_rules.append(f"background-color:{odd}")
    if even:
        table_rules.append(f"alternate-background-color:{even}")
    if grid:
        table_rules.append(f"gridline-color:{grid}")
    selected_custom = bool(style.get("selected_background")
                           or style.get("selected_color"))
    if not table_rules and not selected_custom:
        return ""
    selected_bg, selected_fg = list_selected_colors(style, theme)
    # 選択色はプロパティでも明示する（::item:selected が効かない
    # 描画経路・非フォーカス時の保険）
    table_rules.append(f"selection-background-color:{selected_bg}")
    table_rules.append(f"selection-color:{selected_fg}")
    parts = ["QTableWidget, QTableView{"
             + ";".join(table_rules) + "}"]
    parts.append(
        "QTableWidget::item:selected,"
        "QTableWidget::item:selected:!active,"
        "QTableWidget::item:selected:disabled,"
        "QTableView::item:selected,"
        "QTableView::item:selected:!active,"
        "QTableView::item:selected:disabled{"
        f"background:{selected_bg};color:{selected_fg}" + "}")
    return "".join(parts)


def apply_thread_table_style(widget, style: dict,
                             theme: str = "light") -> None:
    """スレ一覧へ領域スタイルを当てる（未指定なら解除してテーマへ）。

    グリッド線（縦線）が消えないよう showGrid と偶奇色分けは
    常に有効にする。表示順基準の偶奇はセル背景でも当てるので、
    呼び出し側で _refresh_thread_row_colors を呼ぶこと。
    """
    from PySide6.QtGui import QFont as _QFont
    captured_font = _QFont(widget.font())
    widget.setShowGrid(True)
    # 偶奇は表示順基準でセル背景に確定色を塗るので、物理行
    # 基準の alternate 色分けは切る（二重管理で縞が潰れる）
    widget.setAlternatingRowColors(False)
    widget.setStyleSheet(thread_table_qss(style, theme))
    # 選択色はパレット（Highlight）でも当てる。QSS の
    # ::item:selected だけだと、フォーカスが無いときや描画経路に
    # よってはテーマ既定へ戻ってしまうため、Active/Inactive 両方へ
    # 同じ色を入れる。未指定に戻したときもテーマ既定を当て直して
    # 前回のカスタム色を残さない。通常文字色もパレット（Text）で
    # 当てる（::item の QSS color だと勢い着色等のセル前景を潰す）
    try:
        from PySide6.QtGui import QColor, QPalette
        selected_bg, selected_fg = list_selected_colors(style, theme)
        text_color = QColor(list_text_color(style, theme))
        palette = widget.palette()
        for group in (QPalette.ColorGroup.Active,
                      QPalette.ColorGroup.Inactive,
                      QPalette.ColorGroup.Disabled):
            palette.setColor(group, QPalette.ColorRole.Highlight,
                             QColor(selected_bg))
            palette.setColor(group,
                             QPalette.ColorRole.HighlightedText,
                             QColor(selected_fg))
            palette.setColor(group, QPalette.ColorRole.Text,
                             text_color)
            palette.setColor(group, QPalette.ColorRole.WindowText,
                             text_color)
        widget.setPalette(palette)
        viewport = widget.viewport()
        if viewport is not None:
            viewport.setPalette(palette)
    except Exception:  # noqa: BLE001 - QSS 側だけでも効く
        pass
    # QSS 適用で既存の文字サイズ設定へ戻らないよう当て直す
    _set_font_recursive(
        widget, _font_after_qss(widget, style, captured_font))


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
    size = _font_size_int(style["font_size"]) \
        or _font_size_int(base_size) or 15
    family = style["font_family"]
    if not isinstance(family, str):
        family = ""
    return family, max(6, min(72, size or 15))


def date_id_font(styles: dict) -> tuple[str, int]:
    """投稿日時・ID欄のフォント指定（種類, サイズpx）。

    未指定は ("", 0) で従来通り（スレビュー／ヒントの
    フォントとスキンの日時サイズ）。種類だけ・サイズだけの
    指定もできる。MaruGoR-AA 等のAA用フォントも、入って
    いればそのまま使える。
    """
    style = area_style(styles, "date_id")
    family = style["font_family"]
    if not isinstance(family, str):
        family = ""
    family = re.sub(r'["\';{}<>\\\x00-\x1f\x7f]', "",
                    family).strip()
    size = _font_size_int(style["font_size"])
    return family, (max(6, min(72, size)) if size else 0)


def font_choice_from_dialog_result(result) -> dict | None:
    """QFontDialog.getFont の結果を領域スタイルの変更へ変換する。

    PySide6 の getFont は (ok, font) の順で返す。getText /
    getInt の (value, ok) と逆なので、(font, ok) と受けると
    font が bool になり pixelSize() で例外になって、選択が
    プレビューにも保存にも反映されない（実機報告）。
    キャンセル（ok が偽）は None（変更なし）。
    """
    ok, font = result
    if not ok:
        return None
    size = font.pixelSize()
    if size <= 0 and font.pointSizeF() > 0:
        size = round(font.pointSizeF() * 96 / 72)
    return {"font_family": font.family(),
            "font_size": max(6, min(72, size)) if size else 0}


# 指定フォントが無い環境での代替順。日時・IDは英数字中心
# なので、本文と同じ日本語フォントへ落として質感を揃える
DATE_FONT_FALLBACKS = ("Yu Gothic UI", "Meiryo", "MS PGothic",
                       "Hiragino Sans", "sans-serif")


def date_font_family_css(family: str) -> str:
    """日時・ID欄の font-family 値（代替フォント付き）。

    指定フォント（MaruGoR-AA 等）が入っていない環境では
    代替フォントで描かれる。未指定なら空（従来通り）。
    """
    family = re.sub(r'["\';{}<>\\\x00-\x1f\x7f]', "",
                    family if isinstance(family, str) else "").strip()
    if not family:
        return ""
    names = [family] + [name for name in DATE_FONT_FALLBACKS
                        if name.lower() != family.lower()]
    return ",".join(
        name if name == "sans-serif" else f'"{name}"'
        for name in names)


def font_family_installed(family: str) -> bool | None:
    """フォントが入っているか。判定できなければ None。

    設定画面で「未インストールのため代替表示」と理由を
    出すために使う。描画自体は代替フォント付き指定で
    フォールバックするので、ここが None でも表示は続く。
    """
    family = family.strip() if isinstance(family, str) else ""
    if not family:
        return None
    try:
        from PySide6.QtGui import QFontDatabase
        families = QFontDatabase.families()
    except Exception:  # noqa: BLE001 - 判定不可でも表示は続ける
        return None
    if not families:
        # 一覧自体が取れていない（フォントDB未初期化等）のに
        # 「未インストール」と断定しない
        return None
    installed = {name.casefold() for name in families
                 if isinstance(name, str)}
    return family.casefold() in installed


def board_tab_container_height(tab_height, spin_size,
                               area_size=0) -> int:
    """板タブ容器（タブバーだけ）の最大高さpx。

    タブ高さを明示している場合はそちらを正とする。明示が
    無ければ実効フォントサイズ（色・フォント設定「その他」
    があればそちら、無ければ板タブ文字サイズ）に追随させる。
    固定40pxに戻すと、文字を大きくしたときにタブ文字が
    見切れる（起動時の apply_tab_size が apply_font_sizes の
    高さを上書きしていた）。
    """
    def _int(value) -> int:
        return _font_size_int(value)
    explicit = _int(tab_height)
    if explicit > 0:
        return explicit + 8
    effective = _int(area_size) or _int(spin_size) or 13
    return max(40, effective + 20)


def thread_font_style_block(family: str, size: int) -> str:
    """スレビューへフォントを効かせる <style> ブロック。

    Qt のリッチテキストでは body{font-size:...} だけでは dt/dd/div
    等の中身に効かないことがある（背景色が body CSS で付かず
    bgcolor 属性が必要だったのと同じ）。本文を包む要素へ直接
    指定し、スキンの style.css より後に差し込むことで、スキンの
    font-family/font-size 指定より設定を優先させる。名前行等の
    小さい文字は既定スキンの比率（13/15 等）で追随させる。
    """
    size = max(6, min(72, _font_size_int(size, 15) or 15))
    family = re.sub(r'["\';{}<>\\\x00-\x1f\x7f]', "",
                    family if isinstance(family, str) else "").strip()
    rules = [f"font-size:{size}px"]
    if family:
        rules.append(f'font-family:"{family}"')
    main = ";".join(rules)
    head = max(6, round(size * 13 / 15))
    small = max(6, round(size * 12 / 15))
    tiny = max(6, round(size * 10 / 15))
    title = max(6, round(size * 19 / 15))
    return ("<style>"
            f"body,div,p,dt,dd,li,td,th,blockquote{{{main}}}"
            f".res-head{{font-size:{head}px}}"
            f".thread-title{{font-size:{title}px}}"
            f".thread-meta{{font-size:{small}px}}"
            f".bookmark,.new-mark-line{{font-size:{small}px}}"
            f".new-mark,.badge{{font-size:{tiny}px}}"
            "</style>")

_FONT_TAG_RE = re.compile(r"<font\b([^>]*)>", re.IGNORECASE)


def strip_skin_font_attrs(html_text: str, *, strip_family: bool,
                          strip_size: bool) -> str:
    """スキンの <font face=/size=> を外して設定フォントを優先させる。

    ポップアップはラベルの setFont でヒント／スレビューの
    フォントを当てるが、PopupRes.html の <font face="..."> や
    <font size="2"> はその内側の文字へ直接効いて setFont を
    上書きしてしまう（設定した種類・サイズが効かない）。
    color 等の他の属性は残す。ポップアップとスレビュー
    （設定フォント優先時）で使う。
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
