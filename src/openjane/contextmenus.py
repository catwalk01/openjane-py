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
        self._hide_ng_popup()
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

    def _delete_thread_log(self, thread: Thread,
                           confirm: bool = True) -> bool:
        """ログ（dat/idx）と既読・閲覧位置を消す。消したら True。

        右クリック・Deleteキー・マウスジェスチャの共通経路。
        ジェスチャは誤爆しやすいので、どの経路でも確認を挟む
        （既定は「いいえ」）。複数件まとめて消す場合は呼び出し側で
        1回確認して confirm=False で渡す。
        """
        if not thread.board_url or not thread.dat_name:
            self.statusBar().showMessage(
                "ログを削除できません（板URL/キーがありません）")
            return False
        if confirm:
            from PySide6.QtWidgets import QMessageBox
            self._hide_ng_popup()
            answer = QMessageBox.question(
                self, "ログを削除",
                f"「{thread.title or thread.dat_name}」のログを"
                "削除しますか？\n既読・閲覧位置も消え、"
                "元に戻せません。",
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                self.statusBar().showMessage("ログ削除をやめました")
                return False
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
        return True

    # --- ジェスチャ／keyconf 用アクション（対象なしは理由表示） ---
    def _current_thread_or_reason(self) -> Thread | None:
        thread = self.current_thread
        if thread is None:
            self.statusBar().showMessage(
                "開いているスレッドはありません")
        return thread

    def _list_focused(self) -> bool:
        """スレ一覧側で操作しているか（選択中スレを対象にする判定）。"""
        focus = QApplication.focusWidget()
        table = getattr(self, "thread_table", None)
        if focus is None or table is None:
            return False
        if focus is table:
            return True
        pane = getattr(self, "list_pane", None)
        return pane is not None and pane.isAncestorOf(focus)

    def delete_log_action(self) -> None:
        """ログを削除: 一覧側なら選択中、そうでなければ現在のスレ。"""
        if self._list_focused():
            selected = [t for t in self._selected_table_threads()
                        if t.board_url and t.dat_name]
            if not selected:
                row = self.thread_table.currentRow()
                thread = self._table_thread(row) if row >= 0 else None
                if thread is not None and thread.board_url \
                        and thread.dat_name:
                    selected = [thread]
            if not selected:
                self.statusBar().showMessage(
                    "ログを削除するスレが選択されていません")
                return
            if len(selected) == 1:
                self._delete_thread_log(selected[0])
                return
            from PySide6.QtWidgets import QMessageBox
            self._hide_ng_popup()
            answer = QMessageBox.question(
                self, "ログを削除",
                f"選択した{len(selected)}件のスレのログを"
                "削除しますか？\n既読・閲覧位置も消え、"
                "元に戻せません。",
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                self.statusBar().showMessage("ログ削除をやめました")
                return
            deleted = sum(1 for t in selected
                          if self._delete_thread_log(t, confirm=False))
            self.statusBar().showMessage(
                f"{deleted}件のログを削除しました")
            return
        thread = self._current_thread_or_reason()
        if thread is not None:
            self._delete_thread_log(thread)

    def close_tab_unread_action(self) -> None:
        group = self.active_group
        index = group.currentIndex()
        if index < 0:
            self.statusBar().showMessage(
                "開いているスレッドタブはありません")
            return
        self._close_tab_unread(index, group, self.current_thread)

    def close_other_tabs_action(self) -> None:
        group = self.active_group
        index = group.currentIndex()
        if index < 0:
            self.statusBar().showMessage(
                "開いているスレッドタブはありません")
            return
        if group.count() <= 1:
            self.statusBar().showMessage("他のタブはありません")
            return
        self._close_other_thread_tabs(group, index)

    def close_right_tabs_action(self) -> None:
        group = self.active_group
        index = group.currentIndex()
        if index < 0:
            self.statusBar().showMessage(
                "開いているスレッドタブはありません")
            return
        if index >= group.count() - 1:
            self.statusBar().showMessage("右側のタブはありません")
            return
        self._close_thread_tabs_from(group, index + 1)

    def close_board_tab_action(self) -> None:
        index = self.board_tabs.currentIndex()
        if index < 0 or index >= len(self.open_boards):
            self.statusBar().showMessage(
                "開いている板タブはありません")
            return
        self.close_board_tab(index)

    def open_thread_new_tab_action(self) -> None:
        thread = self._current_thread_or_reason()
        if thread is not None:
            self.open_thread_new_tab(thread)

    def open_selected_threads_action(self) -> None:
        selected = self._selected_table_threads()
        if not selected:
            self.statusBar().showMessage(
                "開くスレが選択されていません")
            return
        self.open_selected_threads(selected)

    def open_thread_board_action(self) -> None:
        thread = self._current_thread_or_reason()
        if thread is None:
            return
        if self.board_registry.get(thread.board_url) is None:
            self.statusBar().showMessage(
                "このスレの板が見つかりません")
            return
        self._open_thread_board(thread)

    def check_all_tabs_new_action(self) -> None:
        if not self.tabs:
            self.statusBar().showMessage(
                "開いているスレッドタブはありません")
            return
        self.check_all_tabs_new()
        self.statusBar().showMessage(
            f"全タブ（{len(self.tabs)}件）の新着チェックを開始しました")

    def copy_thread_title_action(self) -> None:
        thread = self._current_thread_or_reason()
        if thread is not None:
            self._copy_text(thread.title)

    def copy_thread_url_action(self) -> None:
        thread = self._current_thread_or_reason()
        if thread is not None:
            self._copy_text(self._thread_url(thread))

    def open_thread_browser_action(self) -> None:
        thread = self._current_thread_or_reason()
        if thread is not None:
            self.open_external(self._thread_url(thread))

    def toggle_tab_lock_action(self) -> None:
        view = self.active_group.currentWidget()
        if view is None:
            self.statusBar().showMessage(
                "開いているスレッドタブはありません")
            return
        self.toggle_tab_lock(view=view)

    def scroll_top_action(self) -> None:
        view = self.active_group.currentWidget()
        if view is None:
            self.statusBar().showMessage(
                "開いているスレッドタブはありません")
            return
        self.show_pane_right_side("review")
        if hasattr(view, "cancel_pending_scroll_anchor"):
            view.cancel_pending_scroll_anchor()
        view.verticalScrollBar().setValue(0)
        if hasattr(view, "note_scroll_position"):
            view.note_scroll_position()

    def scroll_bottom_action(self) -> None:
        view = self.active_group.currentWidget()
        if view is None:
            self.statusBar().showMessage(
                "開いているスレッドタブはありません")
            return
        self.show_pane_right_side("review")
        cancel = getattr(self, "_cancel_view_position_restore", None)
        if cancel is not None:
            cancel(view)
        if hasattr(view, "scroll_to_latest"):
            view.scroll_to_latest()
        else:
            bar = view.verticalScrollBar()
            bar.setValue(bar.maximum())

    def _selected_thread_text(self) -> str:
        view = self.active_group.currentWidget()
        if view is None or not hasattr(view, "textCursor"):
            return ""
        return view.textCursor().selectedText()

    def ng_add_word_selection_action(self) -> None:
        from .ng import normalize_ng_word
        selected = self._selected_thread_text()
        if not selected:
            self.statusBar().showMessage(
                "NGワードに追加する文字列が選択されていません")
            return
        pattern, error = normalize_ng_word(selected)
        if error:
            self.statusBar().showMessage(
                f"NGワードに追加できません（{error}）")
            return
        self._add_ng_rule("word", pattern)

    def ng_add_id_selection_action(self) -> None:
        from .ng import ng_id_from_selection
        selected = self._selected_thread_text()
        if not selected:
            self.statusBar().showMessage(
                "NGIDに追加するIDが選択されていません")
            return
        ident, error = ng_id_from_selection(selected)
        if not ident:
            self.statusBar().showMessage(
                "NGIDに追加できません（"
                + (error or "選択がIDとして読めません") + "）")
            return
        self._add_ng_rule("id", ident)

    def ng_add_name_selection_action(self) -> None:
        selected = self._selected_thread_text()
        if not selected.strip():
            self.statusBar().showMessage(
                "NGネームに追加する名前が選択されていません")
            return
        # 複数行選択は最初の非空行だけ（名前は1行のため）
        lines = [line.strip() for line in selected.replace(
            "\u2029", "\n").replace("\u2028", "\n").splitlines()
            if line.strip()]
        self._add_ng_name(lines[0] if lines else "")

    def toggle_list_search_bar_action(self) -> None:
        bar = getattr(self, "list_search_bar", None)
        if bar is None:
            self.statusBar().showMessage(
                "スレ一覧検索バーがありません")
            return
        if bar.isVisible():
            bar.hide()
            self.thread_table.setFocus()
        else:
            self.show_pane_right_side("list")
            bar.show()
            self.list_search.setFocus()
            self.list_search.lineEdit().selectAll()

    def ref_tree_off_action(self) -> None:
        ref_tree = getattr(self, "_ref_tree", None)
        if ref_tree is None:
            self.statusBar().showMessage(
                "返信ツリー表示中ではありません")
            return
        thread = next((t for t, _v in self.tabs.values()
                       if (t.board_url, t.dat_name) == ref_tree[:2]),
                      None)
        self.toggle_ref_tree(ref_tree[2], thread=thread)

    def close_image_viewer_action(self) -> None:
        dialog = getattr(self, "_image_dialog", None)
        viewer = getattr(self, "_image_viewer", None)
        if dialog is not None and dialog.isVisible():
            dialog.close()
            self.statusBar().showMessage("画像ビューアを閉じました")
        elif viewer is not None and self.viewer_dock.isVisible() \
                and viewer.parent() is self.viewer_dock:
            self.viewer_dock.hide()
            self.statusBar().showMessage("画像ビューアを閉じました")
        else:
            self.statusBar().showMessage(
                "画像ビューアは開いていません")

    def close_video_player_action(self) -> None:
        dialog = getattr(self, "_video_dialog", None)
        player = getattr(self, "_video_player", None)
        if player is not None and hasattr(player, "pause_all"):
            player.pause_all()
        if dialog is not None and dialog.isVisible():
            dialog.close()
            self.statusBar().showMessage(
                "動画プレイヤーを閉じました")
        elif player is not None and self.viewer_dock.isVisible() \
                and player.parent() is self.viewer_dock:
            self.viewer_dock.hide()
            self.statusBar().showMessage(
                "動画プレイヤーを閉じました")
        else:
            self.statusBar().showMessage(
                "動画プレイヤーは開いていません")

    def save_session_now_action(self) -> None:
        # 表示中の閲覧位置を取り込んでから強制保存する
        autosave = getattr(self, "_autosave_session_state", None)
        if autosave is not None:
            autosave()
        ok = self._save_session_state(force=True)
        self.statusBar().showMessage(
            "現在の状態を保存しました（次回起動時に復元）"
            if ok else "現在の状態を保存できませんでした")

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

    # --- NG追加（レス番／ID／選択ワード右クリック） ---
    _NG_LABELS = {"name": "NGネーム", "word": "NGワード",
                  "id": "NGID", "mail": "NGメール",
                  "regex": "NG正規表現", "thread": "NGThread",
                  "ex": "NGEx"}

    def _hide_ng_popup(self) -> None:
        """表示中のレス/IDポップアップを閉じる。

        NG登録前にホバーで出ていたポップアップが残ると、
        あぼーんしたはずのレスがそのまま見え続ける。ホバー
        キーも消し、同じリンクへ戻ったら作り直させる。
        """
        close = getattr(self, "close_popups", None)
        if close is not None:
            close()
        else:
            popup = getattr(self, "popup", None)
            if popup is not None:
                popup.hide()
            self._popup_hover_key = None

    def _add_ng_rule(self, kind: str, pattern: str) -> bool:
        """NGを1件追加して保存・即時再描画する。重複は知らせる。

        共通名の確認はここに集約し、右クリック以外（NG追加
        ダイアログ）から名前を登録しても確認をすり抜けない。
        """
        from .ng import (is_generic_ng_name, ng_pattern_broad,
                         ng_pattern_error, normalize_ng_pattern)
        pattern = normalize_ng_pattern(kind, pattern)
        label = self._NG_LABELS.get(kind, "NG")
        error = ng_pattern_error(kind, pattern)
        if error:
            self.statusBar().showMessage(
                f"{label}に追加できません（{error}）")
            return False
        if self.ng_filter.has(kind, pattern):
            self.statusBar().showMessage(
                f"既に{label}登録済み: 「{pattern}」")
            return False
        broad = (kind == "name" and is_generic_ng_name(pattern)) \
            or ng_pattern_broad(kind, pattern)
        if broad:
            from PySide6.QtWidgets import QMessageBox
            # 最前面ポップアップが確認ダイアログを覆わないよう
            # 先に閉じる（いいえでも再ホバーで出し直せる）
            self._hide_ng_popup()
            reason = "名無し等の共通名です" if kind == "name" \
                else "短い／広く当たるパターンです"
            answer = QMessageBox.question(
                self, f"{label}に追加",
                f"「{pattern}」は{reason}。登録すると"
                "多くのレスがあぼーんされます。登録しますか？",
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                self.statusBar().showMessage(
                    f"{label}への追加をやめました")
                return False
        self.ng_filter.add(kind, pattern)
        try:
            self.ng_filter.save(self.log_dir / "ng.json")
        except OSError as e:
            # 保存できないのにメモリだけ登録済みにすると、
            # 再起動で消えるNGが効いているように見える。
            # 追加を取り消して理由を知らせる
            self.ng_filter.rules = [
                r for r in self.ng_filter.rules
                if not (r.kind == kind and r.pattern == pattern)]
            self.statusBar().showMessage(
                f"{label}を保存できませんでした: {e}")
            return False
        self._hide_ng_popup()
        # NGは全タブ共通（非表示タブは表示時に描く）。完了
        # メッセージは再描画の後に出す（抽出注記等で上書き
        # されて「追加されたか分からない」にならないように）。
        # 再描画で例外が出ても登録自体は保存済みなので、
        # 成功したことと再描画失敗を分けて知らせる
        try:
            self._rerender_all_tabs()
            refresh_list = getattr(
                self, "_refresh_thread_list_for_ng", None)
            if refresh_list is not None:
                refresh_list()
        except Exception as e:  # noqa: BLE001
            self.statusBar().showMessage(
                f"{label}に追加: 「{pattern}」"
                f"（再描画に失敗: {type(e).__name__}: {e}）")
            return True
        self.statusBar().showMessage(f"{label}に追加: 「{pattern}」")
        return True

    def _add_ng_name(self, name: str) -> None:
        from .ng import clean_ng_name
        name = clean_ng_name(name)
        if not name or name == "あぼーん":
            self.statusBar().showMessage(
                "NGネームに追加できません（名前がありません）")
            return
        self._add_ng_rule("name", name)

    def _ng_menu_items(self, menu, view, thread: Thread,
                       anchor: str, selected: str) -> bool:
        """NG関連項目をメニュー先頭へ足す。足したら True。

        対象レスは表示絞り込み（抽出・ツリー・NG適用）前の
        thread.res_list から番号で引くので、抽出・返信ツリー
        表示中やポップアップ表示中でも正しいレスを指す。
        """
        from .ng import (clean_ng_name, is_generic_ng_name,
                         ng_id_from_selection, normalize_ng_word)
        from .popup_chain import internal_res_number
        from .skin import extract_id

        def short(text: str) -> str:
            # QMenu の & はニーモニック指定。名前・ワードに & が
            # あると表示から消えて別物に見えるので && へ逃がす
            # （登録パターン自体は lambda 側の元の文字列）
            clipped = text if len(text) <= 30 else text[:30] + "…"
            return clipped.replace("&", "&&")

        added = False
        res = None
        existing_ident = ""
        # レス番号ヘッダ（resnum:N）だけでなく本文中の >>N
        # アンカー（#resN）でも参照先レスを対象にする
        anchor_number = None
        if anchor.startswith("resnum:"):
            try:
                anchor_number = int(anchor[7:])
            except ValueError:
                anchor_number = None
        else:
            anchor_number = internal_res_number(anchor)
        if anchor_number is not None:
            number = anchor_number
            if True:
                res = next((r for r in thread.res_list
                            if r.number == number), None)
                key = (thread.board_url, thread.dat_name, number)
                if getattr(self, "_ref_tree", None) == key:
                    menu.addAction(
                        "返信ツリー表示を解除",
                        lambda n=number, t=thread:
                        self.toggle_ref_tree(n, thread=t))
                else:
                    menu.addAction(
                        f">>{number} の返信ツリー表示",
                        lambda n=number, t=thread:
                        self.toggle_ref_tree(n, thread=t))
                added = True
        if res is not None:
            # <b>名前</b> のタグは表示側と揃えて除く（メニュー
            # 表示・共通名判定・登録パターンのすべてで）
            name = clean_ng_name(res.name)
            # あぼーん済みレスは元の名前・IDをメニューで再表示
            # しない（伏せた内容を右クリックで漏らさない）。
            # 追加自体はNGを強める用途として選べる
            masked = self.ng_filter.matches(res)
            if not name or name == "あぼーん":
                act = menu.addAction(
                    "NGネームに追加（名前がありません）")
                act.setEnabled(False)
            elif masked:
                menu.addAction(
                    "NGネームに追加（あぼーん中）",
                    lambda n=name: self._add_ng_name(n))
            else:
                suffix = "（共通名・確認あり）" \
                    if is_generic_ng_name(name) else ""
                menu.addAction(
                    f"NGネームに追加「{short(name)}」{suffix}",
                    lambda n=name: self._add_ng_name(n))
            ident = extract_id(res.date_id)
            existing_ident = ident or ""
            if ident and masked:
                menu.addAction(
                    "NGIDに追加（あぼーん中）",
                    lambda i=ident: self._add_ng_rule("id", i))
            elif ident:
                menu.addAction(
                    f"NGIDに追加「ID:{short(ident)}」",
                    lambda i=ident: self._add_ng_rule("id", i))
            else:
                reason = "IDなし（ID:???）" \
                    if "ID:" in (res.date_id or "") else "IDなし"
                act = menu.addAction(f"NGIDに追加（{reason}）")
                act.setEnabled(False)
            added = True
        elif anchor.startswith("id:"):
            # href は生成側でエスケープしていないので unquote
            # しない（ID中の %2F 等を別文字列に化けさせない）
            ident = anchor[3:].strip()
            existing_ident = ident
            if ident and set(ident) != {"?"}:
                menu.addAction(
                    f"NGIDに追加「ID:{short(ident)}」",
                    lambda i=ident: self._add_ng_rule("id", i))
            else:
                act = menu.addAction(
                    "NGIDに追加（IDなし（ID:???））")
                act.setEnabled(False)
            added = True
        # 返信ツリー表示中は、レス番号が無い場所（透明あぼーんで
        # 起点が消えた等）からでも解除できる逃げ道を出す
        ref_tree = getattr(self, "_ref_tree", None)
        if ref_tree is not None and ref_tree[:2] == \
                (thread.board_url, thread.dat_name) \
                and anchor_number != ref_tree[2]:
            menu.addAction(
                "返信ツリー表示を解除",
                lambda n=ref_tree[2], t=thread:
                self.toggle_ref_tree(n, thread=t))
            added = True
        if selected:
            pattern, error = normalize_ng_word(selected)
            if error:
                act = menu.addAction(
                    f"NGワードに追加（本文）（{error}）")
                act.setEnabled(False)
            else:
                # 複数行選択は1行目だけ登録される（NGwords.txt は
                # 1行1件）。黙って切ると選択全体が登録されたと
                # 誤解するので項目名で明示する
                lines = [line for line in selected.replace(
                    "\u2029", "\n").replace("\u2028", "\n")
                    .splitlines() if line.strip()]
                suffix = "（1行目のみ）" if len(lines) > 1 else ""
                # NGワードは本文にだけ当たる（名前・日付等の選択
                # では効かない）ことを項目名で明示する
                menu.addAction(
                    f"NGワードに追加（本文）「{short(pattern)}」"
                    f"{suffix}",
                    lambda w=pattern: self._add_ng_rule("word", w))
            added = True
            # ID文字列の選択でも NGID にできる。レス番・ID上の
            # 右クリックで既に同じIDの項目がある場合だけ重ねず、
            # 選択IDが別物なら「（選択）」として両方出す
            ident, id_error = ng_id_from_selection(selected)
            if ident and ident != existing_ident:
                label = "NGIDに追加（選択）" if existing_ident \
                    else "NGIDに追加"
                menu.addAction(
                    f"{label}「ID:{short(ident)}」",
                    lambda i=ident: self._add_ng_rule("id", i))
            elif id_error and not existing_ident:
                act = menu.addAction(
                    f"NGIDに追加（{id_error}）")
                act.setEnabled(False)
        return added

    def thread_view_menu(self, view, thread: Thread, pos,
                         anchor: str = "") -> None:
        """スレッド表示欄の右クリックメニュー。

        anchor は右クリック位置のリンク（resnum:N / id:xxxx 等）。
        レス番号上では返信ツリー表示とNGネーム／NGID追加、
        ID上ではNGID追加、文字列選択中はNGワード／NGID追加を
        先頭に出す（選択が無ければNGワード項目は出さない）。
        """
        from PySide6.QtWidgets import QMenu
        menu = QMenu(self)
        cursor = view.textCursor()
        selected = cursor.selectedText()
        # 選択範囲の外を右クリックした場合は、離れた場所の選択
        # ワードをNG項目に混ぜない（コピーは従来通り出す）
        ng_selected = selected
        if selected:
            click_pos = view.cursorForPosition(pos).position()
            if not (cursor.selectionStart() <= click_pos
                    <= cursor.selectionEnd()):
                ng_selected = ""
        if self._ng_menu_items(menu, view, thread, anchor,
                               ng_selected):
            menu.addSeparator()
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
        # 最前面の重ねポップアップがメニューを覆って項目を
        # 押せなくしないよう、メニュー表示前に閉じる
        self._hide_ng_popup()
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
        view.on_context_menu = lambda pos, anchor="": \
            self.thread_view_menu(view, dup, pos, anchor)
        view.on_escape = self.close_popups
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

