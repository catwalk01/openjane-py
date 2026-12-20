"""スレ一覧の列幅（MainWindowミックスイン）。

タイトル列は既定では残り幅いっぱいの自動幅（従来の Stretch 相当）。
見出しの境界をドラッグするとその幅で固定され、再起動後も保たれる。
自動幅へは見出し右クリック、またはタイトル列境界の
ダブルクリックで戻せる。他列のドラッグ・列の表示／非表示・
ウィンドウリサイズでは、自動幅のときだけタイトル列が追随する。
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QHeaderView, QMenu

from .listcolumns import (DEFAULT_COLUMN_WIDTHS, THREAD_COLUMNS,
                          TITLE_COLUMN, auto_title_width, clamp_dragged_width,
                          column_widths_to_save,
                          sanitize_column_widths)


class ColumnOpsMixin:
    def _setup_thread_columns(self, header) -> None:
        # 全列 Interactive（ドラッグ可）。タイトル列を Stretch に
        # すると境界をドラッグできないため、自動幅は
        # _fit_title_column で残り幅へ寄せて再現する
        for col in range(len(THREAD_COLUMNS)):
            header.setSectionResizeMode(
                col, QHeaderView.ResizeMode.Interactive)
        header.setMinimumSectionSize(24)
        header.setMaximumSectionSize(2000)
        saved = sanitize_column_widths(
            getattr(self.settings, "thread_column_widths", None))
        # 保存されたタイトル幅があるときだけ固定。無ければ自動幅
        self._title_column_auto = "タイトル" not in saved
        self._column_widths_dirty = False
        self._applying_column_widths = True
        try:
            for col, width in DEFAULT_COLUMN_WIDTHS.items():
                self.thread_table.setColumnWidth(
                    col, saved.get(THREAD_COLUMNS[col], width))
        finally:
            self._applying_column_widths = False
        title_item = self.thread_table.horizontalHeaderItem(
            TITLE_COLUMN)
        if title_item is not None:
            title_item.setToolTip(
                "見出しの境界をドラッグで幅を変更できます。"
                "右クリックまたは境界のダブルクリックで"
                "自動幅（残り幅いっぱい）に戻ります")
        # 列幅ドラッグを覚える（sectionResized /
        # sectionHandleDoubleClicked は QHeaderView の実在
        # シグナル。PySide6スタブで確認。保存は1秒デバウンス）
        self._column_width_timer = QTimer(self)
        self._column_width_timer.setSingleShot(True)
        self._column_width_timer.timeout.connect(
            self._save_column_widths)
        header.sectionResized.connect(self._on_section_resized)
        header.sectionHandleDoubleClicked.connect(
            lambda col: self._reset_title_column_auto()
            if col == TITLE_COLUMN else None)
        header.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu)
        header.customContextMenuRequested.connect(
            self._thread_header_context_menu)
        # 初期表示で viewport 幅が確定してから自動幅を当てる
        # （リサイズイベントでも追随する）
        QTimer.singleShot(0, self._fit_title_column)

    def _fit_title_column(self) -> None:
        """自動幅のときタイトル列を残り幅いっぱいにする。"""
        table = getattr(self, "thread_table", None)
        if table is None or not getattr(
                self, "_title_column_auto", True):
            return
        if table.isColumnHidden(TITLE_COLUMN):
            return
        others = [table.columnWidth(col)
                  for col in range(len(THREAD_COLUMNS))
                  if col != TITLE_COLUMN
                  and not table.isColumnHidden(col)]
        width = auto_title_width(table.viewport().width(), others)
        if width == table.columnWidth(TITLE_COLUMN):
            return
        self._applying_column_widths = True
        try:
            table.setColumnWidth(TITLE_COLUMN, width)
        finally:
            self._applying_column_widths = False

    def _on_section_resized(self, col, _old, _new) -> None:
        if getattr(self, "_applying_column_widths", False):
            return
        # 表示幅を保存時の上下限へ寄せる（再起動で幅が跳ねない）
        clamped = clamp_dragged_width(THREAD_COLUMNS[col], _new)
        if clamped != _new:
            self._applying_column_widths = True
            try:
                self.thread_table.setColumnWidth(col, clamped)
            finally:
                self._applying_column_widths = False
        self._column_widths_dirty = True
        if col == TITLE_COLUMN:
            # ユーザーがドラッグした幅を優先して固定する
            self._title_column_auto = False
        elif getattr(self, "_title_column_auto", True):
            # 他列（フォントで広がった since 列含む）が変わったら
            # 自動幅のタイトルで残りを埋め直す
            self._fit_title_column()
        timer = getattr(self, "_column_width_timer", None)
        if timer is not None:
            timer.start(1000)

    def _reset_title_column_auto(self) -> None:
        self._title_column_auto = True
        self._column_widths_dirty = True
        self._fit_title_column()
        if self._save_column_widths():
            self.statusBar().showMessage(
                "タイトル列を自動幅（残り幅いっぱい）に戻しました")

    def _reset_column_widths(self) -> None:
        self._title_column_auto = True
        self._applying_column_widths = True
        try:
            for col, width in DEFAULT_COLUMN_WIDTHS.items():
                self.thread_table.setColumnWidth(col, width)
        finally:
            self._applying_column_widths = False
        self._column_widths_dirty = True
        self._fit_title_column()
        if self._save_column_widths():
            self.statusBar().showMessage("列幅を既定に戻しました")

    def _thread_header_context_menu(self, pos) -> None:
        header = self.thread_table.horizontalHeader()
        menu = QMenu(self)
        auto_action = menu.addAction(
            "タイトル列を自動幅に戻す")
        auto_action.setCheckable(True)
        auto_action.setChecked(
            getattr(self, "_title_column_auto", True))
        auto_action.triggered.connect(
            lambda _checked=False: self._reset_title_column_auto())
        reset_action = menu.addAction("列幅を既定に戻す")
        reset_action.triggered.connect(
            lambda _checked=False: self._reset_column_widths())
        menu.exec(header.mapToGlobal(pos))

    def _capture_column_widths(self) -> None:
        """現在の列幅を設定オブジェクトへ取り込む（保存はしない）。

        終了直前など、デバウンス保存が間に合わない場面で
        closeEvent の設定保存に乗せるために使う。
        """
        table = getattr(self, "thread_table", None)
        if table is None:
            return
        self.settings.thread_column_widths = column_widths_to_save(
            {name: table.columnWidth(col)
             for col, name in enumerate(THREAD_COLUMNS)},
            getattr(self, "_title_column_auto", True))
        self._column_widths_dirty = False
        timer = getattr(self, "_column_width_timer", None)
        if timer is not None:
            timer.stop()

    def _save_column_widths(self) -> bool:
        """スレ一覧の列幅を設定へ保存する。成功したら True。

        タイトル列はドラッグで固定したときだけ保存し、
        自動幅のときは保存しない（次回起動も自動幅）。
        保存に失敗したら dirty を残し、次回に再試行できる
        ようにする（設定値だけ先に書き換えると、等値判定で
        二度と保存されなくなるため）。
        """
        widths = column_widths_to_save(
            {name: self.thread_table.columnWidth(col)
             for col, name in enumerate(THREAD_COLUMNS)},
            getattr(self, "_title_column_auto", True))
        if not getattr(self, "_column_widths_dirty", False) and \
                widths == sanitize_column_widths(
                    getattr(self.settings,
                            "thread_column_widths", None)):
            return True
        self.settings.thread_column_widths = widths
        try:
            self.settings.save(self.log_dir / "config.json")
        except OSError as e:
            self.statusBar().showMessage(
                f"列幅を保存できませんでした: {e}")
            return False
        self._column_widths_dirty = False
        return True
