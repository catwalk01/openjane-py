"""Ctrl+F の検索先をフォーカス面・最後に触った面で決める。

スレ一覧の見出し・空き領域やタブバーはフォーカスを受け取らない
ことがあり、クリックしてもフォーカスがスレビュー側に残る。
その状態で focusWidget だけを見ると、スレ一覧やタブを触った
直後でもスレ内検索が開いてしまう。最後に押した面を覚えて
おき、検索欄自体にフォーカスがある場合を除いてそちらを
優先することで、触った範囲と開く検索を一致させる。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt

# 検索欄・その操作部品にフォーカスがある面。ここにいる間の
# Ctrl+F は開閉・解除の意味になるので、最後に触った面より
# フォーカスを優先する
SEARCH_CONTROL_SURFACES = frozenset({
    "board_search", "fav_search", "vertical_list",
    "vertical_find", "find", "past", "address", "editor",
})

# フォーカスがスレビューへ移っていても、最後に触ったのが
# こちらならそちらの検索を開く面
LAST_TOUCH_SURFACES = frozenset({"board", "fav", "list"})

# フォーカス自体が具体的な面を指している場合はそちらが正
FOCUS_SURFACES = frozenset({"board", "fav", "list"})


def classify_widget(widget, groups) -> str | None:
    """widget の祖先をたどり、最初に一致した面の名前を返す。

    groups は (面の名前, ルートウィジェット列) の順序付き列。
    具体的な部品（検索欄・タブバー等）を先に、ペイン全体を
    後ろに置くことで、スレタブバーはスレビューではなく
    一覧側として判定できる。
    """
    if widget is None:
        return None
    chain = []
    current = widget
    seen = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        chain.append(current)
        parent = getattr(current, "parentWidget", None)
        current = parent() if callable(parent) else None
    for surface, roots in groups:
        root_ids = {id(root) for root in roots if root is not None}
        if any(id(item) in root_ids for item in chain):
            return surface
    return None


def choose_search_surface(focus, last_touched, cursor) -> str:
    """Ctrl+F で開く検索の面を決める。"""
    if focus in SEARCH_CONTROL_SURFACES:
        return focus
    if focus in FOCUS_SURFACES:
        return focus
    if last_touched in LAST_TOUCH_SURFACES:
        return last_touched
    if focus:
        return focus
    if cursor:
        return cursor
    return "review"


class SearchSurfaceFilter(QObject):
    """最後に押した面を覚えるためのアプリ全体イベントフィルタ。

    押下と通常キーだけを見て、イベントは一切消費しない。
    修飾キー付きのキーはショートカット（Ctrl+F 自体を含む）
    なので面の記録には使わない。キーボードで面を移って
    文字キー等を押せば、その面が最後に触った面になる。
    """

    def __init__(self, callback, parent=None):
        super().__init__(parent)
        self._callback = callback

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        event_type = event.type()
        if event_type in (QEvent.Type.MouseButtonPress,
                          QEvent.Type.MouseButtonDblClick):
            self._callback(obj, event)
        elif event_type == QEvent.Type.KeyPress:
            modifiers = event.modifiers()
            if not modifiers & (
                    Qt.KeyboardModifier.ControlModifier
                    | Qt.KeyboardModifier.AltModifier
                    | Qt.KeyboardModifier.MetaModifier):
                self._callback(obj, event)
        return False
