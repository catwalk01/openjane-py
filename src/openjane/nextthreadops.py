"""次スレ／前スレ候補検索の実行側（MainWindowミックスイン）。

対象スレの板の subject.txt を条件付き取得し（未取得の板でも
取得してから探す）、タイトル類似度で候補を提示する。
候補一覧から開く／最有力候補を直接開くの2経路。
DAT落ちスレからも探せる（板URL・キー・タイトルだけ使う）。
取得はワーカースレッド、結果の反映は run_async 経由で
必ずGUIスレッドで行う。
"""

from __future__ import annotations

from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel,
                               QListWidget, QListWidgetItem,
                               QMessageBox, QPushButton, QVBoxLayout)

from .asyncutil import _fail_reason, run_async
from .dat import parse_subject
from .dialogutil import make_dialog_resizable, resize_dialog_clamped
from .model import Board, Thread
from .net import fetch
from .nextthread import blocked_reason, find_candidates

_LABELS = {"next": "次スレ", "prev": "前スレ"}


class NextThreadDialog(QDialog):
    """次／前スレ候補の一覧。ダブルクリック／「開く」で選択確定。"""

    def __init__(self, parent, direction: str, source_title: str,
                 candidates):
        super().__init__(parent)
        make_dialog_resizable(self, minimum=(420, 240))
        label = _LABELS[direction]
        self.setWindowTitle(f"{label}候補検索")
        self.candidates = list(candidates)
        head = QLabel(
            f"「{source_title}」の{label}候補"
            f"（{len(self.candidates)}件、類似度順）", self)
        head.setWordWrap(True)
        self.list_widget = QListWidget(self)
        for cand in self.candidates:
            part = f" その{cand.part}" if cand.part else ""
            item = QListWidgetItem(
                f"{cand.title}（{cand.res_count}レス）"
                f"  類似度{round(cand.score * 100)}%{part}")
            item.setToolTip(cand.title)
            self.list_widget.addItem(item)
        if self.candidates:
            self.list_widget.setCurrentRow(0)
        self.list_widget.itemDoubleClicked.connect(
            lambda _item: self.accept())
        open_button = QPushButton("開く", self)
        open_button.setDefault(True)
        open_button.clicked.connect(self.accept)
        close_button = QPushButton("閉じる", self)
        close_button.setAutoDefault(False)
        close_button.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(open_button)
        buttons.addWidget(close_button)
        layout = QVBoxLayout(self)
        layout.addWidget(head)
        layout.addWidget(self.list_widget, 1)
        layout.addLayout(buttons)
        resize_dialog_clamped(self, [640, 420], minimum=(420, 240))
        self.list_widget.setFocus()

    def selected_candidate(self):
        row = self.list_widget.currentRow()
        if 0 <= row < len(self.candidates):
            return self.candidates[row]
        return None


