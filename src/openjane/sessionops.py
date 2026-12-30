"""起動時復元・閲覧位置（MainWindowミックスイン）。

Jane の「終了時に開いていたスレ・板を次回開く」「スレを見ていた
ところへジャンプする」相当。状態そのもの（開いている板/スレタブ・
選択中タブ・スレごとの閲覧位置）は設定のON/OFFによらず記録し、
設定は「次回開くか」「開いたとき位置へ飛ぶか」だけを決める。
こうすると設定をオンに戻したときに古い位置へ飛ばず、オフの間に
見ていた最新の状態から復元できる。

保存は終了時だけでなく、タブ/板の切替・開閉でデバウンスして
行い、さらに5秒周期の自動保存で署名が変わっていれば書くので、
クラッシュしても大きく戻らない。閲覧位置はスクロールが止まって
から（ビュー側のスナップショット更新時）に記録し、ファイル書き
込みはデバウンスする（スクロールのたびに書いて固まらない）。
"""

from __future__ import annotations

from PySide6.QtCore import QTimer

# QWidget は板タブ復元でのみ使う。トップレベルで QtWidgets を
# 読むと libEGL の無い環境で純粋ロジックのテストまで落ちるため
# 遅延importにする

from .logdeleteconfirm import (add_thread_key, discard_thread_key,
                               thread_identity, thread_key_in)
from .model import Board, Thread
from .readstate import clamp_position
from .scroll_anchor import ScrollAnchor
from .lazytabs import eager_tab_indices
from .session import Session


