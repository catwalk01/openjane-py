"""画像キャッシュビューワー（履歴一覧・タグ・メモ）。

画像ビューアとは別に、VwCache へ溜め込んだ画像を履歴として
眺めるための窓。取得日時・サイズ・タグ・種類・検索語で
絞り込み、タグ付けとメモ書きができ、ダブルクリックで
画像ビューア（動画フレームは動画プレイヤー）で開く。

件数が多くても固まらないよう:
- フォルダ走査（statだけ）はワーカースレッド
- 一覧は QListView＋モデルで、サムネイルは表示分だけ
  DecorationRole で遅延デコード（縮小デコード＋LRU上限）
- 絞り込み・並べ替えはメタデータだけの純粋処理
"""

from __future__ import annotations

import time
from collections import OrderedDict
from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import (QAbstractListModel, QDate, QModelIndex,
                            QSize, Qt)
from PySide6.QtGui import (QGuiApplication, QIcon, QImageReader,
                           QPixmap)
from PySide6.QtWidgets import (
    QComboBox,
    QDateEdit,
    QDialog,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .asyncutil import run_async
from .cacheindex import (KIND_LABELS, CacheEntry, filter_entries,
                         format_datetime, format_size,
                         merge_entries, parse_tags,
                         scan_cache_files)

THUMB_W, THUMB_H = 128, 96
# サムネイルのデコード済み保持上限（表示分だけ作り、古い分から捨てる）
THUMB_CACHE_MAX = 400
# これより大きいファイルはサムネイルをデコードしない（固まり防止）
THUMB_DECODE_MAX_BYTES = 64 * 1024 * 1024

_DATE_PRESETS = (
    ("すべて", None),
    ("今日", 0),
    ("過去7日", 7),
    ("過去30日", 30),
    ("過去1年", 365),
    ("期間を指定", "custom"),
)
_SORT_ITEMS = (
    ("取得日時: 新しい順", "date_desc"),
    ("取得日時: 古い順", "date_asc"),
    ("サイズ: 大きい順", "size_desc"),
    ("サイズ: 小さい順", "size_asc"),
    ("URL順", "url"),
)


def date_range_for_preset(preset, now=None):
    """日付プリセット → (開始epoch, 終了epoch)。Noneは制限なし。"""
    if preset is None or preset == "custom":
        return (None, None)
    moment = datetime.fromtimestamp(now or time.time())
    if preset == 0:
        start = moment.replace(hour=0, minute=0, second=0,
                               microsecond=0)
        return (start.timestamp(), None)
    start = moment - timedelta(days=int(preset))
    return (start.timestamp(), None)


class _CacheListModel(QAbstractListModel):
    """キャッシュ一覧モデル。サムネイルは表示分だけ遅延生成。"""

    def __init__(self, parent, mosaic_needed):
        super().__init__(parent)
        self.entries: list[CacheEntry] = []
        self._mosaic_needed = mosaic_needed
        self._thumbs: OrderedDict = OrderedDict()

    def set_entries(self, entries) -> None:
        self.beginResetModel()
        self.entries = list(entries or [])
        self.endResetModel()

    def entry_at(self, row: int) -> CacheEntry | None:
        return self.entries[row] \
            if 0 <= row < len(self.entries) else None

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.entries)

    def clear_thumbs(self) -> None:
        self._thumbs.clear()
        if self.entries:
            self.dataChanged.emit(
                self.index(0), self.index(len(self.entries) - 1))

    def _thumbnail(self, entry: CacheEntry) -> QPixmap:
        mosaic = bool(self._mosaic_needed(entry)) \
            if self._mosaic_needed else False
        key = (entry.digest, mosaic)
        cached = self._thumbs.get(key)
        if cached is not None:
            self._thumbs.move_to_end(key)
            return cached
        pixmap = QPixmap()
        if entry.size <= THUMB_DECODE_MAX_BYTES:
            reader = QImageReader(str(entry.path))
            reader.setAutoTransform(True)
            size = reader.size()
            if size.isValid() and size.width() > 0:
                scaled = size.scaled(
                    THUMB_W, THUMB_H,
                    Qt.AspectRatioMode.KeepAspectRatio)
                reader.setScaledSize(scaled)
            image = reader.read()
            if not image.isNull():
                pixmap = QPixmap.fromImage(image)
        if pixmap.isNull():
            pixmap = QPixmap(THUMB_W, THUMB_H)
            pixmap.fill(Qt.GlobalColor.lightGray)
        elif mosaic:
            from .imagemask import mosaic_pixmap
            pixmap = mosaic_pixmap(pixmap)
        self._thumbs[key] = pixmap
        while len(self._thumbs) > THUMB_CACHE_MAX:
            self._thumbs.popitem(last=False)
        return pixmap

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        entry = self.entry_at(index.row()) \
            if index.isValid() else None
        if entry is None:
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            lines = [entry.title,
                     f"{format_datetime(entry.fetched_at)}"
                     f" / {format_size(entry.size)}"]
            if entry.tags:
                lines.append(
                    " ".join(f"#{t}" for t in entry.tags))
            return "\n".join(lines)
        if role == Qt.ItemDataRole.DecorationRole:
            return QIcon(self._thumbnail(entry))
        if role == Qt.ItemDataRole.ToolTipRole:
            lines = [entry.url or "URL不明（旧キャッシュ）",
                     f"{entry.kind_label} / "
                     f"{format_datetime(entry.fetched_at)} / "
                     f"{format_size(entry.size)}"]
            if entry.tags:
                lines.append(
                    "タグ: " + ", ".join(entry.tags))
            if entry.memo:
                lines.append(entry.memo[:200])
            return "\n".join(lines)
        if role == Qt.ItemDataRole.UserRole:
            return entry.digest
        return None


