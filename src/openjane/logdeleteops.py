"""スレログ削除（MainWindowミックスイン）。

contextmenus.py から分割（2026-12-28 リファクタリング）。ContextMenuMixin が継承する。"""

from __future__ import annotations
from .logdeleteconfirm import (
    add_thread_key, log_delete_image_cache_enabled, multi_delete_summary, thread_identity)
from .model import Thread


class LogDeleteOpsMixin:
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

    def _log_delete_board_folders(self, thread: Thread) -> list:
        """板単位の候補フォルダ（一括削除でキャッシュ可）。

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

    def _log_delete_folders(self, thread: Thread,
                            board_folders=None) -> list:
        """削除対象datがあり得る板フォルダ一覧（重複除去）。

        板単位候補（board_folders、キャッシュ可）に、datごとに
        変わる仮名（板キー）フォルダの複製を毎回足す。仮名側は
        そのdatのidxが一致する場合だけ含まれるため、板単位
        キャッシュへ混ぜると一括削除で先のスレの結果を再利用
        して複製が残り、次回統合で復活する。
        """
        folders = list(board_folders) if board_folders is not None \
            else self._log_delete_board_folders(thread)
        seen = {str(f) for f in folders}
        from .loglayout import split_key_folders
        dat_key = thread_identity(
            thread.board_url, thread.dat_name)[1]
        try:
            for folder in split_key_folders(
                    self.log_dir, thread.board_url, dat_key):
                if str(folder) not in seen:
                    seen.add(str(folder))
                    folders.append(folder)
        except Exception:  # noqa: BLE001 - 候補列挙は続ける
            pass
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
        board_folders = None
        if stats is not None:
            cache = stats.setdefault("_folders_cache", {})
            cache_key = thread_identity(thread.board_url, "")[0]
            board_folders = cache.get(cache_key)
            if board_folders is None:
                board_folders = cache[cache_key] = \
                    self._log_delete_board_folders(thread)
        folders = self._log_delete_folders(
            thread, board_folders=board_folders)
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

