"""人気レス抽出の三段階（被アンカー色分けと閾値共通）の純粋ロジック。

段階は被アンカー色分けの三段階と同一で、閾値は
anchor_color_thresholds[段階-1]。既定の選択段階は2で、
従来の popular_threshold（2段階目）と一致するため、旧設定の
ままでは抽出結果が変わらない。タブ色の「重要レスあり」判定は
従来通り2段階目（popular_threshold）を使う。
"""

from __future__ import annotations

DEFAULT_THRESHOLDS = [1, 3, 10]
STAGE_LABELS = ["1段階目", "2段階目", "3段階目"]


def sanitize_stage(value) -> int:
    """選択段階を1〜3へ寄せる（壊れた値は既定の2）。"""
    if isinstance(value, bool) or not isinstance(value, int):
        return 2
    return value if 1 <= value <= 3 else 2


def sanitize_thresholds(values) -> list:
    """三段階閾値を正の整数・昇順へ寄せる。"""
    raw = values if isinstance(values, (list, tuple)) else []
    out = []
    for i in range(3):
        v = raw[i] if i < len(raw) else None
        if isinstance(v, bool) or not isinstance(v, int) or v < 1:
            v = DEFAULT_THRESHOLDS[i]
        out.append(v)
    out.sort()
    return out


def extract_threshold(thresholds, stage) -> int:
    """選択段階の抽出閾値。"""
    return sanitize_thresholds(thresholds)[sanitize_stage(stage) - 1]


def stage_label(stage) -> str:
    return STAGE_LABELS[sanitize_stage(stage) - 1]


def popular_note(stage, threshold, shown, combined=False) -> str:
    """件数・0件理由の注記（全条件適用後の表示数基準）。"""
    head = (f"人気レス抽出（{stage_label(stage)}・"
            f"{threshold}アンカー以上）")
    if shown:
        return (f"{head}: 表示{shown}レス"
                + ("（他条件とのAND）" if combined else ""))
    if combined:
        return (f"{head}: 現在の条件に合う人気レスは"
                "ありません（他条件とのAND）")
    return (f"{head}: 該当するレスはありません"
            "（表示メニューで段階・閾値を下げられます）")