class SessionOpsMixin:
    # --- 初期化・保存スケジューリング ---
    def _init_session_restore(self) -> None:
        self._position_dirty = False
        # 「未読として閉じる」・ログ削除で消した閲覧位置が、
        # 開いたままのタブ（重複含む）の定期保存・閉じる直前の
        # 記録で復活しないよう、次に開き直す／取得し直すまで
        # 記録を止めるスレ（板URL+キー）
        self._position_suppressed: set[tuple[str, str]] = set()
        self._session_signature = None
        self._session_save_timer = QTimer(self)
        self._session_save_timer.setSingleShot(True)
        self._session_save_timer.timeout.connect(
            self._save_session_state)
        # クラッシュ対策の定期保存。署名が変わったときだけ書く
        self._session_autosave_timer = QTimer(self)
        self._session_autosave_timer.timeout.connect(
            self._autosave_session_state)
        self._session_autosave_timer.start(5000)

    def _schedule_session_save(self, delay: int = 1000) -> None:
        if getattr(self, "_restoring_session", False):
            # 復元でタブを作るたびに保存予約しない（復元完了後に
            # _restore_session が1回だけ予約する）
            return
        timer = getattr(self, "_session_save_timer", None)
        if timer is not None:
            timer.start(delay)

    def _autosave_session_state(self) -> None:
        # 表示中ビューの位置を取りこぼさない（スクロール直後の
        # クラッシュでも5秒以内に寄る）。非表示タブは隠れた
        # 時点で記録済みなので触らない
        for thread, view in self._position_capture_targets():
            if view.isVisible():
                anchor = view.capture_scroll_anchor() \
                    if hasattr(view, "capture_scroll_anchor") else None
                if anchor is not None:
                    self._note_view_position(thread, anchor)
        self._save_session_state()

    def _save_session_state(self, force: bool = False) -> bool:
        """セッションと閲覧位置を保存する。書けたら True。"""
        # バックアップ復元後は旧セッション・既読を書き戻さない
        if getattr(self, "_backup_restored_pending", False):
            return True
        ok = True
        try:
            session = self._build_session()
            signature = self._session_signature_of(session)
            if force or signature != getattr(
                    self, "_session_signature", None):
                session.save(self.config_dir / "session.dat")
                self._session_signature = signature
        except OSError:
            ok = False
        if force or getattr(self, "_position_dirty", False):
            try:
                self.read_state.save(self.config_dir / "readstate.json")
                self._position_dirty = False
            except OSError:
                ok = False
        return ok

    @staticmethod
    def _session_signature_of(session: Session) -> tuple:
        return (
            tuple((b["url"], b["name"], b.get("category", ""))
                  for b in session.boards),
            session.active_board,
            tuple((t["board_url"], t["dat_name"], t["title"],
                   t["group"]) for t in session.tabs),
            tuple(session.active_tabs), session.active_group,
            session.split_orientation,
            round(session.split_ratio, 3))

    def _build_session(self) -> Session:
        # 一括削除で登録を消した外部板は、ロック中でタブが
        # 残っていてもセッションに残さない（再起動の復元で
        # subject を取り直して外部板が復活するため）
        cleared_external = getattr(
            self, "_cleared_external_board_urls", set())
        boards = []
        board_index_map: dict[int, int] = {}
        for old_index, b in enumerate(
                getattr(self, "open_boards", [])):
            if b.url in cleared_external:
                continue
            if getattr(b, "category", "") == "外部コマンド":
                # $LIST の仮想板は再実行が必要な仕様なので
                # セッションに残さない（実板として復元して
                # subject を取りに行くのを防ぐ）
                continue
            # category はログフォルダ（カテゴリ/板名）を決める。
            # 落として復元すると外部板フォルダ側を見に行って
            # ローカルログ・subjectキャッシュを見失う
            item = {"url": b.url, "name": b.name}
            if getattr(b, "category", ""):
                item["category"] = b.category
            board_index_map[old_index] = len(boards)
            boards.append(item)
        active_board = -1
        board_tabs = getattr(self, "board_tabs", None)
        if board_tabs is not None and boards:
            active_board = board_index_map.get(
                board_tabs.currentIndex(), -1)
        if active_board < 0 and self.current_board is not None:
            active_board = next(
                (i for i, b in enumerate(boards)
                 if b["url"] == self.current_board.url), -1)
        # スレタブは表示順（メイン→分割→分離）で記録する。
        # 重複タブもそのまま残す（同じ板+キーが複数あってよい）
        groups = [getattr(self, "thread_tabs", None),
                  getattr(self, "thread_tabs_b", None)]
        by_view = {id(view): thread
                   for thread, view in self.tabs.values()}
        entries: list[tuple[Thread, object, int]] = []
        seen_views: set[int] = set()
        for group_index, group in enumerate(groups):
            if group is None:
                continue
            for i in range(group.count()):
                view = group.widget(i)
                thread = by_view.get(id(view))
                if thread is None or id(view) in seen_views:
                    continue
                seen_views.add(id(view))
                entries.append((thread, view, group_index))
        for thread, view in self.tabs.values():
            if id(view) in seen_views:
                continue
            seen_views.add(id(view))
            # どのグループにも無い＝分離ウィンドウ（起動時は
            # タブとして戻す）
            entries.append((thread, view, -1))
        # ログ検索結果の local:// タブは取得先が無く復元できない
        # （復元すると取得失敗の理由表示タブになる）ので残さない。
        # ログ削除済みのタブも残さない（再起動の復元取得で
        # 消したはずのログ・既読・履歴が復活するため。手動で
        # 開き直せば削除済み印が外れて通常どおり残る）。
        # 選択中インデックスは残したタブ基準へ寄せ直す
        deleted = getattr(self, "_log_deleted_keys", set())
        entries = [(t, v, g) for t, v, g in entries
                   if not t.board_url.startswith("local://")
                   and not thread_key_in(deleted, t.board_url,
                                         t.dat_name)]
        tabs = [{"board_url": t.board_url, "dat_name": t.dat_name,
                 "title": t.title, "group": group}
                for t, _view, group in entries]
        index_of = {id(view): i
                    for i, (_t, view, _g) in enumerate(entries)}
        active_tabs: list[int] = []
        for group in groups:
            current = group.currentWidget() if group is not None \
                else None
            active_tabs.append(
                index_of.get(id(current), -1)
                if current is not None else -1)
        active_group = 1 if getattr(self, "active_group", None) \
            is not None and groups[1] is not None \
            and self.active_group is groups[1] else 0
        if active_tabs[active_group] < 0:
            active_group = 0
        current_board = self.current_board
        # 板タブとして開いていない板（閉じた板・お気に入りスレの
        # 板）は board_url に残さない。残すと旧形式互換の補完で
        # 次回起動時に閉じたはずの板タブが復活する
        if current_board is not None and current_board.url not in {
                b["url"] for b in boards}:
            current_board = None
        # 分割の向きと境界比率。未分割なら既定値のままにして
        # 署名が無駄に変わらないようにする
        split_orientation = "horizontal"
        split_ratio = 0.5
        splitter = getattr(self, "thread_splitter", None)
        if groups[1] is not None and splitter is not None:
            from PySide6.QtCore import Qt
            if splitter.orientation() == Qt.Orientation.Vertical:
                split_orientation = "vertical"
            sizes = splitter.sizes()
            if len(sizes) == 2 and sum(sizes) > 0:
                split_ratio = round(
                    max(0.02, min(0.98, sizes[0] / sum(sizes))), 3)
        return Session(
            board_url=current_board.url if current_board else "",
            board_name=current_board.name if current_board else "",
            tabs=tabs,
            active_tab=active_tabs[active_group]
            if active_tabs else -1,
            boards=boards, active_board=active_board,
            active_tabs=active_tabs, active_group=active_group,
            split_orientation=split_orientation,
            split_ratio=split_ratio)

    # --- 閲覧位置の記録・復元 ---
    def _view_position_filtered(self, view) -> bool:
        """抽出表示中のビューの位置を元スレ位置にしない判定。

        別タブ抽出だけでなく、全タブ共通の検索抽出・人気・
        画像動画・リンク・返信ツリーも対象（描画時に
        _render_filtered へ控える）。抽出文書の上端／末尾を
        記録すると、再起動後に抽出時の最寄りレスや末尾へ
        飛んでしまう。
        """
        if view is None:
            return False
        if getattr(view, "_render_filtered", False):
            return True
        state_for = getattr(self, "_view_extract_state", None)
        return state_for is not None and state_for(view) is not None

    def _note_view_position_from_view(self, thread, view, anchor):
        """ユーザー操作で見た位置を記録し、重複代表の材料にする。"""
        if self._view_position_filtered(view):
            return
        import time as _time
        view._position_user_at = _time.monotonic()
        self._note_view_position(thread, anchor)

    def _note_view_position(self, thread: Thread, anchor) -> None:
        """見ていた位置を記録する（保存はデバウンス）。

        設定 restore_view_position がオフでも記録だけはする
        （オンに戻したとき最新の位置へ飛べるように）。
        """
        if thread is None or anchor is None:
            return
        if thread.board_url.startswith("local://"):
            # ログ検索結果タブの位置は板が特定できず、同名板の
            # 別カテゴリと衝突するので記録しない
            return
        if thread_key_in(
                getattr(self, "_position_suppressed", ()),
                thread.board_url, thread.dat_name):
            # 未読として閉じる／ログ削除で消した位置を、開いた
            # ままの重複タブや定期保存で復活させない
            return
        number = getattr(anchor, "number", None)
        if number is None and not getattr(anchor, "bottom", False) \
                and not getattr(anchor, "pixel", 0):
            # レスの無い文書（DAT落ち理由表示・取得中）の
            # 「位置情報なし」を記録すると、保存済みの閲覧位置を
            # 消してしまう（定期保存・終了時保存でも同じ）。
            # 先頭表示はレス番号1として取れるのでここには来ない
            return
        if getattr(anchor, "bottom", False) and number is None \
                and thread.res_count:
            # 末尾にいたことは「その時点の最新レス」として覚える。
            # 次回開くまでに新着が来ていたら、最新へ飛ばず
            # 前回見ていたレスから読めるようにするため
            number = thread.res_count
        changed = self.read_state.set_position(
            thread.board_url, thread.dat_name, number,
            offset=getattr(anchor, "offset", 0),
            pixel=getattr(anchor, "pixel", 0),
            h_pixel=getattr(anchor, "h_pixel", 0),
            bottom=bool(getattr(anchor, "bottom", False)))
        if changed:
            self._position_dirty = True
            self._schedule_session_save(2000)

    def _position_capture_targets(self) -> list:
        """位置記録の対象をスレごとに1タブへ絞って返す。

        重複タブは閲覧位置の保存先（板+キー）が共通なので、
        全タブを順に記録すると最後に処理したタブ（非表示の
        古い位置かもしれない）が勝ってしまう。操作対象タブ＞
        表示中＞非表示の順に優先し、優先度の高いものを
        後で記録する。
        """
        current = None
        group = getattr(self, "active_group", None)
        if group is not None:
            try:
                current = group.currentWidget()
            except Exception:  # noqa: BLE001 - 判定できなければ無し
                current = None

        def rank(pair):
            _thread, view = pair
            # 表示中が非表示より優先。表示中同士は「最後に
            # ユーザーがスクロールした側」が勝つ（分割の
            # 非アクティブ側・分離窓で読んでいても、定期保存が
            # 操作対象側の古い位置で上書きし直さない）。
            # 同点なら操作対象側
            return (bool(view.isVisible()),
                    float(getattr(view, "_position_user_at", 0.0)
                          or 0.0),
                    view is current)

        best: dict[tuple[str, str], tuple] = {}
        for pair in list(getattr(self, "tabs", {}).values()):
            # 抽出表示中（別タブ／全タブ共通）の位置で元タブの
            # 閲覧位置を上書きしない（保存先が板+キーで共通）
            if self._view_position_filtered(pair[1]):
                continue
            thread = pair[0]
            key = (thread.board_url, thread.dat_name)
            if key not in best or rank(pair) >= rank(best[key]):
                best[key] = pair
        return sorted(best.values(), key=rank)

    def _capture_all_view_positions(self) -> None:
        """全タブの位置を取り込む（終了時・保存前）。

        非表示タブは現在のスクロール値が当てにならないので、
        隠れる直前に控えたスナップショット／保留中の当て直し
        先を使う（古い位置を先頭で上書きしない）。重複タブは
        _position_capture_targets で1タブに絞る。
        """
        for thread, view in self._position_capture_targets():
            if view.isVisible() and hasattr(
                    view, "capture_scroll_anchor"):
                anchor = view.capture_scroll_anchor()
            else:
                anchor = getattr(view, "_pending_scroll_anchor",
                                 None) or getattr(
                                     view, "_scroll_snapshot", None)
            if anchor is not None:
                self._note_view_position(thread, anchor)

    def _saved_view_anchor(self, thread: Thread):
        """前回の閲覧位置アンカーと注記。無ければ (None, "")。

        位置が記録されていないスレ（旧データ等）は既読位置を
        代わりに使う（最後に読んだレスへ。mark_read は開いた
        時点で全レス分進むので、新着があればその手前になる）。
        """
        if not self.settings.restore_view_position:
            return None, ""
        position = self.read_state.position(
            thread.board_url, thread.dat_name)
        if position is not None:
            return ScrollAnchor(
                position["number"], float(position["offset"]),
                position["pixel"], position["h_pixel"],
                bottom=position["bottom"]), ""
        prev_read = self.read_state.read_count(
            thread.board_url, thread.dat_name)
        if prev_read > 0:
            return ScrollAnchor(prev_read, 0.0, 0, 0), ""
        return None, ""

    def _arm_view_position_restore(self, thread: Thread, view) -> None:
        """新規タブの初回描画で前回位置へ飛ぶよう仕込む。

        既に開いているタブへの移動では呼ばない（見ている位置を
        動かさない）。明示ジャンプ（検索・アンカー）や最新レス
        追従が先に来たらそちらが優先される。
        """
        # 新規タブで開き直した＝読み直し始めたので、未読／
        # ログ削除で止めていた位置記録を再開する（消した位置
        # 自体は保存側に無いので古い場所へは飛ばない）
        self._allow_position_recording(thread)
        anchor, _note = self._saved_view_anchor(thread)
        view._restore_position_pending = anchor

    def _duplicate_source_thread(self, thread: Thread):
        """同じスレ（板+キー）で既に開いているタブの Thread。

        一覧・起動時復元から重複タブを作ると Thread は別
        オブジェクトになるので、同一性でなく板+キーで探す。
        表示中のタブを優先する。
        """
        candidates = [t for t, v in
                      getattr(self, "tabs", {}).values()
                      if t is not thread
                      and t.board_url == thread.board_url
                      and t.dat_name == thread.dat_name]
        if not candidates:
            return None
        return max(candidates, key=lambda t: bool(
            next((v.isVisible() for tt, v in self.tabs.values()
                  if tt is t), False)))

    def _inherit_view_position(self, thread: Thread, view) -> None:
        """重複タブは元タブで見ていた位置から開く。"""
        sources = [v for t, v in getattr(self, "tabs", {}).values()
                   if v is not view
                   and t.board_url == thread.board_url
                   and t.dat_name == thread.dat_name]
        sources.sort(key=lambda v: bool(v.isVisible()))
        anchor = None
        if sources and hasattr(sources[-1],
                               "capture_scroll_anchor"):
            anchor = sources[-1].capture_scroll_anchor()
        if anchor is not None and anchor.number is None \
                and not anchor.bottom and not anchor.pixel:
            anchor = None  # 位置情報なしは保存位置へ寄せる
        if anchor is None:
            anchor, _note = self._saved_view_anchor(thread)
        view._restore_position_pending = anchor

    def _sync_duplicate_thread_tabs(self, thread: Thread) -> None:
        """取得結果を同じスレの重複タブへも反映して描き直す。

        重複タブは取得中に作られると（起動時復元の重複タブ
        含む）取得ガードに弾かれて真っ白のまま残る。取得が
        終わった側からレス・理由表示を写して描く。各タブの
        見ていた位置は描画側の位置保持／初回復元が守る。
        """
        for tab_thread, view in list(
                getattr(self, "tabs", {}).values()):
            if tab_thread is thread \
                    or tab_thread.board_url != thread.board_url \
                    or tab_thread.dat_name != thread.dat_name:
                continue
            if getattr(view, "_lazy_pending", False):
                # 遅延復元タブは本文も描画も持たない。表示時に
                # 取得済みの重複タブから写して描く
                continue
            tab_thread.res_list = list(thread.res_list)
            tab_thread.res_count = thread.res_count
            tab_thread.fetched_at = max(
                getattr(tab_thread, "fetched_at", 0.0) or 0.0,
                getattr(thread, "fetched_at", 0.0) or 0.0)
            tab_thread.notice = thread.notice
            tab_thread.dat_dropped = thread.dat_dropped
            tab_thread.log_broken = thread.log_broken
            tab_thread.last_modified = thread.last_modified
            if thread.title:
                tab_thread.title = thread.title
            try:
                self.render_thread_tab(tab_thread)
            except Exception:  # noqa: BLE001 - 表示時に描き直す
                view._font_rerender_pending = True

    def _take_view_position_restore(self, view, thread: Thread,
                                    filtered: bool = False):
        """初回描画で当てる閲覧位置を取り出す。

        抽出・返信ツリー・人気レス表示中は当てずに保留し、
        全表示に戻った描画で当てる。レス数が減っていたら
        最後のレスへ寄せて理由を返す。
        """
        anchor = getattr(view, "_restore_position_pending", None)
        if anchor is None or filtered:
            return None, ""
        if not self.settings.restore_view_position:
            # 仕込んだ後に設定をオフにしたら飛ばない
            view._restore_position_pending = None
            return None, ""
        res_count = max(thread.res_count or 0, len(thread.res_list))
        if res_count <= 0:
            # レスがまだ無い描画（取得中・DAT落ち理由表示の
            # 挟み込み等）で復元位置を消費しない。レスが
            # 戻った描画で当てる
            return None, ""
        view._restore_position_pending = None
        note = ""
        if anchor.bottom and anchor.number is not None \
                and res_count > anchor.number:
            # 前回は末尾（その時点の最新）を見ていたが新着が
            # 来ている。最新へ飛ばず前回のレスから読める位置へ
            note = (f"前回見ていた{anchor.number}番へ移動しました"
                    f"（新着{res_count - anchor.number}件はこの下）")
            anchor = ScrollAnchor(anchor.number, 0.0, anchor.pixel,
                                  anchor.h_pixel)
        elif anchor.number is not None and res_count > 0:
            _pos, note = clamp_position(
                {"number": anchor.number}, res_count)
            if note:
                anchor = ScrollAnchor(
                    res_count, 0.0, anchor.pixel, anchor.h_pixel)
        if note:
            # on_dat 等が直後にステータスを上書きするので、
            # そちらで理由を添えられるよう控えておく
            view._restore_position_note = note
        return anchor, note

    def _cancel_view_position_restore(self, view) -> None:
        """明示ジャンプが来たら前回位置への復元はやめる。"""
        if view is not None:
            view._restore_position_pending = None

    def _suppress_position_recording(self, thread: Thread) -> None:
        """消した閲覧位置が開いたままのタブから復活しないようにする。

        「未読として閉じる」・ログ削除用。同じスレの全タブ
        （重複・分割・分離）の保留中復元も取り消し、次に
        新規タブで開き直す／取得し直すまで位置を記録しない。
        """
        if thread is None:
            return
        suppressed = getattr(self, "_position_suppressed", None)
        if suppressed is None:
            suppressed = self._position_suppressed = set()
        add_thread_key(suppressed, thread.board_url,
                       thread.dat_name)
        target = thread_identity(thread.board_url, thread.dat_name)
        for tab_thread, view in list(
                getattr(self, "tabs", {}).values()):
            if thread_identity(tab_thread.board_url,
                               tab_thread.dat_name) == target:
                view._restore_position_pending = None

    def _allow_position_recording(self, thread: Thread) -> None:
        """開き直し・取得し直しで位置記録を再開する。"""
        if thread is not None:
            discard_thread_key(
                getattr(self, "_position_suppressed", set()),
                thread.board_url, thread.dat_name)

    def _sync_thread_tab_title(self, thread: Thread, view) -> None:
        """取得で分かったスレタイをタブ／分離窓の表示へ反映する。

        ドロップ・アドレス指定等でタイトル無しに開いたタブは
        「スレッド」のまま残り、重複タブ・分離窓も古い名前の
        ままになるため、描画のたびに実タイトルへ寄せる。
        """
        if thread is None or view is None or not thread.title:
            return
        # 別タブ抽出タブは「[抽出: 語] タイトル」で分かるように
        # し、描画のたびの同期で通常タイトルへ戻さない
        from .findquery import extract_tab_title
        state_for = getattr(self, "_view_extract_state", None)
        state = state_for(view) if state_for is not None else None
        display = extract_tab_title(thread.title, state)
        ref_state_for = getattr(
            self, "_view_ref_tree_state", None)
        ref_state = ref_state_for(view) \
            if ref_state_for is not None else None
        if ref_state is not None:
            display = f"[返信ツリー: >>{ref_state[2]}] {display}"
        group_of = getattr(self, "_group_of", None)
        group = group_of(view) if group_of is not None else None
        if group is not None:
            index = group.indexOf(view)
            if index >= 0:
                if group.tabText(index) != display[:24]:
                    group.setTabText(index, display[:24])
                group.setTabToolTip(index, display)
            return
        for window in getattr(self, "detached_windows", []):
            if getattr(window, "view", None) is view:
                window.title = display[:24]
                window.setWindowTitle(display)
                return

    # --- 起動時復元 ---
    def _restore_session(self) -> None:
        if not self.settings.restore_session:
            # 状態は記録し続けるが、次回開く設定がオフなら開かない
            # （旧実装は保存だけ止めて復元していた）
            return
        session = Session.load(self.config_dir / "session.dat")
        if not session.boards and not session.tabs:
            if session.skipped:
                self.statusBar().showMessage(
                    f"前回の状態のうち{session.skipped}件は"
                    "壊れていたため復元できませんでした")
            return
        self._restoring_session = True
        try:
            self._restore_board_tabs(session)
            detached = self._restore_thread_tabs(session)
        finally:
            self._restoring_session = False
        notes = []
        if session.boards:
            notes.append(f"板{len(session.boards)}件")
        if session.tabs:
            notes.append(f"スレ{len(session.tabs)}件")
        message = "前回の状態を復元しました（" + "・".join(notes) + "）"
        if detached:
            message += f"（分離中だった{detached}件はタブで復元）"
        if session.skipped:
            message += (f"（壊れていた{session.skipped}件は"
                        "復元できませんでした）")
        self.statusBar().showMessage(message)
        self._schedule_session_save()

    def _restore_board_tabs(self, session: Session) -> None:
        """板タブを並び順に復元し、選択中だった板を開く。

        非選択の板はタブだけ作って取得しない（起動直後に全板の
        subject を取りに行って固まらないように。タブを選んだ
        時点で通常通り取得する）。タブ追加で currentChanged が
        走って非選択の板まで取得しないよう信号を止める。
        """
        from PySide6.QtWidgets import QWidget
        active = None
        self.board_tabs.blockSignals(True)
        try:
            for i, item in enumerate(session.boards):
                # 板一覧キャッシュ側の Board（カテゴリ付き）を
                # カテゴリ無しの新規 Board で上書きしない。
                # 上書きするとログフォルダが外部板側へずれ、
                # ローカルログ・subjectキャッシュを見失う。
                # 既に開いている板・登録済みの板をそのまま使う
                board = next(
                    (b for b in self.open_boards
                     if b.url == item["url"]), None)
                if board is None:
                    board = self.board_registry.get(item["url"])
                if board is None:
                    board = Board(
                        name=item["name"], url=item["url"],
                        category=item.get("category", ""))
                    if board.category not in (
                            "外部コマンド", "過去ログ"):
                        # 仮想板を実板として登録しない
                        self.board_registry[board.url] = board
                if i == session.active_board:
                    active = board
                if board.url in [b.url for b in self.open_boards]:
                    continue
                self.open_boards.append(board)
                index = self.board_tabs.addTab(QWidget(), board.name)
                self.board_tabs.setTabToolTip(
                    index, f"{board.name}\n{board.url}")
        finally:
            self.board_tabs.blockSignals(False)
        if active is not None:
            # load_board が選択・一覧取得を行う（タブは作成済み
            # なので並び順は保存順のまま）
            self.load_board(active)

    def _restore_thread_tabs(self, session: Session) -> int:
        """スレタブを復元する。分離中だった件数を返す。

        タブ枠だけ先に作る: 表示中タブ（分割両側の選択中）だけ
        即時ロードし、非表示タブはタイトル・未読状態・復元
        メタデータだけでタブバーを成立させ、.dat 読み込み・
        スキンHTML構築・サムネイル・位置復元はクリックされて
        初めて行う（_ensure_lazy_tab_loaded）。
        """
        views: list = []
        threads: list = []
        seen: set[tuple[str, str]] = set()
        detached = 0
        eager = eager_tab_indices(session.tabs,
                                  session.active_tabs)
        for index, item in enumerate(session.tabs):
            thread = Thread(board_url=item["board_url"],
                            dat_name=item["dat_name"],
                            title=item["title"])
            key = (thread.board_url, thread.dat_name)
            lazy = index not in eager
            if key in seen:
                # 重複タブとして復元する（遅延分は本文を写さない）
                view = self.open_thread_new_tab(
                    thread, activate=not lazy, lazy=lazy)
                # 重複側の実Thread（dup）を控える
                thread = next(
                    (t for t, v in self.tabs.values()
                     if v is view), thread)
            else:
                seen.add(key)
                view = self.open_tab(thread, activate=False)
                if lazy and view is not None and not (
                        thread.res_list or thread.notice):
                    # 未読込の文言は出さない（表示時に読み込み、
                    # 取得中はステータスバーで知らせる）。既に
                    # 内容のあるタブ（スタートアップお気に入り等で
                    # 先に開いていたもの）は遅延扱いに戻さない
                    view._lazy_pending = True
            views.append(view)
            threads.append(thread)
            if item["group"] == -1:
                detached += 1
        # 分割ビュー側のタブを移す
        group1 = [i for i, item in enumerate(session.tabs)
                  if item["group"] == 1 and views[i] is not None]
        if group1 and getattr(self, "thread_tabs_b", None) is None:
            from PySide6.QtCore import Qt
            # 保存された向きで復元する（上下分割が左右に
            # 戻らないように）。ペインは動かさない約束どおり
            # move_current=False のまま
            orientation = Qt.Orientation.Vertical \
                if session.split_orientation == "vertical" \
                else Qt.Orientation.Horizontal
            self.split_view(orientation, move_current=False)
        if group1 and self.thread_tabs_b is not None:
            for i in group1:
                view = views[i]
                src = self._group_of(view)
                if src is None or src is self.thread_tabs_b:
                    continue
                title = src.tabText(src.indexOf(view))
                src.removeTab(src.indexOf(view))
                index = self.thread_tabs_b.addTab(view, title)
                self.thread_tabs_b.setTabToolTip(
                    index, session.tabs[i]["title"] or title)
        # 選択中タブを戻す（load_thread の前面化で最後に開いた
        # タブが選択中になっているため）。空側の畳み込みより
        # 先に当てることで、畳んでも選択が保たれる
        groups = [self.thread_tabs, self.thread_tabs_b]
        for group_index, group in enumerate(groups):
            if group is None or group.count() == 0:
                continue
            active = session.active_tabs[group_index] \
                if group_index < len(session.active_tabs) else -1
            if 0 <= active < len(views) and views[active] is not None \
                    and group.indexOf(views[active]) >= 0:
                group.setCurrentWidget(views[active])
        # 操作対象も先に寄せる（畳み込み時の選択保持が
        # 操作対象側の現在タブを見るため）
        restored_active = groups[session.active_group] \
            if session.active_group < len(groups) else None
        if restored_active is not None and restored_active.count():
            self.active_group = restored_active
        # 全タブが分割側だった等の旧セッションでは片側が空の
        # まま残るので畳む（ペイン配置は動かさない）
        collapse = getattr(self, "_collapse_empty_split", None)
        if collapse is not None:
            collapse()
        if getattr(self, "thread_tabs_b", None) is not None:
            # 境界比率を当てる。レイアウト確定前は sizes が
            # 仮の値なので、イベントループへ回してから当てる
            def _apply_split_ratio(ratio=session.split_ratio):
                if getattr(self, "thread_tabs_b", None) is None:
                    return
                sizes = self.thread_splitter.sizes()
                total = sum(sizes)
                if len(sizes) == 2 and total > 0:
                    first = max(1, min(total - 1,
                                       round(total * ratio)))
                    self.thread_splitter.setSizes(
                        [first, total - first])
            QTimer.singleShot(0, _apply_split_ratio)
        groups = [self.thread_tabs, self.thread_tabs_b]
        active_group = groups[session.active_group] \
            if session.active_group < len(groups) else None
        if active_group is None or not active_group.count():
            # 畳み込みで分割側が消えた場合はメイン側が対象
            active_group = self.thread_tabs \
                if self.thread_tabs.count() else None
        if active_group is not None and active_group.count():
            self.active_group = active_group
            self.on_thread_tab_changed(active_group.currentIndex())
        # 表示中タブだけ即時ロードする。同じスレの重複が両側で
        # 表示中でも取得は1回（もう一方は取得完了時の重複同期で
        # 描く）。遅延タブはここでは一切触らない
        loaded_keys: set[tuple[str, str]] = set()
        for index in sorted(eager):
            if index >= len(threads):
                continue
            thread = threads[index]
            key = (thread.board_url, thread.dat_name)
            if key in loaded_keys:
                continue
            loaded_keys.add(key)
            self.load_thread(thread, activate=False)
        self.apply_multi_row_tabs()
        self.refresh_tab_colors()
        return detached
