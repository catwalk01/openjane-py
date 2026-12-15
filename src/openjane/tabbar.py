"""多段タブバー — タブを折り返して複数行に表示する。"""

from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QPushButton, QTabWidget, QWidget


class MultiRowTabBar(QWidget):
    """QTabWidget のタブを折り返しボタン列として表示する。"""

    def __init__(self, tabs: QTabWidget, parent=None):
        super().__init__(parent)
        self.tabs = tabs
        self.buttons: list[QPushButton] = []
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(2, 2, 2, 2)
        self._layout.setSpacing(2)
        tabs.currentChanged.connect(lambda _i: self.refresh())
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
