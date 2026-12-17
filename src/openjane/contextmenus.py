"""右クリックコンテクストメニュー（MainWindowミックスイン）。"""

from __future__ import annotations

from PySide6.QtWidgets import QApplication

from .dialogs import DetachedThreadWindow, ThreadView
from .model import Board, Thread


class ContextMenuMixin:
    def _setup_context_menus(self) -> None:
        from PySide6.QtCore import Qt
        for tabs in (self.board_tabs, self.thread_tabs):
            tabs.tabBar().setContextMenuPolicy(
                Qt.ContextMenuPolicy.CustomContextMenu)
            # ダブルクリック更新の位置・ボタン判定用
            tabs.tabBar().installEventFilter(self)
        self.board_tabs.tabBar().customContextMenuRequested.connect(
            self._board_tab_menu)
        self.thread_tabs.tabBar().customContextMenuRequested.connect(
            lambda pos: self._thread_tab_menu(self.thread_tabs, pos))
        self.thread_table.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu)
        self.thread_table.customContextMenuRequested.connect(
            self._thread_list_menu)

    def _copy_text(self, text: str) -> None:
        QApplication.clipboard().setText(text)
        self.statusBar().showMessage("コピーしました")

    def _thread_url(self, thread: Thread) -> str:
        board = self.board_registry.get(thread.board_url)
        key = thread.dat_name.removesuffix(".dat")
        if board is not None:
            host = thread.board_url.split("/")[2]
            board_key = thread.board_url.rstrip("/").rsplit("/", 1)[-1]
            return f"https://{host}/test/read.cgi/{board_key}/{key}/"
        return thread.board_url

    def _board_tab_menu(self, pos) -> None:
        index = self.board_tabs.tabBar().tabAt(pos)
        self._board_tab_menu_at(
            index, self.board_tabs.tabBar().mapToGlobal(pos))

    def _board_tab_menu_at(self, index, global_pos) -> None:
        from PySide6.QtWidgets import QMenu
        if index < 0 or index >= len(self.open_boards):
            return
        board = self.open_boards[index]
        menu = QMenu(self)
        menu.addAction("このタブを閉じる(&C)",
                       lambda: self.close_board_tab(index))
        lock_act = menu.addAction("タブをロック")
        lock_act.setCheckable(True)
        lock_act.setChecked(board.url in self.locked_boards)
        lock_act.triggered.connect(
            lambda: self.toggle_tab_lock(board=board))
        multi_act = menu.addAction("多段タブ")
        multi_act.setCheckable(True)
        multi_act.setChecked(self.settings.multi_row_board_tabs)
        multi_act.triggered.connect(
            lambda on: self.set_multi_row_tabs(on, "board"))
        menu.addAction("タブサイズの設定…",
                       lambda: self.set_tab_size("board"))
        others = menu.addMenu("複数のタブを閉じる(&N)")
        others.addAction("他のタブを全て閉じる",
                         lambda: self._close_other_board_tabs(index))
        others.addAction("右側のタブを閉じる",
                         lambda: self._close_board_tabs_from(index + 1))
        menu.addSeparator()
        menu.addAction("新着を1つ開く(&O)", self.open_one_new)
        menu.addSeparator()
        menu.addAction("お気に入りに追加(&A)",
                       lambda: self._add_board_favorite(board))
        menu.addAction("スレッド新規作成(&B)",
                       lambda: (self.load_board(board), self.open_write_dialog(True)))
        skin_menu = menu.addMenu("板別スキン")
        skin_menu.addAction("既定スキン",
                            lambda: self._set_board_skin(board, ""))
        from .skin import has_res_html, load_custom_skins
        seen_names: set[str] = set()
        for name in load_custom_skins(self.skin_dir):
            seen_names.add(name.lower())
            skin_menu.addAction(
                name, lambda n=name: self._set_board_skin(board, n))
        if self.skin_dir.parent.is_dir():
            for folder in sorted(self.skin_dir.parent.iterdir()):
                # res.html 等の大文字小文字違いもスキンとして拾う。
                # CustomSkin.ini のセクションと同名なら重複させない
                if folder.is_dir() and has_res_html(folder) \
                        and folder.name.lower() not in seen_names:
                    skin_menu.addAction(
                        folder.name,
                        lambda n=folder.name:
                        self._set_board_skin(board, n))
        menu.addSeparator()
        menu.addAction("ブラウザで開く(&Z)",
                       lambda: self.open_external(board.url))
        menu.addAction("看板を表示(&V)", lambda: (self.load_board(board), self.show_board_info()))
        copy_menu = menu.addMenu("コピー(&L)")
        copy_menu.addAction("板名をコピー",
                            lambda: self._copy_text(board.name))
        copy_menu.addAction("URLをコピー",
                            lambda: self._copy_text(board.url))
        menu.addSeparator()
        menu.addAction("再読み込み(&R)", lambda: self.load_board(board))
        menu.exec(global_pos)

    def _close_other_board_tabs(self, keep: int) -> None:
        for i in range(len(self.open_boards) - 1, -1, -1):
            if i != keep:
                self.close_board_tab(i)

    def _close_board_tabs_from(self, start: int) -> None:
        for i in range(len(self.open_boards) - 1, start - 1, -1):
            self.close_board_tab(i)

    def _add_board_favorite(self, board: Board) -> None:
        self.favorites.add_board(board.name, board.url)
        self.favorites.save(self.log_dir / "favorites.json")
        self.refresh_favorites_tree()
        self.statusBar().showMessage(f"お気に入りに追加: {board.name}")

    def _thread_tab_menu(self, group, pos) -> None:
        index = group.tabBar().tabAt(pos)
        self._thread_tab_menu_at(
            group, index, group.tabBar().mapToGlobal(pos))

    def _thread_tab_menu_at(self, group, index, global_pos) -> None:
        from PySide6.QtWidgets import QMenu
        if index < 0 or index >= group.count():
            return
        view = group.widget(index)
        thread = next((t for t, v in self.tabs.values() if v is view), None)
        menu = QMenu(self)
        menu.addAction("このタブを閉じる(&C)",
                       lambda: self.close_tab(index, group))
        lock_act = menu.addAction("タブをロック")
        lock_act.setCheckable(True)
        lock_act.setChecked(view in self.locked_views)
        lock_act.triggered.connect(
            lambda: self.toggle_tab_lock(view=view))
        multi_act = menu.addAction("多段タブ")
        multi_act.setCheckable(True)
        multi_act.setChecked(self.settings.multi_row_thread_tabs)
        multi_act.triggered.connect(
            lambda on: self.set_multi_row_tabs(on, "thread"))
        menu.addAction("タブサイズの設定…",
                       lambda: self.set_tab_size("thread"))
        menu.addAction("未読として閉じる(&Q)",
                       lambda: self._close_tab_unread(index, group, thread))
        others = menu.addMenu("複数のタブを閉じる(&U)")
        others.addAction("他のタブを全て閉じる",
                         lambda: self._close_other_thread_tabs(group, index))
        others.addAction("右側のタブを閉じる",
                         lambda: self._close_thread_tabs_from(
                             group, index + 1))
        others.addAction("重複スレッドを閉じる",
                         self.close_duplicate_tabs)
        menu.addSeparator()
        if thread is not None:
            menu.addAction("新しいタブで開く",
                           lambda: self.open_thread_new_tab(thread))
            menu.addAction("このタブを新しいウィンドウで開く",
                           lambda: self._detach_tab_at(group, index))
            menu.addAction("お気に入りに追加(&A)",
                           lambda: self._add_thread_favorite(thread))
            menu.addSeparator()
            menu.addAction("新着チェック(&N)",
                           lambda: self.load_thread(
                               thread,
                               follow_latest=self.settings
                               .follow_latest_on_update))
            menu.addAction("全タブの新着チェック(&X)", self.check_all_tabs_new)
            self._auto_reload_submenu(menu)
            menu.addAction("レス(&R)...",
                           lambda: self.open_write_dialog(False))
            menu.addSeparator()
            menu.addAction("ブラウザで開く(&Z)", lambda:
                           self.open_external(self._thread_url(thread)))
            copy_menu = menu.addMenu("コピー(&L)")
            copy_menu.addAction("スレタイをコピー",
                                lambda: self._copy_text(thread.title))
            copy_menu.addAction("URLをコピー", lambda:
                                self._copy_text(self._thread_url(thread)))
            menu.addSeparator()
            menu.addAction("この板を開く(&B)",
                           lambda: self._open_thread_board(thread))
            menu.addAction("このログ削除(&D)",
                           lambda: self._delete_thread_log(thread))
            menu.addAction("再読み込み(&O)",
                           lambda: self.load_thread(
                               thread,
                               follow_latest=self.settings
                               .follow_latest_on_update))
        menu.exec(global_pos)

    def _close_tab_unread(self, index, group, thread) -> None:
        if group.widget(index) in self.locked_views:
            self.statusBar().showMessage("ロックされたタブは閉じられません")
            return
        # 先に閉じる（閉じる直前の位置記録は止める）。消してから
        # 閉じると close_tab の位置記録で閲覧位置が復活する。
        # 重複タブが残っていても定期保存で復活しないよう抑制する
        if not self.close_tab(index, group, record_position=False):
            return
        if thread is not None:
            self._suppress_position_recording(thread)
            # mark_read(0) は巻き戻らないので専用の消去を使う
            self.read_state.clear_read(thread.board_url,
                                       thread.dat_name)
            self.read_state.save(self.log_dir / "readstate.json")
            # 未取得に戻ったので一覧の取得・新着と上位表示も戻す
            self._sync_thread_list_row(thread)

    def _close_other_thread_tabs(self, group, keep: int) -> None:
        for i in range(group.count() - 1, -1, -1):
            if i != keep:
                self.close_tab(i, group)

    def _close_thread_tabs_from(self, group, start: int) -> None:
        for i in range(group.count() - 1, start - 1, -1):
            self.close_tab(i, group)

    def _detach_tab_at(self, group, index: int) -> None:
        view = group.widget(index)
        title = group.tabText(index)
        thread = next((t for t, v in self.tabs.values()
                       if v is view), None)
        group.removeTab(index)
        window = DetachedThreadWindow(self, view, title)
        window.show()
        self.detached_windows.append(window)
        # 非表示タブの分離ではタブ切替が起きないので、
        # Ctrl+ホイールで保留中のフォント再描画をここで当てる
        self._render_font_pending(thread, view)
        self._schedule_session_save()

    def _add_thread_favorite(self, thread: Thread) -> None:
        self.favorites.add_thread(thread.title, thread.board_url,
                                  thread.dat_name)
        self.favorites.save(self.log_dir / "favorites.json")
        self.refresh_favorites_tree()
        self.statusBar().showMessage(f"お気に入りに追加: {thread.title}")

    def _open_thread_board(self, thread: Thread) -> None:
        board = self.board_registry.get(thread.board_url)
        if board is not None:
            self.show_pane_right_side("list")
            self.load_board(board)

    def _delete_thread_log(self, thread: Thread) -> None:
        log = self.board_log(thread.board_url)
        for path in (log.dat_path(thread.dat_name),
                     log.idx_path(thread.dat_name)):
            path.unlink(missing_ok=True)
        # ログを消したら既読・閲覧位置も消す（開き直したときに
        # 消したはずの途中位置へ飛ばないように）。開いたままの
        # タブの定期保存・閉じる直前の記録で復活しないよう、
        # 取得し直すまで位置記録も止める
        self._suppress_position_recording(thread)
        self.read_state.clear_read(thread.board_url, thread.dat_name)
        self.read_state.save(self.log_dir / "readstate.json")
        self._sync_thread_list_row(thread)
        self.statusBar().showMessage(f"ログを削除: {thread.title}")

    def _thread_list_menu(self, pos) -> None:
        from PySide6.QtWidgets import QMenu
        item = self.thread_table.itemAt(pos)
        if item is None:
            return
        thread = self._table_thread(item.row())
        if thread is None or not thread.dat_name:
            return
        # 右クリックした行が複数選択の中なら選択を保ち、外なら
        # その行だけを選択し直す（別の選択分を誤って開かない）
        selected = self._selected_table_threads()
        if not any(t.board_url == thread.board_url
                   and t.dat_name == thread.dat_name for t in selected):
            self.thread_table.clearSelection()
            self.thread_table.setCurrentCell(item.row(), item.column())
            selected = [thread]
        menu = QMenu(self)
        menu.addAction("開く(&O)",
                       lambda: self._open_thread_from_list(thread))
        menu.addAction(
            f"選択したスレを全部タブで開く（{len(selected)}件）",
            lambda: self.open_selected_threads(selected))
        menu.addAction("新しいタブで開く",
                       lambda: self.open_thread_new_tab(thread))
        menu.addAction("新しいウィンドウで開く",
                       lambda: self._open_thread_window(thread))
        menu.addSeparator()
        menu.addAction("お気に入りに追加(&A)",
                       lambda: self._add_thread_favorite(thread))
        menu.addAction("ブラウザで開く(&Z)", lambda:
                       self.open_external(self._thread_url(thread)))
        copy_menu = menu.addMenu("コピー(&L)")
        copy_menu.addAction("スレタイをコピー",
                            lambda: self._copy_text(thread.title))
        copy_menu.addAction("URLをコピー", lambda:
                            self._copy_text(self._thread_url(thread)))
        menu.addSeparator()
        menu.addAction("このログ削除(&D)",
                       lambda: self._delete_thread_log(thread))
        menu.exec(self.thread_table.viewport().mapToGlobal(pos))

    def _open_thread_window(self, thread: Thread) -> None:
        # 既に開いているスレはそのタブを分離する。load_thread
        # 経由だと分離中タブのときに現在タブ（別スレ）を
        # 分離してしまう
        existing = self._existing_tab_thread(thread)
        if existing is None:
            self.load_thread(thread)
            existing = self._existing_tab_thread(thread)
        view = next((v for t, v in self.tabs.values()
                     if t is existing), None)
        group = self._group_of(view) if view is not None else None
        if group is None:
            self.statusBar().showMessage(
                "既に別ウィンドウで開いています"
                if view is not None else
                "スレッドを開けなかったため別ウィンドウにできません")
            return
        self._detach_tab_at(group, group.indexOf(view))

    def _close_thread_view(self, view) -> None:
        """右クリックしたビューのタブを閉じる（現在タブではない）。

        分割の非アクティブ側・分離ウィンドウから押しても、
        操作対象グループの現在タブ（別スレ）を閉じない。
        """
        group = self._group_of(view)
        if group is not None:
            self.close_tab(group.indexOf(view), group)
            return
        for window in list(self.detached_windows):
            if getattr(window, "view", None) is view:
                window.close()  # タブに戻る
                group = self._group_of(view)
                if group is not None:
                    self.close_tab(group.indexOf(view), group)
                return
        self.statusBar().showMessage("閉じるタブが見つかりません")

    def thread_view_menu(self, view, thread: Thread, pos) -> None:
        """スレッド表示欄の右クリックメニュー。"""
        from PySide6.QtWidgets import QMenu
        menu = QMenu(self)
        selected = view.textCursor().selectedText()
        if selected:
            menu.addAction("コピー(&C)", view.copy)
            menu.addSeparator()
        menu.addAction("レス(&R)...", lambda: self.open_write_dialog(False))
        menu.addAction("新着チェック(&N)", lambda: self.load_thread(
            thread,
            follow_latest=self.settings.follow_latest_on_update))
        menu.addAction("更新だけチェック(&U)", self.check_new_only)
        self._auto_reload_submenu(menu)
        menu.addSeparator()
        menu.addAction("お気に入りに追加(&A)",
                       lambda: self._add_thread_favorite(thread))
        menu.addAction("ブラウザで開く(&Z)", lambda:
                       self.open_external(self._thread_url(thread)))
        copy_menu = menu.addMenu("コピー(&L)")
        copy_menu.addAction("スレタイをコピー",
                            lambda: self._copy_text(thread.title))
        copy_menu.addAction("URLをコピー", lambda:
                            self._copy_text(self._thread_url(thread)))
        menu.addSeparator()
        menu.addAction("この板を開く(&B)",
                       lambda: self._open_thread_board(thread))
        menu.addAction("このタブを閉じる(&C)",
                       lambda: self._close_thread_view(view))
        menu.exec(view.mapToGlobal(pos))


    def open_thread_new_tab(self, thread: Thread) -> None:
        """同じスレを新しいタブでも開く（重複タブ）。"""
        self.show_pane_right_side("review")
        # 一覧・起動時復元から作ると thread は取得済み内容を
        # 持たない別オブジェクト。既に開いている同じスレの
        # タブがあればそちらの内容を引き継ぐ（取得中なら
        # 取得完了時に _sync_duplicate_thread_tabs が写す）
        source = self._duplicate_source_thread(thread) or thread
        dup = Thread(board_url=thread.board_url, dat_name=thread.dat_name,
                     title=source.title or thread.title,
                     res_list=list(source.res_list),
                     res_count=source.res_count, notice=source.notice,
                     dat_dropped=source.dat_dropped,
                     log_broken=source.log_broken,
                     last_modified=source.last_modified)
        view = ThreadView(self)
        view._thread_ref = dup
        view.on_image = self.open_image_viewer
        view.on_video = self.open_video_player
        view.on_font_size = lambda delta, t=dup: \
            self.change_thread_font(delta, thread=t)
        view.on_url_exec = self.commands.run_url_exec
        # 重複タブでもクリック元スレ／ビューで処理する（threadops
        # の open_tab と同じ理由）
        view.on_res_key = lambda payload, t=dup, v=view: \
            self.on_res_key(payload, thread=t, view=v)
        view.on_hover = lambda url: self.on_link_hovered(dup, url)
        view.on_context_menu = lambda pos: self.thread_view_menu(
            view, dup, pos)
        view.on_gesture = self.on_gesture
        view.on_external = self.open_external
        view.on_scroll_position = lambda anchor, t=dup: \
            self._note_view_position(t, anchor)
        # 重複タブは元タブで見ていた位置から開く
        self._inherit_view_position(thread, view)
        key = (dup.board_url, dup.dat_name, id(view))
        self.tabs[key] = (dup, view)
        index = self.active_group.addTab(view, dup.title[:24] or "スレッド")
        self.active_group.setTabToolTip(index, dup.title)
        self.active_group.setCurrentIndex(index)
        if dup.res_list or dup.notice:
            self.render_thread_tab(dup)
        else:
            self.load_thread(dup)
        self._schedule_session_save()
        return view

    def close_duplicate_tabs(self) -> None:
        """同じスレの重複タブを閉じて1つだけ残す。"""
        seen: set[tuple[str, str]] = set()
        closed = 0
        for group in (self.thread_tabs, self.thread_tabs_b):
            if group is None:
                continue
            for i in range(group.count() - 1, -1, -1):
                view = group.widget(i)
                thread = next((t for t, v in self.tabs.values()
                               if v is view), None)
                if thread is None:
                    continue
                key = (thread.board_url, thread.dat_name)
                if key in seen:
                    if self.close_tab(i, group):
                        closed += 1
                else:
                    seen.add(key)
        self.statusBar().showMessage(f"重複タブを{closed}件閉じました")

    def check_all_tabs_new(self) -> None:
        for thread, _view in list(self.tabs.values()):
            self.load_thread(
                thread,
                follow_latest=self.settings.follow_latest_on_update,
                activate=False)

