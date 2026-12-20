"""お気に入り巡回（更新チェック）の実行側（MainWindowミックスイン）。

お気に入りスレ全体（開いていないもの含む）の新着を、板ごとに
subject.txt を1回だけ取得してレス数と既読数の比較で判定する。
dat は取得しない。並列は最大3板まで。取得はワーカースレッド、
結果の反映は run_async 経由で必ずGUIスレッドで行う。
"""

from __future__ import annotations

from .asyncutil import _fail_reason, run_async
from .dat import parse_subject
from .favpatrol import (FavPatrolStore, error_entries, evaluate_board,
                        fav_key, group_by_board, label_for,
                        next_new_favorite, summarize, thread_favorites,
                        tooltip_for)
from .model import Board, Thread
from .net import fetch

_MAX_PARALLEL_BOARDS = 3


class FavPatrolMixin:
    # --- 状態の保持（遅延読み込み。再起動後もマークが残る） ---
    def _fav_patrol_store(self) -> FavPatrolStore:
        store = getattr(self, "_fav_patrol_state", None)
        if store is None:
            store = FavPatrolStore.load(
                self.config_dir / "favpatrol.json")
            self._fav_patrol_state = store
        return store

    def _fav_patrol_save(self) -> str:
        """保存して失敗理由を返す（成功なら空文字）。"""
        try:
            self._fav_patrol_store().save(
                self.config_dir / "favpatrol.json")
        except OSError as e:
            return str(e)
        return ""

    def fav_patrol_label(self, fav) -> str:
        entry = self._fav_patrol_store().entries.get(
            fav_key(fav.board_url, fav.dat_name)) \
            if fav.kind == "thread" else None
        checking = fav_key(fav.board_url, fav.dat_name) in getattr(
            self, "_fav_patrol_checking", set())
        read = self.read_state.read_count(fav.board_url, fav.dat_name) \
            if fav.kind == "thread" else 0
        # 開いているタブで取得済みの分は既読とみなす（mark_read
        # 前の瞬間や重複タブでも新着マークを誤って付けない）
        read = max(read, self._fav_patrol_open_count(fav))
        return label_for(fav, entry, read, checking=checking)

    def fav_patrol_tooltip(self, fav) -> str:
        entry = self._fav_patrol_store().entries.get(
            fav_key(fav.board_url, fav.dat_name)) \
            if fav.kind == "thread" else None
        read = self.read_state.read_count(fav.board_url, fav.dat_name) \
            if fav.kind == "thread" else 0
        read = max(read, self._fav_patrol_open_count(fav))
        return tooltip_for(fav, entry, read)

    def _fav_patrol_open_count(self, fav) -> int:
        count = 0
        for thread, _view in list(getattr(self, "tabs", {}).values()):
            if thread.board_url == fav.board_url \
                    and thread.dat_name == fav.dat_name:
                count = max(count, len(thread.res_list))
        return count

    def _fav_patrol_read_counts(self, favs) -> dict:
        return {fav_key(f.board_url, f.dat_name): max(
                    self.read_state.read_count(f.board_url, f.dat_name),
                    self._fav_patrol_open_count(f))
                for f in favs}

    def _fav_patrol_prune(self) -> None:
        """削除済みお気に入りの状態を落として保存する。"""
        store = self._fav_patrol_store()
        if store.prune(thread_favorites(self.favorites.items)):
            self._fav_patrol_save()

    def _fav_patrol_note_read_changed(self, thread) -> None:
        """既読が変わったスレがお気に入りなら一覧表示を追随させる。

        新着数は総レス数−既読数で都度計算するので、開いて
        既読が進めばマークは消え、未読として閉じれば戻る。
        一覧を作り直すのは該当お気に入りがあるときだけ。
        """
        if thread is None or not thread.board_url \
                or not thread.dat_name:
            return
        for fav in self.favorites.items:
            if fav.kind == "thread" \
                    and fav.board_url == thread.board_url \
                    and fav.dat_name == thread.dat_name:
                self.refresh_favorites_tree()
                return

    # --- 巡回の開始・キャンセル ---
    def check_favorites_action(self) -> None:
        # QAction.triggered(bool) の bool を受け取らない入口
        self.check_favorites()

    def cancel_favorites_check_action(self) -> None:
        self.cancel_favorites_check()

    def open_next_new_favorite_action(self) -> None:
        self.open_next_new_favorite()

    def check_favorites(self) -> bool:
        """巡回を開始したら True。開始できない理由は表示する。"""
        if getattr(self, "_fav_patrol_running", False):
            self.statusBar().showMessage(
                "お気に入り巡回中です（キャンセルは"
                "お気に入りメニューから）")
            return False
        favs = thread_favorites(self.favorites.items)
        if not favs:
            self.statusBar().showMessage(
                "巡回するお気に入りスレがありません"
                "（スレをお気に入りに追加してください）")
            return False
        groups = group_by_board(favs)
        self._fav_patrol_running = True
        self._fav_patrol_cancelled = False
        # 世代番号で、キャンセル後に遅れて返った結果や
        # 次の巡回の結果と混ざるのを防ぐ
        self._fav_patrol_generation = getattr(
            self, "_fav_patrol_generation", 0) + 1
        generation = self._fav_patrol_generation
        self._fav_patrol_queue = list(groups.items())
        self._fav_patrol_total_boards = len(groups)
        self._fav_patrol_done_boards = 0
        self._fav_patrol_active = 0
        self._fav_patrol_targets = favs
        self._fav_patrol_checking = {
            fav_key(f.board_url, f.dat_name) for f in favs}
        self._fav_patrol_sync_actions()
        self.refresh_favorites_tree()
        self.statusBar().showMessage(
            f"お気に入り巡回中… 0/{len(groups)}板"
            f"（{len(favs)}スレ）")
        for _ in range(min(_MAX_PARALLEL_BOARDS, len(groups))):
            self._fav_patrol_start_next(generation)
        return True

    def cancel_favorites_check(self) -> None:
        if not getattr(self, "_fav_patrol_running", False):
            self.statusBar().showMessage(
                "お気に入り巡回は実行中ではありません")
            return
        self._fav_patrol_cancelled = True
        # 世代を進めて、取得中だった板の結果を捨てる
        # （fetch 自体は止められないが反映はしない）
        self._fav_patrol_generation = getattr(
            self, "_fav_patrol_generation", 0) + 1
        self._fav_patrol_queue = []
        self._fav_patrol_finish(cancelled=True)

    def _fav_patrol_start_next(self, generation: int) -> None:
        if generation != getattr(self, "_fav_patrol_generation", 0) \
                or not getattr(self, "_fav_patrol_running", False):
            return
        queue = getattr(self, "_fav_patrol_queue", [])
        if not queue:
            if getattr(self, "_fav_patrol_active", 0) == 0:
                self._fav_patrol_finish()
            return
        board_url, favs = queue.pop(0)
        self._fav_patrol_active += 1
        board = Board(name=board_url, url=board_url)
        try:
            board = self._resolve_board(
                Board(name="", url=board_url))
            if not board.name:
                # subject.idb の板名を空で上書きしないよう
                # 板キーで代用
                board = Board(
                    name=board_url.rstrip("/").rsplit("/", 1)[-1],
                    url=board_url, category=board.category)
            log = self.board_log(board_url)
            ims = (self.subject_modified.get(board_url)
                   or log.subject_last_modified())
            cached = log.load_subject()
        except Exception as e:  # noqa: BLE001
            # 壊れたキャッシュ等で開始に失敗しても「巡回中」の
            # まま止まらないよう、この板は失敗として次へ進む
            self._fav_patrol_board_done(
                generation, board, favs, None, None,
                error=f"巡回を開始できませんでした: {e}")
            return
        proxy = self.settings.proxy_url
        seq = self._subject_fetch_begin(board_url)

        def job():
            return fetch(board.subject_url,
                         if_modified_since=ims, proxy=proxy)

        def done(result):
            self._fav_patrol_board_done(
                generation, board, favs, result, cached, seq=seq)

        def failed(message):
            self._fav_patrol_board_done(
                generation, board, favs, None, cached,
                error=message, seq=seq)

        run_async(self, job, done, on_error=failed)

    def _fav_patrol_board_done(self, generation, board, favs,
                               result, cached, error="",
                               seq=None) -> None:
        try:
            self._fav_patrol_board_done_inner(
                generation, board, favs, result, cached,
                error=error, seq=seq)
        except Exception as e:  # noqa: BLE001
            # 完了処理の例外で「巡回中」のまま止まらないよう
            # 次の板（無ければ完了）へ進める
            if generation == getattr(
                    self, "_fav_patrol_generation", 0) and \
                    getattr(self, "_fav_patrol_running", False):
                self.statusBar().showMessage(
                    f"お気に入り巡回でエラー: {e}")
                self._fav_patrol_start_next(generation)

    def _fav_patrol_board_done_inner(self, generation, board, favs,
                                     result, cached, error="",
                                     seq=None) -> None:
        if generation != getattr(self, "_fav_patrol_generation", 0):
            return  # キャンセル／次の巡回の結果と混ぜない
        self._fav_patrol_active = max(
            0, getattr(self, "_fav_patrol_active", 1) - 1)
        self._fav_patrol_done_boards = getattr(
            self, "_fav_patrol_done_boards", 0) + 1
        store = self._fav_patrol_store()
        if error or result is None:
            store.entries.update(error_entries(
                favs, error or "取得に失敗しました", store.entries))
        elif result.status == 200:
            entries = parse_subject(result.body)
            if entries and not self._subject_apply_fresh(
                    board.url, seq):
                # 新しい取得が既に反映済み。古い subject で
                # 巡回結果・キャッシュを巻き戻さず、反映済みの
                # 新しい一覧で判定する
                raw = (getattr(self, "_subject_raw_cache", None)
                       or {}).get(board.url)
                newer = parse_subject(raw) if raw else []
                if newer:
                    store.entries.update(
                        evaluate_board(favs, newer))
                entries = []
            elif entries:
                # 解析できたときだけキャッシュと時刻を更新する。
                # 移転HTMLで壊すと次回304で空のまま戻らない
                if result.last_modified:
                    self.subject_modified[board.url] = \
                        result.last_modified
                try:
                    self.board_log(board.url).save_subject(
                        result.body, result.last_modified)
                except OSError:
                    pass  # キャッシュ保存失敗でも判定は続ける
                store.entries.update(evaluate_board(favs, entries))
            else:
                # 移転ページ等のHTMLが200で返ると全件「一覧に
                # 無し」になってしまうので取得失敗として扱う
                store.entries.update(error_entries(
                    favs, "subject.txt を解析できませんでした"
                          "（移転の可能性）", store.entries))
            # 開いている板・タブ側の既知レス数／板タブ色も
            # 同じ subject で追随させる（現在板の一覧表示は
            # _show_subject 側が現在板のときだけ詰め直す）
            if entries:
                try:
                    self._show_subject(board, result.body, fresh=True)
                except Exception:  # noqa: BLE001 - 巡回は止めない
                    pass
        elif result.status == 304 and cached:
            # 変化なし。キャッシュの subject で判定する
            entries = parse_subject(cached)
            if entries:
                store.entries.update(evaluate_board(favs, entries))
                # 板タブ未読点灯の材料も作る（fresh=Falseなので
                # 増レス差分は更新しない。表示中一覧が別物なら
                # _show_subject 側で詰め直しをしない）
                try:
                    self._show_subject(board, cached)
                except Exception:  # noqa: BLE001 - 巡回は止めない
                    pass
            else:
                store.entries.update(error_entries(
                    favs, "キャッシュの subject.txt を"
                          "解析できませんでした", store.entries))
        elif result.status == 304:
            store.entries.update(error_entries(
                favs, "304ですがキャッシュがありません",
                store.entries))
        else:
            store.entries.update(error_entries(
                favs, f"subject.txt の取得に失敗"
                      f"（{_fail_reason(result)}）",
                store.entries))
        checking = getattr(self, "_fav_patrol_checking", set())
        for fav in favs:
            checking.discard(fav_key(fav.board_url, fav.dat_name))
        save_error = self._fav_patrol_save()
        self.refresh_favorites_tree()
        summary = summarize(
            getattr(self, "_fav_patrol_targets", []), store.entries,
            self._fav_patrol_read_counts(
                getattr(self, "_fav_patrol_targets", [])))
        message = (
            f"お気に入り巡回中… "
            f"{self._fav_patrol_done_boards}/"
            f"{self._fav_patrol_total_boards}板"
            f"（新着{summary['new_threads']}スレ・"
            f"{summary['new_res']}レス）")
        if save_error:
            message += f"／状態を保存できませんでした: {save_error}"
        self.statusBar().showMessage(message)
        self._fav_patrol_start_next(generation)

    def _fav_patrol_finish(self, cancelled: bool = False) -> None:
        self._fav_patrol_running = False
        self._fav_patrol_checking = set()
        self._fav_patrol_sync_actions()
        store = self._fav_patrol_store()
        # 巡回中に削除されたお気に入りの状態は残さない
        store.prune(thread_favorites(self.favorites.items))
        save_error = self._fav_patrol_save()
        self.refresh_favorites_tree()
        favs = [f for f in thread_favorites(self.favorites.items)]
        summary = summarize(favs, store.entries,
                            self._fav_patrol_read_counts(favs))
        parts = [f"新着{summary['new_threads']}スレ・"
                 f"{summary['new_res']}レス"]
        if summary["gone"]:
            parts.append(f"一覧に無し{summary['gone']}件")
        if summary["errors"]:
            parts.append(f"取得失敗{summary['errors']}件")
        head = "お気に入り巡回をキャンセルしました" if cancelled \
            else "お気に入り巡回完了"
        message = f"{head}: " + "／".join(parts)
        if summary["new_threads"]:
            message += "（「新着のあるお気に入りを1件開く」で順に開けます）"
        if save_error:
            message += f"／状態を保存できませんでした: {save_error}"
        self.statusBar().showMessage(message)
        if not cancelled and summary["new_threads"]:
            self._play_sound("new")

    def _fav_patrol_sync_actions(self) -> None:
        running = bool(getattr(self, "_fav_patrol_running", False))
        actions = getattr(self, "actions", {})
        check = actions.get("favorites_check")
        if check is not None:
            check.setEnabled(not running)
        cancel = actions.get("favorites_check_cancel")
        if cancel is not None:
            cancel.setEnabled(running)

    # --- 新着のあるお気に入りを順に開く ---
    def open_next_new_favorite(self) -> bool:
        favs = thread_favorites(self.favorites.items)
        if not favs:
            self.statusBar().showMessage(
                "お気に入りスレがありません")
            return False
        store = self._fav_patrol_store()
        if not store.entries:
            self.statusBar().showMessage(
                "巡回結果がありません"
                "（先にお気に入り巡回を実行してください）")
            return False
        fav = next_new_favorite(
            favs, store.entries, self._fav_patrol_read_counts(favs),
            after_key=getattr(self, "_fav_patrol_last_opened", None))
        if fav is None:
            self._fav_patrol_last_opened = None
            self.statusBar().showMessage(
                "新着のあるお気に入りはありません")
            return False
        self._fav_patrol_last_opened = fav_key(
            fav.board_url, fav.dat_name)
        board = self._resolve_board(Board(name="", url=fav.board_url))
        if not board.name:
            board = Board(
                name=fav.board_url.rstrip("/").rsplit("/", 1)[-1],
                url=fav.board_url, category=board.category)
        self.current_board = board
        self.board_registry[board.url] = board
        self.show_pane_right_side("review")
        thread = Thread(board_url=fav.board_url,
                        dat_name=fav.dat_name, title=fav.name)
        # 重複タブだけ残っている場合に通常タブをもう1枚
        # 増やさない（既存タブへ移動して取り直す）
        existing = self._existing_tab_thread(thread)
        self.load_thread(existing if existing is not None
                         else thread)
        return True
