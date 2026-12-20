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
                          TITLE_COLUMN, clamp_dragged_width,
                          column_widths_to_save,
                          sanitize_column_widths,
                          title_display_width)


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
        # 固定幅はドラッグした幅そのもの。自動幅の表示幅を
        # 保存すると、広い画面で開いた幅が狭い画面でも残ってしまう
        self._title_column_fixed_width = saved.get(
            "タイトル", DEFAULT_COLUMN_WIDTHS[TITLE_COLUMN])
        # since列はフォント由来で自動拡大されることがある。
        # ユーザーがドラッグ／保存した幅だけを覚え、自動拡大分を
        # 保存へ混ぜない（終了時captureや他列ドラッグの保存で
        # 拡大後の幅がユーザー幅として残ってしまうため）
        self._since_column_user_width = saved.get("since")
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
            lambda col: self._on_title_handle_double_clicked()
            if col == TITLE_COLUMN else None)
        header.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu)
        header.customContextMenuRequested.connect(
            self._thread_header_context_menu)
        # 初期表示で viewport 幅が確定してから自動幅を当てる
        # （リサイズイベントでも追随する）
        QTimer.singleShot(0, self._fit_title_column)

    def _fit_title_column(self) -> None:
        """自動幅のときタイトル列で残り幅を埋める。

        固定幅のときはドラッグした幅をそのまま保つ（右端まで
        広げ直すと狭めるドラッグが戻されてしまうため）。
        """
        table = getattr(self, "thread_table", None)
        if table is None:
            return
        if table.isColumnHidden(TITLE_COLUMN):
            return
        others = [table.columnWidth(col)
                  for col in range(len(THREAD_COLUMNS))
                  if col != TITLE_COLUMN
                  and not table.isColumnHidden(col)]
        width = title_display_width(
            table.viewport().width(), others,
            getattr(self, "_title_column_auto", True),
            getattr(self, "_title_column_fixed_width", None))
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
        if THREAD_COLUMNS[col] == "since":
            self._since_column_user_width = clamped
        if col == TITLE_COLUMN:
            # ユーザーがドラッグした幅をそのまま固定する。
            # ここで _fit_title_column を呼ぶと表示幅を
            # 書き換えてドラッグと競合するので呼ばない
            self._title_column_auto = False
            self._title_column_fixed_width = clamped
        else:
            # 他列（フォントで広がった since 列含む）が変わったら
            # 自動幅のときだけタイトルで残りを埋め直す
            self._fit_title_column()
        timer = getattr(self, "_column_width_timer", None)
        if timer is not None:
            timer.start(1000)

    def _on_title_handle_double_clicked(self) -> None:
        # Qtは境界ダブルクリックで内容幅へリサイズする既定動作を
        # 持つ。シグナルより後にそのリサイズが走ると
        # sectionResized 経由でタイトルが再び固定されてしまうため、
        # イベント完了後にもう一度自動幅へ戻す（先に走る場合は
        # 冪等で害はない）
        self._reset_title_column_auto()
        QTimer.singleShot(
            0, lambda: self._reset_title_column_auto(message=False))

    def _reset_title_column_auto(self, message: bool = True) -> None:
        self._title_column_auto = True
        self._column_widths_dirty = True
        self._fit_title_column()
        if self._save_column_widths() and message:
            self.statusBar().showMessage(
                "タイトル列を自動幅（残り幅いっぱい）に戻しました")

    def _reset_column_widths(self) -> None:
        self._title_column_auto = True
        self._title_column_fixed_width = \
            DEFAULT_COLUMN_WIDTHS[TITLE_COLUMN]
        self._since_column_user_width = None
        self._applying_column_widths = True
        try:
            for col, width in DEFAULT_COLUMN_WIDTHS.items():
                self.thread_table.setColumnWidth(col, width)
        finally:
            self._applying_column_widths = False
        self._column_widths_dirty = True
        self._fit_title_column()
        # 大きいフォントでは既定幅だとsinceが見切れる。
        # フォント由来の自動拡大を当て直す（保存には混ぜない）
        widen = getattr(self, "_widen_since_column", None)
        if widen is not None:
            widen()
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

    def _widths_for_save(self) -> dict:
        widths = {name: self.thread_table.columnWidth(col)
                  for col, name in enumerate(THREAD_COLUMNS)}
        if not getattr(self, "_title_column_auto", True):
            # ドラッグした固定幅を保存する
            widths["タイトル"] = getattr(
                self, "_title_column_fixed_width", widths["タイトル"])
        # sinceの表示幅にはフォント由来の自動拡大が混ざる。
        # 保存はユーザーが決めた幅（無ければ既定＝保存省略）だけ
        since_user = getattr(self, "_since_column_user_width", None)
        widths["since"] = since_user if since_user is not None \
            else DEFAULT_COLUMN_WIDTHS[THREAD_COLUMNS.index("since")]
        return widths

    def _capture_column_widths(self) -> None:
        """現在の列幅を設定オブジェクトへ取り込む（保存はしない）。

        終了直前など、デバウンス保存が間に合わない場面で
        closeEvent の設定保存に乗せるために使う。
        """
        table = getattr(self, "thread_table", None)
        if table is None:
            return
        self.settings.thread_column_widths = column_widths_to_save(
            self._widths_for_save(),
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
            self._widths_for_save(),
            getattr(self, "_title_column_auto", True))
        if not getattr(self, "_column_widths_dirty", False) and \
                widths == sanitize_column_widths(
                    getattr(self.settings,
                            "thread_column_widths", None)):
            return True
        self.settings.thread_column_widths = widths
        try:
            self.settings.save(self.config_dir / "config.json")
        except OSError as e:
            self.statusBar().showMessage(
                f"列幅を保存できませんでした: {e}")
            return False
        self._column_widths_dirty = False
        return True
