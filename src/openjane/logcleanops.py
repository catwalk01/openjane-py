"""datログ一括削除（まっさら化）ダイアログと実行。

ツールメニュー／keyconf／マウスジェスチャ（既定未割り当て）
から開く。対象件数・容量を見せ、既定は「いいえ」で、
ユーザーが選んだ分だけ消す。設定（config.json等）は
どの選択でも消さない。
"""

from __future__ import annotations

from .logclean import (delete_scanned, format_bytes,
                       is_external_board_url, is_safe_log_dir,
                       scan_log_dir, strip_external_boards)


class LogCleanOpsMixin:
    def clean_all_logs_action(self) -> None:
        """datログ一括削除ダイアログを開く。"""
        from PySide6.QtWidgets import (QCheckBox, QDialog,
                                       QDialogButtonBox, QLabel,
                                       QVBoxLayout)
        from .dialogutil import make_dialog_resizable

        if not is_safe_log_dir(self.log_dir):
            self.statusBar().showMessage(
                "ログフォルダがルート／ホームフォルダのため"
                "一括削除できません（設定でログフォルダを"
                "確認してください）")
            return
        scan = scan_log_dir(self.log_dir)
        external_count = len(getattr(
            getattr(self, "external_boards", None), "boards", [])
            or [])
        brd_boards, brd_custom = self.brd_store.load()
        _kept, _custom, brd_external = strip_external_boards(
            brd_boards, brd_custom)
        favorites_count = len(getattr(
            getattr(self, "favorites", None), "items", []) or [])
        open_tabs = len(getattr(self, "tabs", {}) or {})

        dialog = QDialog(self)
        dialog.setWindowTitle("datログを一括削除（まっさら化）")
        make_dialog_resizable(dialog, minimum=(460, 340))
        layout = QVBoxLayout(dialog)
        summary = QLabel(
            f"ログフォルダ: {self.log_dir}\n"
            f"スレdat {scan.dat_count}件"
            f"（板フォルダ {scan.board_count}件、"
            f"うち外部板 {scan.external_board_count}件）／"
            f"ログ対象 {scan.log_files}ファイル・"
            f"{format_bytes(scan.log_bytes)}\n"
            f"画像キャッシュ {scan.cache_files}ファイル・"
            f"{format_bytes(scan.cache_bytes)}\n"
            "設定（configフォルダ）は消しません。"
            "削除は元に戻せません。", dialog)
        summary.setWordWrap(True)
        layout.addWidget(summary)

        cache_check = QCheckBox(
            "検索索引と画像キャッシュ（VwCache）も空にする",
            dialog)
        cache_check.setChecked(True)
        layout.addWidget(cache_check)

        external_check = QCheckBox(
            "外部掲示板の登録も消す"
            f"（外部板登録 {external_count}件＋"
            f"板一覧内の外部板 {brd_external}件）", dialog)
        # 「外部掲示板もまっさらに」という要望に合わせ既定オン。
        # 残したい場合はチェックを外せばよい
        external_check.setChecked(True)
        layout.addWidget(external_check)

        favorites_check = QCheckBox(
            f"お気に入りも消す（{favorites_count}件）"
            " ※既定では残します", dialog)
        favorites_check.setChecked(False)
        layout.addWidget(favorites_check)

        tabs_check = QCheckBox(
            f"開いているスレタブも閉じる（{open_tabs}件、"
            "ロック中は残ります）", dialog)
        tabs_check.setChecked(True)
        layout.addWidget(tabs_check)

        note = QLabel(
            "既読・閲覧位置・しおり・自分/重要レス記録・"
            "最近の履歴・巡回状態も一緒に消えます。"
            "下書き・NG・Cookieは残ります。"
            "板一覧そのもの（5chの板、ニュー速(嫌儲)等）は"
            "板一覧の取得結果なので残ります。", dialog)
        note.setWordWrap(True)
        layout.addWidget(note)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Yes
            | QDialogButtonBox.StandardButton.No, dialog)
        buttons.button(
            QDialogButtonBox.StandardButton.Yes).setText(
                "削除する")
        buttons.button(
            QDialogButtonBox.StandardButton.No).setText(
                "やめる")
        # 誤爆防止: 既定ボタンは「やめる」
        buttons.button(
            QDialogButtonBox.StandardButton.No).setDefault(True)
        buttons.button(
            QDialogButtonBox.StandardButton.No).setFocus()
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        self._hide_ng_popup()
        if dialog.exec() != QDialog.DialogCode.Accepted:
            self.statusBar().showMessage(
                "datログ一括削除をやめました")
            return
        self._execute_log_clean(
            scan,
            include_cache=cache_check.isChecked(),
            clear_external=external_check.isChecked(),
            clear_favorites=favorites_check.isChecked(),
            close_tabs=tabs_check.isChecked())

    def _execute_log_clean(self, scan, *, include_cache: bool,
                           clear_external: bool,
                           clear_favorites: bool,
                           close_tabs: bool) -> None:
        errors: list[str] = []

        # 取得中・オートリロードで消したログが復活しないよう、
        # 開いているスレは削除済み印＋位置記録停止を先に入れる
        deleted_keys = getattr(self, "_log_deleted_keys", None)
        if deleted_keys is None:
            deleted_keys = self._log_deleted_keys = set()
        open_threads = [thread for thread, _view
                        in list(getattr(self, "tabs", {}).values())]
        for thread in open_threads:
            if thread.board_url and thread.dat_name \
                    and not thread.board_url.startswith("local://"):
                deleted_keys.add((thread.board_url,
                                  thread.dat_name))
                suppress = getattr(
                    self, "_suppress_position_recording", None)
                if suppress is not None:
                    suppress(thread)

        result = delete_scanned(scan, self.log_dir,
                                include_cache=include_cache)
        errors.extend(result.errors)

        if include_cache:
            # search.db は開いたままなので中身だけ空にする
            try:
                self.searcher.clear_all()
            except Exception as e:  # noqa: BLE001
                errors.append(f"検索索引を空にできませんでした: {e}")

        # 既読・履歴・巡回・一覧メタ（消したログ由来の状態）
        try:
            self.read_state.entries.clear()
            self.read_state.version += 1
            self.read_state.save(
                self.config_dir / "readstate.json")
        except OSError as e:
            errors.append(f"既読を保存できませんでした: {e}")
        for attr, filename in (
                ("recent_closed", "RecentlyClosed.dat"),
                ("recent_read", "RecentlyRead.dat"),
                ("recent_wrote", "RecentlyWrote.dat")):
            recent = getattr(self, attr, None)
            if recent is None:
                continue
            recent.entries = []
            try:
                recent.save(self.config_dir / filename)
            except OSError as e:
                errors.append(f"履歴を保存できませんでした: {e}")
        refresh = getattr(self, "_refresh_history_menu", None)
        if refresh is not None:
            refresh()
        try:
            store_fn = getattr(self, "_fav_patrol_store", None)
            if store_fn is not None:
                store = store_fn()
                store.entries.clear()
                store.save(self.config_dir / "favpatrol.json")
        except OSError as e:
            errors.append(f"巡回状態を保存できませんでした: {e}")
        try:
            meta_fn = getattr(self, "_list_meta_store", None)
            if meta_fn is not None:
                meta = meta_fn()
                meta.boards.clear()
                meta.save(self.config_dir / "listmeta.json")
        except OSError as e:
            errors.append(
                f"スレ一覧メタを保存できませんでした: {e}")
        # subject の条件付き取得キャッシュも捨てる
        # （消した subject.txt に対して304が返って空のまま
        # になる経路を断つ）
        if hasattr(self, "subject_modified"):
            self.subject_modified = {}
        if hasattr(self, "_board_thread_counts"):
            self._board_thread_counts = {}
        if hasattr(self, "_board_unread"):
            self._board_unread = {}

        removed_external = 0
        if clear_external:
            removed_external = self._clear_external_boards(errors)
        removed_favorites = 0
        if clear_favorites:
            removed_favorites = len(self.favorites.items)
            self.favorites.items = []
            try:
                self.favorites.save(
                    self.config_dir / "favorites.json")
            except OSError as e:
                errors.append(
                    f"お気に入りを保存できませんでした: {e}")
            refresh_fav = getattr(
                self, "refresh_favorites_tree", None)
            if refresh_fav is not None:
                refresh_fav()

        closed_tabs = locked_tabs = 0
        if close_tabs:
            for _thread, view in list(
                    getattr(self, "tabs", {}).values()):
                if view in getattr(self, "locked_views", set()):
                    locked_tabs += 1
                    continue
                before = len(self.tabs)
                self._close_thread_view(view)
                if len(self.tabs) < before:
                    closed_tabs += 1
        # ログ一覧表示中なら消えた行を残さない。板一覧表示中は
        # サーバ側の一覧なのでそのまま（既読だけ消えた状態）
        table = getattr(self, "thread_table", None)
        if table is not None:
            rows = [self._table_thread(r)
                    for r in range(table.rowCount())]
            if rows and all(t is not None and not t.board_url
                            for t in rows):
                self._fill_thread_table(
                    [], preserve_scroll=False, source="")
        refresh_colors = getattr(self, "refresh_tab_colors", None)
        if refresh_colors is not None:
            refresh_colors()
        # セッションへ即反映（再起動で消したタブが復活しない）
        save_session = getattr(self, "_save_session_state", None)
        if save_session is not None:
            save_session(force=True)
        schedule = getattr(self, "_schedule_session_save", None)
        if schedule is not None:
            schedule()

        notes = []
        if removed_external:
            notes.append(f"外部板登録{removed_external}件")
        if removed_favorites:
            notes.append(f"お気に入り{removed_favorites}件")
        if closed_tabs:
            notes.append(f"タブ{closed_tabs}件を閉じました")
        if locked_tabs:
            notes.append(f"ロック中タブ{locked_tabs}件は残しました")
        if errors:
            notes.append(
                f"{len(errors)}件失敗（{errors[0]}）")
        note = "／".join(notes)
        self.statusBar().showMessage(
            f"datログを一括削除しました: "
            f"{result.deleted_files}ファイル・"
            f"{format_bytes(result.deleted_bytes)}"
            + (f"（{note}）" if note else ""))

    def _clear_external_boards(self, errors: list[str]) -> int:
        """外部板登録（external_boards.json＋brd内）を消す。"""
        removed = 0
        boards = getattr(
            getattr(self, "external_boards", None), "boards", None)
        if boards:
            removed += len(boards)
            self.external_boards.boards = []
            try:
                self.external_boards.save(
                    self.config_dir / "external_boards.json")
            except OSError as e:
                errors.append(
                    f"外部板登録を保存できませんでした: {e}")
        # jane2ch.brd のカスタムカテゴリに残った外部板も除く
        # （5ch系だけのカスタムカテゴリは残す）
        try:
            brd_boards, brd_custom = self.brd_store.load()
            kept, custom, brd_removed = strip_external_boards(
                brd_boards, brd_custom)
            if brd_removed:
                removed += brd_removed
                self.brd_store.save(kept, custom)
                self.custom_categories = custom
                for board in brd_boards:
                    if is_external_board_url(board.url):
                        self.board_registry.pop(board.url, None)
                fill = getattr(self, "_fill_board_tree", None)
                if fill is not None and kept:
                    fill(kept)
        except OSError as e:
            errors.append(f"板一覧を保存できませんでした: {e}")
        refresh = getattr(self, "refresh_external_tree", None)
        if refresh is not None:
            refresh()
        # 開いている外部板タブも閉じる（ロック中は残す）
        for index in range(len(getattr(self, "open_boards", []))
                           - 1, -1, -1):
            board = self.open_boards[index]
            if is_external_board_url(board.url) \
                    and board.url not in getattr(
                        self, "locked_boards", set()):
                close = getattr(self, "close_board_tab", None)
                if close is not None:
                    close(index)
        return removed
