"""タブサイズ（幅・高さpx）のサニタイズ・QSS 変換と並べ替え判定。

指定値はタブの外形サイズとして扱う。多段タブのボタンは
setFixedWidth/Height でそのまま外形になる一方、通常タブの
QTabBar::tab の min/max-width・height は内容サイズで、
テーマの padding（左右14px・上下7px）が外側に足される。
そのまま当てると通常タブだけ指定より大きく、多段と
大きさが揃わないので、QSS 側では padding 分を差し引く。
0 は自動（従来通り）。
"""

from __future__ import annotations

import math

# 0=自動。指定する場合はタブとして押せる下限へ寄せる
# （1px 等の極端な値でタブが潰れて戻せなくならないように）
MIN_TAB_WIDTH = 40
MAX_TAB_WIDTH = 400
MIN_TAB_HEIGHT = 18
MAX_TAB_HEIGHT = 80

# theme.py の QTabBar::tab padding: 7px 14px と対。
# テーマ側を変えたらここも合わせる（テストで照合する）
TAB_PADDING_X = 14
TAB_PADDING_Y = 7

# 多段タブでそろえやすい固定幅の候補（0=自動）。
# 数値欄では40〜400の任意値も指定できる
TAB_WIDTH_PRESETS = (0, 120, 160, 200, 240)

# 多段ボタンのテーマ padding（左右16px）＋枠線。
# 固定幅で文字を省略表示するときの差し引きに使う
MULTI_ROW_BUTTON_PADDING_X = 16
MULTI_ROW_BUTTON_BORDER_X = 1
# 状態マーク（●）のアイコンと文字の間隔
MULTI_ROW_MARK_WIDTH = 18


def _sanitize(value, low: int, high: int) -> int:
    if isinstance(value, bool) \
            or not isinstance(value, (int, float)) \
            or (isinstance(value, float)
                and not math.isfinite(value)):
        return 0
    value = int(value)
    if value <= 0:
        return 0
    return max(low, min(high, value))


def sanitize_tab_width(value) -> int:
    """タブ幅px。0=自動、指定時は40〜400へ寄せる。"""
    return _sanitize(value, MIN_TAB_WIDTH, MAX_TAB_WIDTH)


def sanitize_tab_height(value) -> int:
    """タブ高さpx。0=自動、指定時は18〜80へ寄せる。"""
    return _sanitize(value, MIN_TAB_HEIGHT, MAX_TAB_HEIGHT)


def effective_multi_row_width(configured, available) -> int:
    """多段ボタンの実効固定幅。0=自動。

    バーより広い指定でも右が切れて押せなくならないよう、
    バー内側の幅で頭打ちにする。幅未確定（available<=0）の
    間は指定値をそのまま返し、resize 時に詰め直す。
    """
    width = sanitize_tab_width(configured)
    if not width:
        return 0
    try:
        available = int(available)
    except (TypeError, ValueError):
        available = 0
    if available > 0:
        return max(1, min(width, available))
    return width


def multi_row_text_width(button_width, has_mark=False) -> int:
    """固定幅ボタンで文字に使える幅px（省略表示の判定用）。"""
    try:
        width = int(button_width)
    except (TypeError, ValueError):
        return 0
    reserved = (MULTI_ROW_BUTTON_PADDING_X
                + MULTI_ROW_BUTTON_BORDER_X) * 2
    if has_mark:
        reserved += MULTI_ROW_MARK_WIDTH
    return max(0, width - reserved)


def pack_multi_row_rows(widths, available, spacing=2) -> list[list[int]]:
    """ボタン幅の並びを行へ詰め、行ごとの位置リストを返す。

    間隔はボタンの間だけに数える（行末の余分な間隔まで
    数えると、ちょうど収まるはずのボタンが次行へ落ちて
    列がそろわなくなる）。幅未確定（available<=0）の間は
    8個/行で仮置きする。1個だけでも幅を超えるボタンは
    その行に単独で置く（無限に改行しない）。
    """
    widths = [max(0, int(w)) for w in widths]
    if not widths:
        return []
    try:
        available = int(available)
    except (TypeError, ValueError):
        available = 0
    if available <= 0:
        return [list(range(i, min(i + 8, len(widths))))
                for i in range(0, len(widths), 8)]
    rows: list[list[int]] = []
    row: list[int] = []
    row_width = 0
    for position, width in enumerate(widths):
        needed = width if not row else row_width + spacing + width
        if row and needed > available:
            rows.append(row)
            row = [position]
            row_width = width
        else:
            row.append(position)
            row_width = needed
    if row:
        rows.append(row)
    return rows


def tab_qss_rules(width, height) -> list[str]:
    """通常タブ用 QSS ルール（外形指定→内容サイズへ変換）。"""
    rules = []
    width = sanitize_tab_width(width)
    height = sanitize_tab_height(height)
    # 内容サイズへ下限を付けない。付けると最小指定
    # （幅40・高さ18）付近で外形が指定より大きくなり、
    # 固定サイズの多段ボタンと揃わなくなる
    # （高さ18〜21が全て外形22になっていた）。
    # サニタイズ済みの最小値なら内容は幅12・高さ4以上ある
    if width:
        content = width - TAB_PADDING_X * 2
        rules.append(f"min-width:{content}px;max-width:{content}px")
    if height:
        content = height - TAB_PADDING_Y * 2
        rules.append(
            f"min-height:{content}px;max-height:{content}px")
    return rules


def move_item(items, from_index, to_index) -> list:
    """ドラッグ並べ替えに合わせて中身の並びも動かす。

    範囲外・同位置では元の並びのまま（コピーを返す）。
    """
    items = list(items)
    if 0 <= from_index < len(items) and \
            0 <= to_index < len(items) and from_index != to_index:
        items.insert(to_index, items.pop(from_index))
    return items


def multi_row_drop_index(rects, x, y):
    """多段タブのドラッグ位置から落とし先の位置を返す。

    rects はボタン矩形 (x, y, w, h) の並び、x/y はバー内の
    座標。ボタン上ならその位置、間隔や行末・末尾より先では
    いちばん近いボタン（同距離なら先の位置）を返す。
    ボタンが無ければ None。
    """
    best = None
    best_distance = None
    for index, rect in enumerate(rects):
        rx, ry, rw, rh = rect
        dx = max(rx - x, 0, x - (rx + rw - 1))
        dy = max(ry - y, 0, y - (ry + rh - 1))
        distance = dx * dx + dy * dy
        if best_distance is None or distance < best_distance:
            best = index
            best_distance = distance
            if distance == 0:
                break
    return best
