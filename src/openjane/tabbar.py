"""多段タブバー — タブを折り返して複数行に表示する。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QHBoxLayout, QPushButton, QTabWidget,
                               QVBoxLayout, QWidget)


class MultiRowTabBar(QWidget):
    """QTabWidget のタブを折り返しボタン列として表示する。

    1行の個数は固定せず、バーの幅と各ボタンの幅から詰める
    （タブ幅を大きく設定したときや窓が狭いときに右側が切れない）。
    非表示の間は組み直さず、表示されたときにまとめて作る
    （多段OFFでもタブ切替のたびにボタンを作り直していた）。
    """

    def __init__(self, tabs: QTabWidget, parent=None):
        super().__init__(parent)
        self.tabs = tabs
        self.buttons: list[QPushButton] = []
        self.on_context_menu = None  # (index, global_pos) -> None
        self.is_locked = None  # (index) -> bool。ロック中は🔒を付ける
        self._button_width = 0
        self._button_height = 0
        self._dirty = True
        self._last_width = 0
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(2, 2, 2, 2)
        self._layout.setSpacing(2)
        # QTabBar/QTabWidgetにtabInserted/tabRemovedというシグナルは無い
        # （同名のprotected仮想関数があるだけ。connectすると
        # 'builtin_function_or_method' object has no attribute 'connect'
        # で起動時に落ちる。2026-12-15に2回踏んだ）。
        # 追加・削除・タイトル変更は定期チェックで拾い、
        # タブ切替だけは実在するcurrentChangedで即時反映する
        # （ボタンが2つチェックされたまま最大0.5秒残るのを防ぐ）。
        from PySide6.QtCore import QTimer
        self._signature = None
        tabs.currentChanged.connect(lambda _i: self._poll())
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._poll)
        self._timer.start(500)

    def _poll(self) -> None:
        signature = (self.tabs.count(), self.tabs.currentIndex(),
                     tuple((self.tabs.tabText(i),
                            self.tabs.tabToolTip(i))
                           for i in range(self.tabs.count())))
        if signature != self._signature:
            self._signature = signature
            self._dirty = True
            if self.isVisible():
                self.refresh()

    def set_button_size(self, width: int, height: int) -> None:
        self._button_width = width
        self._button_height = height
        self.refresh()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._dirty:
            self.refresh()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        # 幅が変わったら行の詰め方も変わる（高さだけの変化では作り直さない）
        if self.isVisible() and self.width() != self._last_width:
            self.refresh()

    def _clear_layout(self, layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
            elif item.layout() is not None:
                self._clear_layout(item.layout())
                item.layout().deleteLater()

    def refresh(self) -> None:
        if not self.isVisible():
            self._dirty = True
            return
        self._dirty = False
        self._last_width = self.width()
        self._clear_layout(self._layout)
        self.buttons = []
        # タブ0件のときは余白の帯だけ残さない
        self.setMaximumHeight(0 if self.tabs.count() == 0 else 16777215)
        for index in range(self.tabs.count()):
            text = self.tabs.tabText(index)
            if self.is_locked is not None and self.is_locked(index):
                text = "🔒 " + text
            button = QPushButton(text, self)
            button.setCheckable(True)
            button.setChecked(index == self.tabs.currentIndex())
            button.setToolTip(self.tabs.tabToolTip(index))
            button.clicked.connect(
                lambda _c=False, i=index: self.tabs.setCurrentIndex(i))
            if self._button_width:
                # バーより広い指定でも右が切れて押せなくならないよう、
                # バーの幅に収まる範囲で頭打ちにする
                available = self.width() - 4
                button.setFixedWidth(
                    min(self._button_width, available)
                    if available > 0 else self._button_width)
            if self._button_height:
                button.setFixedHeight(self._button_height)
            # 多段表示でもタブロック等の右クリックメニューを使えるように
            button.setContextMenuPolicy(
                Qt.ContextMenuPolicy.CustomContextMenu)
            button.customContextMenuRequested.connect(
                lambda pos, i=index, b=button:
                self.on_context_menu(i, b.mapToGlobal(pos))
                if self.on_context_menu else None)
            self.buttons.append(button)
        # 幅に収まる分だけ1行に詰める（幅未確定の間は8個/行で仮置きし、
        # resizeEventで詰め直す）
        available = self.width() - 4
        row = None
        row_width = 0
        for position, button in enumerate(self.buttons):
            button_width = (
                min(self._button_width, available)
                if self._button_width and available > 0
                else self._button_width or button.sizeHint().width())
            if row is None or (available > 0
                               and row_width + button_width > available
                               and row.count() > 0) or \
                    (available <= 0 and position % 8 == 0):
                row = QHBoxLayout()
                row.setSpacing(2)
                self._layout.addLayout(row)
                row_width = 0
            row.addWidget(button)
            row_width += button_width + 2
        for i in range(self._layout.count()):
            row_layout = self._layout.itemAt(i).layout()
            if row_layout is not None:
                row_layout.addStretch(1)
        if self.buttons:
            self._layout.addStretch(0)
