"""中身のリンクをホバーできるポップアップ用ラベル。

従来の QLabel(Qt.ToolTip) はマウスを受け取れないため、
ポップアップの中の >>N / ID / 画像リンクへホバーしても
子ポップアップを重ねられなかった。Tool + フレームレス +
最前面で表示し、アクティブ化しない（フォーカスを奪わない）
ウィンドウにして、QLabel の linkHovered / linkActivated
（PySide6 スタブで実在確認済み）と enter/leave を拾う。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel


class HoverPopupLabel(QLabel):
    """リンクホバーと出入りをコールバックで知らせるポップアップ。

    on_enter / on_leave は引数なし、リンクのホバー・クリックは
    QLabel 標準シグナル linkHovered / linkActivated を使う。
    """

    def __init__(self, parent=None):
        super().__init__(
            parent,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint)
        # フォーカスを奪わない（書き込み欄や検索欄の入力を
        # ポップアップ表示で切らない）
        self.setAttribute(
            Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        self.setWordWrap(True)
        # リンクは自前で処理する（外部ブラウザを勝手に開かない）
        self.setOpenExternalLinks(False)
        # リンクホバーに加えて本文を選択できるようにする
        # （右クリックメニューのコピー・NGワード追加用。
        # TextSelectableByMouse / selectedText は PySide6
        # スタブで実在確認済み）
        self.setTextInteractionFlags(
            Qt.TextInteractionFlag.LinksAccessibleByMouse
            | Qt.TextInteractionFlag.TextSelectableByMouse)
        self.on_enter = lambda: None
        self.on_leave = lambda: None
        self.on_plain_click = lambda: None
        self.on_context_menu = lambda global_pos: None
        self.on_select_end = lambda: None
        self._popup_hover_url = ""
        # 左ボタン押下中（選択ドラッグ中）は子ポップアップ
        # 展開と猶予クローズを止めるための目印
        self._popup_selecting = False
        self._popup_press_pos = None
        # 選択ドラッグした直後の linkActivated を誤爆として
        # 止める目印（次の左押下で解除）
        self._popup_drag_selected = False

    def enterEvent(self, event):  # noqa: N802
        self.on_enter()
        super().enterEvent(event)

    def leaveEvent(self, event):  # noqa: N802
        self.on_leave()
        super().leaveEvent(event)


    def mousePressEvent(self, event):  # noqa: N802
        # リンクのクリックは linkActivated が処理する。画像
        # ポップアップ等リンクでない面のクリックだけ通知する
        if event.button() == Qt.MouseButton.LeftButton:
            self._popup_selecting = True
            self._popup_drag_selected = False
            self._popup_press_pos = event.position().toPoint()
            self.on_plain_click()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):  # noqa: N802
        if self._popup_selecting \
                and self._popup_press_pos is not None:
            delta = event.position().toPoint() \
                - self._popup_press_pos
            if delta.manhattanLength() > 4:
                self._popup_drag_selected = True
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._popup_selecting = False
            # 選択ドラッグで外へ出たまま離したら、猶予クローズ
            # 判定を再開させる（押下中は止めてあった）
            self.on_select_end()
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event):  # noqa: N802
        # ポップアップ内のレス番／ID上でもNG追加メニューを
        # 出せるよう、右クリックを親へ知らせる
        self.on_context_menu(event.globalPos())
        event.accept()
