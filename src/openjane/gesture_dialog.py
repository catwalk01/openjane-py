"""マウスジェスチャ編集ダイアログ。"""

from __future__ import annotations


from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .dialogutil import (guard_wheel_focus,
                         make_dialog_resizable,
                         resize_dialog_clamped)




class GestureCanvas(QWidget):
    """ジェスチャを描いて方向列を記録するキャンバス（CrxMouse式）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(260, 200)
        self.points: list[tuple[int, int]] = []
        self._drawing = False
        self.on_sequence = lambda seq: None

    def mousePressEvent(self, event) -> None:
        self._drawing = True
        self.points = [(int(event.position().x()),
                        int(event.position().y()))]
        self.update()

    def mouseMoveEvent(self, event) -> None:
        # ボタンを離した後のホバーで軌跡が伸びないようにする
        if self._drawing and event.buttons():
            self.points.append((int(event.position().x()),
                                int(event.position().y())))
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        if not self._drawing:
            return
        self._drawing = False
        self.points.append((int(event.position().x()),
                            int(event.position().y())))
        self.update()
        from .keyconf import gesture_sequence
        # 実行時と同じ閾値で判定する（編集画面で描けた
        # 小さいジェスチャが本番で別方向列になるのを防ぐ）
        seq = gesture_sequence(self.points)
        if seq:
            self.on_sequence(seq)

    def clear(self) -> None:
        self.points = []
        self._drawing = False
        self.update()

    def paintEvent(self, event) -> None:
        from PySide6.QtGui import QColor, QPainter, QPen
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(245, 245, 245))
        painter.setPen(QPen(QColor(180, 180, 180), 1))
        painter.drawRect(self.rect().adjusted(0, 0, -1, -1))
        if not self.points:
            painter.setPen(QColor(120, 120, 120))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                             "ここでドラッグして\nジェスチャを描く")
            return
        painter.setPen(QPen(QColor(30, 120, 220), 3))
        for a, b in zip(self.points, self.points[1:]):
            painter.drawLine(a[0], a[1], b[0], b[1])


class GestureDialog(QDialog):
    """マウスジェスチャ編集（mouse.dat）。描いて割り当てる。"""

    def __init__(self, parent, gestures: dict[str, str]):
        super().__init__(parent)
        self.setWindowTitle("マウスジェスチャ編集")
        make_dialog_resizable(self, minimum=(520, 400))
        resize_dialog_clamped(self, [640, 460], minimum=(520, 400))
        self.gestures = dict(gestures)
        self._current_seq = ""
        from PySide6.QtWidgets import QAbstractItemView, QTableWidget
        self.table = QTableWidget(0, 2, self)
        self.table.setHorizontalHeaderLabels(["ジェスチャ", "アクション"])
        self.table.horizontalHeader().setStretchLastSection(True)
        # セル直接編集は保存に反映されないので読み取り専用・行選択にする
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection)
        self.table.itemClicked.connect(self._on_row)
        # 矢印キーで選んだ行も読み込む（クリックだけにしない）
        self.table.currentCellChanged.connect(
            lambda row, _col, _prow, _pcol:
            self._on_row(self.table.item(row, 0))
            if row >= 0 and self.table.item(row, 0) is not None
            else None)
        self._refresh()
        self.canvas = GestureCanvas(self)
        self.canvas.on_sequence = self._on_drawn
        self.seq_label = QLabel("ジェスチャ: （未入力）", self)
        self.action_combo = QComboBox(self)
        from .keyconf import DEFAULT_ACTIONS
        for name, (_key, caption) in DEFAULT_ACTIONS.items():
            self.action_combo.addItem(f"{caption} ({name})", name)
        self.add_button = QPushButton("このジェスチャに割り当て", self)
        self.add_button.setEnabled(False)  # 描く/選ぶまでは押せない
        self.add_button.clicked.connect(self._add)
        del_button = QPushButton("選択を削除", self)
        del_button.clicked.connect(self._delete)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        right = QVBoxLayout()
        right.addWidget(QLabel(
            "右側でドラッグして描くと方向列になります", self))
        right.addWidget(self.canvas, 1)
        right.addWidget(self.seq_label)
        right.addWidget(self.action_combo)
        right.addWidget(self.add_button)
        right.addWidget(del_button)
        body = QHBoxLayout()
        body.addWidget(self.table, 1)
        body.addLayout(right, 1)
        layout = QVBoxLayout(self)
        layout.addLayout(body, 1)
        layout.addWidget(buttons)  # OK/キャンセルは下部に横並び
        # コンボ等でEnterを押しても割り当て／削除／OKが
        # 既定ボタンとして押されないようにする
        for button in (self.add_button, del_button,
                       buttons.button(
                           QDialogButtonBox.StandardButton.Ok),
                       buttons.button(
                           QDialogButtonBox.StandardButton.Cancel)):
            if button is not None:
                button.setAutoDefault(False)
                button.setDefault(False)
        guard_wheel_focus(self)

    def _on_drawn(self, seq: str) -> None:
        self._current_seq = seq
        self.seq_label.setText(f"ジェスチャ: {seq}")
        self.add_button.setEnabled(bool(seq))
        existing = self.gestures.get(seq)
        if existing:
            idx = self.action_combo.findData(existing)
            if idx >= 0:
                self.action_combo.setCurrentIndex(idx)

    def _on_row(self, item) -> None:
        seq = self.table.item(item.row(), 0).text()
        self.canvas.clear()  # 前の軌跡と選択中のジェスチャを混同しない
        self._on_drawn(seq)

    def _refresh(self) -> None:
        from PySide6.QtWidgets import QTableWidgetItem
        from .keyconf import DEFAULT_ACTIONS
        self.table.setRowCount(0)
        for seq, action in sorted(self.gestures.items()):
            caption = DEFAULT_ACTIONS.get(action, ("", action))[1]
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, 0, QTableWidgetItem(seq))
            self.table.setItem(row, 1, QTableWidgetItem(
                f"{caption} ({action})"))

    def _add(self) -> None:
        if self._current_seq:
            self.gestures[self._current_seq] = \
                self.action_combo.currentData()
            self._refresh()
            # 割り当てた行を選択状態にして結果が見えるようにする
            for row in range(self.table.rowCount()):
                if self.table.item(row, 0).text() == self._current_seq:
                    self.table.setCurrentCell(row, 0)
                    break

    def _delete(self) -> None:
        row = self.table.currentRow()
        if row >= 0 and self.table.item(row, 0) is not None:
            seq = self.table.item(row, 0).text()
            self.gestures.pop(seq, None)
            if seq == self._current_seq:
                self._current_seq = ""
                self.seq_label.setText("ジェスチャ: （未入力）")
                self.add_button.setEnabled(False)
            self._refresh()
