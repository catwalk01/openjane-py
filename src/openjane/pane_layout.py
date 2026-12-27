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


def dock_title_bar_visible(setting: object,
                           floating: bool = False) -> bool:
    """ドックタイトルバーを出すか。

    設定で隠していても、分離中（別ウィンドウ）は移動・結合・
    閉じる操作手段を失わないよう出す。結合し直したら設定通り
    隠れる。壊れた設定値は表示側へ寄せる。
    """
    return setting is not False or bool(floating)


def board_tabs_strip_visible(auto_hide: object,
                             hover_shown: bool = False) -> bool:
    """板タブ帯を出すか。自動非表示中はホバー一時表示の間だけ。"""
    return auto_hide is not True or bool(hover_shown)


def sanitize_pane_visible_override(value: object) -> bool | None:
    """手動表示／非表示の上書き。True/False 以外は「上書きなし」。"""
    return value if value is True or value is False else None


def effective_pane_visibility(
        layout: str, right_side: str = "list",
        board_override: object = None,
        listing_override: object = None) -> dict[str, bool]:
    """配置プリセットへ手動表示／非表示の上書きを当てた表示可否。

    板一覧だけ手動で隠す等、プリセットに無い組み合わせも
    再起動後に戻らないよう、上書きを config に保存して
    起動時にここで当てる。全部隠れる組み合わせだけは
    スレビューを出して、戻れなくならないようにする。
    """
    visible = pane_visibility(layout, right_side)
    board = sanitize_pane_visible_override(board_override)
    listing = sanitize_pane_visible_override(listing_override)
    if board is not None:
        visible["board"] = board
    if listing is not None:
        visible["list"] = listing
    if not any(visible.values()):
        visible["review"] = True
    return visible


def manual_pane_state(board: bool, listing: bool, review: bool,
                      current: str = "normal",
                      right_side: str = "list",
                      board_pinned: bool = False):
    """手動表示／非表示の結果を保存すべき状態へ変換する。

    戻り値は (配置, 右側, 板一覧上書き, スレ一覧上書き)。
    結果がプリセットに一致すれば従来どおり配置として保存し
    上書きは消す。一致しなければ配置は変えず、プリセット
    から外れた分だけを上書きとして保存する（板一覧だけ
    隠した状態が再起動で戻らない）。
    ピン留めで出ている板一覧は手動表示ではないので、
    上書き True にはしない（解除したら元の表示へ戻る）。
    """
    matched = layout_for_visibility(
        board, listing, review, current, right_side)
    if matched is not None:
        layout, side = matched
        return layout, side, None, None
    layout = sanitize_pane_layout(current)
    side = sanitize_right_side(right_side)
    base = pane_visibility(layout, side)
    board_override = None if bool(board) == base["board"] \
        or (board_pinned and board) else bool(board)
    listing_override = None if bool(listing) == base["list"] \
        else bool(listing)
    return layout, side, board_override, listing_override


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
