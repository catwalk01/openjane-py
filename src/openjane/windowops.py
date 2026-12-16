"""分割・分離・窓配置（MainWindowミックスイン）。"""

from __future__ import annotations


from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QTabWidget, QVBoxLayout, QWidget

from .dialogs import DetachedThreadWindow
from .pane_layout import (PANE_LAYOUTS, PANE_RIGHT_SIDES, other_right_side,
                          pane_visibility, sanitize_pane_layout,
                          sanitize_right_side, toggle_two_three)



class WindowOpsMixin:

    def toggle_viewer(self) -> None:
        self.viewer_dock.setVisible(not self.viewer_dock.isVisible())

    # --- ペイン配置プリセット（Jane式 2⇔3ペイン切替・右側切替） ---
    def set_pane_layout(self, layout: str) -> None:
        """表示メニュー等から配置を切り替えて設定へ保存する。"""
        layout = sanitize_pane_layout(layout)
        self.settings.pane_layout = layout
        self.settings.pane_right_side = sanitize_right_side(
            self.settings.pane_right_side)
        note = self._apply_pane_layout()
        self._sync_pane_layout_menu()
        self.settings.save(self.log_dir / "config.json")
        label = PANE_LAYOUTS[layout]
        if layout == "two_pane":
            label += f"（右側: {PANE_RIGHT_SIDES[self.settings.pane_right_side]}）"
        self.statusBar().showMessage(f"ペイン配置: {label}{note}")

    def toggle_pane_2_3(self) -> None:
        """Jane の「2⇔3ペイン切替」。"""
        self.set_pane_layout(toggle_two_three(self.settings.pane_layout))

    def switch_pane_right_side(self) -> None:
        """Jane の「右側切替」。2ペイン以外では2ペインへ移って切り替える。"""
        self.settings.pane_right_side = other_right_side(
            self.settings.pane_right_side)
        self.set_pane_layout("two_pane")

    def show_pane_right_side(self, side: str) -> None:
        """2ペイン時に右側を寄せる（板を選んだら一覧、スレを開いたら
        スレビュー）。他の配置では何もしない。"""
        if sanitize_pane_layout(self.settings.pane_layout) != "two_pane":
            return
        side = sanitize_right_side(side)
        if self.settings.pane_right_side == side:
            return
        self.settings.pane_right_side = side
        self._apply_pane_layout()
        self.settings.save(self.log_dir / "config.json")

    def _apply_pane_layout(self) -> str:
        """現在の設定の配置をドックへ反映する。注意書きを返す。

        開いているタブ・選択には触らない（ドックの移動と表示切替だけ）。
        分離中（別ウィンドウ）のドックは勝手に引き戻さない。
        ビューアドックも対象外。
        """
        layout = sanitize_pane_layout(self.settings.pane_layout)
        visible = pane_visibility(layout, self.settings.pane_right_side)
        board, listing = self.board_dock, self.list_dock
        skipped = []
        # 並び: 縦3列だけ板一覧の右にスレ一覧を割り込ませ、
        # それ以外は板一覧=左、スレ一覧=上（右上）の通常の並びに戻す
        if not board.isFloating() and not listing.isFloating():
            self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, board)
            if layout == "columns3":
                self.splitDockWidget(board, listing,
                                     Qt.Orientation.Horizontal)
            else:
                self.addDockWidget(Qt.DockWidgetArea.TopDockWidgetArea,
                                   listing)
            self.setCorner(Qt.Corner.TopLeftCorner,
                           Qt.DockWidgetArea.LeftDockWidgetArea)
        else:
            skipped = [d.windowTitle() for d in (board, listing)
                       if d.isFloating()]
        for dock, key in ((board, "board"), (listing, "list")):
            if dock.isFloating():
                continue  # 分離中は表示もそのまま
            dock.setVisible(visible[key])
            if visible[key]:
                dock.raise_()
        # スレビューは中央ウィジェット。隠すときは高さも潰して
        # スレ一覧が右側いっぱいに広がるようにする
        review = getattr(self, "review_pane", None)
        if review is not None:
            if visible["review"]:
                review.setMaximumHeight(16777215)  # QWIDGETSIZE_MAX
                review.show()
            else:
                review.hide()
                review.setMaximumHeight(0)
        # 潰れていたら最低限の大きさへ戻す（ユーザーの調整は尊重）
        if visible["board"] and not board.isFloating() \
                and board.width() < 180:
            self.resizeDocks([board], [260], Qt.Orientation.Horizontal)
        if visible["list"] and not listing.isFloating():
            if layout == "columns3" and listing.width() < 240:
                self.resizeDocks([listing], [420],
                                 Qt.Orientation.Horizontal)
            elif layout != "columns3" and listing.height() < 200:
                self.resizeDocks([listing], [420],
                                 Qt.Orientation.Vertical)
        if skipped:
            return (f"（分離中の{'・'.join(skipped)}はそのまま）")
        return ""

    def _sync_pane_layout_menu(self) -> None:
        actions = getattr(self, "pane_layout_actions", None)
        if not actions:
            return
        layout = sanitize_pane_layout(self.settings.pane_layout)
        for name, action in actions.items():
            action.setChecked(name == layout)

    # --- 分割ビュー・ウィンドウ分離（マルチモニタ対応） ---
    def _activate_group(self, group: QTabWidget) -> None:
        self.active_group = group
        self.on_thread_tab_changed(group.currentIndex())

    def _group_of(self, view) -> QTabWidget | None:
        for group in (self.thread_tabs, self.thread_tabs_b):
            if group is not None and group.indexOf(view) >= 0:
                return group
        return None

    def split_view(self, orientation) -> None:
        """スレッド表示を左右／上下に分割し、現在のタブを反対側へ。"""
        if self.thread_tabs_b is not None:
            self.thread_splitter.setOrientation(orientation)
            return
        group_b = QTabWidget(self)
        group_b.setTabsClosable(True)
        group_b.setDocumentMode(True)
        group_b.tabCloseRequested.connect(
            lambda i: self.close_tab(i, group_b))
        group_b.currentChanged.connect(
            lambda _i: self._activate_group(group_b))
        # 2つ目のグループでもタブ右クリック（ロック等）を使えるように
        group_b.tabBar().setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu)
        group_b.tabBar().customContextMenuRequested.connect(
            lambda pos: self._thread_tab_menu(group_b, pos))
        self.thread_tabs_b = group_b
        # 多段タブ用バーをグループの上に置く（1つ目のグループと同じ形）
        from .tabbar import MultiRowTabBar
        self.thread_multi_bar_b = MultiRowTabBar(group_b, self)
        container = QWidget(self)
        container_layout = QVBoxLayout(container)
        container_layout.setContentsMargins(0, 0, 0, 0)
        container_layout.setSpacing(0)
        container_layout.addWidget(self.thread_multi_bar_b)
        container_layout.addWidget(group_b, 1)
        self.apply_font_sizes()
        self.thread_splitter.setOrientation(orientation)
        self.thread_splitter.addWidget(container)
        self.apply_multi_row_tabs()
        self.apply_tab_size()
        self.move_tab_other()
        sizes = self.thread_splitter.sizes()
        total = sum(sizes) or 800
        self.thread_splitter.setSizes([total // 2, total // 2])

    def unsplit_view(self) -> None:
        if self.thread_tabs_b is None:
            return
        group_b = self.thread_tabs_b
        while group_b.count():
            view = group_b.widget(0)
            title = group_b.tabText(0)
            group_b.removeTab(0)
            idx = self.thread_tabs.addTab(view, title)
            self.thread_tabs.setTabToolTip(idx, title)
        container = self.thread_splitter.widget(1)
        container.setParent(None)
        container.deleteLater()
        self.thread_tabs_b = None
        self.thread_multi_bar_b = None
        self.active_group = self.thread_tabs

    def move_tab_other(self) -> None:
        if self.thread_tabs_b is None:
            self.split_view(Qt.Orientation.Horizontal)
            return
        src_group = self.active_group
        dst_group = self.thread_tabs_b \
            if src_group is self.thread_tabs else self.thread_tabs
        index = src_group.currentIndex()
        if index < 0:
            return
        view = src_group.widget(index)
        title = src_group.tabText(index)
        src_group.removeTab(index)
        idx = dst_group.addTab(view, title)
        dst_group.setTabToolTip(idx, title)
        dst_group.setCurrentWidget(view)
        self.active_group = dst_group

    def reattach_all(self) -> None:
        """分離したドックとスレッドウィンドウをすべて戻す。"""
        for dock in (self.board_dock, self.list_dock, self.viewer_dock):
            dock.setFloating(False)
            dock.show()
        # 戻した板一覧・スレ一覧は現在のペイン配置の並び・表示へ寄せる
        # （スレビューのみ等の配置で勝手に全部出てこないように）
        self._apply_pane_layout()
        for window in list(self.detached_windows):
            window.close()  # closeEvent でタブに戻る

    def detach_tab(self) -> None:
        """現在のタブを別ウィンドウで開く（閉じるとタブに戻る）。"""
        group = self.active_group
        index = group.currentIndex()
        if index < 0:
            return
        view = group.widget(index)
        title = group.tabText(index)
        group.removeTab(index)
        window = DetachedThreadWindow(self, view, title)
        window.show()
        self.detached_windows.append(window)

    def reattach_view(self, view, title: str) -> None:
        idx = self.active_group.addTab(view, title)
        self.active_group.setTabToolTip(idx, title)
        self.active_group.setCurrentWidget(view)

    def arrange_windows(self, mode: str) -> None:
        """別ウィンドウのスレッドを重ねて/並べて/最大化表示。"""
        windows = [w for w in self.detached_windows if w.isVisible()]
        if not windows:
            self.statusBar().showMessage(
                "別ウィンドウのスレッドがありません"
                "（タブを別ウィンドウで開いてください）")
            return
        screen = QApplication.primaryScreen().availableGeometry()
        if mode == "cascade":
            for i, w in enumerate(windows):
                w.showNormal()
                w.setGeometry(screen.x() + i * 32, screen.y() + i * 32,
                              900, 700)
        elif mode in ("tile_h", "tile_v"):
            n = len(windows)
            for i, w in enumerate(windows):
                w.showNormal()
                if mode == "tile_h":
                    width = screen.width() // n
                    w.setGeometry(screen.x() + i * width, screen.y(),
                                  width, screen.height())
                else:
                    height = screen.height() // n
                    w.setGeometry(screen.x(), screen.y() + i * height,
                                  screen.width(), height)
        elif mode == "maximize":
            for w in windows:
                w.showMaximized()
        elif mode == "restore":
            for w in windows:
                w.showNormal()