class CacheViewerDialog(QDialog):
    """キャッシュ履歴の窓（非モーダル、1つだけ保持して使い回す）。"""

    def __init__(self, parent, *, store, cache_dir_provider,
                 open_entry, mosaic_needed, reveal_entry,
                 delete_entries, status_message):
        super().__init__(parent)
        self.setWindowTitle("画像キャッシュ履歴")
        self.setModal(False)
        from .dialogutil import (make_dialog_resizable,
                                 resize_dialog_clamped)
        make_dialog_resizable(self, minimum=(640, 420))
        resize_dialog_clamped(self, [1080, 680],
                              minimum=(640, 420))
        self._store = store
        self._cache_dir_provider = cache_dir_provider
        self._open_entry = open_entry
        self._mosaic_needed = mosaic_needed
        self._reveal_entry = reveal_entry
        self._delete_entries = delete_entries
        self._status_message = status_message
        self._all_entries: list[CacheEntry] = []
        self._loading = False
        self._current_digest = ""
        self._detail_dirty = False

        # --- 絞り込み行 ---
        self.search_edit = QLineEdit(self)
        self.search_edit.setPlaceholderText(
            "URL・タグ・メモで検索")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(
            lambda _t: self._apply_filter())
        self.tag_combo = QComboBox(self)
        self.tag_combo.setEditable(True)
        self.tag_combo.lineEdit().setPlaceholderText("タグ")
        self.tag_combo.currentTextChanged.connect(
            lambda _t: self._apply_filter())
        self.kind_combo = QComboBox(self)
        self.kind_combo.addItem("種類: すべて", "")
        for kind, label in KIND_LABELS.items():
            self.kind_combo.addItem(label, kind)
        self.kind_combo.currentIndexChanged.connect(
            lambda _i: self._apply_filter())
        self.date_combo = QComboBox(self)
        for label, preset in _DATE_PRESETS:
            self.date_combo.addItem(label, preset)
        self.date_combo.currentIndexChanged.connect(
            lambda _i: self._on_date_preset_changed())
        self.date_from = QDateEdit(self)
        self.date_to = QDateEdit(self)
        for edit in (self.date_from, self.date_to):
            edit.setCalendarPopup(True)
            edit.setDisplayFormat("yyyy-MM-dd")
            edit.setEnabled(False)
            edit.dateChanged.connect(
                lambda _d: self._apply_filter())
        self.date_from.setDate(QDate.currentDate().addMonths(-1))
        self.date_to.setDate(QDate.currentDate())
        self.size_min = QDoubleSpinBox(self)
        self.size_max = QDoubleSpinBox(self)
        for spin, label in ((self.size_min, "最小"),
                            (self.size_max, "最大")):
            spin.setRange(0, 10240)
            spin.setDecimals(1)
            spin.setSuffix(" MB")
            spin.setSpecialValueText(f"{label}: 制限なし")
            spin.valueChanged.connect(
                lambda _v: self._apply_filter())
        self.sort_combo = QComboBox(self)
        for label, sort in _SORT_ITEMS:
            self.sort_combo.addItem(label, sort)
        self.sort_combo.currentIndexChanged.connect(
            lambda _i: self._apply_filter())
        self.refresh_btn = QPushButton("再読み込み", self)
        self.refresh_btn.clicked.connect(
            lambda _c=False: self.reload())
        filter_row = QHBoxLayout()
        filter_row.addWidget(self.search_edit, 2)
        filter_row.addWidget(self.tag_combo, 1)
        filter_row.addWidget(self.kind_combo)
        filter_row.addWidget(self.date_combo)
        filter_row.addWidget(self.date_from)
        filter_row.addWidget(QLabel("〜", self))
        filter_row.addWidget(self.date_to)
        filter_row.addWidget(self.size_min)
        filter_row.addWidget(self.size_max)
        filter_row.addWidget(self.sort_combo)
        filter_row.addWidget(self.refresh_btn)

        # --- 一覧 ---
        self.model = _CacheListModel(self, mosaic_needed)
        self.view = QListView(self)
        self.view.setModel(self.model)
        self.view.setViewMode(QListView.ViewMode.IconMode)
        self.view.setIconSize(QSize(THUMB_W, THUMB_H))
        self.view.setGridSize(QSize(THUMB_W + 24, THUMB_H + 64))
        self.view.setResizeMode(QListView.ResizeMode.Adjust)
        self.view.setMovement(QListView.Movement.Static)
        self.view.setSelectionMode(
            QListView.SelectionMode.ExtendedSelection)
        self.view.setUniformItemSizes(True)
        self.view.setWordWrap(True)
        self.view.doubleClicked.connect(self._on_double_clicked)
        selection = self.view.selectionModel()
        selection.currentChanged.connect(
            lambda _c, _p: self._show_detail())
        selection.selectionChanged.connect(
            lambda _s, _d: self._show_detail())

        # --- 詳細 ---
        detail = QWidget(self)
        detail_layout = QVBoxLayout(detail)
        self.preview = QLabel("画像を選んでください", detail)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(240, 180)
        self.preview.setWordWrap(True)
        self.info_label = QLabel("", detail)
        self.info_label.setWordWrap(True)
        self.info_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        self.tags_edit = QLineEdit(detail)
        self.tags_edit.setPlaceholderText(
            "タグ（カンマ・空白区切り）")
        self.memo_edit = QTextEdit(detail)
        self.memo_edit.setPlaceholderText("メモ")
        self.memo_edit.setMaximumHeight(110)
        for edit in (self.tags_edit,):
            edit.textChanged.connect(
                lambda _t: self._mark_detail_dirty())
        self.memo_edit.textChanged.connect(
            self._mark_detail_dirty)
        self.save_btn = QPushButton("タグ・メモを保存", detail)
        self.save_btn.clicked.connect(
            lambda _c=False: self._save_detail())
        self.open_btn = QPushButton(
            "画像ビューアで開く", detail)
        self.open_btn.clicked.connect(
            lambda _c=False: self._open_current())
        self.reveal_btn = QPushButton("モザイクを解除", detail)
        self.reveal_btn.clicked.connect(
            lambda _c=False: self._reveal_current())
        self.copy_url_btn = QPushButton("URLをコピー", detail)
        self.copy_url_btn.clicked.connect(
            lambda _c=False: self._copy_url())
        self.delete_btn = QPushButton(
            "選択したキャッシュを削除", detail)
        self.delete_btn.clicked.connect(
            lambda _c=False: self._delete_selected())
        detail_layout.addWidget(self.preview)
        detail_layout.addWidget(self.info_label)
        detail_layout.addWidget(QLabel("タグ", detail))
        detail_layout.addWidget(self.tags_edit)
        detail_layout.addWidget(QLabel("メモ", detail))
        detail_layout.addWidget(self.memo_edit)
        detail_layout.addWidget(self.save_btn)
        detail_layout.addWidget(self.open_btn)
        detail_layout.addWidget(self.reveal_btn)
        detail_layout.addWidget(self.copy_url_btn)
        detail_layout.addWidget(self.delete_btn)
        detail_layout.addStretch(1)

        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        splitter.addWidget(self.view)
        splitter.addWidget(detail)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        self.count_label = QLabel("", self)
        layout = QVBoxLayout(self)
        layout.addLayout(filter_row)
        layout.addWidget(splitter, 1)
        layout.addWidget(self.count_label)

    # --- 読み込み・絞り込み --------------------------------------
    def reload(self) -> None:
        if self._loading:
            return
        cache_dir = self._cache_dir_provider()
        if cache_dir is None:
            self._all_entries = []
            self.model.set_entries([])
            self.count_label.setText(
                "画像キャッシュが無効です"
                "（設定→閲覧→画像・動画で有効にできます）")
            self._show_detail()
            return
        self._loading = True
        self.refresh_btn.setEnabled(False)
        self.count_label.setText("キャッシュを読み込み中…")
        self._store.load()
        run_async(
            self, lambda d=cache_dir: scan_cache_files(d),
            self._on_scanned,
            on_error=self._on_scan_error)

    def _on_scanned(self, scanned) -> None:
        self._loading = False
        self.refresh_btn.setEnabled(True)
        self._store.prune(
            {digest for digest, _p, _m, _s in scanned})
        self._all_entries = merge_entries(
            scanned, self._store.entries)
        self._refresh_tag_candidates()
        self._apply_filter()
        if not scanned:
            cache_dir = self._cache_dir_provider()
            self.count_label.setText(
                f"キャッシュはまだありません（{cache_dir}）")

    def _on_scan_error(self, message: str) -> None:
        self._loading = False
        self.refresh_btn.setEnabled(True)
        self.count_label.setText(
            f"キャッシュを読み込めませんでした: {message}")

    def _refresh_tag_candidates(self) -> None:
        current = self.tag_combo.currentText()
        self.tag_combo.blockSignals(True)
        try:
            self.tag_combo.clear()
            self.tag_combo.addItem("")
            for tag in self._store.all_tags():
                self.tag_combo.addItem(tag)
            self.tag_combo.setCurrentText(current)
        finally:
            self.tag_combo.blockSignals(False)

    def _on_date_preset_changed(self) -> None:
        custom = self.date_combo.currentData() == "custom"
        self.date_from.setEnabled(custom)
        self.date_to.setEnabled(custom)
        self._apply_filter()

    def _date_range(self):
        preset = self.date_combo.currentData()
        if preset == "custom":
            start = datetime(
                self.date_from.date().year(),
                self.date_from.date().month(),
                self.date_from.date().day())
            end = datetime(
                self.date_to.date().year(),
                self.date_to.date().month(),
                self.date_to.date().day(),
                23, 59, 59)
            if end < start:
                start, end = end.replace(
                    hour=0, minute=0, second=0), \
                    start.replace(hour=23, minute=59, second=59)
            return (start.timestamp(), end.timestamp())
        return date_range_for_preset(preset)

    def _apply_filter(self) -> None:
        # 生成途中のシグナル（日付欄の初期値設定等）では
        # まだ無い部品を触らない
        if self._loading or not hasattr(self, "size_min") \
                or not hasattr(self, "model"):
            return
        date_from, date_to = self._date_range()
        entries = filter_entries(
            self._all_entries,
            query=self.search_edit.text(),
            tag=self.tag_combo.currentText(),
            kind=self.kind_combo.currentData() or "",
            date_from=date_from, date_to=date_to,
            size_min=int(self.size_min.value() * 1024 * 1024),
            size_max=int(self.size_max.value() * 1024 * 1024),
            sort=self.sort_combo.currentData() or "date_desc")
        keep = self._current_digest
        self.model.set_entries(entries)
        total_size = sum(e.size for e in entries)
        if self._all_entries:
            self.count_label.setText(
                f"{len(entries)}件 / 全{len(self._all_entries)}件"
                f"（表示分 {format_size(total_size)}）"
                + ("　絞り込みに合うキャッシュがありません"
                   if not entries else ""))
        # 絞り込み後も選択中が残っていれば選び直す
        if keep:
            for row, entry in enumerate(entries):
                if entry.digest == keep:
                    self.view.setCurrentIndex(
                        self.model.index(row))
                    break
        self._show_detail()

    # --- 詳細・編集 ------------------------------------------------
    def _selected_entries(self) -> list[CacheEntry]:
        rows = {index.row() for index in
                self.view.selectionModel().selectedIndexes()}
        return [self.model.entries[row] for row in sorted(rows)
                if 0 <= row < len(self.model.entries)]

    def _current_entry(self) -> CacheEntry | None:
        index = self.view.currentIndex()
        return self.model.entry_at(index.row()) \
            if index.isValid() else None

    def _mark_detail_dirty(self) -> None:
        self._detail_dirty = True

    def _show_detail(self) -> None:
        entry = self._current_entry()
        selected = self._selected_entries()
        if entry is None:
            if self._detail_dirty and self._current_digest:
                self._save_detail(silent=True)
            self._current_digest = ""
            self.preview.setPixmap(QPixmap())
            self.preview.setText("画像を選んでください")
            self.info_label.setText("")
            for widget in (self.save_btn, self.open_btn,
                           self.reveal_btn, self.copy_url_btn,
                           self.delete_btn, self.tags_edit,
                           self.memo_edit):
                widget.setEnabled(False)
            return
        if entry.digest != self._current_digest:
            # 未保存の編集は選択を移す前に保存する（捨てない）
            if self._detail_dirty and self._current_digest:
                self._save_detail(silent=True)
            self._current_digest = entry.digest
            self.tags_edit.blockSignals(True)
            self.memo_edit.blockSignals(True)
            try:
                self.tags_edit.setText(", ".join(entry.tags))
                self.memo_edit.setPlainText(entry.memo)
            finally:
                self.tags_edit.blockSignals(False)
                self.memo_edit.blockSignals(False)
            self._detail_dirty = False
        mosaic = bool(self._mosaic_needed(entry)) \
            if self._mosaic_needed else False
        pixmap = self.model._thumbnail(entry)
        preview = pixmap.scaled(
            320, 240, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation)
        self.preview.setPixmap(preview)
        dimensions = ""
        reader = QImageReader(str(entry.path))
        size = reader.size()
        if size.isValid():
            dimensions = f"{size.width()}×{size.height()} / "
        self.info_label.setText(
            f"{entry.url or 'URL不明（旧キャッシュ）'}\n"
            f"{entry.kind_label} / {dimensions}"
            f"{format_size(entry.size)}\n"
            f"取得: {format_datetime(entry.fetched_at)}"
            + (f"\n選択中: {len(selected)}件"
               if len(selected) > 1 else ""))
        self.save_btn.setEnabled(True)
        self.open_btn.setEnabled(True)
        self.open_btn.setText(
            "動画プレイヤーで開く"
            if entry.kind == "video_frame"
            else "画像ビューアで開く")
        self.reveal_btn.setEnabled(mosaic)
        self.copy_url_btn.setEnabled(bool(entry.url))
        self.delete_btn.setEnabled(bool(selected))
        self.tags_edit.setEnabled(True)
        self.memo_edit.setEnabled(True)

    def _save_detail(self, silent: bool = False) -> bool:
        entry = None
        for candidate in self._all_entries:
            if candidate.digest == self._current_digest:
                entry = candidate
                break
        if entry is None:
            return False
        tags = parse_tags(self.tags_edit.text())
        memo = self.memo_edit.toPlainText()
        if not self._store.set_tags_memo(
                entry.digest, tags, memo, entry):
            return False
        entry.tags = tags
        entry.memo = memo[:4000]
        error = self._store.save()
        self._detail_dirty = False
        self._refresh_tag_candidates()
        if error:
            self.count_label.setText(
                f"タグ・メモを保存できませんでした: {error}")
            return False
        if not silent:
            self._status_message("タグ・メモを保存しました")
        # 一覧のタグ表示を更新する（選択は維持）
        self._apply_filter()
        return True

    def _open_current(self) -> None:
        entry = self._current_entry()
        if entry is not None:
            self._open_entry(entry)

    def _on_double_clicked(self, index) -> None:
        entry = self.model.entry_at(index.row())
        if entry is not None:
            self._open_entry(entry)

    def _reveal_current(self) -> None:
        entry = self._current_entry()
        if entry is not None and self._reveal_entry(entry):
            self.model.clear_thumbs()
            self._show_detail()

    def _copy_url(self) -> None:
        entry = self._current_entry()
        if entry is not None and entry.url:
            QGuiApplication.clipboard().setText(entry.url)
            self._status_message("URLをコピーしました")

    def _delete_selected(self) -> None:
        selected = self._selected_entries()
        if not selected:
            return
        answer = QMessageBox.question(
            self, "キャッシュの削除",
            f"選択した{len(selected)}件のキャッシュを"
            "削除しますか？\n"
            "タグ・メモも一緒に消えます。",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        deleted, errors = self._delete_entries(selected)
        digests = {e.digest for e in selected}
        self._all_entries = [
            e for e in self._all_entries
            if e.digest not in digests]
        self._current_digest = ""
        self._detail_dirty = False
        self.model.clear_thumbs()
        self._refresh_tag_candidates()
        self._apply_filter()
        message = f"キャッシュを{deleted}件削除しました"
        if errors:
            message += f"（失敗: {errors[0]}）"
        self._status_message(message)
        self.count_label.setText(message)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) \
                and self.view.hasFocus():
            self._open_current()
            event.accept()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event) -> None:
        if self._detail_dirty and self._current_digest:
            self._save_detail(silent=True)
        super().closeEvent(event)


