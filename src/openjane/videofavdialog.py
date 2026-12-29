"""動画お気に入り一覧ダイアログ（Qt側）。

保存ロジックは videofavorites.py（Qtなし）に分けてある。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout,
)


class VideoFavoritesDialog(QDialog):
    """動画お気に入り一覧（検索・再生・削除）。"""

    def __init__(self, parent, *, store, open_url, on_changed=None,
                 status_message=None):
        super().__init__(parent)
        from .dialogutil import make_dialog_resizable, \
            resize_dialog_clamped
        make_dialog_resizable(self, minimum=(420, 320), size_grip=True)
        resize_dialog_clamped(self, [760, 520], minimum=(420, 320))
        self.setWindowTitle("動画お気に入り")
        self.store = store
        self._open_url = open_url
        self._on_changed = on_changed
        self._status = status_message or (lambda _m: None)

        layout = QVBoxLayout(self)
        self.search = QLineEdit(self)
        self.search.setPlaceholderText("タイトル・URLで検索")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _t: self.reload())
        layout.addWidget(self.search)
        self.list = QListWidget(self)
        self.list.setSelectionMode(
            QListWidget.SelectionMode.ExtendedSelection)
        self.list.itemDoubleClicked.connect(
            lambda _item: self.play_selected())
        self.list.itemSelectionChanged.connect(self._refresh_buttons)
        layout.addWidget(self.list, 1)
        self.empty_label = QLabel("", self)
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setWordWrap(True)
        layout.addWidget(self.empty_label)
        row = QHBoxLayout()
        self.play_btn = QPushButton("再生", self)
        self.play_btn.clicked.connect(
            lambda _c=False: self.play_selected())
        self.delete_btn = QPushButton("削除", self)
        self.delete_btn.clicked.connect(
            lambda _c=False: self.delete_selected())
        close_btn = QPushButton("閉じる", self)
        close_btn.clicked.connect(self.close)
        row.addWidget(self.play_btn)
        row.addWidget(self.delete_btn)
        row.addStretch(1)
        row.addWidget(close_btn)
        layout.addLayout(row)
        self.reload()

    def reload(self) -> None:
        query = self.search.text()
        entries = self.store.entries(query)
        self.list.clear()
        for entry in entries:
            item = QListWidgetItem(
                f"{entry.display_title}\n"
                f"{entry.kind_label}・{entry.added_label}・{entry.url}",
                self.list)
            item.setData(Qt.ItemDataRole.UserRole, entry.url)
            item.setToolTip(entry.url)
        total = len(self.store.entries())
        if entries:
            self.empty_label.setText(f"{len(entries)}件")
            if self.list.currentRow() < 0:
                self.list.setCurrentRow(0)
        elif total:
            self.empty_label.setText(
                "検索に一致する動画お気に入りはありません")
        else:
            self.empty_label.setText(
                "動画お気に入りはまだありません。"
                "動画ビューアの「☆ お気に入り」で登録できます")
        self._refresh_buttons()

    def _selected_urls(self) -> list[str]:
        return [item.data(Qt.ItemDataRole.UserRole)
                for item in self.list.selectedItems()]

    def _refresh_buttons(self) -> None:
        selected = bool(self._selected_urls())
        self.play_btn.setEnabled(selected)
        self.delete_btn.setEnabled(selected)

    def play_selected(self) -> None:
        urls = self._selected_urls()
        if not urls:
            self._status("再生する動画お気に入りを選択してください")
            return
        # 複数選択でも意図しない大量タブを開かないよう先頭だけ
        self._open_url(urls[0])

    def delete_selected(self) -> None:
        urls = self._selected_urls()
        if not urls:
            return
        answer = QMessageBox.question(
            self, "動画お気に入りの削除",
            f"選択した{len(urls)}件を動画お気に入りから削除しますか？",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        removed = self.store.remove(urls)
        error = self.store.save()
        if error:
            self._status(f"動画お気に入りを保存できませんでした: {error}")
        else:
            self._status(f"動画お気に入りを{removed}件削除しました")
        self.reload()
        if self._on_changed is not None:
            self._on_changed()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Delete \
                and self.list.hasFocus():
            self.delete_selected()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) \
                and self.list.hasFocus():
            self.play_selected()
            return
        super().keyPressEvent(event)
