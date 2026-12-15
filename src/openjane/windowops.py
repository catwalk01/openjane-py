"""分割・分離・窓配置（MainWindowミックスイン）。"""

from __future__ import annotations


from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QTabWidget, QVBoxLayout, QWidget

from .dialogs import DetachedThreadWindow



class WindowOpsMixin:

    def toggle_viewer(self) -> None:
        self.viewer_dock.setVisible(not self.viewer_dock.isVisible())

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
