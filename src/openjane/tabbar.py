"""多段タブバー — タブを折り返して複数行に表示する。"""

from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QPushButton, QTabWidget, QWidget


class MultiRowTabBar(QWidget):
    """QTabWidget のタブを折り返しボタン列として表示する。"""

    def __init__(self, tabs: QTabWidget, parent=None):
        super().__init__(parent)
        self.tabs = tabs
        self.buttons: list[QPushButton] = []
        self.on_context_menu = None  # (index, global_pos) -> None
        self._button_width = 0
        self._button_height = 0
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(2, 2, 2, 2)
        self._layout.setSpacing(2)
        tabs.currentChanged.connect(lambda _i: self.refresh())
        # 現在タブが変わらない追加・削除（右側のタブを閉じる等）でも
        # ボタン列が古いまま残らないよう、タブバーの増減にも追随する
        bar = tabs.tabBar()
        bar.tabInserted.connect(lambda _i: self.refresh())
        bar.tabRemoved.connect(lambda _i: self.refresh())
        bar.tabMoved.connect(lambda _f, _t: self.refresh())
        self.refresh()

    def set_button_size(self, width: int, height: int) -> None:
        self._button_width = width
        self._button_height = height
        self.refresh()

    def refresh(self) -> None:
        for button in self.buttons:
            self._layout.removeWidget(button)
            button.deleteLater()
        self.buttons = []
        # 折り返しは幅に応じて行を分ける簡易方式（1行8タブ）
        rows: list[QHBoxLayout] = []
        for index in range(self.tabs.count()):
            if index % 8 == 0:
                row = QHBoxLayout()
                row.setSpacing(2)
                rows.append(row)
            button = QPushButton(self.tabs.tabText(index), self)
            button.setCheckable(True)
            button.setChecked(index == self.tabs.currentIndex())
            button.setToolTip(self.tabs.tabToolTip(index))
            button.clicked.connect(
                lambda _c=False, i=index: self.tabs.setCurrentIndex(i))
            if self._button_width:
                button.setFixedWidth(self._button_width)
            if self._button_height:
                button.setFixedHeight(self._button_height)
            # 多段表示でもタブロック等の右クリックメニューを使えるように
            from PySide6.QtCore import Qt
            button.setContextMenuPolicy(
                Qt.ContextMenuPolicy.CustomContextMenu)
            button.customContextMenuRequested.connect(
                lambda pos, i=index, b=button:
                self.on_context_menu(i, b.mapToGlobal(pos))
                if self.on_context_menu else None)
            rows[-1].addWidget(button)
            self.buttons.append(button)
        # 既存レイアウトを組み直す
        while self._layout.count():
            item = self._layout.takeAt(0)
            if item.layout():
                item.layout().deleteLater()
        from PySide6.QtWidgets import QVBoxLayout
        outer = QVBoxLayout()
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(2)
        for row in rows:
            outer.addLayout(row)
        self._layout.addLayout(outer)
