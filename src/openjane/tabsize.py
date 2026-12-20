"""タブサイズ（幅・高さpx）のサニタイズと QSS 変換。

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
