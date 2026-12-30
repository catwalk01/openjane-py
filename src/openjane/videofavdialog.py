"""動画お気に入り一覧ダイアログ（Qt側）。

保存ロジックは videofavorites.py（Qtなし）に分けてある。
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout,
)


class VideoFavoritesDialog(QDialog):
    """動画お気に入り一覧（検索・再生・削除）。"""

    def __init__(self, parent, *, store, open_url, on_changed=None,
                 status_message=None, mosaic_needed=None,
                 reveal_mosaic=None):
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
        self._mosaic_needed = mosaic_needed
        self._reveal_mosaic = reveal_mosaic

        layout = QVBoxLayout(self)
        self.search = QLineEdit(self)
        self.search.setPlaceholderText("タイトル・URLで検索")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _t: self.reload())
        layout.addWidget(self.search)
        self.list = QListWidget(self)
        self.list.setSelectionMode(
            QListWidget.SelectionMode.ExtendedSelection)
        self.list.setIconSize(QSize(160, 90))
        self.list.setSpacing(4)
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
        self.reveal_btn = QPushButton("モザイクを解除", self)
        self.reveal_btn.clicked.connect(
            lambda _c=False: self.reveal_selected())
        close_btn = QPushButton("閉じる", self)
        close_btn.clicked.connect(self.close)
        row.addWidget(self.play_btn)
        row.addWidget(self.delete_btn)
        row.addWidget(self.reveal_btn)
        row.addStretch(1)
        row.addWidget(close_btn)
        layout.addLayout(row)
        self.reload()

    def reload(self) -> None:
        query = self.search.text()
        entries = self.store.entries(query)
        # 補完完了の再描画で選択を失わない
        selected = set(self._selected_urls()) \
            if hasattr(self, "list") else set()
        self.list.clear()
        for entry in entries:
            item = QListWidgetItem(
                f"{entry.display_title}\n"
                f"{entry.kind_label}・{entry.added_label}\n"
                f"{entry.url}",
                self.list)
            item.setData(Qt.ItemDataRole.UserRole, entry.url)
            item.setToolTip(
                f"{entry.display_title}\n{entry.url}")
            item.setIcon(QIcon(self._thumb_pixmap(entry)))
            item.setSizeHint(QSize(0, 98))
            if entry.url in selected:
                item.setSelected(True)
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

    def _is_mosaic(self, entry) -> bool:
        if self._mosaic_needed is None:
            return False
        try:
            return bool(self._mosaic_needed(entry.url))
        except Exception:  # noqa: BLE001
            return False

    def _thumb_pixmap(self, entry) -> QPixmap:
        pixmap = QPixmap()
        path = self.store.thumb_path(entry) \
            if hasattr(self.store, "thumb_path") else None
        if path is not None:
            pixmap = QPixmap(str(path))
        if pixmap.isNull():
            pixmap = QPixmap(160, 90)
            pixmap.fill(QColor("#20242b"))
            painter = QPainter(pixmap)
            painter.setPen(QColor("#cfd6df"))
            painter.drawText(
                pixmap.rect(), Qt.AlignmentFlag.AlignCenter,
                "▶\nサムネイルなし")
            painter.end()
            return pixmap
        pixmap = pixmap.scaled(
            160, 90, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation)
        if self._is_mosaic(entry):
            from .imagemask import mosaic_pixmap
            pixmap = mosaic_pixmap(pixmap)
        return pixmap

    def reveal_selected(self) -> None:
        urls = self._selected_urls()
        if not urls or self._reveal_mosaic is None:
            return
        if self._reveal_mosaic(urls[0]):
            self.reload()

    def _selected_urls(self) -> list[str]:
        return [item.data(Qt.ItemDataRole.UserRole)
                for item in self.list.selectedItems()]

    def _refresh_buttons(self) -> None:
        urls = self._selected_urls()
        selected = bool(urls)
        self.play_btn.setEnabled(selected)
        self.delete_btn.setEnabled(selected)
        entry = self.store.get(urls[0]) if urls and \
            hasattr(self.store, "get") else None
        self.reveal_btn.setEnabled(
            entry is not None and self._is_mosaic(entry)
            and self._reveal_mosaic is not None)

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