class CacheViewerOpsMixin:
    """MainWindow側の配線（索引記録・窓の開閉・開く/削除）。"""

    def _cache_index_store(self):
        store = getattr(self, "_cache_index", None)
        if store is None:
            from .cacheindex import CacheIndexStore
            store = self._cache_index = CacheIndexStore(
                getattr(self, "config_dir", None))
        return store

    def record_image_cache(self, key: str, url: str = "",
                           size: int = 0, kind: str = "") -> None:
        """キャッシュ保存を履歴索引へ記録する（保存はまとめて）。"""
        if not key:
            return
        try:
            self._cache_index_store().record(
                key, url=url or key, size=size, kind=kind)
        except Exception:  # noqa: BLE001 — 記録失敗で取得を落とさない
            return
        timer = getattr(self, "_cache_index_timer", None)
        if timer is None:
            from PySide6.QtCore import QTimer
            timer = self._cache_index_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self.flush_cache_index)
        timer.start(1500)

    def flush_cache_index(self) -> None:
        store = getattr(self, "_cache_index", None)
        if store is None:
            return
        error = store.save()
        if error:
            self.statusBar().showMessage(
                f"画像キャッシュ履歴を保存できませんでした: {error}")

    def _cache_entry_mosaic_needed(self, entry) -> bool:
        if entry is None:
            return False
        if entry.url:
            needed = getattr(self, "_image_mosaic_needed", None)
            return bool(needed(entry.url)) if needed else False
        # URL不明の旧キャッシュはNG判定ができないため、
        # 「すべての画像にモザイク」設定のときだけ掛ける
        # （解除済みなら掛けない）
        revealed = getattr(self, "_image_mosaic_revealed", None)
        if revealed is not None and \
                f"cache:{entry.digest}" in revealed():
            return False
        return bool(getattr(
            getattr(self, "settings", None),
            "image_mosaic_all", False))

    def _reveal_cache_entry(self, entry) -> bool:
        if entry is None:
            return False
        if not entry.url:
            revealed = getattr(
                self, "_image_mosaic_revealed", None)
            if revealed is None:
                return False
            revealed().add(f"cache:{entry.digest}")
            return True
        reveal = getattr(self, "_reveal_image_mosaic", None)
        return bool(reveal(entry.url)) if reveal else False

    def _open_cache_entry(self, entry) -> None:
        if entry is None:
            return
        if entry.kind == "video_frame" and entry.url:
            self.open_video_player(entry.url)
            return
        if entry.url:
            self.open_image_viewer(entry.url)
            return
        # URL不明の旧キャッシュは実体をそのままビューアへ
        try:
            body = Path(entry.path).read_bytes()
        except OSError as e:
            self.statusBar().showMessage(
                f"キャッシュを読めませんでした: {e}")
            return
        viewer = self._ensure_image_viewer()
        self._note_media_viewer_opened("image")
        # ドック／窓の出し方は通常の画像オープンに合わせる:
        # いったん空URLで開かず、表示先を整えてから実体を足す
        if self.viewer_dock.isVisible():
            if viewer.parent() is not self.viewer_dock:
                self._park_viewer_dock_widget(keep=viewer)
                self.viewer_dock.setWidget(viewer)
                viewer.show()
            if getattr(self, "_image_dialog", None) is not None:
                self._image_dialog.hide()
        else:
            # 窓側の生成・付け替えは通常経路に任せるため、
            # ダミーではなく実体ページを直接足してから出す
            if getattr(self, "_image_dialog", None) is None:
                self._open_image_viewer_urls([])
            elif viewer.parent() is not self._image_dialog:
                self._image_dialog.viewer = viewer
                self._image_dialog.layout().addWidget(viewer)
                viewer.show()
            if getattr(self, "_image_dialog", None) is not None:
                self._image_dialog.show()
                self._image_dialog.raise_()
        viewer.open_cached_body(
            f"cache:{entry.digest}", body,
            force_mosaic=self._cache_entry_mosaic_needed(entry))
        viewer.setFocus()
        refresh = getattr(
            self, "_refresh_media_viewer_switch_buttons", None)
        if refresh is not None:
            refresh()

    def _delete_cache_entries(self, entries):
        """キャッシュビューワーからの削除（実体＋タグ・メモ）。"""
        cache_dir = self._image_cache_dir()
        deleted = 0
        errors: list[str] = []
        digests = []
        for entry in entries or []:
            digests.append(entry.digest)
            try:
                Path(entry.path).unlink()
                deleted += 1
            except FileNotFoundError:
                deleted += 1
            except OSError as e:
                errors.append(str(e))
        store = self._cache_index_store()
        store.remove(digests)
        error = store.save()
        if error:
            errors.append(error)
        # ビューア・サムネイル保持分も捨てる（URLが分かる分）
        urls = [e.url for e in entries or [] if e.url]
        if urls:
            delete = getattr(self, "delete_image_cache_urls",
                             None)
            if delete is not None:
                delete(urls, announce=False,
                       force_refetch=False)
        elif cache_dir is not None:
            viewer = getattr(self, "_image_viewer", None)
            forget = getattr(viewer, "forget_pages", None)
            if forget is not None:
                forget([f"cache:{d}" for d in digests])
        return deleted, errors

    def close_cache_viewer_for_exit(self) -> None:
        """終了時: 履歴索引を書き切り、開いている窓を閉じる。"""
        try:
            self.flush_cache_index()
        except Exception:  # noqa: BLE001 - 終了を妨げない
            pass
        dialog = getattr(self, "_cache_viewer_dialog", None)
        if dialog is not None and dialog.isVisible():
            try:
                dialog.close()
            except Exception:  # noqa: BLE001 - 終了を妨げない
                pass

    def show_cache_viewer_action(self) -> None:
        dialog = getattr(self, "_cache_viewer_dialog", None)
        if dialog is None:
            dialog = self._cache_viewer_dialog = \
                CacheViewerDialog(
                    self,
                    store=self._cache_index_store(),
                    cache_dir_provider=self._image_cache_dir,
                    open_entry=self._open_cache_entry,
                    mosaic_needed=self._cache_entry_mosaic_needed,
                    reveal_entry=self._reveal_cache_entry,
                    delete_entries=self._delete_cache_entries,
                    status_message=lambda m:
                    self.statusBar().showMessage(m))
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        dialog.reload()
