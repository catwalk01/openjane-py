"""スレタブ分割・ドラッグ移動の設定サニタイズとドロップ判定。

GUIに依存しない純粋ロジックだけを置く（ヘッドレスでテスト可能）。
"""

from __future__ import annotations

import math

# ドラッグ中タブを識別するMIMEタイプ（実体はMainWindow側で保持し、
# MIMEには目印だけ入れる。外部アプリからのドロップと混同しない）
TAB_DRAG_MIME = "application/x-openjane-thread-tab"

MIN_RATIO_PERCENT = 20
MAX_RATIO_PERCENT = 80
# 未分割時に「端へドロップしたら分割」とみなす領域（右/下の割合）
EDGE_FRACTION = 0.25


def sanitize_ratio_percent(value) -> int:
    """分割時の左／上側の割合（%）を20〜80へ寄せる。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 50
    if isinstance(value, float) and not math.isfinite(value):
        return 50
    return max(MIN_RATIO_PERCENT,
               min(MAX_RATIO_PERCENT, int(round(value))))


def sanitize_split_ratio(value) -> float:
    """覚えた分割比率（左／上側の割合 0〜1）を安全な範囲へ寄せる。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.5
    if isinstance(value, float) and not math.isfinite(value):
        return 0.5
    return max(0.1, min(0.9, float(value)))


def effective_split_ratio(settings) -> float:
    """次に分割するときの左／上側の割合。

    「比率を覚える」がオンなら前回の比率、オフなら設定した
    既定の割合（%）を使う。
    """
    if getattr(settings, "split_remember_ratio", True):
        return sanitize_split_ratio(
            getattr(settings, "split_ratio", 0.5))
    return sanitize_ratio_percent(
        getattr(settings, "split_default_ratio_percent", 50)) / 100.0


def edge_split_orientation(x: float, y: float,
                           width: float, height: float):
    """未分割時のドロップ位置から分割の向きを決める。

    右端の領域なら左右分割（ドラッグしたタブが右側へ）、
    下端の領域なら上下分割（下側へ）。どちらでもなければ None。
    右下の角では、より端に近い方を優先する。
    """
    if width <= 0 or height <= 0:
        return None
    right = x >= width * (1.0 - EDGE_FRACTION)
    bottom = y >= height * (1.0 - EDGE_FRACTION)
    if right and bottom:
        # 角では端までの相対距離が小さい方
        return "horizontal" if (width - x) / width <= \
            (height - y) / height else "vertical"
    if right:
        return "horizontal"
    if bottom:
        return "vertical"
    return None


def insert_index_from_rects(rects, x: float) -> int:
    """タブ矩形（(左端, 幅) の並び）とドロップx座標から挿入位置。

    タブの左半分ならその前、右半分ならその後ろ。範囲外は
    先頭／末尾へ寄せる。
    """
    for i, (left, width) in enumerate(rects):
        if x < left + width / 2:
            return i
    return len(rects)
