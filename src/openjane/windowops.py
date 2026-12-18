"""分割・分離・窓配置（MainWindowミックスイン）。"""

from __future__ import annotations


from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QTabWidget, QVBoxLayout, QWidget

from .dialogs import DetachedThreadWindow
from .pane_layout import (PANE_LAYOUTS, PANE_RIGHT_SIDES,
                          layout_for_visibility, other_right_side,
                          pane_visibility, sanitize_pane_layout,
                          sanitize_pane_sizes, sanitize_right_side,
                          toggle_two_three)



class WindowOpsMixin:

    def _close_popups_for_layout(self) -> None:
        """配置・分割・分離の切替前に重ねポップアップを閉じる。

        ホバー元ビューが隠れたり別窓へ移ったりしても最前面
        ポップアップだけ旧位置に残るのを防ぐ。
        """
        close = getattr(self, "close_popups", None)
        if close is not None:
            close()

    def toggle_viewer(self) -> None:
        self.viewer_dock.setVisible(not self.viewer_dock.isVisible())

    # --- ペイン配置プリセット（Jane式 2⇔3ペイン切替・右側切替） ---
    def set_pane_layout(self, layout: str) -> None:
        """表示メニュー等から配置を切り替えて設定へ保存する。"""
        layout = sanitize_pane_layout(layout)
        self._close_popups_for_layout()
        # 切替前に現在の配置でドラッグした幅を取り込む
        self._capture_pane_sizes()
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
        self._close_popups_for_layout()
        self.settings.pane_right_side = side
        self._apply_pane_layout()
        self.settings.save(self.log_dir / "config.json")

    def _capture_pane_sizes(self) -> None:
        """現在の配置でドラッグ調整されたペイン幅/高さを設定へ取り込む。

        適用済み配置（_applied_pane_layout）が基準。切替直後でまだ
        旧配置の並びのままの幅を新配置の幅として誤って拾わない。
        分離中・非表示のドックは対象外。
        """
        applied = getattr(self, "_applied_pane_layout", None)
        board = getattr(self, "board_dock", None)
        listing = getattr(self, "list_dock", None)
        if applied is None or board is None or listing is None:
            return
        if applied == "columns3":
            if not board.isFloating() and board.isVisible() \
                    and board.width() > 50:
                widths = sanitize_pane_sizes(
                    self.settings.pane_columns3_widths)
                widths[0] = board.width()
                self.settings.pane_columns3_widths = widths
            if not listing.isFloating() and listing.isVisible() \
                    and listing.width() > 50:
                widths = sanitize_pane_sizes(
                    self.settings.pane_columns3_widths)
                widths[1] = listing.width()
                self.settings.pane_columns3_widths = widths
        elif applied in ("normal", "two_pane"):
            if not board.isFloating() and board.isVisible() \
                    and board.width() > 50:
                sizes = sanitize_pane_sizes(self.settings.pane_normal_sizes)
                sizes[0] = board.width()
                self.settings.pane_normal_sizes = sizes
            if not listing.isFloating() and listing.isVisible() \
                    and listing.height() > 50:
                sizes = sanitize_pane_sizes(self.settings.pane_normal_sizes)
                sizes[1] = listing.height()
                self.settings.pane_normal_sizes = sizes

    def _restore_pane_sizes(self, layout: str) -> None:
        """保存されたペイン幅/高さを当てる（配置が変わっていたら何もしない）。"""
        if sanitize_pane_layout(self.settings.pane_layout) != layout:
            return
        board, listing = self.board_dock, self.list_dock
        if layout == "columns3":
            widths = sanitize_pane_sizes(
                self.settings.pane_columns3_widths)
            docks, sizes = [], []
            for dock, width in zip((board, listing), widths):
                if not dock.isFloating() and dock.isVisible():
                    docks.append(dock)
                    sizes.append(width)
            if docks:
                self.resizeDocks(docks, sizes, Qt.Orientation.Horizontal)
        elif layout in ("normal", "two_pane"):
            sizes = sanitize_pane_sizes(self.settings.pane_normal_sizes)
            if not board.isFloating() and board.isVisible():
                self.resizeDocks([board], [sizes[0]],
                                 Qt.Orientation.Horizontal)
            if not listing.isFloating() and listing.isVisible():
                self.resizeDocks([listing], [sizes[1]],
                                 Qt.Orientation.Vertical)

    def _apply_pane_layout(self) -> str:
        """現在の設定の配置をドックへ反映する。注意書きを返す。

        開いているタブ・選択には触らない（ドックの移動と表示切替だけ）。
        分離中（別ウィンドウ）のドックは勝手に引き戻さない。
        ビューアドックも対象外。
        """
        # 再適用（分離から戻す等）でもドラッグした幅を失わない
        self._capture_pane_sizes()
        layout = sanitize_pane_layout(self.settings.pane_layout)
        visible = pane_visibility(layout, self.settings.pane_right_side)
        board, listing = self.board_dock, self.list_dock
        skipped = [d.windowTitle() for d in (board, listing)
                   if d.isFloating()]
        # 表示切替が手動操作と誤認されないよう、適用中は同期を止める
        self._applying_pane_layout = True
        try:
            # 並び: 縦3列だけ板一覧の右にスレ一覧を割り込ませ、
            # それ以外は板一覧=左、スレ一覧=上（右上）の通常の並びに戻す。
            # 片方だけ分離中でも、残りのドックは配置の並びへ寄せる
            if not board.isFloating() and not listing.isFloating():
                self.addDockWidget(
                    Qt.DockWidgetArea.LeftDockWidgetArea, board)
                if layout == "columns3":
                    self.splitDockWidget(board, listing,
                                         Qt.Orientation.Horizontal)
                else:
                    self.addDockWidget(
                        Qt.DockWidgetArea.TopDockWidgetArea, listing)
            elif not board.isFloating():
                self.addDockWidget(
                    Qt.DockWidgetArea.LeftDockWidgetArea, board)
            elif not listing.isFloating():
                self.addDockWidget(
                    Qt.DockWidgetArea.LeftDockWidgetArea
                    if layout == "columns3"
                    else Qt.DockWidgetArea.TopDockWidgetArea, listing)
            self.setCorner(Qt.Corner.TopLeftCorner,
                           Qt.DockWidgetArea.LeftDockWidgetArea)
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
        finally:
            self._applying_pane_layout = False
        if visible["review"]:
            # スレビュー再表示ではタブ切替が起きないので、
            # Ctrl+ホイールで保留中のフォント再描画を当てる
            # （分離側でサイズを変えた間に隠れていた表示中タブ等）
            for group in (getattr(self, "thread_tabs", None),
                          getattr(self, "thread_tabs_b", None)):
                if group is None:
                    continue
                view = group.currentWidget()
                thread = next(
                    (t for t, v in getattr(
                        self, "tabs", {}).values() if v is view),
                    None)
                self._render_font_pending(thread, view)
        self._rescue_pane_focus(visible)
        self._applied_pane_layout = layout
        # ドックの再配置で幅が既定へ戻るため、保存した幅を当て直す。
        # 起動直後などレイアウト確定前は resizeDocks が効かないことが
        # あるので、イベントループへ回してからも当てる
        self._restore_pane_sizes(layout)
        QTimer.singleShot(0, lambda: self._restore_pane_sizes(layout))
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

    def _rescue_pane_focus(self, visible: dict) -> None:
        """隠れたペインにフォーカスが残ったら見えている側へ移す。

        ダイアログやアドレスバー等、見えている場所のフォーカスは奪わない。
        """
        focus = QApplication.focusWidget()
        if focus is not None and focus.isVisible():
            return
        target = None
        group = getattr(self, "active_group", None)
        view = group.currentWidget() if group is not None else None
        if visible.get("review") and not visible.get("list") \
                and view is not None:
            target = view
        elif visible.get("list") and not visible.get("review"):
            target = getattr(self, "thread_table", None)
        elif visible.get("board") and not visible.get("list") \
                and not visible.get("review"):
            target = getattr(self, "board_tree", None)
        elif focus is not None:
            # 全部表示なのにフォーカス先が隠れている場合の逃げ道
            target = view or getattr(self, "thread_table", None)
        if target is not None:
            target.setFocus()

    def _on_pane_dock_visibility(self, _visible: bool) -> None:
        """表示メニューやドックの×で手動表示/非表示されたときの同期。

        結果がプリセットに一致すれば配置として保存し、一致しなければ
        プリセット外であること（再起動・配置切替で戻る）を知らせる。
        配置適用中・分離中・起動直後は対象外。
        """
        if getattr(self, "_applying_pane_layout", False):
            return
        if not self.isVisible():
            return  # 起動前・最小化等で全部隠れて見える状態は対象外
        board, listing = self.board_dock, self.list_dock
        if board.isFloating() or listing.isFloating():
            return
        review = getattr(self, "review_pane", None)
        matched = layout_for_visibility(
            board.isVisible(), listing.isVisible(),
            review.isVisible() if review is not None else True,
            self.settings.pane_layout, self.settings.pane_right_side)
        if matched is None:
            self.statusBar().showMessage(
                "ペイン配置プリセット外の表示です"
                "（配置切替や再起動でプリセットに戻ります）")
            return
        layout, side = matched
        if layout == self.settings.pane_layout and \
                side == self.settings.pane_right_side:
            return
        self.settings.pane_layout = layout
        self.settings.pane_right_side = side
        self._sync_pane_layout_menu()
        self.settings.save(self.log_dir / "config.json")
        label = PANE_LAYOUTS[layout]
        if layout == "two_pane":
            label += f"（右側: {PANE_RIGHT_SIDES[side]}）"
        self.statusBar().showMessage(f"ペイン配置: {label}")

    def toggle_detach_pane(self, dock) -> None:
        """板一覧/スレ一覧ペインの分離⇔結合。

        配置で隠れているペインを分離したら見えるようにし、結合したら
        配置プリセットの表示へ戻す（勝手に全部出てこない）。
        """
        self._capture_pane_sizes()
        self._applying_pane_layout = True
        try:
            dock.setFloating(not dock.isFloating())
            if dock.isFloating():
                dock.show()
                dock.raise_()
        finally:
            self._applying_pane_layout = False
        if not dock.isFloating():
            self._apply_pane_layout()

    # --- 分割ビュー・ウィンドウ分離（マルチモニタ対応） ---
    def _activate_group(self, group: QTabWidget) -> None:
        self.active_group = group
        self.on_thread_tab_changed(group.currentIndex())
        # アクティブ/非アクティブでタブ色が変わる
        self.refresh_tab_colors()

    def _group_of(self, view) -> QTabWidget | None:
        for group in (self.thread_tabs, self.thread_tabs_b):
            if group is not None and group.indexOf(view) >= 0:
                return group
        return None

    def _balance_splitter(self) -> None:
        """分割の片側が潰れていたら半々へ戻す。

        境界を端までドラッグした状態で左右⇔上下を切り替えると、
        向きだけ変わって片側が見えないまま「効かない」ように
        見えるため、極端に小さい側があるときだけ均す。
        """
        sizes = self.thread_splitter.sizes()
        total = sum(sizes)
        if len(sizes) == 2 and total > 0 and min(sizes) < 80:
            self.thread_splitter.setSizes(
                [total // 2, total - total // 2])

    def split_view(self, orientation,
                   move_current: bool = True, view=None,
                   move_view: bool = False) -> None:
        """スレッド表示を左右／上下に分割し、現在のタブを反対側へ。

        move_current=False は起動時のセッション復元用（分割側の
        タブは復元側が移すので、現在タブを勝手に移さない）。
        view 指定時はそのタブ（右クリックしたタブ）を反対側へ移す。
        ジェスチャ元が分離窓ならメイン側を勝手に分割しない。
        """
        if move_current:
            if view is None:
                context = getattr(self, "_gesture_context", None) or {}
                view = context.get("view")
            if view is not None and self._group_of(view) is None:
                self.statusBar().showMessage(
                    "分離ウィンドウでは分割できません"
                    "（タブに戻してから実行してください）")
                return
            # 2ペインでスレ一覧側を表示中だと、分割しても
            # スレビューが隠れたままで効かないように見える
            self.show_pane_right_side("review")
        self._close_popups_for_layout()
        label = ("左右" if orientation == Qt.Orientation.Horizontal
                 else "上下")
        if self.thread_tabs_b is not None:
            self.thread_splitter.setOrientation(orientation)
            self._balance_splitter()
            if move_current and move_view and view is not None:
                # 右クリックしたタブを反対側へ移す
                # （既に分割中でも対象タブが動く）
                self.move_tab_other(view=view)
                self._balance_splitter()
            if move_current:
                self.statusBar().showMessage(
                    f"スレッドを{label}に分割表示しています")
                self._schedule_session_save()
            return
        group_b = QTabWidget(self)
        group_b.setTabsClosable(True)
        group_b.setDocumentMode(True)
        group_b.tabCloseRequested.connect(
            lambda i: self.close_tab(i, group_b))
        group_b.currentChanged.connect(
            lambda _i: self._activate_group(group_b))
        group_b.tabBarDoubleClicked.connect(
            lambda i: self._on_thread_tab_double_clicked(group_b, i))
        group_b.tabBar().installEventFilter(self)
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
        if move_current:
            self.move_tab_other(view=view)
        sizes = self.thread_splitter.sizes()
        total = sum(sizes) or 800
        self.thread_splitter.setSizes(
            [total // 2, total - total // 2])
        if move_current:
            self.statusBar().showMessage(
                f"スレッドを{label}に分割表示しました")
        # 新しいグループのタブバー／多段ボタンへ色・フォント設定
        # （スレタイトル）を当て、apply_font_sizes で基準サイズへ
        # 戻った既存バーの領域フォントも当て直す
        self.apply_area_styles()

    def unsplit_view(self) -> None:
        """分割を解除してタブを重ねて表示する。"""
        if self.thread_tabs_b is None:
            self.statusBar().showMessage(
                "分割されていません"
                "（既にタブを重ねて表示しています）")
            return
        self.show_pane_right_side("review")
        self._close_popups_for_layout()
        group_b = self.thread_tabs_b
        while group_b.count():
            view = group_b.widget(0)
            title = group_b.tabText(0)
            group_b.removeTab(0)
            idx = self.thread_tabs.addTab(view, title)
            self.thread_tabs.setTabToolTip(idx, title)
        container = self.thread_splitter.widget(1)
        if container is not None:
            container.setParent(None)
            container.deleteLater()
        self.thread_tabs_b = None
        self.thread_multi_bar_b = None
        self.active_group = self.thread_tabs
        # addTab し直したタブは文字色・●マークを引き継がないので
        # 即当て直す（定期タイマー任せだと最大1秒無色になる）
        self.refresh_tab_colors()
        self.statusBar().showMessage(
            "分割を解除してタブを重ねて表示しました")
        self._schedule_session_save()

    def move_tab_other(self, view=None) -> None:
        if self.thread_tabs_b is None:
            self.split_view(Qt.Orientation.Horizontal)
            return
        self._close_popups_for_layout()
        # ジェスチャ元タブがあればそれを移す（分割の
        # 非アクティブ側で描いてもアクティブ側の別タブが
        # 移動しない。分離窓では理由表示）
        if view is None:
            context = getattr(self, "_gesture_context", None) or {}
            view = context.get("view")
        if view is not None:
            src_group = self._group_of(view)
            if src_group is None:
                self.statusBar().showMessage(
                    "分離ウィンドウのタブは反対側へ移動できません"
                    "（タブに戻してから実行してください）")
                return
            index = src_group.indexOf(view)
        else:
            src_group = self.active_group
            index = src_group.currentIndex()
        dst_group = self.thread_tabs_b \
            if src_group is self.thread_tabs else self.thread_tabs
        if index < 0:
            return
        view = src_group.widget(index)
        title = src_group.tabText(index)
        src_group.removeTab(index)
        idx = dst_group.addTab(view, title)
        dst_group.setTabToolTip(idx, title)
        dst_group.setCurrentWidget(view)
        self.active_group = dst_group
        # active_group 確定後に当て直す（オートリロード中の判定は
        # current_thread 経由で active_group を見るため。addTab
        # し直したタブの文字色・●マークもここで付く）
        self.refresh_tab_colors()
        self._schedule_session_save()

    def reattach_all(self) -> None:
        """分離したドックとスレッドウィンドウをすべて戻す。"""
        self._applying_pane_layout = True
        try:
            for dock in (self.board_dock, self.list_dock,
                         self.viewer_dock):
                dock.setFloating(False)
                dock.show()
        finally:
            self._applying_pane_layout = False
        # 戻した板一覧・スレ一覧は現在のペイン配置の並び・表示へ寄せる
        # （スレビューのみ等の配置で勝手に全部出てこないように）
        self._apply_pane_layout()
        for window in list(self.detached_windows):
            window.close()  # closeEvent でタブに戻る

    def detach_tab(self) -> None:
        """対象タブを別ウィンドウで開く（閉じるとタブに戻る）。

        ジェスチャ元タブがあればそれを分離する（分割の
        非アクティブ側で描いてもアクティブ側の別タブが
        分離されない。分離窓では理由表示）。
        """
        context = getattr(self, "_gesture_context", None) or {}
        gesture_view = context.get("view")
        if gesture_view is not None:
            group = self._group_of(gesture_view)
            if group is None:
                self.statusBar().showMessage(
                    "既に別ウィンドウで開いています")
                return
            index = group.indexOf(gesture_view)
        else:
            group = self.active_group
            index = group.currentIndex()
        if index < 0:
            self.statusBar().showMessage(
                "開いているスレッドタブはありません")
            return
        self._close_popups_for_layout()
        view = group.widget(index)
        title = group.tabText(index)
        thread = next((t for t, v in self.tabs.values()
                       if v is view), None)
        group.removeTab(index)
        window = DetachedThreadWindow(self, view, title)
        window.show()
        self.detached_windows.append(window)
        # 保留中のフォント再描画があれば分離先で当てる
        self._render_font_pending(thread, view)
        self._schedule_session_save()

    def reattach_view(self, view, title: str) -> None:
        self._close_popups_for_layout()
        idx = self.active_group.addTab(view, title)
        self.active_group.setTabToolTip(idx, title)
        self.active_group.setCurrentWidget(view)
        # addTab し直したタブへ文字色・●マークを即当てる
        self.refresh_tab_colors()
        self._schedule_session_save()

    def arrange_windows(self, mode: str) -> None:
        """別ウィンドウのスレッドを重ねて/並べて/最大化表示。"""
        windows = [w for w in self.detached_windows if w.isVisible()]
        if not windows:
            # タブ表示中は別ウィンドウが無いので、重ねて＝分割解除、
            # 左右／上下に並べて＝分割ビューとして効かせる。
            # 以前は理由表示だけで何も起きず、窓メニューの
            # 「重ねて／並べて」が効かないように見えていた
            if mode == "cascade":
                self.unsplit_view()
            elif mode == "tile_h":
                self.split_view(Qt.Orientation.Horizontal)
            elif mode == "tile_v":
                self.split_view(Qt.Orientation.Vertical)
            else:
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
