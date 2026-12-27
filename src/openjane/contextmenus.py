"""右クリックコンテクストメニュー（MainWindowミックスイン）。"""

from __future__ import annotations

from PySide6.QtWidgets import QApplication

from .dialogs import DetachedThreadWindow, ThreadView
from .logdeleteconfirm import (add_thread_key,
                               log_delete_image_cache_enabled,
                               multi_delete_summary,
                               thread_identity, thread_key_in)
from .model import Board, Thread
from .pastlog import is_past_board, real_board_url


class ContextMenuMixin:
    def _setup_context_menus(self) -> None:
        from PySide6.QtCore import Qt
        for tabs in (self.board_tabs, self.thread_tabs):
            tabs.tabBar().setContextMenuPolicy(
                Qt.ContextMenuPolicy.CustomContextMenu)
            # ダブルクリック更新の位置・ボタン判定用
            tabs.tabBar().installEventFilter(self)
        # 左ペイン（板一覧／お気に入り）もホイール切替の対象
        left_tabs = getattr(self, "left_tabs", None)
        if left_tabs is not None:
            left_tabs.tabBar().installEventFilter(self)
        self.board_tabs.tabBar().customContextMenuRequested.connect(
            self._board_tab_menu)
        self.thread_tabs.tabBar().customContextMenuRequested.connect(
            lambda pos: self._thread_tab_menu(self.thread_tabs, pos))
        self.thread_table.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu)
        self.thread_table.customContextMenuRequested.connect(
            self._thread_list_menu)
        # お気に入り一覧の右クリック（開く／削除／検索クリア）。
        # これが無いとお気に入りを一覧から削除できなかった
        self.fav_tree.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu)
        self.fav_tree.customContextMenuRequested.connect(
            self._fav_tree_menu)

    def _copy_text(self, text: str) -> None:
        if not text:
            # 空をコピーするとクリップボードが消えたのに
            # 「コピーしました」と出てしまう
            self.statusBar().showMessage(
                "コピーする内容がありません")
            return
        QApplication.clipboard().setText(text)
        self.statusBar().showMessage("コピーしました")

    def _thread_url(self, thread: Thread) -> str:
        """スレURL。板が未登録（外部板・ドロップで開いた等）でも
        板URLから組み立てる。ログ検索結果（local://）等URLが
        作れないものは空文字（呼び出し側で理由を出す）。"""
        if not thread.board_url or not thread.dat_name \
                or thread.board_url.startswith("local://"):
            return ""
        key = thread.dat_name.removesuffix(".dat")
        base = thread.board_url.rstrip("/")
        server, sep, board_key = base.rpartition("/")
        if not sep or not board_key or "://" not in server:
            return ""
        return f"{server}/test/read.cgi/{board_key}/{key}/"

    def _copy_thread_url(self, thread: Thread) -> None:
        url = self._thread_url(thread)
        if not url:
            self.statusBar().showMessage(
                "このスレのURLはコピーできません"
                "（ログ検索結果など）")
            return
        self._copy_text(url)

    def _open_thread_browser(self, thread: Thread) -> None:
        url = self._thread_url(thread)
        if not url:
            self.statusBar().showMessage(
                "このスレはブラウザで開けません"
                "（ログ検索結果など）")
            return
        self.open_external(url)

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
        menu.addAction("タブ固定幅・サイズの設定…",
                       lambda: self.set_tab_size("board"))
        others = menu.addMenu("複数のタブを閉じる(&N)")
        others.addAction("他のタブを全て閉じる",
                         lambda: self._close_other_board_tabs(index))
        others.addAction("右側のタブを閉じる",
                         lambda: self._close_board_tabs_from(index + 1))
        menu.addSeparator()
        menu.addAction("新着を1つ開く(&O)", self.open_one_new)
        menu.addSeparator()
        # $LIST の仮想板は実板ではないので、お気に入り・
        # 新規スレ・板別スキン・看板の対象にしない。
        # 過去ログタブも同様（看板だけ実板のものを出す）
        is_past = is_past_board(board)
        is_virtual = getattr(board, "category", "") == "外部コマンド" \
            or is_past
        real_url = real_board_url(board.url)
        real_name = board.name.removesuffix("（過去ログ）")
        fav_act = menu.addAction(
            "お気に入りに追加(&A)",
            lambda: self._add_board_favorite(board))
        fav_act.setEnabled(not is_virtual)
        new_act = menu.addAction(
            "スレッド新規作成(&B)",
            lambda: (self.load_board(board),
                     self.open_write_dialog(True, board=board)))
        new_act.setEnabled(not is_virtual)
        skin_menu = menu.addMenu("板別スキン")
        skin_menu.setEnabled(not is_virtual)
        past_act = menu.addAction(
            "過去ログ一覧を新しいタブで開く",
            lambda: self.open_past_log_list_new_tab(board=board))
        past_act.setEnabled(
            getattr(board, "category", "") != "外部コマンド")
        rebuild_act = menu.addAction(
            "ボードを再構成",
            lambda: self.rebuild_board_action(board=board))
        rebuild_act.setEnabled(
            getattr(board, "category", "") != "外部コマンド")
        skin_menu.addAction("既定スキン",
                            lambda: self._set_board_skin(board, ""))
        from .skin import has_res_html, load_custom_skins
        seen_names: set[str] = set()
        for name in load_custom_skins(self.skin_dir):
            seen_names.add(name.lower())
            skin_menu.addAction(
                name, lambda _checked=False, n=name: self._set_board_skin(board, n))
        if self.skin_dir.parent.is_dir():
            for folder in sorted(self.skin_dir.parent.iterdir()):
                # res.html 等の大文字小文字違いもスキンとして拾う。
                # CustomSkin.ini のセクションと同名なら重複させない
                if folder.is_dir() and has_res_html(folder) \
                        and folder.name.lower() not in seen_names:
                    skin_menu.addAction(
                        folder.name,
                        lambda _checked=False, n=folder.name:
                        self._set_board_skin(board, n))
        menu.addSeparator()
        menu.addAction("ブラウザで開く(&Z)",
                       lambda: self.open_external(real_url))
        info_act = menu.addAction(
            "看板を表示(&V)",
            lambda: (self.load_board(board),
                     self.show_board_info()))
        # 過去ログタブでは実板の看板を出す（show_board_info側で解決）
        info_act.setEnabled(
            getattr(board, "category", "") != "外部コマンド")
        copy_menu = menu.addMenu("コピー(&L)")
        copy_menu.addAction("板名をコピー",
                            lambda: self._copy_text(real_name))
        copy_menu.addAction("URLをコピー",
                            lambda: self._copy_text(real_url))
        menu.addSeparator()
        menu.addAction("再読み込み(&R)", lambda: self.load_board(board))
        self.customize_context_menu(menu, "context.board_tab")
        menu.exec(global_pos)

    def _close_other_board_tabs(self, keep: int) -> None:
        closed = locked = 0
        for i in range(len(self.open_boards) - 1, -1, -1):
            if i != keep:
                if self.close_board_tab(i):
                    closed += 1
                else:
                    locked += 1
        self._report_tabs_closed(closed, locked)

    def _close_board_tabs_from(self, start: int) -> None:
        closed = locked = 0
        for i in range(len(self.open_boards) - 1, start - 1, -1):
            if self.close_board_tab(i):
                closed += 1
            else:
                locked += 1
        self._report_tabs_closed(closed, locked)

    def _report_tabs_closed(self, closed: int, locked: int) -> None:
        # ロックで残った分があるときだけ要約を出す（全部閉じ
        # られたときは従来どおり静かに。ロック理由の表示が
        # 最後の1件分だけ残って「全部閉じられなかった」と
        # 誤解されないように）
        if locked:
            self.statusBar().showMessage(
                f"タブを{closed}件閉じました"
                f"（ロック中の{locked}件は残しています）")

    def _add_board_favorite(self, board: Board) -> None:
        self._add_favorite_safely(
            lambda: self.favorites.add_board(board.name, board.url),
            board.name)

    def _thread_tab_menu(self, group, pos) -> None:
        index = group.tabBar().tabAt(pos)
        self._thread_tab_menu_at(
            group, index, group.tabBar().mapToGlobal(pos))

    def _thread_tab_menu_at(self, group, index, global_pos) -> None:
        from PySide6.QtWidgets import QMenu
        if index < 0 or index >= group.count():
            self.statusBar().showMessage(
                "タブの上で実行してください")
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
        menu.addAction("タブ固定幅・サイズの設定…",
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
        others.addAction("書き込み不可（DAT落ち）のタブを閉じる",
                         self.close_write_ng_tabs)
        others.addAction("新着なしのタブを閉じる",
                         self.close_no_new_tabs)
        menu.addSeparator()
        if thread is not None:
            menu.addAction("新しいタブで開く",
                           lambda: self.open_thread_new_tab(thread))
            menu.addAction("このタブを新しいウィンドウで開く",
                           lambda: self._detach_tab_at(group, index))
            from PySide6.QtCore import Qt as _Qt
            split_menu = menu.addMenu("分割表示")
            split_menu.addAction(
                "左右に分割",
                lambda: self.split_view(
                    _Qt.Orientation.Horizontal, view=view, move_view=True))
            split_menu.addAction(
                "上下に分割",
                lambda: self.split_view(
                    _Qt.Orientation.Vertical, view=view, move_view=True))
            split_menu.addAction(
                "分割を解除（重ねて表示）", lambda: self.unsplit_view())
            menu.addAction("お気に入りに追加(&A)",
                           lambda: self._add_thread_favorite(thread))
            menu.addSeparator()
            menu.addAction("新着チェック(&N)",
                           lambda: self.load_thread(
                               thread,
                               follow_latest=self.settings
                               .follow_latest_on_update,
                               clear_popular=True))
            menu.addAction("全タブの新着チェック(&X)", self.check_all_tabs_new)
            self._auto_reload_submenu(menu)
            menu.addAction("レス(&R)...",
                           lambda: self.open_write_dialog(
                               False, thread=thread))
            menu.addSeparator()
            menu.addAction("ブラウザで開く(&Z)", lambda:
                           self._open_thread_browser(thread))
            copy_menu = menu.addMenu("コピー(&L)")
            copy_menu.addAction("スレタイをコピー",
                                lambda: self._copy_text(thread.title))
            copy_menu.addAction("URLをコピー", lambda:
                                self._copy_thread_url(thread))
            menu.addSeparator()
            self._add_next_thread_menu(menu, thread)
            menu.addSeparator()
            menu.addAction("この板を開く(&B)",
                           lambda: self._open_thread_board(thread))
            menu.addAction("このログ削除(&D)",
                           lambda: self._delete_thread_log(thread))
            menu.addAction("再読み込み(&O)",
                           lambda: self.load_thread(
                               thread,
                               follow_latest=self.settings
                               .follow_latest_on_update,
                               clear_popular=True))
        self.customize_context_menu(menu, "context.thread_tab")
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
            # 未読に戻すだけでは自分のレス・重要レスの記録は残す
            self.read_state.clear_read(thread.board_url,
                                       thread.dat_name,
                                       keep_marks=True)
            try:
                self.read_state.save(
                    self.config_dir / "readstate.json")
            except OSError as e:
                # 保存できないと再起動で既読・しおりが復活する。
                # 後続（新着マーク・一覧同期）は止めず理由を出す
                self.statusBar().showMessage(
                    "未読に戻しましたが保存できませんでした"
                    f"（再起動で既読に戻る可能性）: {e}")
            # 未読に戻った分、お気に入りの新着マークも戻す
            note = getattr(self, "_fav_patrol_note_read_changed", None)
            if note is not None:
                note(thread)
            # 未取得に戻ったので一覧の取得・新着と上位表示も戻す
            self._sync_thread_list_row(thread)

    def _close_other_thread_tabs(self, group, keep: int) -> None:
        closed = locked = 0
        for i in range(group.count() - 1, -1, -1):
            if i != keep:
                if self.close_tab(i, group):
                    closed += 1
                else:
                    locked += 1
        self._report_tabs_closed(closed, locked)

    def _close_thread_tabs_from(self, group, start: int) -> None:
        closed = locked = 0
        for i in range(group.count() - 1, start - 1, -1):
            if self.close_tab(i, group):
                closed += 1
            else:
                locked += 1
        self._report_tabs_closed(closed, locked)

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
        # 遅延復元タブを分離したら表示された時点で読み込む
        ensure = getattr(self, "_ensure_lazy_tab_loaded", None)
        if ensure is not None:
            ensure(view)
        # 非表示タブの分離ではタブ切替が起きないので、
        # Ctrl+ホイールで保留中のフォント再描画をここで当てる
        self._render_font_pending(thread, view)
        # 分割の片側が空になったら畳んで全幅に戻す
        self._schedule_split_collapse()
        self._schedule_session_save()

    def _add_thread_favorite(self, thread: Thread) -> None:
        self._add_favorite_safely(
            lambda: self.favorites.add_thread(
                thread.title, thread.board_url, thread.dat_name),
            thread.title)

    def _open_thread_board(self, thread: Thread) -> None:
        if not thread.board_url \
                or thread.board_url.startswith("local://"):
            self.statusBar().showMessage(
                "このスレの板は開けません（ログ検索結果など）")
            return
        board = self.board_registry.get(thread.board_url)
        if board is None:
            # 外部板・ドロップで開いたスレは板が未登録でも
            # 板URLから開ける（load_board 側で登録・解決する）
            key = thread.board_url.rstrip("/").rsplit("/", 1)[-1]
            board = Board(name=key, url=thread.board_url)
        self.show_pane_right_side("list")
        self.load_board(board)

    def _close_tabs_for_deleted_thread(
            self, thread: Thread) -> tuple[int, int, int]:
        """削除したスレの開いているタブを閉じる。

        (閉じた数, ロック数, 閉じられなかった数)。重複・抽出
        タブや分離ウィンドウも対象。ロック中と、閉じる処理を
        しても残った分は数だけ返す（ステータスバーで知らせる
        ため、_close_thread_view の理由表示で上書きしない。
        残った分を数えないと「ログを削除」表示だけが出て
        タブが閉じていないことに気づけない）。
        """
        closed = locked = failed = 0
        locked_views = getattr(self, "locked_views", set())
        target = thread_identity(thread.board_url, thread.dat_name)
        for tab_thread, view in list(
                getattr(self, "tabs", {}).values()):
            if thread_identity(tab_thread.board_url,
                               tab_thread.dat_name) != target:
                continue
            if view in locked_views:
                locked += 1
                continue
            self._close_thread_view(view)
            # 辞書から消えただけでは数えない（removeTab前に
            # 例外が出ると見えているタブだけ残るため）
            still_open = any(
                v is view for _t, v in getattr(
                    self, "tabs", {}).values())
            group = self._group_of(view) \
                if hasattr(self, "_group_of") else None
            if not still_open and group is None:
                closed += 1
            else:
                failed += 1
        return closed, locked, failed

    def _log_delete_folders(self, thread: Thread) -> list:
        """削除対象datがあり得る板フォルダ一覧（重複除去）。

        板レジストリ・開いている板・外部板・現在の板で
        カテゴリ／板名の解決が食い違うと board_log の
        フォルダだけ見て「消した」つもりで実datが残る。
        同一板（正規化URL一致）の候補は全部見る。
        """
        from .loglayout import board_folder, find_board_folder
        folders = []
        seen = set()

        def add(folder):
            key = str(folder)
            if key not in seen:
                seen.add(key)
                folders.append(folder)

        try:
            add(self.board_log(thread.board_url).folder)
        except Exception:  # noqa: BLE001 - 候補列挙は続ける
            pass
        target = thread_identity(thread.board_url, "")[0]
        boards = []
        registry = getattr(self, "board_registry", None) or {}
        boards.extend(registry.values())
        boards.extend(getattr(self, "open_boards", []) or [])
        external = getattr(
            getattr(self, "external_boards", None), "boards", [])
        boards.extend(external or [])
        current = getattr(self, "current_board", None)
        if current is not None:
            boards.append(current)
        for board in boards:
            if board is None or thread_identity(
                    getattr(board, "url", ""), "")[0] != target:
                continue
            add(board_folder(
                self.log_dir, getattr(board, "category", "") or "",
                getattr(board, "name", "") or "", thread.board_url))
            add(find_board_folder(
                self.log_dir, getattr(board, "category", "") or "",
                getattr(board, "name", "") or "", thread.board_url))
        return folders

    def _thread_media_urls(self, thread: Thread) -> list:
        """そのスレの画像・動画URL（キャッシュ同時削除用）。

        開いているスレは表示材料（ReplaceStr適用後）から、
        一覧だけのスレは削除前の dat から拾う。BEアイコンは
        他スレと共有するので対象にしない。
        """
        from .render import image_urls, selected_media_urls
        from .video import video_urls
        urls: list[str] = []
        seen: set[str] = set()

        def add(found):
            for url in found:
                if url not in seen:
                    seen.add(url)
                    urls.append(url)

        replacer = getattr(self, "replacer", None)
        classifier = getattr(self, "image_classifier", None)
        for res in getattr(thread, "res_list", None) or []:
            body = replacer.apply(res.body) \
                if replacer is not None else res.body
            add(image_urls(body, classifier=classifier))
            add(video_urls(body))
        if urls:
            return urls
        # 一覧行だけのスレ（未オープン）は dat 本文から拾う
        dat_key = thread_identity(
            thread.board_url, thread.dat_name)[1]
        from .loglayout import BoardLog
        for folder in self._log_delete_folders(thread):
            try:
                raw = BoardLog(folder).dat_path(
                    dat_key).read_bytes()
            except OSError:
                continue
            add(selected_media_urls(
                raw.decode("cp932", errors="ignore"),
                classifier=classifier))
            if urls:
                break
        return urls

    def _delete_thread_log(self, thread: Thread,
                           confirm: bool = True,
                           stats: dict | None = None,
                           include_image_cache=None) -> bool:
        """ログ削除の全入口共通ガード。消したら True。

        ジェスチャ／メニュー経由（delete_log_action）には
        例外時の理由表示があるが、右クリックから直接呼ぶ
        経路には無かった。確認・フォルダ解決・履歴処理で
        例外が出ても無反応／クラッシュだけにならないよう、
        ここで受けて理由と crash.log を残す（dat削除後の
        例外では一部削除済みの可能性も知らせる）。
        """
        try:
            result = self._purge_thread_log(
                thread, confirm=confirm, stats=stats,
                include_image_cache=include_image_cache)
            if result and stats is None:
                # 単体削除では消えた過去ログ行をすぐ外す。
                # 結果表示は _purge_thread_log 側が出したものを
                # 残す（refresh は announce しない）
                bar = self.statusBar()
                message = bar.currentMessage() if hasattr(
                    bar, "currentMessage") else ""
                refresh_past = getattr(
                    self, "_refresh_past_logs_after_delete", None)
                if refresh_past is not None:
                    refresh_past(thread.board_url,
                                 [thread.dat_name])
                if message:
                    self.statusBar().showMessage(message)
            return result
        except Exception as e:  # noqa: BLE001 - 無反応にしない
            from .crashlog import append_current_exception
            append_current_exception(
                getattr(self, "log_dir", None))
            if stats is not None:
                stats["partial"] = stats.get("partial", 0) + 1
            self.statusBar().showMessage(
                "ログ削除で失敗しました"
                f"（一部削除済みの可能性があります）: {e}"
                "（詳細はログフォルダの crash.log）")
            return False

    def _purge_thread_log(self, thread: Thread,
                                 confirm: bool = True,
                                 stats: dict | None = None,
                                 include_image_cache=None) -> bool:
        """ログ（dat/idx）と既読・閲覧位置を消す。消したら True。

        右クリック・Deleteキー・マウスジェスチャの共通経路。
        確認ダイアログは既定で表示し既定ボタンは「やめる」。
        設定で非表示にした場合は確認なしで消し、結果は
        ステータスバーに出す。複数件まとめて消す場合は
        呼び出し側で1回確認して confirm=False で渡す。
        """
        if not thread.board_url or not thread.dat_name:
            self.statusBar().showMessage(
                "ログを削除できません（板URL/キーがありません）")
            return False
        if thread.board_url.startswith("local://"):
            # ログ検索結果タブは実datの場所が板名しか分からず、
            # ここで消すと別フォルダを見て「削除しました」と
            # 嘘になる。実ログは元の板・一覧から消してもらう
            self.statusBar().showMessage(
                "ログ検索結果からは削除できません"
                "（元の板のスレ一覧から削除してください）")
            return False
        confirm_note = ""
        if include_image_cache is None:
            include_image_cache = \
                log_delete_image_cache_enabled(
                    getattr(self, "settings", None))
        if confirm:
            proceed, confirm_note, include_image_cache = \
                self._confirm_log_delete(
                f"「{thread.title or thread.dat_name}」のログを"
                "削除しますか？\n既読・閲覧位置・しおり・自分/重要レス記録も消え、"
                "開いているタブも閉じます（ロック中は残ります）。"
                "元に戻せません。")
            if not proceed:
                self.statusBar().showMessage("ログ削除をやめました")
                return False
        # 画像キャッシュ同時削除の対象は dat を消す前に拾う
        # （一覧だけのスレは dat 本文が唯一の材料）
        media_urls = []
        if include_image_cache:
            try:
                media_urls = self._thread_media_urls(thread)
            except Exception as e:  # noqa: BLE001
                media_urls = []
                confirm_note += (
                    f"（画像キャッシュの対象を拾えませんでした: {e}）")
        dat_key = thread_identity(
            thread.board_url, thread.dat_name)[1]
        # dat と idx は個別に消す。dat が消えた後に idx で
        # 失敗したとき「削除できませんでした」とだけ出すと、
        # 実態（dat消失・既読/履歴は残る）と表示がずれる。
        # フォルダ解決の食い違いで実datが残らないよう、
        # 同一板の候補フォルダ全部から消す
        dat_error = idx_error = None
        dat_existed = False
        deleted_copies = 0
        from .loglayout import BoardLog
        # 一括削除では同一板の候補フォルダを再利用する
        # （候補列挙は板レジストリ全件のURL正規化を伴うため、
        # 件数分繰り返すと大量選択で固まる）
        folders = None
        if stats is not None:
            cache = stats.setdefault("_folders_cache", {})
            cache_key = thread_identity(thread.board_url, "")[0]
            folders = cache.get(cache_key)
            if folders is None:
                folders = cache[cache_key] = \
                    self._log_delete_folders(thread)
        if folders is None:
            folders = self._log_delete_folders(thread)
        # 過去ログDBは該当行だけ消す（板全体を捨てると
        # 次回表示で全再構築になる）。照合用に削除前の
        # フォルダ指紋を控える
        fingerprints = getattr(
            self, "_past_folder_fingerprints", None)
        before_map = fingerprints(folders) \
            if fingerprints is not None else {}
        for folder in folders:
            board_log = BoardLog(folder)
            dat_path = board_log.dat_path(dat_key)
            idx_path = board_log.idx_path(dat_key)
            existed = dat_path.exists()
            dat_existed = dat_existed or existed
            try:
                dat_path.unlink(missing_ok=True)
                if existed:
                    deleted_copies += 1
            except OSError as e:
                dat_error = dat_error or e
            try:
                idx_path.unlink(missing_ok=True)
            except OSError as e:
                idx_error = idx_error or e
        if dat_error is not None:
            # 使用中・権限不足で消せないのに既読だけ消して
            # 「削除しました」と出さない（複数件削除でも
            # 残りを止めず、件数に数えない）
            self.statusBar().showMessage(
                f"ログを削除できませんでした: {dat_error}"
                f"{confirm_note}")
            return False
        apply_db_delete = getattr(
            self, "_apply_past_db_deletions", None)
        if apply_db_delete is not None:
            apply_db_delete(dat_key, folders, before_map,
                            stats=stats)
        idx_note = (f"（idxは削除できませんでした: {idx_error}）"
                    if idx_error is not None else "")
        if not dat_existed:
            idx_note += "（ログファイルは既にありませんでした）"
        elif deleted_copies > 1:
            idx_note += f"（{deleted_copies}か所のログを削除）"
        # ログを消したら既読・閲覧位置も消す（開き直したときに
        # 消したはずの途中位置へ飛ばないように）。開いたままの
        # タブの定期保存・閉じる直前の記録で復活しないよう、
        # 取得し直すまで位置記録も止める
        step_errors: list[str] = []
        try:
            self._suppress_position_recording(thread)
        except Exception as e:  # noqa: BLE001 - 後段を止めない
            step_errors.append(f"閲覧位置の記録停止: {e}")
        # 削除後にタブを閉じても「最近閉じたスレ」へ入れず、
        # オートリロードでも取り直さない（手動で開き直す／
        # 新着チェックするまでは削除済みのままにする）
        deleted = getattr(self, "_log_deleted_keys", None)
        if deleted is None:
            deleted = self._log_deleted_keys = set()
        # 照合側（タブ・取得・セッション）の表記ゆれでも
        # 効くよう正規化キーも入れる
        add_thread_key(deleted, thread.board_url, dat_key)
        add_thread_key(deleted, thread.board_url, thread.dat_name)
        # 履歴（最近閉じた／読んだ／書いた）からも外す。
        # 残すと履歴・Ctrl+Shift+T から開き直して
        # 消したはずのログが再取得で復活する
        history_error = None
        if stats is not None:
            # 一括削除では履歴除去・保存も最後に1回だけ
            # （1件ごとに履歴3リスト全件走査＋保存すると
            # 大量選択で十数秒固まる。_delete_logs 側）
            stats.setdefault("_history_remove_pairs", []).append(
                (thread.board_url, dat_key))
            if dat_key != thread.dat_name:
                stats["_history_remove_pairs"].append(
                    (thread.board_url, thread.dat_name))
        else:
            for attr, filename in (
                    ("recent_closed", "RecentlyClosed.dat"),
                    ("recent_read", "RecentlyRead.dat"),
                    ("recent_wrote", "RecentlyWrote.dat")):
                recent = getattr(self, attr, None)
                if recent is not None and (
                        recent.remove(thread.board_url, dat_key)
                        or recent.remove(
                            thread.board_url, thread.dat_name)):
                    try:
                        recent.save(self.config_dir / filename)
                    except OSError as e:
                        # 無言だと再起動で履歴が復活しても
                        # 分からない
                        history_error = e
        # 一括削除では履歴メニュー更新を最後に1回だけ行う
        # （_delete_logs 側）。単体削除では即時反映する
        if stats is None:
            refresh = getattr(self, "_refresh_history_menu", None)
            if refresh is not None:
                try:
                    refresh()
                except Exception as e:  # noqa: BLE001
                    step_errors.append(f"履歴メニュー更新: {e}")
        notes = idx_note + (
            f"（履歴を保存できませんでした: {history_error}）"
            if history_error is not None else "") + confirm_note
        read_error = None
        try:
            if stats is not None:
                # 一括削除では既読消去・保存を最後に1回だけ
                # 行う（_delete_logs 側。全エントリ走査と
                # 全件書き出しを件数分繰り返すと大量選択で
                # 分単位固まる）
                stats.setdefault("_clear_read_pairs", []).append(
                    (thread.board_url, dat_key))
            else:
                self.read_state.clear_read(
                    thread.board_url, dat_key)
                if dat_key != thread.dat_name:
                    self.read_state.clear_read(
                        thread.board_url, thread.dat_name)
                self.read_state.save(
                    self.config_dir / "readstate.json")
        except Exception as e:  # noqa: BLE001 - 後段を止めない
            read_error = e
        # 一括削除では行同期を最後の1回走査に寄せる
        # （_clear_deleted_list_row_caches。1件ごとの同期は
        # 選択全件の読み直しを伴い二乗コストになる）
        if stats is None:
            try:
                self._sync_thread_list_row(thread)
            except Exception as e:  # noqa: BLE001
                step_errors.append(f"一覧行の同期: {e}")
        # 消したログのタブが開いたままだと「削除できていない」
        # ように見え、再取得で復活する入口にもなるので閉じる
        # （ロック中は残して件数を知らせる）
        try:
            closed_tabs, locked_tabs, failed_tabs = \
                self._close_tabs_for_deleted_thread(thread)
        except Exception as e:  # noqa: BLE001 - 最終表示は出す
            closed_tabs, locked_tabs, failed_tabs = 0, 0, 0
            step_errors.append(f"タブを閉じる処理: {e}")
        if closed_tabs:
            notes += f"（タブ{closed_tabs}件を閉じました）"
        if locked_tabs:
            notes += (f"（ロック中タブ{locked_tabs}件は"
                      "残しました）")
        if failed_tabs:
            notes += (f"（タブ{failed_tabs}件は"
                      "閉じられませんでした）")
        if include_image_cache and media_urls:
            # ログ削除が成功した後だけ消す。タブは閉じるので
            # 上限超えの取り直し予約や全タブ再描画はしない
            # （他スレで同じ画像を見ていても勝手に取り直さない）
            try:
                cache_result = self.delete_image_cache_urls(
                    media_urls, announce=False,
                    force_refetch=False, rerender=False)
                cache_deleted = cache_result.get("deleted", 0)
                notes += ("（画像キャッシュ"
                          f"{cache_deleted}件も削除）")
                if stats is not None:
                    stats["image_cache_deleted"] = \
                        stats.get("image_cache_deleted", 0) \
                        + cache_deleted
            except Exception as e:  # noqa: BLE001
                step_errors.append(f"画像キャッシュ削除: {e}")
                notes += f"（画像キャッシュ削除に失敗: {e}）"
        elif include_image_cache:
            notes += "（画像キャッシュの対象はありませんでした）"
        if stats is not None:
            # 複数削除の最終表示用（個別表示は上書きされる）
            stats["closed_tabs"] = \
                stats.get("closed_tabs", 0) + closed_tabs
            stats["locked_tabs"] = \
                stats.get("locked_tabs", 0) + locked_tabs
            stats["failed_tabs"] = \
                stats.get("failed_tabs", 0) + failed_tabs
            if idx_error is not None or history_error is not None \
                    or read_error is not None or step_errors:
                stats["partial"] = stats.get("partial", 0) + 1
        if step_errors:
            notes += "（一部失敗: " + "／".join(step_errors) + "）"
        if read_error is not None:
            self.statusBar().showMessage(
                "ログは削除しましたが既読を保存できませんでした: "
                f"{read_error}{notes}")
            return True
        self.statusBar().showMessage(
            f"ログを削除: {thread.title}{notes}")
        return True

    # --- ジェスチャ／keyconf 用アクション（対象なしは理由表示） ---
    def _action_context(self) -> dict:
        """ジェスチャ元の文脈（on_gesture が実行中だけ入れる）。

        分離ウィンドウ・分割の非アクティブ側・スレ一覧上で
        描いたジェスチャが、メイン側で表示中の別スレ／別タブに
        効かないよう、対象解決はまずここを見る。keyconf の
        キー割り当てでは空で、従来どおり現在のタブが対象。
        """
        return getattr(self, "_gesture_context", None) or {}

    def _action_thread(self) -> Thread | None:
        thread = self._action_context().get("thread")
        return thread if thread is not None else self.current_thread

    def _action_view(self):
        view = self._action_context().get("view")
        if view is not None:
            return view
        group = getattr(self, "active_group", None)
        return group.currentWidget() if group is not None else None

    def _action_group_index(self):
        """対象タブの (グループ, 位置)。分離中は (None, -1)。"""
        view = self._action_context().get("view")
        if view is not None:
            group = self._group_of(view)
            return group, group.indexOf(view) if group else -1
        group = self.active_group
        return group, group.currentIndex()

    def _current_thread_or_reason(self) -> Thread | None:
        thread = self._action_thread()
        if thread is None:
            self.statusBar().showMessage(
                "開いているスレッドはありません")
        return thread

    def close_tab_action(self) -> None:
        """タブを閉じる（ジェスチャ元タブ／分離窓を対象にする）。"""
        view = self._action_context().get("view")
        if view is not None:
            self._close_thread_view(view)
            return
        group = self.active_group
        if group.currentIndex() < 0:
            self.statusBar().showMessage(
                "開いているスレッドタブはありません")
            return
        self.close_tab(group.currentIndex(), group)

    def check_new_action(self) -> None:
        """新着チェック（ジェスチャ元スレを対象にする）。"""
        thread = self._current_thread_or_reason()
        if thread is not None:
            self.load_thread(
                thread,
                follow_latest=self.settings.follow_latest_on_update,
                clear_popular=True)

    def check_new_only_action(self) -> None:
        self.check_new_only(self._action_thread())

    def font_bigger_action(self) -> None:
        self.change_thread_font(1, thread=self._action_thread())

    def font_smaller_action(self) -> None:
        self.change_thread_font(-1, thread=self._action_thread())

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

    def _action_focus_kind(self) -> str | None:
        """キー／メニュー実行時のフォーカス先の種類。

        "viewer"（画像／動画ビューアドック内）・"input"
        （入力欄）なら、スレ表示を対象にするアクション
        （ログ削除・選択画像見開き・本文全部選択）を
        そのまま実行すると、見ている場所と違うスレ／
        古い選択に効いたり、ビューアからフォーカスを
        奪ったりする。呼び出し側で理由表示に変える。
        ジェスチャ実行中は描いた場所が正なので対象外
        （呼び出し側で文脈の有無を見る）。スレビュー
        自体（ThreadView は QTextEdit 派生）は通常扱い。
        """
        focus = QApplication.focusWidget()
        if focus is None or isinstance(focus, ThreadView):
            return None
        dock = getattr(self, "viewer_dock", None)
        if dock is not None and dock.isVisible() and (
                focus is dock or dock.isAncestorOf(focus)):
            return "viewer"
        from PySide6.QtWidgets import (
            QAbstractSpinBox, QComboBox, QLineEdit,
            QPlainTextEdit, QTextEdit)
        if isinstance(focus, (QLineEdit, QPlainTextEdit, QTextEdit,
                              QAbstractSpinBox, QComboBox)):
            return "input"
        return None

    def _left_focus_source(self) -> str | None:
        """左ペイン側にフォーカスがあるときの対象面。

        ジェスチャでは板一覧＝対象なし・お気に入り＝
        選択中スレと決まっているのに、キー実行では
        どちらも「現在のスレ」に化けて、確認非表示だと
        別のスレのログが消え得た。キーでも同じ面判定に
        揃える（検索欄は _action_focus_kind 側で止まる）。
        """
        focus = QApplication.focusWidget()
        if focus is None:
            return None
        for attr, source in (("fav_tree", "fav"),
                             ("board_tree", "board"),
                             ("board_tabs", "board")):
            widget = getattr(self, attr, None)
            if widget is not None and (
                    focus is widget or widget.isAncestorOf(focus)):
                return source
        left_tabs = getattr(self, "left_tabs", None)
        if left_tabs is not None and (
                focus is left_tabs
                or left_tabs.isAncestorOf(focus)):
            return "fav" if left_tabs.currentIndex() == 1 \
                else "board"
        return None

    def _delete_logs(self, selected: list) -> None:
        """選択分（1件以上）のログ削除。確認は1回だけ。"""
        # 同一スレの重複（表記ゆれ含む）は1回だけ消す
        unique, seen = [], set()
        for thread in selected:
            key = thread_identity(thread.board_url, thread.dat_name)
            if key not in seen:
                seen.add(key)
                unique.append(thread)
        if len(unique) == 1:
            self._delete_thread_log(unique[0])
            return
        proceed, confirm_note, include_cache = \
            self._confirm_log_delete(
            f"選択した{len(unique)}件のスレのログを"
            "削除しますか？\n既読・閲覧位置・しおり・自分/重要レス記録も消え、"
            "開いているタブも閉じます（ロック中は残ります）。"
            "元に戻せません。")
        if not proceed:
            self.statusBar().showMessage("ログ削除をやめました")
            return
        stats: dict = {}
        deleted = 0
        deleted_threads = []
        for t in unique:
            try:
                if self._delete_thread_log(
                        t, confirm=False, stats=stats,
                        include_image_cache=include_cache):
                    deleted += 1
                    deleted_threads.append(t)
            except Exception:  # noqa: BLE001 - 残りを続ける
                stats["partial"] = stats.get("partial", 0) + 1
        # 既読保存・履歴メニュー更新は1件ごとに行わず最後に
        # 1回だけ行う（_purge_thread_log 側で stats がある
        # ときは遅延する。既読全件の書き出しと履歴メニュー
        # 再構築を件数分繰り返すと大量選択で分単位固まる）
        if deleted:
            try:
                pairs = stats.pop("_clear_read_pairs", [])
                if pairs:
                    self.read_state.clear_read_many(pairs)
                self.read_state.save(
                    self.config_dir / "readstate.json")
            except Exception:  # noqa: BLE001 - 最終表示に残す
                stats["partial"] = stats.get("partial", 0) + 1
            # 履歴除去・保存も最後に1回だけ（履歴側1回走査）
            pairs = stats.pop("_history_remove_pairs", [])
            if pairs:
                for attr, filename in (
                        ("recent_closed", "RecentlyClosed.dat"),
                        ("recent_read", "RecentlyRead.dat"),
                        ("recent_wrote", "RecentlyWrote.dat")):
                    recent = getattr(self, attr, None)
                    remove_many = getattr(
                        recent, "remove_many", None)
                    if remove_many is not None and remove_many(pairs):
                        try:
                            recent.save(self.config_dir / filename)
                        except OSError:
                            stats["partial"] = \
                                stats.get("partial", 0) + 1
            refresh = getattr(self, "_refresh_history_menu", None)
            if refresh is not None:
                try:
                    refresh()
                except Exception:  # noqa: BLE001
                    stats["partial"] = stats.get("partial", 0) + 1
        # 過去ログDBの該当行だけまとめて消す（板全体を
        # 捨てて次回全再構築にしない）
        flush_db_deletes = getattr(
            self, "_flush_past_db_deletions", None)
        if flush_db_deletes is not None:
            flush_db_deletes(stats)
        # 消えた過去ログ行を一覧に残さない（最終表示の前に）
        refresh_past = getattr(
            self, "_refresh_past_logs_after_delete", None)
        if refresh_past is not None and deleted:
            keys_by_board: dict = {}
            for t in deleted_threads:
                keys_by_board.setdefault(
                    t.board_url, []).append(t.dat_name)
            for board_url, dat_keys in keys_by_board.items():
                refresh_past(board_url, dat_keys)
        if deleted:
            self._clear_deleted_list_row_caches(deleted_threads)
        self.statusBar().showMessage(multi_delete_summary(
            deleted, len(unique), stats, confirm_note))

    def _clear_deleted_list_row_caches(self, threads) -> None:
        """一括削除した行の表示材料を捨てて再描画させる。

        1件ごとの _sync_thread_list_row は選択全件の読み直し
        を伴い、全選択中の大量削除では二乗コストになる
        （実測: 19万件全選択で1件あたり約0.32秒）。代わりに
        最後に1回の走査で該当行の材料キャッシュだけ捨て、
        取得・新着列は再描画時に既読なしで作り直させる。
        過去ログ行自体は refresh_past 側の詰め直しで消える。
        新着上位表示の並びは次の詰め直し／ソートで追随する。
        """
        table = getattr(self, "thread_table", None)
        model = getattr(table, "thread_model", None)
        if model is None or not model.records:
            return
        targets = {thread_identity(t.board_url, t.dat_name)
                   for t in threads}
        # 全行に thread_identity（URL解析）を掛けないよう
        # dat名の集合で先に絞る（19万行で約2秒かかる）
        target_dats = {dat for _url, dat in targets}
        target_dats |= {dat + ".dat" for dat in target_dats}
        changed = False
        for record in model.records:
            thread = record.thread
            if getattr(thread, "dat_name", "") not in target_dats:
                continue
            if thread_identity(
                    getattr(thread, "board_url", ""),
                    getattr(thread, "dat_name", "")) in targets:
                record._cache = None
                record.fetched_unread = False
                changed = True
        if changed and model.rowCount():
            model.dataChanged.emit(
                model.index(0, 0),
                model.index(model.rowCount() - 1,
                            model.columnCount() - 1))

    def delete_log_action(self) -> None:
        """ログを削除: 一覧側なら選択中、そうでなければ現在のスレ。

        ジェスチャ元が分かればそちらを正とする（一覧検索欄に
        フォーカスが残ったままスレ表示上で描いても、一覧の
        選択分を消さない。逆に一覧上で描けば現在のスレを
        消さない）。キー割り当てではフォーカスで判定する。
        どの入口でも無反応にせず、対象なし・失敗は理由を出す。
        """
        try:
            self._delete_log_action_inner()
        except Exception as e:  # noqa: BLE001 - 無反応にしない
            from .crashlog import append_current_exception
            append_current_exception(
                getattr(self, "log_dir", None))
            self.statusBar().showMessage(
                f"ログを削除できませんでした: {e}"
                "（詳細はログフォルダの crash.log）")

    def _delete_log_action_inner(self) -> None:
        source = self._action_context().get("source")
        if source is None:
            # キー実行（ジェスチャ・右クリック経由でない）。
            # 入力欄・ビューアで押したら現在のスレを消さず、
            # 板一覧／お気に入り側ならジェスチャと同じ面判定
            kind = self._action_focus_kind()
            if kind is not None:
                self.statusBar().showMessage(
                    "ビューアにフォーカスがある間はログを"
                    "削除しません（対象のスレ一覧・スレ表示を"
                    "クリックしてから実行してください）"
                    if kind == "viewer" else
                    "入力欄にフォーカスがある間はログを"
                    "削除しません（対象のスレ一覧・スレ表示を"
                    "クリックしてから実行してください）")
                return
            source = self._left_focus_source()
        if source == "board":
            # 板一覧にはスレ選択が無い。素通りすると表示中の
            # 別スレのログを消すので、理由を出して止める
            self.statusBar().showMessage(
                "板一覧からはログを削除できません"
                "（スレ一覧かスレ表示で実行してください）")
            return
        if source == "fav":
            # お気に入り上で描いたジェスチャは選択中のお気に入り
            # スレが対象（板お気に入りは対象外で理由表示）
            favs = self._selected_favorites() \
                if hasattr(self, "_selected_favorites") else []
            selected = [
                Thread(board_url=f.board_url, dat_name=f.dat_name,
                       title=f.name)
                for f in favs
                if getattr(f, "kind", "") == "thread"
                and f.board_url and f.dat_name]
            if not selected:
                self.statusBar().showMessage(
                    "ログを削除するお気に入りスレが"
                    "選択されていません")
                return
            self._delete_logs(selected)
            return
        if source == "list" or (source is None
                                and self._list_focused()):
            context = self._action_context()
            if context.get("list_blank"):
                self.statusBar().showMessage(
                    "ログを削除するスレの行で実行してください")
                return
            selected = [t for t in self._selected_table_threads()
                        if t.board_url and t.dat_name]
            list_thread = context.get("list_thread")
            if list_thread is not None and list_thread.board_url \
                    and list_thread.dat_name and not any(
                        thread_identity(t.board_url, t.dat_name)
                        == thread_identity(
                            list_thread.board_url,
                            list_thread.dat_name)
                        for t in selected):
                # 描き始めの行が選択外ならその行だけが対象
                selected = [list_thread]
            if not selected:
                row = self.thread_table.currentRow()
                # 絞り込みで隠れた現在行は対象にしない
                # （見えていないスレを消さない）
                thread = self._table_thread(row) \
                    if row >= 0 and not self.thread_table.isRowHidden(row) \
                    else None
                if thread is not None and thread.board_url \
                        and thread.dat_name:
                    selected = [thread]
            if not selected:
                self.statusBar().showMessage(
                    "ログを削除するスレが選択されていません")
                return
            self._delete_logs(selected)
            return
        thread = self._current_thread_or_reason()
        if thread is not None:
            self._delete_thread_log(thread)

    def close_tab_unread_action(self) -> None:
        group, index = self._action_group_index()
        if group is None:
            self.statusBar().showMessage(
                "分離ウィンドウでは未読として閉じられません"
                "（タブに戻してから実行してください）")
            return
        if index < 0:
            self.statusBar().showMessage(
                "開いているスレッドタブはありません")
            return
        self._close_tab_unread(index, group, self._action_thread())

    def close_other_tabs_action(self) -> None:
        group, index = self._action_group_index()
        if group is None:
            self.statusBar().showMessage(
                "分離ウィンドウでは他のタブを閉じられません")
            return
        if index < 0:
            self.statusBar().showMessage(
                "開いているスレッドタブはありません")
            return
        if group.count() <= 1:
            self.statusBar().showMessage("他のタブはありません")
            return
        self._close_other_thread_tabs(group, index)

    def close_right_tabs_action(self) -> None:
        group, index = self._action_group_index()
        if group is None:
            self.statusBar().showMessage(
                "分離ウィンドウでは右側のタブを閉じられません")
            return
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
        if thread is not None:
            self._open_thread_board(thread)

    def check_all_tabs_new_action(self) -> None:
        if not self.tabs:
            self.statusBar().showMessage(
                "開いているスレッドタブはありません")
            return
        count = self.check_all_tabs_new()
        if count:
            self.statusBar().showMessage(
                f"全タブ（{count}件）の新着チェックを開始しました")
        else:
            self.statusBar().showMessage(
                "新着チェックできるタブはありません"
                "（ログ検索結果など）")

    def copy_thread_title_action(self) -> None:
        thread = self._current_thread_or_reason()
        if thread is not None:
            self._copy_text(thread.title)

    def copy_thread_url_action(self) -> None:
        thread = self._current_thread_or_reason()
        if thread is not None:
            self._copy_thread_url(thread)

    def open_thread_browser_action(self) -> None:
        thread = self._current_thread_or_reason()
        if thread is not None:
            self._open_thread_browser(thread)

    def toggle_tab_lock_action(self) -> None:
        view = self._action_view()
        if view is None:
            self.statusBar().showMessage(
                "開いているスレッドタブはありません")
            return
        self.toggle_tab_lock(view=view)

    def scroll_top_action(self) -> None:
        view = self._action_view()
        if view is None:
            self.statusBar().showMessage(
                "開いているスレッドタブはありません")
            return
        if self._group_of(view) is not None:
            self.show_pane_right_side("review")
        if hasattr(view, "cancel_pending_scroll_anchor"):
            view.cancel_pending_scroll_anchor()
        view.verticalScrollBar().setValue(0)
        if hasattr(view, "note_scroll_position"):
            view.note_scroll_position()

    def scroll_bottom_action(self) -> None:
        view = self._action_view()
        if view is None:
            self.statusBar().showMessage(
                "開いているスレッドタブはありません")
            return
        if self._group_of(view) is not None:
            self.show_pane_right_side("review")
        cancel = getattr(self, "_cancel_view_position_restore", None)
        if cancel is not None:
            cancel(view)
        if hasattr(view, "scroll_to_latest"):
            view.scroll_to_latest()
        else:
            bar = view.verticalScrollBar()
            bar.setValue(bar.maximum())

    def _focused_thread_view(self):
        """フォーカスのある表示中スレビュー（無ければ None）。

        分割の非アクティブ側をクリックしても active_group は
        切り替わらないため、Ctrl+A 等の全体アクションが
        反対側（アクティブ側）のビューを対象にしてしまう。
        選択・全部選択のようなビュー単位の操作は、ジェスチャ
        元が無いときフォーカスのある側を正とする。隠れた
        タブにフォーカスが残っていても対象にしない。
        """
        focus = QApplication.focusWidget()
        if isinstance(focus, ThreadView) and focus.isVisible():
            return focus
        return None

    def _selected_thread_text(self) -> str:
        # ジェスチャ元ビューの選択を見る（分離・分割の反対側で
        # 選択しても、メイン側タブの古い選択を登録しない）。
        # ジェスチャでなければフォーカスのある側（分割の
        # 非アクティブ側で選択してキー／メニュー実行した場合に
        # アクティブ側の古い選択を開かない）
        view = self._action_context().get("view") \
            or self._focused_thread_view() or self._action_view()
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
        if self._add_ng_rule("word", pattern) and len([
                line for line in selected.replace(
                    "\u2029", "\n").replace("\u2028", "\n")
                .splitlines() if line.strip()]) > 1:
            # 右クリック項目の「（1行目のみ）」と揃える
            self.statusBar().showMessage(
                f"NGワードに追加: 「{pattern}」（1行目のみ）")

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
        if lines and self._add_ng_name(lines[0]) and len(lines) > 1:
            self.statusBar().showMessage(
                f"NGネームに追加: 「{lines[0]}」（1行目のみ）")

    def toggle_list_search_bar_action(self) -> None:
        bar = getattr(self, "list_search_bar", None)
        if bar is None:
            self.statusBar().showMessage(
                "スレ一覧検索バーがありません")
            return
        if bar.isVisible():
            bar.hide()
            self.thread_table.setFocus()
        elif getattr(self, "vertical_bars_dock", None) is not None \
                and getattr(
                    self.settings, "vertical_bars_enabled", False) \
                is True \
                and getattr(
                    self.settings, "vertical_hide_horizontal", True) \
                is not False:
            # 横を隠す設定では横バーを出し直さず縦検索欄へ。
            # 縦バーがタブ化して裏へ回っていても、ensure が
            # 前面へ出すので横バーへフォールバックしない
            self.show_pane_right_side("list")
            self.ensure_vertical_panel_open("search")
            vertical = self.vertical_list_search
            vertical.setFocus()
            vertical.lineEdit().selectAll()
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
        # ジェスチャ元が別スレなら、そのスレのツリー表示を
        # 勝手に解除しない（右クリックでは同じスレのときだけ
        # 解除項目が出るのと揃える。キー割り当ては全体解除）
        context_thread = self._action_context().get("thread")
        if context_thread is not None and \
                (context_thread.board_url,
                 context_thread.dat_name) != ref_tree[:2]:
            self.statusBar().showMessage(
                "このスレは返信ツリー表示中ではありません")
            return
        thread = next((t for t, _v in self.tabs.values()
                       if (t.board_url, t.dat_name) == ref_tree[:2]),
                      None)
        if thread is None:
            # 返信ツリー表示中のタブが既に閉じられている。
            # toggle_ref_tree(thread=None) は現在のスレで
            # ツリー表示を有効化してしまうので直接消す
            self._ref_tree = None
            self.statusBar().showMessage(
                "返信ツリー表示を解除しました")
            return
        self.toggle_ref_tree(ref_tree[2], thread=thread)

    def _select_res_in_view(self, view, number: int) -> None:
        """その番号のレス内容だけを全部選択する。

        スレビューでもポップアップ（ヒント欄）でも同じ項目
        から呼ぶ。対象は表示済みのそのレス分だけなので、
        NGあぼーん・ReplaceStrで伏せた内容は漏れない。
        選択後はそのままコピー・選択画像見開きが使える。
        """
        select_res = getattr(view, "select_res", None)
        if select_res is not None:
            if not getattr(view, "_is_popup_widget", False):
                # フォーカスを先に移す（選択後に移すとカーソル
                # 可視化でスクロールが跳ぶ経路を避ける。スレ全体
                # 選択と同じ順序）。ポップアップはフォーカスを
                # 奪わない設計なので移さない
                view.setFocus()
            if not select_res(number):
                self.statusBar().showMessage(
                    f">>{number} は表示されていないため"
                    "選択できません（抽出・あぼーん等）")
                return
        else:
            # ポップアップ（QLabel）: 表示時に控えたレス区間を
            # 選択する。フォーカスは奪わない設計のまま
            segments = getattr(
                view, "_popup_res_segments", None) or {}
            segment = segments.get(number)
            if segment is None or not hasattr(
                    view, "setSelection"):
                self.statusBar().showMessage(
                    f">>{number} はこのポップアップに"
                    "表示されていないため選択できません")
                return
            view.setSelection(segment[0], segment[1])
        self.statusBar().showMessage(
            f">>{number} このレスを全部選択しました")

    def _select_all_view_body(self, view) -> None:
        """指定ビューのスレ全体（表示分）を全部選択する。"""
        # フォーカスを先に移す。選択（カーソルは末尾）後に
        # フォーカスを移すと、フォーカス取得時のカーソル
        # 可視化で末尾へ跳び、select_all_body が保った
        # スクロール位置が崩れる経路を避ける（推定含む）
        view.setFocus()
        if not view.select_all_body():
            self.statusBar().showMessage(
                "選択できる本文がありません")
            return
        self.statusBar().showMessage(
            "スレ全体を全部選択しました（表示中の分だけ）")

    def select_all_thread_body_action(self) -> None:
        """スレ全体を全部選択（Ctrl+A／ジェスチャ／メニュー）。

        Ctrl+A は標準通りスレ全体（表示中の分だけ、抽出中は
        抽出分）。レス単位の選択はレス番号／本文右クリックの
        「このレスを全部選択」。入力欄・
        一覧にフォーカスがあるときは全体ショートカットで
        そちらの全選択を奪わず、フォーカス先を全選択する。
        ジェスチャ元ビューが分かればそちら（分離・分割の
        反対側含む）を対象にする。
        """
        view = self._action_context().get("view")
        # ジェスチャ実行中は描いた場所が対象。フォーカスが
        # 一覧等に残っていてもそちらの全選択に化けさせない
        if view is None and not self._action_context():
            # ビューアドック表示中に Ctrl+A すると、裏の
            # スレ本文が選択されてフォーカスまで奪われる。
            # 入力欄と違いビューア側に全選択は無いので理由表示
            if self._action_focus_kind() == "viewer":
                self.statusBar().showMessage(
                    "ビューアにフォーカスがある間はスレ全体を"
                    "全部選択しません（スレ表示をクリック"
                    "してから実行してください）")
                return
            focus = QApplication.focusWidget()
            if focus is not None and not isinstance(focus, ThreadView):
                from PySide6.QtWidgets import (
                    QAbstractItemView, QAbstractSpinBox, QComboBox,
                    QLineEdit, QPlainTextEdit, QTextEdit)
                if isinstance(focus, QComboBox):
                    edit = focus.lineEdit()
                    if edit is not None:
                        edit.selectAll()
                        return
                elif isinstance(focus, (QLineEdit, QPlainTextEdit,
                                        QTextEdit, QAbstractSpinBox,
                                        QAbstractItemView)):
                    focus.selectAll()
                    return
        if view is None:
            # Ctrl+A の全体ショートカットは ThreadView の
            # keyPressEvent より先に届くため、分割の
            # 非アクティブ側にフォーカスがあってもここで
            # フォーカス側を対象にしないと反対側が選択される
            view = self._focused_thread_view() \
                or self._action_view()
        if view is None or not hasattr(view, "select_all_body"):
            self.statusBar().showMessage(
                "開いているスレッドタブはありません")
            return
        group = self._group_of(view)
        if group is not None:
            self.show_pane_right_side("review")
            # タブバー上のジェスチャ等で隠れたタブが対象の
            # ときは前面へ出す（隠れたまま選択しても見えず、
            # コピーもできない）。前面化の再描画で選択が
            # 消えないよう、選択より前に行う
            if group.currentWidget() is not view:
                group.setCurrentWidget(view)
            if getattr(self, "active_group", None) is not group:
                activate = getattr(self, "_activate_group", None)
                if activate is not None:
                    activate(group)
                else:
                    self.active_group = group
        self._select_all_view_body(view)

    def open_selected_images_spread_action(self) -> None:
        """選択範囲の画像URLをまとめて見開きで開く（キー／ジェスチャ）。"""
        # キー／メニュー実行で入力欄・ビューアにフォーカスが
        # あるときは、そちらの選択ではなくスレ表示の古い
        # 選択を開いてしまうので理由表示で止める
        # （ジェスチャは描いた場所の選択が正）
        if not self._action_context():
            kind = self._action_focus_kind()
            if kind is not None:
                self.statusBar().showMessage(
                    "ビューアにフォーカスがある間は選択した"
                    "画像を開きません（スレ表示で選択してから"
                    "実行してください）"
                    if kind == "viewer" else
                    "入力欄にフォーカスがある間は選択した"
                    "画像を開きません（スレ表示で選択してから"
                    "実行してください）")
                return
        selected = self._selected_thread_text()
        if not selected.strip():
            self.statusBar().showMessage(
                "画像URLを含む範囲が選択されていません")
            return
        self.open_selected_images_spread(selected)

    def delete_selected_image_cache_action(self) -> None:
        """選択範囲の画像URLのキャッシュ削除（キー／ジェスチャ）。"""
        if not self._action_context():
            kind = self._action_focus_kind()
            if kind is not None:
                self.statusBar().showMessage(
                    "ビューアにフォーカスがある間は選択した"
                    "画像のキャッシュを削除しません"
                    "（スレ表示で選択してから実行してください）"
                    if kind == "viewer" else
                    "入力欄にフォーカスがある間は選択した"
                    "画像のキャッシュを削除しません"
                    "（スレ表示で選択してから実行してください）")
                return
        selected = self._selected_thread_text()
        if not selected.strip():
            self.statusBar().showMessage(
                "画像URLを含む範囲が選択されていません")
            return
        self.delete_selected_image_cache(selected)

    def close_image_viewer_action(self) -> None:
        dialog = getattr(self, "_image_dialog", None)
        viewer = getattr(self, "_image_viewer", None)
        # 実体のいる場所を閉じる（空の別窓だけ閉じて
        # ドックの画像が残る経路にしない）
        if dialog is not None and dialog.isVisible() and \
                viewer is not None and viewer.parent() is dialog:
            dialog.close()
            self.statusBar().showMessage("画像ビューアを閉じました")
        elif viewer is not None and self.viewer_dock.isVisible() \
                and viewer.parent() is self.viewer_dock:
            if dialog is not None and dialog.isVisible():
                dialog.hide()  # 空の窓枠だけ片付ける
            self.viewer_dock.hide()
            self.statusBar().showMessage("画像ビューアを閉じました")
        else:
            if dialog is not None and dialog.isVisible() and \
                    (viewer is None or viewer.parent() is not dialog):
                dialog.hide()
            self.statusBar().showMessage(
                "画像ビューアは開いていません")

    def close_video_player_action(self) -> None:
        dialog = getattr(self, "_video_dialog", None)
        player = getattr(self, "_video_player", None)
        if player is not None and hasattr(player, "pause_all"):
            player.pause_all()
        if dialog is not None and dialog.isVisible() and \
                player is not None and player.parent() is dialog:
            dialog.close()
            self.statusBar().showMessage(
                "動画プレイヤーを閉じました")
        elif player is not None and self.viewer_dock.isVisible() \
                and player.parent() is self.viewer_dock:
            if dialog is not None and dialog.isVisible():
                dialog.hide()  # 空の窓枠だけ片付ける
            self.viewer_dock.hide()
            self.statusBar().showMessage(
                "動画プレイヤーを閉じました")
        else:
            if dialog is not None and dialog.isVisible() and \
                    (player is None or player.parent() is not dialog):
                dialog.hide()
            self.statusBar().showMessage(
                "動画プレイヤーは開いていません")

    def save_session_now_action(self) -> None:
        # 表示中の閲覧位置を取り込んでから強制保存する
        autosave = getattr(self, "_autosave_session_state", None)
        if autosave is not None:
            autosave()
        ok = self._save_session_state(force=True)
        if not ok:
            self.statusBar().showMessage(
                "現在の状態を保存できませんでした")
        elif getattr(self.settings, "restore_session", True):
            self.statusBar().showMessage(
                "現在の状態を保存しました（次回起動時に復元）")
        else:
            # 復元設定がオフだと保存しても次回開かない
            self.statusBar().showMessage(
                "現在の状態を保存しました"
                "（起動時復元がオフのため次回は開きません）")

    def _thread_list_menu(self, pos) -> None:
        from PySide6.QtWidgets import QMenu
        item = self.thread_table.itemAt(pos)
        if item is None:
            self.statusBar().showMessage(
                "スレの行で実行してください")
            return
        thread = self._table_thread(item.row())
        if thread is None or not thread.dat_name:
            self.statusBar().showMessage(
                "この行からはログを削除できません"
                "（ログ一覧等。元の板のスレ一覧から"
                "削除してください）")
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
                       self._open_thread_browser(thread))
        copy_menu = menu.addMenu("コピー(&L)")
        copy_menu.addAction("スレタイをコピー",
                            lambda: self._copy_text(thread.title))
        copy_menu.addAction("URLをコピー", lambda:
                            self._copy_thread_url(thread))
        menu.addSeparator()
        # ログ一覧等の board_url 空の行では現在板へ
        # フォールバックさせない（別板を対象にしない）
        past_list_act = menu.addAction(
            "過去ログ一覧を新しいタブで開く",
            lambda: self.open_past_log_list_new_tab(
                board_url=thread.board_url))
        past_list_act.setEnabled(bool(thread.board_url))
        past_toggle = menu.addAction(
            "スレ一覧に過去ログも表示する")
        past_toggle.setCheckable(True)
        past_toggle.setChecked(
            getattr(self.settings, "show_past_logs_in_list", False)
            is True)
        past_toggle.triggered.connect(
            lambda on: self.set_show_past_logs(on))
        rebuild_act = menu.addAction(
            "ボードを再構成",
            lambda: self.rebuild_board_action(
                board_url=thread.board_url))
        rebuild_act.setEnabled(bool(thread.board_url))
        menu.addSeparator()
        self._add_next_thread_menu(menu, thread)
        # 外部コマンド（command.dat の % と無印。対象は右クリック行）
        self._add_command_submenu(
            menu, "list",
            self._command_context(
                thread=thread, link=self._thread_url(thread)))
        menu.addSeparator()
        if len(selected) > 1:
            # 複数選択中の右クリックでは、開く操作と揃えて
            # 選択分全部を対象にする（確認は1回・既定いいえ）
            menu.addAction(
                f"選択した{len(selected)}件のログ削除(&D)",
                lambda: self._delete_selected_logs())
        else:
            menu.addAction("このログ削除(&D)",
                           lambda: self._delete_thread_log(thread))
        self.customize_context_menu(menu, "context.thread_list")
        menu.exec(self.thread_table.viewport().mapToGlobal(pos))

    def _delete_selected_logs(self) -> None:
        """一覧の選択分をまとめて削除（ジェスチャ/Deleteと共通）。"""
        self._gesture_context = {"source": "list"}
        try:
            self.delete_log_action()
        finally:
            self._gesture_context = None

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
        if view in getattr(self, "locked_views", set()):
            # ロック確認前に分離窓を閉じると、閉じられないのに
            # タブへ戻るだけになる
            self.statusBar().showMessage(
                "ロックされたタブは閉じられません")
            return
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
                  "url": "NG URL",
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

    def _add_ng_rule(self, kind: str, pattern: str,
                     masked: bool = False) -> bool:
        """NGを1件追加して保存・即時再描画する。重複は知らせる。

        共通名の確認はここに集約し、右クリック以外（NG追加
        ダイアログ）から名前を登録しても確認をすり抜けない。
        masked（あぼーん中レス由来）では、確認・重複・完了の
        どのメッセージでも元の名前・IDを表示しない
        （メニュー項目名だけ伏せても直後に漏れてしまうため）。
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
        shown = "（あぼーん中）" if masked else f": 「{pattern}」"
        if self.ng_filter.has(kind, pattern):
            self.statusBar().showMessage(
                f"既に{label}登録済み{shown}")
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
            subject = "このパターン（あぼーん中）" if masked \
                else f"「{pattern}」"
            effect = "そのドメインの画像がモザイクになります" \
                if kind == "url" else "多くのレスがあぼーんされます"
            answer = QMessageBox.question(
                self, f"{label}に追加",
                f"{subject}は{reason}。登録すると{effect}。"
                "登録しますか？",
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                self.statusBar().showMessage(
                    f"{label}への追加をやめました")
                return False
        self.ng_filter.add(kind, pattern)
        try:
            self.ng_filter.save(self.config_dir / "ng.json")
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
        if kind == "url":
            # 以前クリック解除した分も、NG登録後は伏せ直す
            revealed = getattr(
                self, "_image_mosaic_revealed", None)
            if revealed is not None:
                from .imagemask import url_ng_matches
                revealed().difference_update({
                    u for u in list(revealed())
                    if url_ng_matches(pattern, u)})
            viewer = getattr(self, "_image_viewer", None)
            if viewer is not None:
                viewer._refresh()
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
                f"{label}に追加{shown}"
                f"（再描画に失敗: {type(e).__name__}: {e}）")
            return True
        self.statusBar().showMessage(f"{label}に追加{shown}")
        return True

    def _add_image_ng_menu_items(self, menu, url: str) -> bool:
        """画像URL右クリック用: URLをNGに追加＋モザイク切替。"""
        if not url or not url.lower().startswith(
                ("http://", "https://")):
            return False
        from .imagemask import url_ng_patterns_from_url
        exact, host = url_ng_patterns_from_url(url)
        if not exact:
            return False
        ng_menu = menu.addMenu("URLをNGに追加（画像）")
        ng_menu.addAction(
            f"このURL「{exact}」",
            lambda _checked=False, pat=exact:
            self._add_ng_rule("url", pat))
        if host and host != exact:
            ng_menu.addAction(
                f"このドメイン「{host}」",
                lambda _checked=False, pat=host:
                self._add_ng_rule("url", pat))
        needed = getattr(self, "_image_mosaic_needed", None)
        revealed = getattr(self, "_image_mosaic_revealed", None)
        if needed is not None and needed(url):
            menu.addAction(
                "モザイクを解除",
                lambda _checked=False, u=url:
                self._reveal_image_mosaic(u))
        elif revealed is not None and url in revealed():
            menu.addAction(
                "モザイクを掛ける",
                lambda _checked=False, u=url:
                self._remosaic_image(u))
        return True

    def _remosaic_image(self, url: str) -> None:
        revealed = getattr(self, "_image_mosaic_revealed", None)
        if revealed is not None:
            revealed().discard(url)
        rerender = getattr(self, "_rerender_all_tabs", None)
        if rerender is not None:
            rerender()
        viewer = getattr(self, "_image_viewer", None)
        if viewer is not None:
            viewer._refresh()
        self.statusBar().showMessage("モザイクを掛けました")

    def _add_ng_name(self, name: str,
                     masked: bool = False) -> bool:
        from .ng import clean_ng_name
        name = clean_ng_name(name)
        if not name or name == "あぼーん":
            self.statusBar().showMessage(
                "NGネームに追加できません（名前がありません）")
            return False
        return self._add_ng_rule("name", name, masked=masked)

    def set_manual_bookmark(self, thread: Thread,
                            number) -> bool:
        """手動「ここまで読んだ」しおりを設定／解除する。

        number がレス番号ならそのレスの後へしおりを付け
        （既に別の位置にあれば移動）、None なら解除して
        既読位置の自動しおりに戻す。保存は readstate.json
        （再起動保持）。保存に失敗したらメモリ側も戻して
        理由を知らせる（再起動で消えるしおりが効いて
        いるように見せない）。反映は全タブ再描画
        （分割・分離・重複タブ含む、非表示は表示時）。
        """
        if not thread.board_url or not thread.dat_name \
                or thread.board_url.startswith("local://"):
            self.statusBar().showMessage(
                "しおりを付けられません"
                "（ログ検索結果など、保存先がありません）")
            return False
        if number is not None and (
                isinstance(number, bool)
                or not isinstance(number, int) or number < 1
                or not any(r.number == number
                           for r in thread.res_list)):
            self.statusBar().showMessage(
                "しおりを付けられません（そのレスがありません）")
            return False
        previous = self.read_state.bookmark(
            thread.board_url, thread.dat_name)
        if previous == number:
            self.statusBar().showMessage(
                f"しおりは既に >>{number} の後にあります"
                if number is not None else "しおりはありません")
            return False
        self.read_state.set_bookmark(
            thread.board_url, thread.dat_name, number)
        try:
            self.read_state.save(self.config_dir / "readstate.json")
        except OSError as e:
            self.read_state.set_bookmark(
                thread.board_url, thread.dat_name, previous)
            self.statusBar().showMessage(
                f"しおりを保存できませんでした: {e}")
            return False
        # ポップアップから付けた場合も本文側へ即反映する。
        # タブ外Thread（レスURL先読み等）のポップアップは
        # 再描画では閉じず古い表示が残るので明示的に閉じる
        self._hide_ng_popup()
        # 再描画で例外が出ても保存自体は済んでいるので分けて知らせる
        try:
            self._rerender_all_tabs()
        except Exception as e:  # noqa: BLE001
            self.statusBar().showMessage(
                "しおりを保存しました"
                f"（再描画に失敗: {type(e).__name__}: {e}）")
            return True
        if number is None:
            self.statusBar().showMessage(
                "しおりを解除しました"
                "（既読位置の自動しおりに戻ります）")
        elif previous is not None:
            self.statusBar().showMessage(
                f"しおりを >>{previous} の後から "
                f">>{number} の後へ移しました")
        else:
            self.statusBar().showMessage(
                f">>{number} の後にしおり（ここまで読んだ）"
                "を付けました")
        return True

    def toggle_res_mark(self, thread: Thread, number: int,
                        kind: str) -> bool:
        """自分のレス／重要レスの手動指定を切り替える。

        kind は "my"（自分の書き込み）か "marked"（重要）。
        保存は readstate.json（再起動保持、ログ削除で消える）。
        保存失敗時はメモリ側も戻して理由を知らせる。反映は
        全タブ再描画（分割・分離・重複タブ含む）。
        """
        label = "自分の書き込み" if kind == "my" else "重要レス"
        if not thread.board_url or not thread.dat_name \
                or thread.board_url.startswith("local://"):
            self.statusBar().showMessage(
                f"{label}にできません"
                "（ログ検索結果など、保存先がありません）")
            return False
        if not any(r.number == number for r in thread.res_list):
            self.statusBar().showMessage(
                f"{label}にできません（そのレスがありません）")
            return False
        getter = self.read_state.my_posts if kind == "my" \
            else self.read_state.marked
        setter = self.read_state.set_my_post if kind == "my" \
            else self.read_state.set_marked
        on = number not in getter(thread.board_url, thread.dat_name)
        setter(thread.board_url, thread.dat_name, number, on)
        try:
            self.read_state.save(self.config_dir / "readstate.json")
        except OSError as e:
            setter(thread.board_url, thread.dat_name, number, not on)
            self.statusBar().showMessage(
                f"{label}を保存できませんでした: {e}")
            return False
        # 重要レス解除でNG本文が表示中ポップアップに残る
        # 経路を閉じる（タブ外Threadは再描画で閉じない）
        self._hide_ng_popup()
        try:
            self._rerender_all_tabs()
        except Exception as e:  # noqa: BLE001
            self.statusBar().showMessage(
                f"{label}を保存しました"
                f"（再描画に失敗: {type(e).__name__}: {e}）")
            return True
        if kind == "my":
            self.statusBar().showMessage(
                f">>{number} を自分の書き込みにしました"
                "（返信レスに REPLY 表示が付きます）" if on else
                f">>{number} の自分の書き込み指定を解除しました")
        else:
            self.statusBar().showMessage(
                f">>{number} を重要レスにしました"
                "（NGあぼーんの対象外になります）" if on else
                f">>{number} の重要レス指定を解除しました")
        return True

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
                # >>N へレス: アンカー入りの書き込み／下書き／
                # メモ欄を開く。宛先は右クリックしたスレで確定
                # （分割・分離の反対側でもそのスレ宛てになる）。
                # ログ検索結果・DAT落ち・1000レス到達・>>0 は
                # 理由付きで無効化する（実行側でも同じ判定）
                # このレスを全部選択: その番号のレス内容だけを
                # 選択する（コピー・選択画像見開きの前段）。
                # 表示に無いレス（不存在・抽出・透明あぼーん・
                # ポップアップ外）は理由付きで無効化し、別レス
                # やスレ全体を選択してしまわない
                if res is None:
                    act = menu.addAction(
                        f">>{number} このレスを全部選択"
                        "（そのレスがありません）")
                    act.setEnabled(False)
                elif hasattr(view, "select_res"):
                    visible_numbers = getattr(
                        view, "_visible_res_numbers", None)
                    if visible_numbers is not None and \
                            number not in visible_numbers:
                        act = menu.addAction(
                            f">>{number} このレスを全部選択"
                            "（表示されていません）")
                        act.setEnabled(False)
                    else:
                        menu.addAction(
                            f">>{number} このレスを全部選択",
                            lambda _checked=False, v=view,
                            n=number:
                            self._select_res_in_view(v, n))
                else:
                    segments = getattr(
                        view, "_popup_res_segments", None) or {}
                    if number in segments:
                        menu.addAction(
                            f">>{number} このレスを全部選択",
                            lambda _checked=False, v=view,
                            n=number:
                            self._select_res_in_view(v, n))
                    else:
                        act = menu.addAction(
                            f">>{number} このレスを全部選択"
                            "（このポップアップに表示されて"
                            "いません）")
                        act.setEnabled(False)
                from .anchorreply import reply_blocked_reason
                blocked = reply_blocked_reason(thread, number)
                if not blocked:
                    menu.addAction(
                        f">>{number} へレス",
                        lambda _checked=False, n=number, t=thread:
                        self.reply_to_res(t, n))
                else:
                    act = menu.addAction(
                        f">>{number} へレス（{blocked}）")
                    act.setEnabled(False)
                key = (thread.board_url, thread.dat_name, number)
                if getattr(self, "_ref_tree", None) == key:
                    menu.addAction(
                        "返信ツリー表示を解除",
                        lambda _checked=False, n=number, t=thread:
                        self.toggle_ref_tree(n, thread=t))
                else:
                    menu.addAction(
                        f">>{number} の返信ツリー表示",
                        lambda _checked=False, n=number, t=thread:
                        self.toggle_ref_tree(n, thread=t))
                # 手動しおり（ここまで読んだ）。レス番号上でも
                # 本文中の >>N アンカー上でも、ポップアップ内でも
                # 同じ項目を出す（_ng_menu_items 共通経路）。
                # ログ検索結果・存在しないレスは理由付きで無効
                _bookmark_of = getattr(
                    self.read_state, "bookmark", None)
                manual = _bookmark_of(
                    thread.board_url, thread.dat_name) \
                    if _bookmark_of is not None else None
                if not thread.board_url or not thread.dat_name \
                        or thread.board_url.startswith("local://"):
                    act = menu.addAction(
                        "しおり（ここまで読んだ）"
                        "（ログ検索結果では付けられません）")
                    act.setEnabled(False)
                elif res is None:
                    act = menu.addAction(
                        f">>{number} の後にしおり"
                        "（そのレスがありません）")
                    act.setEnabled(False)
                elif manual == number:
                    menu.addAction(
                        f"しおりを解除（>>{number} の後）",
                        lambda _checked=False, t=thread:
                        self.set_manual_bookmark(t, None))
                else:
                    label = (
                        f"しおりを >>{number} の後へ移す"
                        if manual is not None else
                        f">>{number} の後にしおり（ここまで読んだ）")
                    menu.addAction(
                        label,
                        lambda _checked=False, n=number, t=thread:
                        self.set_manual_bookmark(t, n))
                    if manual is not None:
                        menu.addAction(
                            f"しおりを解除（>>{manual} の後）",
                            lambda _checked=False, t=thread:
                            self.set_manual_bookmark(t, None))
                # 自分／重要レスの手動指定（MYPOST/MARK）。
                # ポップアップ内でも同じ項目を出す
                if not thread.board_url or not thread.dat_name \
                        or thread.board_url.startswith("local://"):
                    for label in ("自分の書き込みにする",
                                  "このレスをチェック（重要）"):
                        act = menu.addAction(
                            f"{label}"
                            "（ログ検索結果ではできません）")
                        act.setEnabled(False)
                elif res is None:
                    for label in ("自分の書き込みにする",
                                  "このレスをチェック（重要）"):
                        act = menu.addAction(
                            f"{label}（そのレスがありません）")
                        act.setEnabled(False)
                else:
                    is_mine = number in self.read_state.my_posts(
                        thread.board_url, thread.dat_name)
                    menu.addAction(
                        f">>{number} の自分の書き込み指定を解除"
                        if is_mine else
                        f">>{number} を自分の書き込みにする",
                        lambda _checked=False, n=number, t=thread:
                        self.toggle_res_mark(t, n, "my"))
                    is_marked = number in self.read_state.marked(
                        thread.board_url, thread.dat_name)
                    menu.addAction(
                        f">>{number} の重要レス指定を解除"
                        if is_marked else
                        f">>{number} をチェック（重要レス）",
                        lambda _checked=False, n=number, t=thread:
                        self.toggle_res_mark(t, n, "marked"))
                added = True
        if res is not None:
            # <b>名前</b> のタグは表示側と揃えて除く（メニュー
            # 表示・共通名判定・登録パターンのすべてで）
            name = clean_ng_name(res.name)
            # あぼーん済みレスは元の名前・IDをメニューで再表示
            # しない（伏せた内容を右クリックで漏らさない）。
            # 追加自体はNGを強める用途として選べる
            # 重要レスはNG対象外で表示されているので伏せ扱いにしない
            masked = self._is_ng_res(thread, res)
            if not name or name == "あぼーん":
                act = menu.addAction(
                    "NGネームに追加（名前がありません）")
                act.setEnabled(False)
            elif masked:
                menu.addAction(
                    "NGネームに追加（あぼーん中）",
                    lambda _checked=False, n=name: self._add_ng_name(
                        n, masked=True))
            else:
                suffix = "（共通名・確認あり）" \
                    if is_generic_ng_name(name) else ""
                menu.addAction(
                    f"NGネームに追加「{short(name)}」{suffix}",
                    lambda _checked=False, n=name: self._add_ng_name(n))
            ident = extract_id(res.date_id)
            existing_ident = ident or ""
            if ident and masked:
                menu.addAction(
                    "NGIDに追加（あぼーん中）",
                    lambda _checked=False, i=ident: self._add_ng_rule(
                        "id", i, masked=True))
            elif ident:
                menu.addAction(
                    f"NGIDに追加「ID:{short(ident)}」",
                    lambda _checked=False, i=ident: self._add_ng_rule("id", i))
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
                    lambda _checked=False, i=ident: self._add_ng_rule("id", i))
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
                lambda _checked=False, n=ref_tree[2], t=thread:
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
                    lambda _checked=False, w=pattern: self._add_ng_rule("word", w))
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
                    lambda _checked=False, i=ident: self._add_ng_rule("id", i))
            elif id_error and not existing_ident:
                act = menu.addAction(
                    f"NGIDに追加（{id_error}）")
                act.setEnabled(False)
        return added

    def thread_view_menu(self, view, thread: Thread, pos,
                         anchor: str = "") -> None:
        """スレッド表示欄の右クリックメニュー。

        anchor は右クリック位置のリンク（resnum:N / id:xxxx 等）。
        レス番号上では >>N へレス・返信ツリー表示と
        NGネーム／NGID追加、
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
            # 選択範囲の外を右クリックした場合はNG項目と同様に
            # 離れた場所の選択画像を開かない
            if ng_selected:
                self._add_selected_images_menu_item(
                    menu, ng_selected)
        # 画像リンク上では選択しなくてもその1件を消せる
        if anchor.lower().startswith(("http://", "https://")):
            from .render import selected_media_urls
            if selected_media_urls(
                    anchor, classifier=self.image_classifier):
                menu.addAction(
                    "この画像のキャッシュを削除",
                    lambda _checked=False, u=anchor:
                    self.delete_image_cache_urls([u]))
                self._add_image_ng_menu_items(menu, anchor)
        elif anchor.lower().startswith(("http://", "https://")):
            # 画像でないリンクでもURL／ドメインをNG登録できる
            self._add_image_ng_menu_items(menu, anchor)
        # このレスを全部選択: レス番号上では _ng_menu_items
        # 側で出したので、ここでは本文上（番号以外）の
        # 右クリックで、その位置のレスを対象に出す。
        # スレタイ・しおり等のレス外では出さない
        from .popup_chain import internal_res_number as _irn
        if not anchor.startswith("resnum:") \
                and _irn(anchor) is None:
            at_number = view.res_number_at(pos) \
                if hasattr(view, "res_number_at") else None
            if at_number is not None:
                menu.addAction(
                    f">>{at_number} このレスを全部選択",
                    lambda _checked=False, v=view, n=at_number:
                    self._select_res_in_view(v, n))
        # スレ全体を全部選択: 選択の有無によらず出す（コピー
        # や選択画像見開きの前段）。対象は表示中の分だけ
        # （抽出中は抽出分）で、レス単位とは名前で区別する。
        # 空なら理由付きで無効化する
        if view.document().characterCount() <= 1:
            act = menu.addAction(
                "スレ全体を全部選択（本文がありません）")
            act.setEnabled(False)
        else:
            menu.addAction(
                "スレ全体を全部選択",
                lambda _checked=False, v=view:
                self._select_all_view_body(v))
        menu.addSeparator()
        # >>N へレスだけ無効で通常レスが有効だと矛盾するので、
        # 書けないスレではこちらも理由付きで無効化する
        from .anchorreply import reply_blocked_reason
        blocked = reply_blocked_reason(thread)
        if blocked:
            act = menu.addAction(f"レス(&R)...（{blocked}）")
            act.setEnabled(False)
        else:
            menu.addAction("レス(&R)...",
                           lambda: self.open_write_dialog(
                               False, thread=thread))
        menu.addAction("新着チェック(&N)", lambda: self.load_thread(
            thread,
            follow_latest=self.settings.follow_latest_on_update,
            clear_popular=True))
        # 右クリックしたビュー（分離・分割の反対側含む）のスレが
        # 対象。無指定だとメイン側の別スレをチェックしてしまう
        menu.addAction("更新だけチェック(&U)",
                       lambda: self.check_new_only(thread))
        self._auto_reload_submenu(menu)
        menu.addSeparator()
        menu.addAction("お気に入りに追加(&A)",
                       lambda: self._add_thread_favorite(thread))
        menu.addAction("ブラウザで開く(&Z)", lambda:
                       self._open_thread_browser(thread))
        copy_menu = menu.addMenu("コピー(&L)")
        copy_menu.addAction("スレタイをコピー",
                            lambda: self._copy_text(thread.title))
        copy_menu.addAction("URLをコピー", lambda:
                            self._copy_thread_url(thread))
        if anchor.startswith("be:"):
            # BEリンク上ではポップアップ内右クリックと同じく
            # プロフィールURLのコピー／外部ブラウザを開ける
            # （コピー(&L) の「URLをコピー」はスレURLなので別項目）
            from .beprofile import be_profile_url, valid_be_number
            be_number = valid_be_number(anchor[3:])
            if be_number:
                be_url = be_profile_url(be_number)
                menu.addAction(
                    "BEプロフィールURLをコピー",
                    lambda _checked=False, u=be_url:
                    self._copy_text(u))
                menu.addAction(
                    "BEプロフィールを開く",
                    lambda _checked=False, u=be_url:
                    self.open_external(u))
        menu.addSeparator()
        self._add_next_thread_menu(menu, thread)
        menu.addSeparator()
        # 外部コマンド（command.dat の / と無印。レス番上では
        # + の項目も $NUMBER 付きで出す）
        from .popup_chain import internal_res_number
        number = ""
        if anchor.startswith("resnum:"):
            number = anchor[7:]
        else:
            found = internal_res_number(anchor)
            number = str(found) if found is not None else ""
        link = anchor if anchor.lower().startswith(
            ("http://", "https://")) else ""
        if anchor.startswith("be:"):
            # 外部コマンドの $LINK はBEプロフィールURLにする
            from .beprofile import be_profile_url, valid_be_number
            be_number = valid_be_number(anchor[3:])
            link = be_profile_url(be_number) if be_number else ""
        command_context = self._command_context(
            thread=thread, text=ng_selected, link=link,
            number=number)
        self._add_command_submenu(
            menu, ("thread", "resnum") if number else "thread",
            command_context)
        menu.addAction("この板を開く(&B)",
                       lambda: self._open_thread_board(thread))
        menu.addAction("このログ削除(&D)",
                       lambda: self._delete_thread_log(thread))
        menu.addAction("このタブを閉じる(&C)",
                       lambda: self._close_thread_view(view))
        # 最前面の重ねポップアップがメニューを覆って項目を
        # 押せなくしないよう、メニュー表示前に閉じる
        self._hide_ng_popup()
        self.customize_context_menu(menu, "context.thread_view")
        menu.exec(view.mapToGlobal(pos))


    def open_thread_new_tab(self, thread: Thread,
                            activate: bool = True,
                            lazy: bool = False):
        """同じスレを新しいタブでも開く（重複タブ）。

        lazy=True は起動時復元の非表示タブ用: タブ枠だけ作り、
        本文のコピー・描画・取得・前面化をしない（表示時に
        _ensure_lazy_tab_loaded が取得済み内容を写すか取得する）。
        """
        if activate:
            self.show_pane_right_side("review")
        # 一覧・起動時復元から作ると thread は取得済み内容を
        # 持たない別オブジェクト。既に開いている同じスレの
        # タブがあればそちらの内容を引き継ぐ（取得中なら
        # 取得完了時に _sync_duplicate_thread_tabs が写す）
        source = self._duplicate_source_thread(thread) or thread
        dup = Thread(
            board_url=thread.board_url, dat_name=thread.dat_name,
            title=source.title or thread.title,
            # 遅延分は本文スナップショットを持たない
            res_list=[] if lazy else list(source.res_list),
            res_count=0 if lazy else source.res_count,
            notice="" if lazy else source.notice,
            dat_dropped=False if lazy else source.dat_dropped,
            log_broken=False if lazy else source.log_broken,
            last_modified=None if lazy else source.last_modified)
        view = ThreadView(self)
        view.setAcceptDrops(True)
        view.installEventFilter(self)
        view.set_wheel_scroll_multiplier(
            self.settings.wheel_scroll_multiplier)
        view._thread_ref = dup
        view.on_image = self.open_image_viewer
        view.on_image_replace_link = self.open_link_url
        view.on_video = self.open_video_player
        view.on_font_size = lambda delta, t=dup: \
            self.change_thread_font(delta, thread=t)
        view.on_url_exec = lambda url: \
            self.ensure_commands().run_url_exec(url)
        # 重複タブでもクリック元スレ／ビューで処理する（threadops
        # の open_tab と同じ理由）
        view.on_res_key = lambda payload, t=dup, v=view: \
            self.on_res_key(payload, thread=t, view=v)
        view.on_hover = lambda url: self.on_link_hovered(dup, url)
        view.on_context_menu = lambda pos, anchor="": \
            self.thread_view_menu(view, dup, pos, anchor)
        view.on_escape = self.close_popups
        view.on_gesture = lambda seq, t=dup, v=view: \
            self.on_gesture(seq, view=v, thread=t, source="thread")
        view.on_external = self.open_external
        view.on_thread_link = self.open_thread_link
        view.on_scroll_position = lambda anchor, t=dup, v=view: \
            None if self._view_extract_state(v) is not None \
            else self._note_view_position(t, anchor)
        # 重複タブは元タブで見ていた位置から開く
        self._inherit_view_position(thread, view)
        key = (dup.board_url, dup.dat_name, id(view))
        self.tabs[key] = (dup, view)
        # ジェスチャ元タブのグループへ開く（分割の非アクティブ
        # 側で描いても反対側の現在タブが切り替わらない。
        # 分離窓・一覧・復元経由は従来どおりアクティブ側）
        gesture_view = self._action_context().get("view")
        group = self._group_of(gesture_view) \
            if gesture_view is not None else None
        group = group or self.active_group
        index = group.addTab(view, dup.title[:24] or "スレッド")
        group.setTabToolTip(index, dup.title)
        if lazy:
            view._lazy_pending = True
            view.setPlainText(
                "未読込のタブです。"
                "このタブを表示すると読み込みます。")
        elif activate:
            group.setCurrentIndex(index)
            self.active_group = group
            if dup.res_list or dup.notice:
                self.render_thread_tab(dup)
            else:
                self.load_thread(dup)
        else:
            # 起動時復元の表示中重複タブ: 取得は復元側が
            # まとめて1回だけ行い、完了時の重複同期で描く
            if dup.res_list or dup.notice:
                self.render_thread_tab(dup)
        self._schedule_session_save()
        return view

    def close_duplicate_tabs(self) -> None:
        """同じスレの重複タブを閉じて1つだけ残す。

        残すのはロック中＞ジェスチャ元タブ＞表示中
        （各グループの現在タブ）＞先頭の順。分割両側とも
        表示中の同点で、描いた側自体が閉じないようにする。
        右端を無条件に残すと、見ているタブが
        閉じて表示が跳ぶ。ロック中の重複は閉じられないので
        件数を分けて知らせる。分離ウィンドウの重複は
        対象外（閉じるとタブに戻る仕様のため）。別タブ抽出
        タブは元タブと意図して分けた別ビューなので、抽出
        状態（モード・語）まで同じ場合だけ重複とみなす。
        """
        entries: dict[tuple, list] = {}
        state_for = getattr(self, "_view_extract_state", None)
        for group in (self.thread_tabs, self.thread_tabs_b):
            if group is None:
                continue
            for i in range(group.count()):
                view = group.widget(i)
                thread = next((t for t, v in self.tabs.values()
                               if v is view), None)
                if thread is None:
                    continue
                state = state_for(view) \
                    if state_for is not None else None
                key = (thread.board_url, thread.dat_name, state)
                entries.setdefault(key, []).append(
                    (group, i, view, thread))
        targets = []
        for group_entries in entries.values():
            if len(group_entries) < 2:
                continue
            gesture_view = self._action_context().get("view")
            keeper = next(
                (e for e in group_entries
                 if e[2] in self.locked_views), None) or next(
                (e for e in group_entries
                 if e[2] is gesture_view), None) or next(
                (e for e in group_entries
                 if e[0].currentWidget() is e[2]), None) \
                or group_entries[0]
            targets.extend(e for e in group_entries if e is not keeper)
        # 分離ウィンドウ側の重複は閉じられないので件数を知らせる
        in_group_views = {id(e[2]) for group_entries
                          in entries.values()
                          for e in group_entries}
        detached_dup = 0
        for thread, view in list(self.tabs.values()):
            if id(view) in in_group_views:
                continue
            state = state_for(view) \
                if state_for is not None else None
            if (thread.board_url, thread.dat_name, state) in entries:
                detached_dup += 1
        notes = []
        if detached_dup:
            notes.append(
                f"分離ウィンドウの重複{detached_dup}件は対象外です")
        if not targets:
            note = f"（{'、'.join(notes)}）" if notes else ""
            self.statusBar().showMessage(
                f"重複タブはありません{note}")
            return
        # 閉じる途中で反対側の現在タブがずれて操作対象
        # グループが跳ばないよう、元の操作対象を戻す材料
        prev_active = getattr(self, "active_group", None)
        refreshing = getattr(self, "_refreshing_threads", set())
        closed = locked = busy = failed = 0
        # 位置ずれを避けるためグループごとに右から閉じる。
        # 取得中タブを閉じると取得完了の描画で復活するので残す
        for group, i, _view, thread in sorted(
                targets, key=lambda e: (id(e[0]), -e[1])):
            if (thread.board_url, thread.dat_name) in refreshing:
                busy += 1
                continue
            try:
                done = self.close_tab(i, group)
            except OSError:
                # 履歴保存失敗等で全体を途中中断しない
                failed += 1
                continue
            if done:
                closed += 1
            else:
                locked += 1
        if prev_active is not None and prev_active.count() \
                and getattr(self, "active_group", None) \
                is not prev_active:
            activate = getattr(self, "_activate_group", None)
            if activate is not None:
                activate(prev_active)
        if locked:
            notes.insert(0, f"ロック中の{locked}件は残しています")
        if busy:
            notes.append(f"更新中の{busy}件は残しています")
        if failed:
            notes.append(f"保存に失敗した{failed}件は残しています")
        note = f"（{'、'.join(notes)}）" if notes else ""
        self.statusBar().showMessage(
            f"重複タブを{closed}件閉じました{note}")

    def close_write_ng_tabs(self) -> None:
        """書き込み不可（DAT落ち・1000レス到達）タブを閉じる。"""
        self._close_tabs_matching("write_ng")

    def close_no_new_tabs(self) -> None:
        """新着なし（既読が取得済みに追いついた）タブを閉じる。"""
        self._close_tabs_matching("no_new")

    def _close_tabs_matching(self, kind: str) -> None:
        """条件に合うスレタブを分割両側からまとめて閉じる。

        分離ウィンドウは対象外（閉じるとタブに戻る仕様のため。
        重複タブを閉じると同じ扱いで、件数は知らせる）。
        ロック中・更新中（新着が来る直前かもしれない）も残し、
        件数を分けて表示する。閉じたスレは close_tab 経由で
        「最近閉じたスレ」へ入り Ctrl+Shift+T で戻せ、セッション
        保存も close_tab が予約する（最後にもう一度予約して、
        一括クローズ後の状態で確実に保存させる）。
        ログ検索結果（local://）は履歴・セッションに残らず
        戻せないので対象外にし、件数を知らせる。別タブ抽出
        タブも意図して分けた別ビューなので対象外。
        既知レス数は重複タブ・subjectスナップショット・
        お気に入り巡回結果・表示中一覧の最大値で見る
        （取得失敗で古いローカルログを表示中でも、巡回で
        分かっている新着を「新着なし」として閉じない）。
        """
        from .tabclose import has_no_new, thread_is_write_ng, \
            thread_total
        labels = {"write_ng": "書き込み不可（DAT落ち）のタブ",
                  "no_new": "新着なしのタブ"}
        label = labels[kind]

        def known_total(thread) -> int:
            total = thread_total(thread)
            key = (thread.board_url, thread.dat_name)
            for other, _view in list(self.tabs.values()):
                if (other.board_url, other.dat_name) == key:
                    total = max(total, thread_total(other))
            snapshots = getattr(
                self, "_board_thread_counts", None) or {}
            for dat_name, count in snapshots.get(
                    thread.board_url, ()):
                if dat_name == thread.dat_name:
                    total = max(total, count or 0)
            for entry_thread in getattr(
                    self, "board_threads", None) or []:
                if entry_thread.board_url == thread.board_url \
                        and entry_thread.dat_name == thread.dat_name:
                    total = max(total, entry_thread.res_count or 0)
            patrol = getattr(self, "_fav_patrol_state", None)
            if patrol is None:
                store_fn = getattr(self, "_fav_patrol_store", None)
                if callable(store_fn):
                    try:
                        patrol = store_fn()
                    except Exception:  # noqa: BLE001 - 材料なしで続ける
                        patrol = None
            entry = patrol.entries.get(key) \
                if patrol is not None else None
            if entry is not None and entry.status != "gone":
                total = max(total, entry.total or 0)
            return total

        def matches(thread) -> bool:
            if not thread.board_url \
                    or thread.board_url.startswith("local://"):
                return False
            if kind == "write_ng":
                return thread_is_write_ng(
                    thread, total=known_total(thread))
            fetched = len(thread.res_list or [])
            read = self.read_state.read_count(
                thread.board_url, thread.dat_name)
            if not has_no_new(read, fetched, known_total(thread)):
                return False
            # 手動しおりが取得済みの途中にあれば、既読数が
            # 進んでいても「ここまで読んだ」先が残っている
            bookmark = self.read_state.bookmark(
                thread.board_url, thread.dat_name)
            return bookmark is None or bookmark >= fetched

        def would_match_local(thread) -> bool:
            # local:// でなければ対象だった件数（理由表示用）
            if not (thread.board_url or "").startswith("local://"):
                return False
            if kind == "write_ng":
                return thread_is_write_ng(thread)
            return False

        by_view = {id(v): t for t, v in self.tabs.values()}
        view_by_id = {id(v): v for _t, v in self.tabs.values()}
        state_for = getattr(self, "_view_extract_state", None)

        def is_extract(view_id: int) -> bool:
            # 別タブ抽出タブは意図して分けた別ビューなので
            # 一括クローズでは閉じない（件数は知らせる）
            return state_for is not None and state_for(
                view_by_id.get(view_id)) is not None

        targets = []
        in_groups: set[int] = set()
        for group in (self.thread_tabs,
                      getattr(self, "thread_tabs_b", None)):
            if group is None:
                continue
            for i in range(group.count()):
                view = group.widget(i)
                in_groups.add(id(view))
                thread = by_view.get(id(view))
                if thread is not None and matches(thread) \
                        and not is_extract(id(view)):
                    targets.append((group, i, view, thread))
        detached = sum(
            1 for view_id, thread in by_view.items()
            if view_id not in in_groups and matches(thread)
            and not is_extract(view_id))
        extract_excluded = sum(
            1 for view_id, thread in by_view.items()
            if is_extract(view_id)
            and (matches(thread) or would_match_local(thread)))
        local_excluded = sum(
            1 for view_id, thread in by_view.items()
            if view_id in in_groups and would_match_local(thread)
            and not is_extract(view_id))
        notes = []
        if detached:
            notes.append(f"分離ウィンドウの{detached}件は対象外です")
        if extract_excluded:
            notes.append(
                f"別タブ抽出の{extract_excluded}件は対象外です")
        if local_excluded:
            notes.append(
                f"ログ検索結果の{local_excluded}件は対象外です")
        if not targets:
            note = f"（{'、'.join(notes)}）" if notes else ""
            self.statusBar().showMessage(f"{label}はありません{note}")
            return
        # 現在タブの閲覧位置を最後に記録し直す材料。重複タブを
        # 全部閉じると、非表示側の古い位置が現在側の位置を
        # 上書きして開き直したときに巻き戻るため
        current_thread = getattr(self, "current_thread", None)
        current_anchor = None
        target_keys = {(t.board_url, t.dat_name)
                       for _g, _i, _v, t in targets}
        if current_thread is not None and (
                current_thread.board_url,
                current_thread.dat_name) in target_keys:
            view = self.active_group.currentWidget() \
                if getattr(self, "active_group", None) else None
            # 抽出タブの位置は元スレの閲覧位置にしない
            # （close_tab 本体と同じ扱い）
            if view is not None and not is_extract(id(view)) \
                    and hasattr(view, "capture_scroll_anchor"):
                current_anchor = view.capture_scroll_anchor()
        # 閉じる途中で反対側の現在タブがずれて操作対象
        # グループが跳ばないよう、元の操作対象を戻す材料
        prev_active = getattr(self, "active_group", None)
        refreshing = getattr(self, "_refreshing_threads", set())
        loading_boards = getattr(self, "_loading_boards", set())
        patrol_checking = getattr(
            self, "_fav_patrol_checking", set())
        closed = locked = busy = failed = 0
        # 位置ずれを避けるためグループごとに右から閉じる
        for group, i, view, thread in sorted(
                targets, key=lambda e: (id(e[0]), -e[1])):
            if view in self.locked_views:
                locked += 1
                continue
            key = (thread.board_url, thread.dat_name)
            if key in refreshing or (
                    kind == "no_new" and (
                        thread.board_url in loading_boards
                        or key in patrol_checking)):
                busy += 1
                continue
            try:
                done = self.close_tab(i, group)
            except OSError:
                # 履歴保存失敗等で全体を途中中断しない
                failed += 1
                continue
            if done:
                closed += 1
            else:
                locked += 1
        if closed and current_thread is not None \
                and current_anchor is not None:
            note_position = getattr(
                self, "_note_view_position", None)
            if note_position is not None:
                note_position(current_thread, current_anchor)
        if prev_active is not None and prev_active.count() \
                and getattr(self, "active_group", None) \
                is not prev_active:
            activate = getattr(self, "_activate_group", None)
            if activate is not None:
                activate(prev_active)
        if closed:
            self._schedule_session_save()
        if locked:
            notes.insert(0, f"ロック中の{locked}件は残しています")
        if busy:
            notes.insert(
                1 if locked else 0,
                f"更新中の{busy}件は残しています")
        if failed:
            notes.append(f"保存に失敗した{failed}件は残しています")
        note = f"（{'、'.join(notes)}）" if notes else ""
        self.statusBar().showMessage(
            f"{label}を{closed}件閉じました{note}")

    def check_all_tabs_new(self) -> int:
        """全タブの新着チェック。開始したスレ数を返す。

        重複タブは1回だけ（同じスレを二重に取りに行かない）。
        ログ検索結果（local://）は取得先が無いので外す
        （取りに行くと表示中の検索結果が消えてしまう）。
        ログ削除済みも外す（一括チェックは個別の取り直し
        意思表示ではないため）。更新中のスレは開始件数に
        数えない。
        """
        seen: set[tuple[str, str]] = set()
        deleted = getattr(self, "_log_deleted_keys", set())
        refreshing = getattr(self, "_refreshing_threads", set())
        count = 0
        for thread, _view in list(self.tabs.values()):
            key = (thread.board_url, thread.dat_name)
            if key in seen or key in refreshing \
                    or thread_key_in(deleted, thread.board_url,
                                     thread.dat_name) \
                    or not thread.board_url \
                    or not thread.dat_name \
                    or thread.board_url.startswith("local://"):
                continue
            seen.add(key)
            count += 1
            self.load_thread(
                thread,
                follow_latest=self.settings.follow_latest_on_update,
                activate=False, clear_popular=True)
        return count

