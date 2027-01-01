"""datログ一括削除（まっさら化）ダイアログと実行。

ツールメニュー／keyconf／マウスジェスチャ（既定未割り当て）
から開く。対象件数・容量を見せ、既定は「やめる」で、
ユーザーが選んだ分だけ消す。確認ダイアログを非表示に
した場合は、最後に選んだ選択肢でそのまま実行し、結果は
ステータスバーに出す。設定（config.json等）は
どの選択でも消さない。検索索引は消したdatの本文が残らない
ようチェックによらず常に空にする。
"""

from __future__ import annotations

from pathlib import Path

from .logclean import (delete_legacy_state_copies, delete_scanned,
                       format_bytes, is_external_board_url,
                       is_safe_log_dir, scan_log_dir,
                       strip_external_boards)
from .logdeleteconfirm import (DONT_SHOW_AGAIN_LABEL,
                               LOG_CLEAN_CONFIRM_FIELD,
                               add_thread_key, confirm_enabled,
                               log_clean_options)
from .paths import default_app_dir


class LogCleanOpsMixin:
    def _log_clean_cache_dir(self) -> Path:
        """実際に使う画像キャッシュフォルダ（無効設定でも既存分）。

        設定でキャッシュ無効でも、残っている VwCache は
        一括削除の対象として数える。
        """
        cache_fn = getattr(self, "_image_cache_dir", None)
        cache = cache_fn() if cache_fn is not None else None
        return cache if cache is not None \
            else Path(self.log_dir) / "VwCache"

    def clean_all_logs_action(self) -> None:
        """datログ一括削除の入口ガード。

        ツールメニューから直接押した経路には run_action の
        例外時理由表示が無い。集計・ダイアログ・実行の
        どこで例外が出ても無反応／クラッシュだけにならず、
        実行途中の失敗では一部削除済みの可能性を知らせる。
        """
        try:
            self._clean_all_logs_action_inner()
        except Exception as e:  # noqa: BLE001 - 無反応にしない
            from .crashlog import append_current_exception
            append_current_exception(
                getattr(self, "log_dir", None))
            self.statusBar().showMessage(
                "datログ一括削除で失敗しました"
                f"（一部削除済みの可能性があります）: {e}"
                "（詳細はログフォルダの crash.log）")

    def _clean_all_logs_action_inner(self) -> None:
        """datログ一括削除ダイアログを開く。"""
        from PySide6.QtWidgets import (QCheckBox, QDialog,
                                       QDialogButtonBox, QLabel,
                                       QVBoxLayout)
        from .dialogutil import make_dialog_resizable

        if not is_safe_log_dir(self.log_dir,
                               config_dir=self.config_dir,
                               app_dir=default_app_dir()):
            self.statusBar().showMessage(
                "ログフォルダがルート／ホーム等を指しているため"
                "一括削除できません（設定でログフォルダを"
                "確認してください）")
            return
        scan = scan_log_dir(self.log_dir,
                            config_dir=self.config_dir,
                            cache_dir=self._log_clean_cache_dir())
        external_count = len(getattr(
            getattr(self, "external_boards", None), "boards", [])
            or [])
        brd_boards, brd_custom = self.brd_store.load()
        _kept, _custom, brd_external = strip_external_boards(
            brd_boards, brd_custom)
        favorites_count = len(getattr(
            getattr(self, "favorites", None), "items", []) or [])
        open_tabs = len(getattr(self, "tabs", {}) or {})
        options = log_clean_options(
            getattr(self, "settings", None))
        if not confirm_enabled(
                getattr(self, "settings", None),
                LOG_CLEAN_CONFIRM_FIELD):
            # 非表示設定: 最後に選んだ選択肢で確認なしに実行。
            # 件数・容量・失敗は実行後のステータスバー／
            # 失敗一覧で分かる
            self._execute_log_clean(scan, **options)
            return

        dialog = QDialog(self)
        dialog.setWindowTitle("datログを一括削除（まっさら化）")
        make_dialog_resizable(dialog, minimum=(460, 340))
        layout = QVBoxLayout(dialog)
        try:
            log_label = str(Path(self.log_dir).resolve())
        except OSError:
            log_label = str(self.log_dir)
        cache_label = (
            f"画像キャッシュ {scan.cache_files}ファイル・"
            f"{format_bytes(scan.cache_bytes)}")
        if scan.cache_dir is not None:
            cache_label += f"（{scan.cache_dir}）"
        if scan.cache_skipped_reason:
            cache_label += f"\n※{scan.cache_skipped_reason}"
        summary = QLabel(
            f"ログフォルダ: {log_label}\n"
            f"スレdat {scan.dat_count}件"
            f"（板フォルダ {scan.board_count}件、"
            f"うち外部板 {scan.external_board_count}件）／"
            f"ログ対象 {scan.log_files}ファイル・"
            f"{format_bytes(scan.log_bytes)}\n"
            f"{cache_label}\n"
            "設定（configフォルダ）は消しません。"
            "検索索引は常に空にします。件数は表示後に取得された分も"
            "含めて削除するため概算です。"
            "削除は元に戻せません。", dialog)
        summary.setWordWrap(True)
        layout.addWidget(summary)

        cache_check = QCheckBox(
            "画像キャッシュも空にする", dialog)
        cache_check.setChecked(options["include_cache"])
        layout.addWidget(cache_check)

        external_check = QCheckBox(
            "外部掲示板の登録も消す"
            f"（外部板登録 {external_count}件＋"
            f"板一覧内の外部板 {brd_external}件）", dialog)
        # 初回は「外部掲示板もまっさらに」に合わせ既定オン。
        # 以後は最後に選んだ内容を覚える
        external_check.setChecked(options["clear_external"])
        layout.addWidget(external_check)

        favorites_check = QCheckBox(
            f"お気に入りも消す（{favorites_count}件）"
            " ※既定では残します", dialog)
        favorites_check.setChecked(options["clear_favorites"])
        layout.addWidget(favorites_check)

        tabs_check = QCheckBox(
            f"開いているスレタブも閉じる（{open_tabs}件、"
            "ロック中は残ります）", dialog)
        tabs_check.setChecked(options["close_tabs"])

        dont_show_check = QCheckBox(DONT_SHOW_AGAIN_LABEL, dialog)
        dont_show_check.setToolTip(
            "次回からはこのダイアログを出さず、今回選んだ"
            "選択肢のまま一括削除します。設定→データと接続→ログ削除で"
            "再び表示できます")
        layout.addWidget(tabs_check)
        # 「次回から表示しない」は削除内容の選択肢の後に置く
        # （選択肢の途中に挟まるとタブを閉じるかが
        # 別扱いに見える）
        layout.addWidget(dont_show_check)

        note = QLabel(
            "既読・閲覧位置・しおり・自分/重要レス記録・"
            "最近の履歴・巡回状態も一緒に消えます"
            "（旧配置に残ったコピー・世代バックアップ含む）。"
            "下書き・NG・Cookie・書き込み履歴（kakikomi.txt）"
            "は残ります。お気に入りを残した場合、その中の"
            "外部板・スタートアップ指定も残ります。"
            "板一覧そのもの（5chの板、ニュー速(嫌儲)等）は"
            "板一覧の取得結果なので残ります。", dialog)
        note.setWordWrap(True)
        layout.addWidget(note)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Yes
            | QDialogButtonBox.StandardButton.No, dialog)
        yes_button = buttons.button(
            QDialogButtonBox.StandardButton.Yes)
        no_button = buttons.button(
            QDialogButtonBox.StandardButton.No)
        yes_button.setText("削除する")
        no_button.setText("やめる")
        # 誤爆防止: 既定ボタンは「やめる」
        no_button.setDefault(True)
        no_button.setFocus()
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        # Yes/No の役割経由の accepted/rejected だけに頼らず、
        # ボタン自体の clicked でも確定させる（押しても
        # ダイアログが閉じず削除もタブクローズも起きない
        # 経路を断つ。accept/reject の二重呼び出しは無害）
        yes_button.clicked.connect(dialog.accept)
        no_button.clicked.connect(dialog.reject)
        layout.addWidget(buttons)
        self._hide_ng_popup()
        if dialog.exec() != QDialog.DialogCode.Accepted:
            self.statusBar().showMessage(
                "datログ一括削除をやめました")
            return
        chosen = {
            "include_cache": cache_check.isChecked(),
            "clear_external": external_check.isChecked(),
            "clear_favorites": favorites_check.isChecked(),
            "close_tabs": tabs_check.isChecked(),
        }
        setting_note = self._remember_log_clean_choices(
            chosen, dont_show_check.isChecked())
        self._execute_log_clean(
            scan, setting_note=setting_note, **chosen)

    def _invalidate_inflight_for_log_clean(self) -> None:
        """削除前に始めた非同期取得が結果を書き戻さないようにする。"""
        self._log_clean_epoch = getattr(
            self, "_log_clean_epoch", 0) + 1
        guard_fn = getattr(self, "_subject_fetch_guard", None)
        if guard_fn is not None:
            guard_fn().invalidate_all()
        if getattr(self, "_fav_patrol_running", False):
            cancel = getattr(self, "cancel_favorites_check", None)
            if cancel is not None:
                cancel()
        # 次スレ検索の取得中結果も捨てる
        self._next_thread_generation = getattr(
            self, "_next_thread_generation", 0) + 1
        if hasattr(self, "_loading_boards"):
            self._loading_boards = set()

    def _execute_log_clean(self, scan, *, include_cache: bool,
                           clear_external: bool,
                           clear_favorites: bool,
                           close_tabs: bool,
                           setting_note: str = "") -> None:
        errors: list[str] = []
        self._invalidate_inflight_for_log_clean()
        # ダイアログ表示中（モーダルでも非同期完了は走る）に
        # 生まれた dat/subject/キャッシュも消えるよう、
        # 実行時点でもう一度集計し直す。件数表示は概算
        scan = scan_log_dir(self.log_dir,
                            config_dir=self.config_dir,
                            cache_dir=self._log_clean_cache_dir())
        if hasattr(self, "_pending_my_posts"):
            self._pending_my_posts = []
        if hasattr(self, "_fav_patrol_last_opened"):
            self._fav_patrol_last_opened = None

        # 取得中・オートリロードで消したログが復活しないよう、
        # 開いているスレと取得中のスレ（タブを閉じた分含む）は
        # 削除済み印＋位置記録停止を先に入れる
        deleted_keys = getattr(self, "_log_deleted_keys", None)
        if deleted_keys is None:
            deleted_keys = self._log_deleted_keys = set()
        for key in list(getattr(self, "_refreshing_threads",
                                set()) or set()):
            if isinstance(key, tuple) and len(key) == 2:
                add_thread_key(deleted_keys, key[0], key[1])
            else:
                deleted_keys.add(key)
        open_threads = [thread for thread, _view
                        in list(getattr(self, "tabs", {}).values())]
        for thread in open_threads:
            if thread.board_url and thread.dat_name \
                    and not thread.board_url.startswith("local://"):
                add_thread_key(deleted_keys, thread.board_url,
                               thread.dat_name)
                suppress = getattr(
                    self, "_suppress_position_recording", None)
                if suppress is not None:
                    suppress(thread)

        result = delete_scanned(scan, self.log_dir,
                                include_cache=include_cache,
                                config_dir=self.config_dir)
        errors.extend(result.errors)

        # 検索索引はチェックによらず空にする（残すと消した
        # dat の本文が検索に残る）。search.db は開いたまま
        # なので中身だけ空にする
        try:
            self.searcher.clear_all()
        except Exception as e:  # noqa: BLE001
            errors.append(f"検索索引を空にできませんでした: {e}")
        # 過去ログの走査キャッシュ・走査中結果も捨てる
        # （消したdatが一覧へ復活しないように）
        invalidate_past = getattr(
            self, "_invalidate_past_cache", None)
        if invalidate_past is not None:
            db_error = invalidate_past()
            if db_error:
                errors.append(
                    "過去ログのデータベースを空にできません"
                    f"でした: {db_error}")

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
        # subject の条件付き取得・生データ・一覧表示の材料も
        # 捨てる（消した subject.txt に対して304が返って
        # 空のままになる経路と、メモリ上の一覧から消した
        # スレが残って見える経路を断つ）
        if hasattr(self, "subject_modified"):
            self.subject_modified = {}
        if hasattr(self, "_board_thread_counts"):
            self._board_thread_counts = {}
        if hasattr(self, "_board_unread"):
            self._board_unread = {}
        if hasattr(self, "_subject_raw_cache"):
            self._subject_raw_cache = {}
        if hasattr(self, "_shown_subject_fingerprint"):
            self._shown_subject_fingerprint = None
        if hasattr(self, "board_threads"):
            self.board_threads = []
        # 検索結果のスニペット・ポップアップに消した本文が
        # 残って見えないようにする
        search_results = getattr(self, "search_results", None)
        if search_results is not None:
            search_results.clear()
            search_results.setVisible(False)
        search_dialog = getattr(self, "_search_dialog", None)
        if search_dialog is not None:
            # 実行中の検索を止める。止めないと、消す前の
            # スナップショットを読んだ検索の完了が、クリア
            # したはずの結果へ消した本文を戻してしまう
            if hasattr(search_dialog, "_search_generation"):
                search_dialog._search_generation += 1
            cancel = getattr(search_dialog, "_search_cancel", None)
            if cancel is not None:
                cancel.set()
                search_dialog._search_cancel = None
            timer = getattr(search_dialog, "_timer", None)
            if timer is not None:
                timer.stop()
            if hasattr(search_dialog, "_executed_query"):
                search_dialog._executed_query = ""
            results = getattr(search_dialog, "results", None)
            if results is not None:
                results.clear()
            if hasattr(search_dialog, "_hits"):
                search_dialog._hits = []
            count_label = getattr(search_dialog, "count_label",
                                  None)
            if count_label is not None:
                count_label.setText("0 件")
            search_dialog._log_choices_cache = None
            search_dialog._log_choice_by_url_cache = None
            # 読み込み中の板一覧が消す前の材料で戻らないよう、
            # 世代を進めて読み直す
            invalidate = getattr(
                search_dialog, "_invalidate_board_panel", None)
            if callable(invalidate):
                invalidate()
        close_popups = getattr(self, "close_popups", None)
        if close_popups is not None:
            close_popups()
        if include_cache:
            for attr in ("_thumb_pixmap_cache",
                         "_video_pixmap_cache"):
                cache = getattr(self, attr, None)
                clear = getattr(cache, "clear", None)
                if clear is not None:
                    clear()
            _gif_player = getattr(self, "_gif_thumb_player", None)
            if _gif_player is not None:
                _gif_player.clear_all()
            # キャッシュ履歴索引（URL・タグ・メモ）も一緒に消す
            # （実体だけ消してURL履歴が残ると「まっさら」に
            # ならない）
            store_fn = getattr(self, "_cache_index_store", None)
            if store_fn is not None:
                store = store_fn()
                store.clear_all()
                error = store.save()
                if error:
                    errors.append(
                        "画像キャッシュ履歴を消せませんでした: "
                        f"{error}")
            cache_dialog = getattr(
                self, "_cache_viewer_dialog", None)
            if cache_dialog is not None and \
                    cache_dialog.isVisible():
                cache_dialog.reload()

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

        # 旧配置に残ったコピーと世代バックアップも消す
        # （config 側だけ空にしても旧コピーから復活する／
        # 「まっさら」にならないため）
        legacy_names = [
            "readstate.json", "RecentlyClosed.dat",
            "RecentlyRead.dat", "RecentlyWrote.dat",
            "favpatrol.json", "listmeta.json", "session.dat"]
        if clear_external:
            legacy_names += ["external_boards.json", "jane2ch.brd"]
        if clear_favorites:
            legacy_names.append("favorites.json")
        if include_cache:
            legacy_names.append("image_cache_index.json")
        # 追加プロファイルでは旧配置（Log直下・exe直下）を
        # 消さない。あれは既定プロファイルの移行元で、追加分
        # のまっさら化が既定側の状態コピーまで巻き込むと
        # プロファイル分離が崩れる（共有ログのdat自体は
        # ダイアログで対象として見せた上で消す従来通り）
        added_profile = (
            getattr(self, "profile_managed", True) is not False
            and getattr(self, "profile_id", "default")
            not in ("", "default"))
        errors.extend(delete_legacy_state_copies(
            legacy_names, self.log_dir, self.config_dir,
            app_dir=default_app_dir(),
            include_legacy_bases=not added_profile))

        closed_tabs = locked_tabs = failed_tabs = 0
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
                else:
                    # 閉じられなかった分を数えないと成功表示
                    # だけが出てタブ残りに気づけない
                    failed_tabs += 1
        # 板一覧・ログ一覧の行は材料（subject・ログ）が消えた
        # ので空にする。板タブ自体は残り、更新すればサーバ側
        # の一覧を取り直せる。お気に入り一覧表示中（source="")
        # でお気に入りを残した場合は行を残す
        table = getattr(self, "thread_table", None)
        if table is not None and table.rowCount():
            source = getattr(self, "_thread_list_source", None)
            # ログ一覧かどうかは板URL空の行だけかで判定する。
            # 19万件一覧で全行の代理を作らないよう短絡する
            log_list = all(
                (t := self._table_thread(r)) is not None
                and not t.board_url
                for r in range(table.rowCount()))
            if source or clear_favorites or log_list:
                self._fill_thread_table(
                    [], preserve_scroll=False, source="")
        refresh_colors = getattr(self, "refresh_tab_colors", None)
        if refresh_colors is not None:
            refresh_colors()
        # セッションへ即反映（再起動で消したタブが復活しない）
        save_session = getattr(self, "_save_session_state", None)
        if save_session is not None \
                and save_session(force=True) is False:
            errors.append(
                "セッションを保存できませんでした"
                "（再起動でタブが復活する場合があります）")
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
        if not close_tabs and getattr(self, "tabs", None):
            notes.append(
                "タブを閉じない設定のため開いたままです")
        if locked_tabs:
            notes.append(f"ロック中タブ{locked_tabs}件は残しました")
        if failed_tabs:
            notes.append(
                f"タブ{failed_tabs}件は閉じられませんでした")
        if result.missing_files:
            notes.append(
                f"既に消えていた{result.missing_files}件")
        if scan.cache_skipped_reason:
            # 非表示時はダイアログの注意書きが見えないので、
            # キャッシュを対象外にした理由を結果にも残す
            notes.append(scan.cache_skipped_reason)
        if errors:
            notes.append(f"{len(errors)}件失敗")
        if setting_note:
            notes.append(setting_note.strip("（）"))
        note = "／".join(notes)
        headline = "datログを一括削除しました" if not errors \
            else "datログを一括削除しました（一部失敗）"
        self.statusBar().showMessage(
            f"{headline}: "
            f"{result.deleted_files}ファイル・"
            f"{format_bytes(result.deleted_bytes)}"
            + (f"（{note}）" if note else ""))
        if errors:
            from PySide6.QtWidgets import QMessageBox
            shown = "\n".join(errors[:20])
            if len(errors) > 20:
                shown += f"\n…ほか{len(errors) - 20}件"
            QMessageBox.warning(
                self, "datログ一括削除（一部失敗）",
                "次の項目は消せませんでした。再起動後に"
                "復活する場合があります。\n\n" + shown)

    def _clear_external_boards(self, errors: list[str]) -> int:
        """外部板登録（external_boards.json＋brd内）を消す。

        メモリ上0件でも空のファイルを書く（墓標）。書かないと
        旧配置のコピーが次回移行で復活し得る。
        """
        removed = 0
        cleared_urls = getattr(
            self, "_cleared_external_board_urls", None)
        if cleared_urls is None:
            cleared_urls = self._cleared_external_board_urls = set()
        boards = getattr(
            getattr(self, "external_boards", None), "boards", None)
        if boards:
            removed += len(boards)
            cleared_urls.update(b.url for b in boards)
            self.external_boards.boards = []
        try:
            self.external_boards.save(
                self.config_dir / "external_boards.json")
        except (OSError, AttributeError) as e:
            errors.append(
                f"外部板登録を保存できませんでした: {e}")
        # jane2ch.brd のカスタムカテゴリに残った外部板も除く
        # （5ch系だけのカスタムカテゴリは残す）。外部板が
        # 無くても書き直して墓標にする
        try:
            brd_boards, brd_custom = self.brd_store.load()
            kept, custom, brd_removed = strip_external_boards(
                brd_boards, brd_custom)
            removed += brd_removed
            for board in brd_boards:
                if is_external_board_url(board.url):
                    cleared_urls.add(board.url)
            self.brd_store.save(kept, custom)
            self.custom_categories = custom
            # 板レジストリからも外部板を外す（検索の板選択や
            # 仮Board解決に消した外部板が残らないように）
            registry = getattr(self, "board_registry", None)
            if registry is not None:
                for url in [u for u in registry
                            if is_external_board_url(u)]:
                    cleared_urls.add(url)
                    registry.pop(url, None)
            fill = getattr(self, "_fill_board_tree", None)
            if fill is not None:
                # kept が空でもツリーを空にする（古い外部板が
                # 表示に残ってクリックで復活しないように）
                fill(kept)
        except OSError as e:
            errors.append(f"板一覧を保存できませんでした: {e}")
        refresh = getattr(self, "refresh_external_tree", None)
        if refresh is not None:
            refresh()
        # 開いている外部板タブも閉じる（ロック中は残すが
        # セッションには残さない。sessionops 側で除外）。
        # 閉じる連鎖で次の板タブへ切り替わって subject 取得が
        # 始まらないよう、板タブの信号を止めて閉じる
        board_tabs = getattr(self, "board_tabs", None)
        if board_tabs is not None:
            board_tabs.blockSignals(True)
        try:
            for index in range(
                    len(getattr(self, "open_boards", []))
                    - 1, -1, -1):
                board = self.open_boards[index]
                if is_external_board_url(board.url) \
                        and board.url not in getattr(
                            self, "locked_boards", set()):
                    close = getattr(self, "close_board_tab", None)
                    if close is not None:
                        # 消す経路なので閉じた板の履歴へ入れない
                        # （空き領域中クリックで復活させない）
                        try:
                            close(index, record_history=False)
                        except TypeError:
                            close(index)
        finally:
            if board_tabs is not None:
                board_tabs.blockSignals(False)
        # 閉じた板の履歴に残った外部板も外す（空き領域
        # 中クリックで消したはずの外部板が復活しないように）
        recent_boards = getattr(
            self, "recent_closed_boards", None)
        if recent_boards is not None and cleared_urls:
            from .session import board_identity
            cleared = {board_identity(u) for u in cleared_urls}
            kept_entries = [
                e for e in recent_boards.entries
                if board_identity(e.url) not in cleared]
            if len(kept_entries) != len(recent_boards.entries):
                recent_boards.entries = kept_entries
                try:
                    recent_boards.save(
                        self.config_dir
                        / "RecentlyClosedBoards.dat")
                except OSError as e:
                    errors.append(
                        "最近閉じた板の履歴を保存できません"
                        f"でした: {e}")
        current = getattr(self, "current_board", None)
        if current is not None \
                and is_external_board_url(current.url):
            # ロック中でタブが残っていても現在板にはしない
            # （一覧更新で外部板を取り直す経路を断つ）
            self.current_board = None
        return removed