class NextThreadMixin:
    # --- 入口（メニュー／右クリック／ジェスチャ・keyconf共通） ---
    # QAction.triggered(bool) の bool を対象スレとして受け取らない
    # よう、対象は引数なしで _action_thread から解決する
    # （ジェスチャ元＝分割・分離・重複タブのスレが対象になる）。
    def _next_thread_target(self):
        """ジェスチャ／keyconf の対象スレを解決する。

        スレ表示上で描いたジェスチャはそのスレ（分割・分離・
        重複タブ含む）、スレ一覧上なら選択中のスレ、板一覧上
        なら対象なし（表示中の別スレを勝手に探さない）。
        キー割り当てではフォーカスで一覧かどうか判定する。
        """
        context = self._action_context()
        source = context.get("source")
        if source == "board":
            return None
        if context.get("thread") is not None:
            return context["thread"]
        if source == "list" or (source is None
                                and self._list_focused()):
            selected = [t for t in self._selected_table_threads()
                        if t.board_url and t.dat_name]
            if selected:
                return selected[0]
            row = self.thread_table.currentRow()
            if row >= 0 and not self.thread_table.isRowHidden(row):
                return self._table_thread(row)
            return None
        return self._action_thread()

    def next_thread_search_action(self) -> None:
        self.search_next_thread(self._next_thread_target(), "next")

    def open_next_thread_action(self) -> None:
        self.search_next_thread(self._next_thread_target(), "next",
                                open_best=True)

    def prev_thread_search_action(self) -> None:
        self.search_next_thread(self._next_thread_target(), "prev")

    def open_prev_thread_action(self) -> None:
        self.search_next_thread(self._next_thread_target(), "prev",
                                open_best=True)

    def search_next_thread(self, thread, direction: str = "next",
                           open_best: bool = False) -> bool:
        """候補検索を開始したら True。開始できない理由は表示する。"""
        label = _LABELS[direction]
        reason = blocked_reason(thread)
        if reason:
            self.statusBar().showMessage(
                f"{label}候補を検索できません: {reason}")
            return False
        # 対象は開始時点で固定する（取得中にタブを切り替えても
        # 別のスレの候補を出さない。タイトルが後から埋まっても
        # 開始時点のもので探す）
        board_url = thread.board_url
        if not board_url.endswith("/"):
            board_url += "/"
        dat_name = thread.dat_name
        if dat_name.endswith(".dat"):
            dat_name = dat_name[:-4]
        source = Thread(board_url=board_url, dat_name=dat_name,
                        title=thread.title or "")
        board = self._resolve_board(Board(name="", url=source.board_url))
        if not board.name:
            # subject.idb の板名を空で上書きしないよう板キーで代用
            board = Board(
                name=source.board_url.rstrip("/").rsplit("/", 1)[-1],
                url=source.board_url, category=board.category)
        log = self.board_log(source.board_url)
        ims = (self.subject_modified.get(source.board_url)
               or log.subject_last_modified())
        cached = log.load_subject()
        proxy = self.settings.proxy_url
        # 世代番号で、続けて実行した検索の古い結果を捨てる
        self._next_thread_generation = getattr(
            self, "_next_thread_generation", 0) + 1
        generation = self._next_thread_generation
        seq = self._subject_fetch_begin(source.board_url)
        self.statusBar().showMessage(
            f"{label}候補を検索中…（{board.name} のスレ一覧を取得中）")

        def job():
            return fetch(board.subject_url,
                         if_modified_since=ims, proxy=proxy)

        def done(result):
            self._next_thread_done(generation, board, source,
                                   direction, open_best, result,
                                   cached, seq=seq)

        def failed(message):
            self._next_thread_done(generation, board, source,
                                   direction, open_best, None,
                                   cached, error=message, seq=seq)

        run_async(self, job, done, on_error=failed)
        return True

    def _next_thread_done(self, generation, board, source, direction,
                          open_best, result, cached,
                          error: str = "", seq=None) -> None:
        if generation != getattr(self, "_next_thread_generation", 0):
            return  # 新しい検索が始まっている。古い結果は捨てる
        label = _LABELS[direction]
        entries = []
        note = ""
        if error or result is None:
            note = f"スレ一覧の取得に失敗（{error or '不明'}）"
        elif result.status == 200:
            entries = parse_subject(result.body)
            if entries and not self._subject_apply_fresh(
                    board.url, seq):
                # 新しい取得が既に反映済み。古い一覧で候補を
                # 探さず反映済みの新しい一覧を使う（保存・
                # fresh反映もしない）
                raw = (getattr(self, "_subject_raw_cache", None)
                       or {}).get(board.url)
                entries = parse_subject(raw) if raw else entries
            elif entries:
                if result.last_modified:
                    self.subject_modified[board.url] = \
                        result.last_modified
                try:
                    self.board_log(board.url).save_subject(
                        result.body, result.last_modified)
                except OSError:
                    pass  # キャッシュ保存失敗でも検索は続ける
                # 開いている板・タブ側の既知レス数も追随させる
                try:
                    self._show_subject(board, result.body, fresh=True)
                except Exception:  # noqa: BLE001 - 検索は止めない
                    pass
            else:
                # 移転ページ等のHTMLが200で返ると候補なしに
                # 見えてしまうので取得失敗として扱う
                note = ("スレ一覧を解析できませんでした"
                        "（移転の可能性）")
        elif result.status == 304:
            entries = parse_subject(cached) if cached else []
            if entries:
                # 板タブ未読点灯の材料も作る（増レスは更新しない）
                try:
                    self._show_subject(board, cached)
                except Exception:  # noqa: BLE001 - 検索は止めない
                    pass
            if not entries:
                note = "304ですがキャッシュのスレ一覧がありません"
        else:
            note = f"スレ一覧の取得に失敗（{_fail_reason(result)}）"
        if not entries and cached:
            # 取得に失敗してもキャッシュがあればそれで探す
            # （理由は併記して、古い一覧であることを隠さない）
            entries = parse_subject(cached)
            if entries:
                note += "。キャッシュのスレ一覧で検索しました"
        if not entries:
            self.statusBar().showMessage(
                f"{label}候補を検索できませんでした: {note}")
            if not open_best:
                QMessageBox.information(
                    self, f"{label}候補検索",
                    f"{label}候補を検索できませんでした。\n{note}")
            return
        title = source.title
        if not title:
            # タイトル未取得のタブ（復元直後等）は subject の
            # 自分の行から補う。DAT落ちで一覧に無ければ理由表示
            own = next((e for e in entries
                        if e.dat_name == source.dat_name), None)
            title = own.title if own is not None else ""
        if not title:
            message = (f"{label}候補を検索できません: "
                       "スレタイが分かりません"
                       "（一覧に無く、タブにもタイトルがありません）")
            self.statusBar().showMessage(message)
            if not open_best:
                QMessageBox.information(
                    self, f"{label}候補検索", message)
            return
        candidates = find_candidates(title, source.dat_name, entries,
                                     direction=direction)
        if not candidates:
            message = (f"「{title}」の{label}候補は"
                       "見つかりませんでした"
                       f"（{board.name} のスレ一覧{len(entries)}件"
                       "から類似スレなし）")
            if note:
                message += f"。{note}"
            self.statusBar().showMessage(message)
            if not open_best:
                QMessageBox.information(
                    self, f"{label}候補検索", message)
            return
        if open_best:
            best = candidates[0]
            self.statusBar().showMessage(
                f"{label}候補を開きます: {best.title}"
                f"（類似度{round(best.score * 100)}%）"
                + (f"。{note}" if note else ""))
            self._open_next_thread_candidate(source, best)
            return
        if note:
            self.statusBar().showMessage(note)
        dialog = NextThreadDialog(self, direction, title, candidates)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            cand = dialog.selected_candidate()
            if cand is not None:
                self._open_next_thread_candidate(source, cand)

    def _add_next_thread_menu(self, menu, thread) -> None:
        """右クリックメニューへ次／前スレ項目を足す。

        対象は右クリックしたスレで固定する（分割・分離・
        重複タブでも現在タブの別スレを探さない）。
        検索できないスレでは理由付きで無効化する。
        """
        reason = blocked_reason(thread)
        if reason:
            act = menu.addAction(f"次スレ候補検索（{reason}）")
            act.setEnabled(False)
            return
        # lambda の既定引数で対象を束縛する。QAction.triggered
        # (bool) が位置引数に入ると対象が False に化けるため、
        # _checked を先に受ける
        menu.addAction(
            "次スレ候補検索",
            lambda _checked=False, t=thread:
                self.search_next_thread(t, "next"))
        menu.addAction(
            "次スレ候補を開く",
            lambda _checked=False, t=thread:
                self.search_next_thread(t, "next", open_best=True))
        menu.addAction(
            "前スレ候補検索",
            lambda _checked=False, t=thread:
                self.search_next_thread(t, "prev"))
        menu.addAction(
            "前スレ候補を開く",
            lambda _checked=False, t=thread:
                self.search_next_thread(t, "prev", open_best=True))
        start = getattr(self, "start_past_fetch", None)
        if callable(start):
            menu.addAction(
                "前スレをたどって過去ログを取得",
                lambda _checked=False, t=thread:
                    start(t, manual=True))
            if getattr(self, "_past_fetch_state", None) is not None:
                menu.addAction(
                    "過去ログ取得を停止",
                    lambda _checked=False:
                        self.stop_past_fetch("停止しました"))

    def _open_next_thread_candidate(self, source, cand) -> None:
        # 既に開いていればそのタブへ移動（重複タブを作らない）。
        # 2ペイン時は _open_thread_from_list がレビューへ寄せる
        self._open_thread_from_list(Thread(
            board_url=source.board_url, dat_name=cand.dat_name,
            title=cand.title, res_count=cand.res_count))
