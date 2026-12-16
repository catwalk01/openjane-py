"""ペイン配置プリセット（Jane Style の 2⇔3ペイン切替相当）。

配置の定義と「どのペインを見せるか」の判定だけを持つ純粋ロジック。
実際のドック移動・表示切替は windowops.WindowOpsMixin が行う。

- normal      3ペイン（通常）: 左=板一覧、右上=スレ一覧、右下=スレビュー
- two_pane    2ペイン: 左=板一覧、右=スレ一覧かスレビューのどちらか
              （Jane の「右側切替」で交互に切り替える）
- columns3    縦3列: 板一覧｜スレ一覧｜スレビュー
- review_only スレビューのみ: 板一覧・スレ一覧を隠して全面スレビュー
"""

from __future__ import annotations

# 配置名 → 表示メニュー等のラベル（並び順もこの順）
PANE_LAYOUTS: dict[str, str] = {
    "normal": "3ペイン（通常）",
    "two_pane": "2ペイン（右側切替）",
    "columns3": "縦3列",
    "review_only": "スレビューのみ",
}

# 2ペイン時に右側へ出すもの
PANE_RIGHT_SIDES: dict[str, str] = {
    "list": "スレ一覧",
    "review": "スレビュー",
}


def sanitize_pane_layout(value: object) -> str:
    """手編集等で壊れた配置名を通常配置へ寄せる。"""
    return value if isinstance(value, str) and value in PANE_LAYOUTS \
        else "normal"


def sanitize_pane_sizes(value: object, defaults=(260, 420),
                        minimums=(140, 240)) -> list[int]:
    """保存されたペイン幅/高さを [板一覧, スレ一覧] の妥当な値へ寄せる。"""
    sizes = []
    values = value if isinstance(value, (list, tuple)) else ()
    for i in range(2):
        raw = values[i] if i < len(values) else None
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            sizes.append(defaults[i])
        else:
            sizes.append(max(minimums[i], min(3000, int(raw))))
    return sizes


def sanitize_right_side(value: object) -> str:
    return value if isinstance(value, str) and value in PANE_RIGHT_SIDES \
        else "list"


def pane_visibility(layout: str, right_side: str = "list") -> dict[str, bool]:
    """配置ごとに板一覧/スレ一覧/スレビューの表示可否を返す。

    どの配置でも最低1つは見える（全部消えて戻れなくならない）。
    """
    layout = sanitize_pane_layout(layout)
    if layout == "review_only":
        return {"board": False, "list": False, "review": True}
    if layout == "two_pane":
        side = sanitize_right_side(right_side)
        return {"board": True,
                "list": side == "list",
                "review": side == "review"}
    # normal / columns3 は全部表示（並びだけが違う）
    return {"board": True, "list": True, "review": True}


def layout_for_visibility(board: bool, listing: bool, review: bool,
                          current: str = "normal",
                          right_side: str = "list"):
    """手動でペインを表示/非表示した結果が配置プリセットに一致すれば
    (配置, 右側) を返す。一致しなければ None（プリセット外の表示）。

    全部表示は通常配置。ただし縦3列のまま全部表示なら縦3列を保つ
    （並びは表示可否だけでは分からないため）。
    """
    visible = {"board": bool(board), "list": bool(listing),
               "review": bool(review)}
    if all(visible.values()):
        layout = "columns3" if sanitize_pane_layout(current) == \
            "columns3" else "normal"
        return layout, sanitize_right_side(right_side)
    for layout in ("two_pane", "review_only"):
        for side in ("list", "review"):
            if pane_visibility(layout, side) == visible:
                return layout, side
    return None


def toggle_two_three(layout: str) -> str:
    """Jane の「2⇔3ペイン切替」: 2ペインと通常（3ペイン）を往復する。

    縦3列・スレビューのみから押した場合は通常へ戻す
    （迷子にならないための逃げ道）。
    """
    return "two_pane" if sanitize_pane_layout(layout) == "normal" \
        else "normal"


def other_right_side(right_side: str) -> str:
    """Jane の「右側切替」: スレ一覧⇔スレビュー。"""
    return "review" if sanitize_right_side(right_side) == "list" else "list"
