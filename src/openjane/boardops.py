"""板一覧・スレ一覧まわり（MainWindowミックスイン）。"""

from __future__ import annotations


from PySide6.QtCore import (
    QItemSelectionModel,
    QSignalBlocker,
    Qt,
    QTimer,
)
from PySide6.QtWidgets import (
    QDialog,
    QMessageBox,
    QPlainTextEdit,
    QTableWidgetItem,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .asyncutil import _fail_reason, run_async
from .dat import (
    decode,
    parse_bbsmenu,
    parse_relocation,
    parse_setting_txt,
    parse_subject,
)
from .favorites import Favorite
from .list_order import (DISPLAY_ROW_LIMIT, current_then_past,
                         display_limit_note, has_fetched_unread,
                         limit_for_display, list_row_order,
                         past_log_date_key)
from .listcolumns import (COL_MOMENTUM, ListMetaStore, format_epoch,
                          is_new_mark, momentum_highlighted,
                          sanitize_momentum_color,
                          sanitize_momentum_threshold)
from .loglayout import BoardLog, find_board_folder
from .model import Board, Thread, resolve_board
from .net import fetch
from .pastlog import is_past_board, real_board_url

BBSMENU_URL = "https://menu.5ch.io/bbsmenu.html"


class _SortItem(QTableWidgetItem):
    """数値列を数値で並べ替えるセル（UserRole+1 に比較値）。

    同値のときは元の行順（UserRole+2）で決める。Qt の並べ替えは
    安定とは限らないので、同値が多い新着0・勢い同値などで
    押すたび順序がばらつくのを防ぐ。
    """

    def __lt__(self, other):
        mine = self.data(Qt.ItemDataRole.UserRole + 1)
        theirs = other.data(Qt.ItemDataRole.UserRole + 1)
        if mine is not None and theirs is not None:
            if mine != theirs:
                return mine < theirs
        elif self.text() != other.text():
            return self.text() < other.text()
        my_tie = self.data(Qt.ItemDataRole.UserRole + 2)
        their_tie = other.data(Qt.ItemDataRole.UserRole + 2)
        if my_tie is not None and their_tie is not None:
            return my_tie < their_tie
        return False


class BoardOpsMixin:

    # --- セッション・板一覧キャッシュ ---
    def _load_board_cache(self) -> None:
        boards, custom = self.brd_store.load()
        self.custom_categories = custom
        if not boards:
            boards = self.bbsmenu_store.load_boards()
        if boards:
            self._fill_board_tree(boards)

    def _open_startup_favorites(self) -> None:
        """お気に入りの「スタートアップ/」配下を起動時に開く（Jane FAQ）。

        起動を軽くするため、スレはタブ枠だけ作って最後の1件
        （表示されるタブ）だけ即時ロードし、残りは表示時に
        読み込む遅延タブにする。板は従来どおり開く（非選択の
        板タブは選んだ時点で取得される）。
        """
        favs = [fav for fav in self.favorites.items
                if fav.name.startswith("スタートアップ/")]
        thread_favs = [fav for fav in favs if fav.kind != "board"]
        for fav in favs:
            if fav.kind == "board":
                self.load_board(Board(name=fav.name.split("/", 1)[1],
                                      url=fav.board_url))
            else:
                thread = Thread(
                    board_url=fav.board_url, dat_name=fav.dat_name,
                    title=fav.name.split("/", 1)[1])
                if fav is thread_favs[-1]:
                    self.load_thread(thread)
                else:
                    view = self.open_tab(thread, activate=False)
                    if view is not None and not (
                            thread.res_list or thread.notice):
                        view._lazy_pending = True
                        view.setPlainText(
                            "未読込のタブです。"
                            "このタブを表示すると読み込みます。")

    def reload_bbsmenu(self) -> None:
        self.statusBar().showMessage("板一覧を取得中…")
        self._fetch_bbsmenu()

    def _fetch_bbsmenu(self) -> None:
        ims = self.bbsmenu_store.last_modified()
        epoch = getattr(self, "_log_clean_epoch", 0)
        run_async(self,
                  lambda: fetch(BBSMENU_URL, if_modified_since=ims,
                                proxy=self.settings.proxy_url),
                  lambda r: self.on_bbsmenu(r, epoch=epoch))

    # --- 板一覧 ---
    def on_bbsmenu(self, result, epoch: int | None = None) -> None:
        if epoch is not None and epoch != getattr(
                self, "_log_clean_epoch", 0):
            # datログ一括削除前に始めた取得。完了で bbsmenu や
            # 外部板登録を書き戻さない
            return
        if result.status == 304:
            self.refresh_favorites_tree()
            self.refresh_external_tree()
            self.statusBar().showMessage("板一覧は最新です（304）")
            return
        if result.status != 200:
            self.refresh_favorites_tree()
            self.refresh_external_tree()
            self.statusBar().showMessage(
                f"板一覧の取得に失敗（{_fail_reason(result)}）。"
                "bbsmenu.dat を表示しています")
            return
        boards = parse_bbsmenu(result.body)
        self.bbsmenu_store.save(result.body, result.last_modified)
        # ユーザー追加カテゴリ（外部板等）は更新で消さない
        custom_boards, _ = self.brd_store.load()
        kept = [b for b in custom_boards
                if b.category in self.custom_categories]
        self.brd_store.save(kept + boards, self.custom_categories)
        self._fill_board_tree(kept + boards)
        self.statusBar().showMessage(f"板 {len(boards)} 件")

    def _resolve_board(self, board: Board) -> Board:
        """カテゴリ無しの仮Boardで既知の板を上書きしない。

        お気に入り・アドレスバー・ドロップ・スタートアップ
        経由でも、登録済み／開いている板のカテゴリ・正式名を
        保つ（ログフォルダが外部板側へずれないように）。
        """
        # 外部板も候補に含める（含めないと再起動後、お気に入り
        # 経由の仮Boardでログフォルダが板名違いにずれる）
        external = getattr(
            getattr(self, "external_boards", None), "boards", [])
        return resolve_board(board, [
            self.board_registry.get(board.url),
            *getattr(self, "open_boards", []),
            *(external or []),
            self.current_board])

    def board_log(self, board_url: str) -> BoardLog:
        board = self.board_registry.get(board_url)
        if board is None or not board.category:
            # 登録側がカテゴリ無しの仮Boardでも、開いている
            # 板タブ側にカテゴリがあればそちらでフォルダを決める
            external = getattr(
                getattr(self, "external_boards", None),
                "boards", [])
            board = resolve_board(
                board or Board(name="", url=board_url),
                [*getattr(self, "open_boards", []),
                 *(external or []),
                 self.current_board])
        category = board.category if board else ""
        name = board.name if board else ""
        # 既存Janeのログフォルダ指定ではカテゴリ名違い等で
        # 正規の場所が空のことがある。指定フォルダ内の実配置を
        # 探し、結果は板ごとに覚える（毎回カテゴリを列挙しない）
        cache = getattr(self, "_board_folder_cache", None)
        if not isinstance(cache, dict):
            cache = self._board_folder_cache = {}
        cache_key = (str(self.log_dir), board_url, category, name)
        folder = cache.get(cache_key)
        if folder is None:
            folder = find_board_folder(
                self.log_dir, category, name, board_url)
            cache[cache_key] = folder
        return BoardLog(folder, board_name=name, board_url=board_url)

    def _fill_board_tree(self, boards: list[Board]) -> None:
        for b in boards:
            self.board_registry[b.url] = b
        self.board_tree.clear()
        cats: dict[str, QTreeWidgetItem] = {}
        for board in boards:
            cat = cats.get(board.category)
            if cat is None:
                cat = QTreeWidgetItem([board.category or "その他"])
                cats[board.category] = cat
                self.board_tree.addTopLevelItem(cat)
            item = QTreeWidgetItem([board.name])
            item.setData(0, 0x0100, board)  # Qt.UserRole
            cat.addChild(item)
        self.refresh_favorites_tree()
        self.refresh_external_tree()
        # 板一覧を作り直しても検索の絞り込みと件数を保つ
        apply_search = getattr(self, "apply_board_search", None)
        if apply_search is not None:
            apply_search()

    def on_board_chosen(self, item: QTreeWidgetItem, _col: int) -> None:
        data = item.data(0, 0x0100)
        if isinstance(data, Board):
            # 2ペイン時は右側をスレ一覧へ寄せる（Jane式）
            self.show_pane_right_side("list")
            self.load_board(data)
        elif isinstance(data, Favorite):
            # スレお気に入りでは data.name はスレタイ。板名として
            # 使うとログフォルダ・セッションの板名がスレタイに
            # 化けるので、既知の板（カテゴリ・正式名）へ寄せる
            board = self._resolve_board(Board(
                name=data.name if data.kind == "board" else "",
                url=data.board_url))
            if not board.name:
                board = Board(
                    name=data.board_url.rstrip("/").rsplit("/", 1)[-1],
                    url=data.board_url, category=board.category)
            self.current_board = board
            self.board_registry[board.url] = board
            if data.kind == "thread":
                self.show_pane_right_side("review")
                self.load_thread(Thread(board_url=data.board_url,
                                        dat_name=data.dat_name,
                                        title=data.name))
            else:
                self.show_pane_right_side("list")
                self.load_board(board)

    def open_board_url(self) -> None:
        """アドレスバー／URLジャンプの入力を開く。

        スレURLを板として扱わないよう、判別は urlinput に任せる
        （read.cgi・dat形式のスレ判定が板判定より先）。
        読み込めない入力は理由をステータスバーに出す。
        """
        from .urlinput import parse_url_input
        target = parse_url_input(self.url_edit.text())
        if target.kind == "thread":
            if target.has_res_spec:
                # レス番付きURLは開いてそのレスへジャンプ
                self.open_res_url_target(target, self.url_edit.text())
                return
            self.show_pane_right_side("review")
            self.url_edit.setText(target.url)
            self.statusBar().showMessage(
                f"スレッドを開きます: {target.url}")
            self.load_thread(Thread(board_url=target.board_url,
                                    dat_name=target.dat_name, title=""))
        elif target.kind == "board":
            self.show_pane_right_side("list")
            self.url_edit.setText(target.board_url)
            self.load_board(Board(name=target.board_key,
                                  url=target.board_url))
        elif target.kind == "external":
            # 画像・ImageViewURLReplace.dat 対象はビューア等へ
            if not self.open_link_url(target.url):
                self.statusBar().showMessage(
                    "板／スレURLではないため外部ブラウザで"
                    f"開きます: {target.url}")
                self.open_external(target.url)
        else:
            self.statusBar().showMessage(
                f"URLを開けません: {target.reason}")

    def open_thread_link(self, url_text: str) -> bool:
        """本文／ポップアップのリンクがスレURLなら内部で開く。

        アドレスバー・ドロップと同じ判別（urlinput）を使うが、
        クリックでは read.cgi／dat 形式のスレURLだけを拾う。
        板URLの形は一般サイトのURL（例: x.com/user/status/…）
        と区別が付かないため、板としては開かず外部ブラウザへ
        任せる。開いたら True（呼び出し側は外部へ流さない）。
        """
        from .urlinput import parse_url_input
        target = parse_url_input(url_text)
        if target.kind != "thread":
            return False
        if target.has_res_spec:
            # レス番付きURLは開いてそのレスへジャンプ
            # （既に開いていればそのタブでジャンプ）
            return self.open_res_url_target(target, url_text)
        self.show_pane_right_side("review")
        self.url_edit.setText(target.url)
        self.statusBar().showMessage(
            f"スレッドを開きます: {target.url}")
        self.load_thread(Thread(board_url=target.board_url,
                                dat_name=target.dat_name, title=""))
        return True

    def close_board_tab(self, index: int) -> bool:
        if not 0 <= index < len(self.open_boards):
            return False
        if self.open_boards[index].url in self.locked_boards:
            self.statusBar().showMessage("ロックされたタブは閉じられません")
            return False
        if 0 <= index < len(self.open_boards):
            closed_url = self.open_boards[index].url
            del self.open_boards[index]
            # 閉じた板の新着点灯・subject スナップショットは捨てる
            # （開き直したときに古い点灯が復活しないように。
            # 開いているスレタブに未読があれば refresh が点け直す）
            getattr(self, "_board_unread", {}).pop(closed_url, None)
            getattr(self, "_board_thread_counts", {}).pop(
                closed_url, None)
            self._board_counts_version = getattr(
                self, "_board_counts_version", 0) + 1
        self.board_tabs.removeTab(index)
        self.refresh_tab_colors()
        schedule = getattr(self, "_schedule_session_save", None)
        if schedule is not None:
            schedule()
        return True

    def on_board_tab_changed(self, index: int) -> None:
        # アクティブ/非アクティブでタブ色が変わる
        self.refresh_tab_colors()
        if 0 <= index < len(self.open_boards):
            board = self.open_boards[index]
            if self.current_board is None or \
                    board.url != self.current_board.url:
                self.load_board(board)
            elif getattr(self, "_thread_list_source",
                         None) != board.url:
                # 現在板でも、お気に入り・ログ一覧等が一覧を
                # 占めているときは板タブ選択で出し直す。
                # 同一板として何もしないと過去ログ走査も
                # 発火せず「読み込まない」ままになる
                self.load_board(board)

    def reload_thread_list(self) -> None:
        if self.current_board is not None:
            # 更新だけでは2ペインの右側を一覧へ寄せない
            # （スレを見ながら更新するとスレ欄が閉じてしまうため。
            # 一覧側を見ているときはそのまま一覧が更新される）
            self.load_board(self.current_board)
        else:
            self.statusBar().showMessage("先に板を開いてください")

    def load_board(self, board: Board) -> None:
        if is_past_board(board):
            # 過去ログタブ。subject.txt は取りに行かず、
            # ローカルdatだけを一覧にする
            self._show_past_log_list(board)
            return
        if board.category == "外部コマンド":
            # $LIST の仮想板。subject.txt は取りに行かず、
            # 抽出条件が残っていればページを取り直す
            loader = getattr(self, "_load_command_list_board", None)
            if loader is not None:
                loader(board)
                return
        # 開いている板・選択中板の変化をセッションへ
        schedule = getattr(self, "_schedule_session_save", None)
        if schedule is not None:
            schedule()
        # アドレスバー・お気に入り・スタートアップ等の仮Boardで
        # カテゴリ・正式名を落とさない（全入口でここを通る）
        board = self._resolve_board(board)
        self.current_board = board
        self.url_edit.setText(board.url)
        self.setWindowTitle(f"OpenJane-Py [{board.name}]")
        # 板タブ（開いた板をタブで保持）
        urls = [b.url for b in self.open_boards]
        if board.url in urls:
            index = urls.index(board.url)
            # 開いている側が仮Boardだったら正式な板へ差し替える
            # （セッション保存・ログフォルダがそちらを見るため）
            self.open_boards[index] = board
            self.board_tabs.setTabText(index, board.name)
            self.board_tabs.setTabToolTip(
                index, f"{board.name}\n{board.url}")
            self.board_tabs.setCurrentIndex(index)
        else:
            self.open_boards.append(board)
            index = self.board_tabs.addTab(QWidget(), board.name)
            self.board_tabs.setTabToolTip(index, f"{board.name}\n{board.url}")
            self.board_tabs.setCurrentIndex(index)
        self.board_registry[board.url] = board
        cached = self.board_log(board.url).load_subject()
        if cached:
            # 板を明示的に開いたので一覧を切り替える
            self._show_subject(board, cached, display=True)
        if board.url in self._loading_boards:
            # タブ切替＋ダブルクリック等で二重取得しない
            note = self._past_status_note(board)
            self.statusBar().showMessage(
                f"{board.name} のスレッド一覧を更新中です"
                + (f"／{note}" if note else ""))
            return
        self._loading_boards.add(board.url)
        self.refresh_tab_colors()
        # キャッシュ表示で出した「過去ログを読み込み中…」や
        # 表示オフ案内を、取得中メッセージで消さない
        note = self._past_status_note(board)
        if not cached and getattr(
                self.settings, "show_past_logs_in_list", False):
            # subject キャッシュが無いと _show_subject が
            # 呼ばれず走査が発火しない。取得完了（304・
            # 失敗含む）で発火させる旨を理由として出す
            note = note or f"{board.name}: 過去ログは一覧取得後に読み込みます"
        self.statusBar().showMessage(
            f"{board.name} のスレッド一覧を取得中…"
            + (f"／{note}" if note else ""))
        ims = (self.subject_modified.get(board.url)
               or self.board_log(board.url).subject_last_modified())
        seq = self._subject_fetch_begin(board.url)
        run_async(self,
                  lambda: fetch(board.subject_url, if_modified_since=ims,
                                proxy=self.settings.proxy_url),
                  lambda r: self.on_subject(board, r, seq),
                  on_error=lambda m: self._board_load_failed(board, m))

    def _subject_fetch_guard(self):
        from .listcolumns import SubjectFetchGuard
        guard = getattr(self, "_subject_guard", None)
        if guard is None:
            guard = self._subject_guard = SubjectFetchGuard()
        return guard

    def _subject_fetch_begin(self, board_url: str) -> int:
        """subject 取得の開始世代を発行する（板更新・巡回・
        次スレ検索で共通）。"""
        return self._subject_fetch_guard().begin()

    def _subject_apply_fresh(self, board_url: str,
                             seq: int | None) -> bool:
        return self._subject_fetch_guard().apply_fresh(
            board_url, seq)

    def _board_load_failed(self, board: Board, message: str) -> None:
        self._loading_boards.discard(board.url)
        self.refresh_tab_colors()
        # 取得失敗でもローカル過去ログは表示できる。走査を
        # 発火させ、理由を最終メッセージへ添える
        note = self._ensure_past_logs(board)
        self.statusBar().showMessage(
            f"{board.name} のスレッド一覧の更新に失敗しました: {message}"
            + (f"／{note}" if note else ""))

    def on_subject(self, board: Board, result,
                   seq: int | None = None) -> None:
        # 移転確認（on_board_top）へ進む場合も一旦解除する。
        # 移転先の取得は load_board が改めてガードを張る
        self._loading_boards.discard(board.url)
        self.refresh_tab_colors()
        if self._subject_fetch_guard().is_stale(seq):
            # datログ一括削除前に始めた取得。移転確認へ進んで
            # subject を取り直したり保存したりしない
            return
        self._note_server_date(result.date)
        if result.status == 304:
            # キャッシュ無し＋304では _show_subject が一度も
            # 呼ばれず過去ログ走査が発火しない。ここで発火
            note = self._ensure_past_logs(board)
            self.statusBar().showMessage(
                "スレッド一覧は更新されていません"
                + (f"／{note}" if note else ""))
            return
        if result.status == 0:
            # 接続失敗は移転ではないので移転確認はしない。
            # ローカル過去ログは取得失敗でも表示できる
            note = self._ensure_past_logs(board)
            self.statusBar().showMessage(
                f"subject.txt の取得に失敗（{_fail_reason(result)}）"
                + (f"／{note}" if note else ""))
            return
        if result.status != 200:
            # 板移転の可能性: 板トップのHTMLに移転先が書いてある（仕様メモ）
            self.statusBar().showMessage(
                f"subject.txt の取得に失敗（{_fail_reason(result)}）。移転を確認中…")
            run_async(self, lambda: fetch(board.url),
                      lambda r: self.on_board_top(board, r),
                      on_error=lambda m: self._board_load_failed(
                          board, m))
            return
        if not parse_subject(result.body):
            # 移転ページ等のHTMLが200で返った場合。キャッシュと
            # If-Modified-Since 用時刻を壊すと、次回304で空一覧
            # のまま戻らなくなるので保存せず失敗として扱う
            note = self._ensure_past_logs(board)
            self.statusBar().showMessage(
                "subject.txt を解析できませんでした"
                "（移転の可能性）。前回の一覧を保持します"
                + (f"／{note}" if note else ""))
            return
        if not self._subject_apply_fresh(board.url, seq):
            # 巡回・次スレ検索の新しい取得が既に反映済み。
            # 古い結果でキャッシュ・増レスを巻き戻さない
            return
        if result.last_modified:
            self.subject_modified[board.url] = result.last_modified
        self.board_log(board.url).save_subject(result.body,
                                               result.last_modified)
        self._fetch_board_files(board, seq=seq)
        count = self._show_subject(board, result.body, fresh=True)
        self._play_sound("L_new")
        # 過去ログ走査中の表示をこの最終メッセージで消さない。
        # 表示オフ案内も毎回添える（1回だけだと上書き後に
        # 理由が一切出ず未発火に見える）
        note = self._past_status_note(board)
        self.statusBar().showMessage(
            f"スレッド {count} 件"
            + (f"／{note}" if note else ""))

    def _fetch_board_files(self, board: Board,
                           seq: int | None = None) -> None:
        """head.txt / SETTING.TXT を取得して保存する（条件付き）。"""
        log = self.board_log(board.url)
        epoch = getattr(self, "_log_clean_epoch", 0)

        def job():
            head = fetch(f"{board.url}head.txt",
                         if_modified_since=log.head_last_modified(),
                         proxy=self.settings.proxy_url)
            setting = fetch(f"{board.url}SETTING.TXT",
                            if_modified_since=log.setting_last_modified(),
                            proxy=self.settings.proxy_url)
            return head, setting

        def done(pair):
            if epoch != getattr(self, "_log_clean_epoch", 0) \
                    or self._subject_fetch_guard().is_stale(seq):
                return  # 一括削除後に head/setting を書き戻さない
            head, setting = pair
            if head.status == 200:
                log.save_head(head.body, head.last_modified)
            if setting.status == 200:
                log.save_setting(setting.body, setting.last_modified)

        run_async(self, job, done)

    def _refresh_thread_list_for_ng(self) -> None:
        """NGThread 変更を現在板の一覧へ即反映する（再取得なし）。"""
        board = getattr(self, "current_board", None)
        if is_past_board(board):
            # 過去ログタブ表示中はNGThread変更をそちらへ反映
            if getattr(self, "_thread_list_source", None) == board.url:
                self._show_past_log_list(board, announce=False)
            return
        cache = getattr(self, "_subject_raw_cache", None) or {}
        raw = cache.get(board.url) if board is not None else None
        if board is not None and raw is None:
            # 設定画面で過去ログをオンにした直後等、subject
            # 生データが無いと何も起きず未発火になる。
            # ディスクのキャッシュから出し直す
            raw = self.board_log(board.url).load_subject() or None
        if board is not None and raw is not None:
            self._show_subject(board, raw)
        elif board is not None and getattr(
                self.settings, "show_past_logs_in_list", False):
            note = self._ensure_past_logs(board)
            if note:
                self.statusBar().showMessage(note)

    def _list_meta_store(self) -> ListMetaStore:
        """増レス・最終書込推定・！の材料（板ごとスナップショット）。"""
        store = getattr(self, "_list_meta", None)
        if store is None:
            store = self._list_meta = ListMetaStore.load(
                self.config_dir / "listmeta.json")
        return store

    def _show_subject(self, board: Board, raw: bytes,
                      fresh: bool = False,
                      display: bool | None = None) -> int:
        """subject.txt の生データをスレッド一覧に表示する。

        fresh=True は新しく取得した subject（板更新・お気に入り
        巡回・次スレ検索）のときだけ。キャッシュ表示やNG反映で
        差分を更新すると増レスが潰れるため、そこでは更新しない。
        display=None（既定）は、その板の一覧を表示中のときだけ
        詰め直す。お気に入り一覧・ログ一覧（source=""）を
        表示中に巡回等の非同期完了で現在板の一覧へ化けさせない。
        板を明示的に開く load_board だけ display=True を渡す。
        """
        # NGThread を消したときに一覧へ戻せるよう生データを保持
        # （表示済み一覧はNGで除かれた後なので材料にならない）
        cache = getattr(self, "_subject_raw_cache", None)
        if not isinstance(cache, dict):
            cache = self._subject_raw_cache = {}
        cache[board.url] = raw
        while len(cache) > 8:
            cache.pop(next(iter(cache)))
        entries = parse_subject(raw)
        # 過去ログ判定はNGで除く前の現行キー全部で行う
        # （NGThreadのローカルdatが過去ログとして復活しない）
        current_keys = {e.dat_name for e in entries}
        if fresh and entries:
            # 増レス・最終書込推定はNGで除く前の全件で比べる
            import time as _time
            store = self._list_meta_store()
            if store.update(board.url,
                            [(e.dat_name, e.res_count)
                             for e in entries],
                            int(_time.time())):
                try:
                    store.save(self.config_dir / "listmeta.json")
                except OSError:
                    pass  # 保存できなくても今回の表示は続ける
        # NGThread: タイトルがNGのスレッドは一覧から除く
        entries = [e for e in entries
                   if not self.ng_filter.is_ng_thread(e.title)]
        threads = [Thread(board_url=board.url, dat_name=e.dat_name,
                          title=e.title, res_count=e.res_count)
                   for e in entries]
        # タブ色用: 開いているスレタブの既知レス数を subject で
        # 更新する（未取得あり/新着ありを板更新で判定できるように。
        # 取得済みレス数より小さくはしない）
        # 重複タブは別Threadオブジェクトなので全枚に当てる
        # （1枚だけ更新するとタブ色・一括クローズ判定が
        # 重複間で食い違う）
        open_by_dat: dict[str, list] = {}
        for open_thread, _view in list(self.tabs.values()):
            if open_thread.board_url == board.url:
                open_by_dat.setdefault(
                    open_thread.dat_name, []).append(open_thread)
        for entry_thread in threads:
            for open_thread in open_by_dat.get(
                    entry_thread.dat_name, ()):
                open_thread.res_count = max(
                    open_thread.res_count or 0,
                    entry_thread.res_count,
                    len(open_thread.res_list))
        # 板タブ色用: subject のレス数を板ごとに保持し、refresh の
        # たびに既読の現在値で新着を再計算できるようにする
        # （スレを読んだ後に板タブの点灯が残らないため）
        if not isinstance(getattr(self, "_board_thread_counts", None),
                          dict):
            self._board_thread_counts = {}
        self._board_thread_counts[board.url] = [
            (t.dat_name, t.res_count) for t in threads]
        self._board_counts_version = getattr(
            self, "_board_counts_version", 0) + 1
        # 板タブ色用: この板に取得済み新着ありスレがあるか
        self._board_unread[board.url] = any(
            has_fetched_unread(
                self.read_state.read_count(board.url, t.dat_name),
                t.res_count)
            for t in threads)
        self.refresh_tab_colors()
        source = getattr(self, "_thread_list_source", None)
        show_list = display if display is not None else (
            source is None or source == board.url)
        if show_list and self.current_board \
                and self.current_board.url == board.url:
            # board_threads は現行スレだけ（新着判定・巡回・
            # 板タブ色の材料に過去ログを混ぜない）
            self.board_threads = threads
            display_threads = threads
            # 過去ログ走査は同期実行しない（10GB級ログで
            # 起動・板切替が固まる）。キャッシュがあれば即
            # 足し、無ければ現行一覧を先に出して走査完了時に
            # 足す。古いキャッシュでも裏で更新される
            past_immediate = None
            show_past = bool(getattr(
                self.settings, "show_past_logs_in_list", False))
            if show_past:
                def _past_ready(past, _board=board):
                    current = getattr(self, "current_board", None)
                    if current is None \
                            or current.url != _board.url \
                            or not getattr(
                                self.settings,
                                "show_past_logs_in_list", False):
                        return
                    if getattr(self, "_thread_list_source",
                               None) != _board.url:
                        # 別のリスト表示中で足せないときも
                        # 無言で捨てず理由を出す
                        self.statusBar().showMessage(
                            f"{_board.name}: 過去ログ "
                            f"{len(past)} 件あります"
                            "（板タブの一覧で表示します）")
                        return
                    self._fill_thread_table(
                        list(self.board_threads) + list(past),
                        preserve_scroll=True, source=_board.url)
                    shown = getattr(
                        self, "_shown_subject_fingerprint", None)
                    if shown is not None and shown[0] == _board.url:
                        self._shown_subject_fingerprint = (
                            _board.url,
                            shown[1][:-1] + ((
                                len(past),
                                past[0].dat_name if past else "",
                                past[-1].dat_name if past else ""),))
                    if past:
                        limit_note = self._display_limit_note()
                        self.statusBar().showMessage(
                            f"{_board.name}: 過去ログ "
                            f"{len(past)} 件を一覧へ足しました"
                            + (f"／{limit_note}"
                               if limit_note else ""))
                    else:
                        folder = self.board_log(_board.url).folder
                        self.statusBar().showMessage(
                            f"{_board.name}: 過去ログはありません"
                            f"（確認先: {folder}）")
                past_immediate = self._request_past_threads(
                    board, current_keys, on_ready=_past_ready)
                if past_immediate is None:
                    # 走査中であることを出す（無表示だと
                    # 「読み込まない」ように見える）
                    self.statusBar().showMessage(
                        f"{board.name}: 過去ログを読み込み中…")
            # 同じ板の再読み込みでは見ている位置を保ち、板切替では
            # 先頭から見せる（ChMate式に新着ありが上位にまとまる）
            same_board = getattr(
                self, "_thread_list_source", None) == board.url
            # キャッシュ表示→取得完了で同じ subject を二度詰め
            # 直さない（600行×12列のセル生成がリロードのたびに
            # 2回走っていた）。材料（生データ・NGThread・既読・
            # 板名・新着上位表示・勢いの時間バケット）が前回と
            # 同じときだけ詰め直しを省く。板名は一覧の「板」列が
            # 引くレジストリ側の名前で見る（板一覧更新で名前が
            # 変わっても古い列が残らないように）。勢いは時刻で
            # 減るので、1時間ごとに詰め直して追随させる
            import hashlib
            import time as time_mod
            registry_board = getattr(
                self, "board_registry", {}).get(board.url)
            fingerprint = (
                hashlib.sha1(raw).digest(),
                registry_board.name if registry_board is not None
                else board.name,
                tuple(r.pattern for r in self.ng_filter.rules
                      if r.kind == "thread"),
                getattr(self.read_state, "version", None),
                bool(getattr(self.settings, "unread_first", False)),
                int(time_mod.time()) // 3600,
                # ！マークの時間設定を変えたら詰め直す
                getattr(self.settings, "new_thread_mark_hours", 24),
                # 過去ログ表示のオン/オフと表示中の過去ログ
                show_past,
                # 19万件のキー列を指紋にしない（件数と両端で足りる。
                # 中身が変われば走査完了側で詰め直される）
                (len(past_immediate),
                 past_immediate[0].dat_name if past_immediate else "",
                 past_immediate[-1].dat_name if past_immediate else "")
                if past_immediate is not None else None,
            )
            shown = getattr(self, "_shown_subject_fingerprint", None)
            if same_board and shown == (board.url, fingerprint):
                return len(entries)
            if past_immediate:
                display_threads = threads + past_immediate
            self._fill_thread_table(
                display_threads, preserve_scroll=same_board,
                source=board.url)
            # 指紋は詰め直しが成功してから保存する。先に保存
            # すると例外時に半端な一覧のまま省略され続ける
            self._shown_subject_fingerprint = (board.url, fingerprint)
        return len(entries)

    def _thread_list_scroll(self) -> tuple[int, int]:
        """スレ一覧のスクロール位置（縦, 横）。"""
        table = self.thread_table
        return (table.verticalScrollBar().value(),
                table.horizontalScrollBar().value())

    def _restore_thread_list_scroll(
            self, pos: tuple[int, int] | None) -> None:
        """覚えたスクロール位置へ戻す（選択行へ飛ばないため）。

        並べ替え・再読み込み・既読反映で選択を復元すると Qt が
        現在行を見える位置へ寄せ、水色の選択行へ表示が飛んで
        しまう。選択自体は保持しつつ、見ている位置は保つ。
        """
        if pos is None:
            return
        table = self.thread_table
        table.verticalScrollBar().setValue(pos[0])
        table.horizontalScrollBar().setValue(pos[1])

    def _selected_table_threads(self) -> list[Thread]:
        """選択中のスレを表示順に返す（隠れた行・重複は除く）。"""
        model = self.thread_table.selectionModel()
        rows = sorted({index.row() for index in model.selectedRows()}) \
            if model is not None else []
        threads: list[Thread] = []
        seen: set[tuple[str, str]] = set()
        for row in rows:
            if self.thread_table.isRowHidden(row):
                continue
            thread = self._table_thread(row)
            if thread is None:
                continue
            key = (thread.board_url, thread.dat_name)
            if key not in seen:
                seen.add(key)
                threads.append(thread)
        return threads

    def _remember_thread_selection(self, *_args) -> None:
        """並べ替え前に選択中のスレ全部を覚える（行番号は変わる）。"""
        row = self.thread_table.currentRow()
        current = self._table_thread(row) if row >= 0 else None
        self._sort_selection = (
            self._selected_table_threads(), current,
            self.thread_table.currentColumn(),
            self._thread_list_scroll())

    def _find_thread_row(self, thread) -> int:
        """同じスレ（板URL+キー）の表示中の行。無ければ -1。"""
        if thread is None:
            return -1
        matches = []
        for row in range(self.thread_table.rowCount()):
            item = self.thread_table.item(row, 1)
            cand = item.data(0x0100) if item is not None else None
            if isinstance(cand, Thread) and \
                    cand.board_url == thread.board_url and \
                    cand.dat_name == thread.dat_name:
                matches.append((row, cand))
        if not matches:
            return -1
        # 同じキーが複数ある場合（ログ一覧等）はタイトル一致を優先
        row = next((r for r, cand in matches
                    if cand is thread or cand.title == thread.title),
                   matches[0][0])
        return -1 if self.thread_table.isRowHidden(row) else row

    def _restore_thread_selections(self, threads, current=None,
                                   column: int = 1,
                                   scroll: bool = False) -> bool:
        """選択全部と現在行をスレ基準で戻す。隠れた行は選ばない。

        1件でも戻せたら True。現在行のスレが居なければ、
        戻せた選択の先頭を現在行にする。既定では選択行へ
        スクロールしない（再読み込み・ソート・新着上位の適用で
        水色の選択行へ表示が飛ぶのを防ぐ）。scroll=True は
        意図的にその行を見せたい場面だけ使う。
        """
        col = column if 0 <= column < self.thread_table.columnCount() \
            else 1
        rows = []
        seen_rows: set[int] = set()
        for thread in threads or []:
            row = self._find_thread_row(thread)
            if row >= 0 and row not in seen_rows:
                seen_rows.add(row)
                rows.append(row)
        current_row = self._find_thread_row(current)
        if not rows and current_row < 0:
            return False
        pos = None if scroll else self._thread_list_scroll()
        self.thread_table.clearSelection()
        model = self.thread_table.selectionModel()
        flags = (QItemSelectionModel.SelectionFlag.Select
                 | QItemSelectionModel.SelectionFlag.Rows)
        for row in rows:
            if model is not None:
                model.select(
                    self.thread_table.model().index(row, 0), flags)
        if current_row < 0:
            current_row = rows[0]
        # NoUpdate で複数選択を潰さず現在行だけ移す
        self.thread_table.setCurrentCell(
            current_row, col,
            QItemSelectionModel.SelectionFlag.NoUpdate)
        item = self.thread_table.item(current_row, 1)
        if item is not None and scroll:
            self.thread_table.scrollToItem(item)
        else:
            # setCurrentCell が現在行へ寄せた分を戻す
            self._restore_thread_list_scroll(pos)
        return True

    def _restore_thread_selection(self, thread, column: int = 1) -> bool:
        """同じスレ（板URL+キー）の行へ選択を戻す。隠れた行は選ばない。"""
        return self._restore_thread_selections(
            [thread] if thread is not None else [], thread, column,
            scroll=False)

    def _on_thread_sort_changed(self, *_args) -> None:
        # 見出しクリックの並べ替えが終わってから後始末する。
        # 隠れた行の状態は行番号に付くので、並べ替えると絞り込みと
        # 食い違う。選択も行番号のままでは別のスレを指してしまう
        QTimer.singleShot(0, self._after_thread_sort)

    def _after_thread_sort(self) -> None:
        # 現在のソート結果を副キーとして保ったまま、新着ありを上へ
        self._apply_unread_first()
        search = getattr(self, "list_search", None)
        if search is not None:
            self._filter_thread_list(search.currentText())
        remembered = getattr(self, "_sort_selection", None)
        self._sort_selection = None
        if remembered is not None:
            threads, current, column, pos = remembered
            if (threads or current is not None) and not \
                    self._restore_thread_selections(
                        threads, current, column, scroll=False):
                # 絞り込みで隠れたスレを選択したままにしない
                self.thread_table.clearSelection()
                self.thread_table.setCurrentCell(-1, -1)
            # ソートで選択行へ飛んだ分も含め、見ていた位置へ戻す
            self._restore_thread_list_scroll(pos)

    def _apply_unread_first(self) -> bool:
        """一覧の最終順を当てる: 現行（新着上位は設定オン時）→過去ログ。

        Jane式に、dat落ち過去ログは現行スレのソートへ混ぜず
        現行一覧の下へ付け、日付の新しい順に固定する。現行
        グループ内では現在の並び（番号/勢い等のソート結果）を
        保ち、新着上位オン時はその中で安定分割する。行の移動は
        セルごと行うので番号表示・タイトル等の対応は崩れない。
        既にこの順なら何もしない（選択を無駄に壊さない）。
        呼び出し側で絞り込み・選択復元・行色の当て直しを行うこと。
        """
        table = self.thread_table
        past_flags = []
        unread_flags = []
        date_keys = []
        for row in range(table.rowCount()):
            item = table.item(row, 1)
            thread = item.data(0x0100) if item is not None else None
            past_flags.append(bool(
                getattr(thread, "past_log", False)))
            unread_flags.append(bool(item is not None and item.data(
                Qt.ItemDataRole.UserRole + 3)))
            date_keys.append(past_log_date_key(
                getattr(thread, "dat_name", "")))
        order = list_row_order(
            past_flags, unread_flags, date_keys,
            bool(getattr(self.settings, "unread_first", False)))
        if order == list(range(len(past_flags))):
            return False
        # 移動中に並べ替えが割り込むと行が壊れるので止める。
        # ただし setSortingEnabled(True) は現在のソート列で即座に
        # 並べ直して分割を打ち消すため、再有効化の間だけソート
        # インジケータを -1（並べ替えなし）に退避して戻す。
        # 退避は行を動かす前に行う（途中で例外が出ても、finally の
        # 再有効化が半端に移動した行を再ソートしないため）。
        # インジケータ変更で後始末が二重に走らないよう信号も止める
        header = table.horizontalHeader()
        section = header.sortIndicatorSection()
        sort_order = header.sortIndicatorOrder()
        sorting = table.isSortingEnabled()
        with QSignalBlocker(header):
            table.setSortingEnabled(False)
            header.setSortIndicator(-1, sort_order)
            try:
                rows = []
                for row in range(table.rowCount()):
                    rows.append((table.isRowHidden(row),
                                 [table.takeItem(row, col)
                                  for col in range(table.columnCount())]))
                for new_row, old_row in enumerate(order):
                    hidden, items = rows[old_row]
                    for col, item in enumerate(items):
                        if item is not None:
                            table.setItem(new_row, col, item)
                    table.setRowHidden(new_row, hidden)
            finally:
                table.setSortingEnabled(sorting)
                header.setSortIndicator(section, sort_order)
        return True

    def set_unread_first(self, on: bool) -> None:
        """表示→取得済み新着スレを上位に並べる（即反映・保存）。"""
        self.settings.unread_first = bool(on)
        action = getattr(self, "unread_first_action", None)
        if action is not None:
            action.setChecked(self.settings.unread_first)
        self.settings.save(self.config_dir / "config.json")
        selected = self._selected_table_threads()
        row = self.thread_table.currentRow()
        current = self._table_thread(row) if row >= 0 else None
        column = self.thread_table.currentColumn()
        pos = self._thread_list_scroll()
        if self.settings.unread_first:
            self._apply_unread_first()
        else:
            # オフに戻したら現在のソートだけの並びへ戻す
            header = self.thread_table.horizontalHeader()
            self.thread_table.sortItems(
                header.sortIndicatorSection(),
                header.sortIndicatorOrder())
            # ソートで過去ログが現行へ混ざらないよう下へ戻す
            self._apply_unread_first()
        search = getattr(self, "list_search", None)
        if search is not None:
            self._filter_thread_list(search.currentText())
        else:
            self._refresh_thread_row_colors()
        if (selected or current is not None) and not \
                self._restore_thread_selections(
                    selected, current, column, scroll=False):
            self.thread_table.clearSelection()
            self.thread_table.setCurrentCell(-1, -1)
        self._restore_thread_list_scroll(pos)
        self.statusBar().showMessage(
            "取得済み新着スレを上位に並べます"
            if self.settings.unread_first else
            "取得済み新着スレの上位表示を解除しました")

    def _sync_thread_list_row(self, thread) -> bool:
        """既読が変わったスレの一覧行をその場で最新にする。

        スレを開く／新着チェック／過去ログ取得で既読が進んだ後や
        「未読として閉じる」で既読を消した後、一覧を再読み込みする
        まで取得・新着列と上位表示の判定が古いままだと、読み終わった
        スレが上位グループに残り続ける。該当行（お気に入り一覧の
        重複行含む）のレス・取得・新着・勢いと新着判定を当て直し、
        上位表示がオンなら現在のソート→分割の順で並べ直す。
        オフのときは並びを変えない（従来どおり）。一覧に居なければ
        何もしない。選択はスレ基準で戻し、一覧はスクロールさせない。
        """
        if thread is None or not thread.board_url or not thread.dat_name:
            return False
        table = getattr(self, "thread_table", None)
        if table is None:
            return False
        rows = []
        for row in range(table.rowCount()):
            item = table.item(row, 1)
            cand = item.data(0x0100) if item is not None else None
            if isinstance(cand, Thread) and \
                    cand.board_url == thread.board_url and \
                    cand.dat_name == thread.dat_name:
                rows.append((row, cand))
        if not rows:
            return False
        read = self.read_state.read_count(thread.board_url,
                                          thread.dat_name)
        selected = self._selected_table_threads()
        current_row = table.currentRow()
        current = self._table_thread(current_row) \
            if current_row >= 0 else None
        column = table.currentColumn()
        pos = self._thread_list_scroll()
        # セル更新で並べ替えが割り込まないよう止める。再有効化で
        # 勝手に再ソートされないようインジケータも退避する
        # （_apply_unread_first と同じ扱い）
        header = table.horizontalHeader()
        section = header.sortIndicatorSection()
        sort_order = header.sortIndicatorOrder()
        sorting = table.isSortingEnabled()
        with QSignalBlocker(header):
            table.setSortingEnabled(False)
            header.setSortIndicator(-1, sort_order)
            try:
                for row, cand in rows:
                    # レス数が分からない経路（未読として閉じる等）では
                    # 一覧に出ているレス数をそのまま使う
                    res_item = table.item(row, 2)
                    known = res_item.data(
                        Qt.ItemDataRole.UserRole + 1) \
                        if res_item is not None else None
                    res_count = thread.res_count or known or 0
                    if res_count:
                        cand.res_count = res_count
                    unread = max(0, res_count - read) if read else 0
                    # 過去ログ行は新着扱いしない（上位表示・太字へ
                    # 混ぜない。未読として閉じても同様）
                    fetched_unread = not getattr(
                        cand, "past_log", False) and \
                        has_fetched_unread(read, res_count)
                    last_fetch = self.read_state.opened_at(
                        thread.board_url, thread.dat_name)
                    values = {2: (str(res_count or ""), res_count or 0),
                              3: (str(read or ""), read or 0),
                              4: (str(unread or ""), unread or 0),
                              9: (format_epoch(last_fetch),
                                  last_fetch)}
                    if res_count and thread.dat_name.isdigit():
                        # 勢いもレス数に連動するので一緒に当て直す
                        import time as time_mod
                        created = int(thread.dat_name)
                        try:
                            time_mod.localtime(created)
                        except (OverflowError, OSError, ValueError):
                            created = 0
                        if created:
                            days = max(
                                (time_mod.time() - created) / 86400, 0.01)
                            ikioi = res_count / days
                            values[6] = (f"{ikioi:.1f}", ikioi)
                    for col in range(table.columnCount()):
                        item = table.item(row, col)
                        if item is None:
                            continue
                        item.setData(Qt.ItemDataRole.UserRole + 3,
                                     fetched_unread)
                        if col in values:
                            text, sort_value = values[col]
                            item.setText(text)
                            item.setData(
                                Qt.ItemDataRole.UserRole + 1, sort_value)
            finally:
                table.setSortingEnabled(sorting)
                header.setSortIndicator(section, sort_order)
        if not getattr(self.settings, "unread_first", False):
            # 並びは変えなくても、新着判定が変わった行の太字・
            # 新着列アクセント色（と絞り込み一致色）は当て直す。
            # 当て直さないと読み終わった行が太字のまま残る
            self._refresh_thread_row_colors()
            return True
        # 読み終わった行が上位グループに残らないよう、現在の
        # ソートだけの並びに戻してから分割し直す（分割だけだと
        # 下位グループ内での位置がソート順に戻らない）
        if section >= 0:
            table.sortItems(section, sort_order)
        self._apply_unread_first()
        search = getattr(self, "list_search", None)
        if search is not None:
            self._filter_thread_list(search.currentText())
        else:
            self._refresh_thread_row_colors()
        if (selected or current is not None) and not \
                self._restore_thread_selections(
                    selected, current, column, scroll=False):
            table.clearSelection()
            table.setCurrentCell(-1, -1)
        self._restore_thread_list_scroll(pos)
        return True

    def _display_limit_note(self) -> str:
        """表示上限で切り取っているときの理由（無ければ空）。"""
        return display_limit_note(
            getattr(self, "_thread_list_display_total", 0),
            getattr(self, "_thread_list_shown_count", 0))

    def _fill_thread_table(self, threads: list[Thread],
                           preserve_scroll: bool = True,
                           source: str | None = None,
                           _full: bool = True) -> None:
        # 一覧の中身が変わったら古いホイール端数を混ぜない
        self.thread_table._wheel_scroll_remainder = 0.0
        if _full:
            # 全件は絞り込み検索用に保持する。セルを作るのは
            # 表示上限まで（19万行×12列で固まらないため）
            self._thread_list_all = list(threads)
            self._thread_list_filtered_query = None
        display = threads
        search = getattr(self, "list_search", None)
        query = search.currentText() if search is not None else ""
        if _full and query.strip() \
                and len(threads) > DISPLAY_ROW_LIMIT:
            # 絞り込み中は表示上限の外も含め全件から探して出す
            matcher = self._find_matcher(query)
            if not matcher.error:
                display = [t for t in threads
                           if matcher.matches(t.title)]
                self._thread_list_filtered_query = query
        # 詰める間は再描画を止める（セル差し替えで描画が
        # 何度も走らないように。例外でも必ず戻す）
        self.thread_table.setUpdatesEnabled(False)
        try:
            self._fill_thread_table_rows(
                display, preserve_scroll=preserve_scroll,
                source=source)
        finally:
            self.thread_table.setUpdatesEnabled(True)

    def _fill_thread_table_rows(self, threads: list[Thread],
                                preserve_scroll: bool = True,
                                source: str | None = None) -> None:
        import time as time_mod
        if source is not None:
            self._thread_list_source = source
        # 再読み込みで選択と見ている位置が消えないよう先に覚える。
        # 板切替・お気に入り/ログ一覧など別のリストでは先頭から
        pos = self._thread_list_scroll() if preserve_scroll else None
        selected = self._selected_table_threads()
        selected_row = self.thread_table.currentRow()
        selected_current = self._table_thread(selected_row) \
            if selected_row >= 0 else None
        selected_col = self.thread_table.currentColumn()
        # Jane式: 過去ログは現行の下へ日付順（新しい順）に付け、
        # 現行のソートへ混ぜない。番号は現行スレだけに振る
        threads = current_then_past(threads)
        self._thread_list_display_total = len(threads)
        threads = limit_for_display(threads)
        self._thread_list_shown_count = len(threads)
        current_number = 0
        # 並べ替え中にセルが動くと行が壊れるので、詰める間は止める
        self.thread_table.setSortingEnabled(False)
        try:
            self.thread_table.setRowCount(len(threads))
            for row, t in enumerate(threads):
                read = self.read_state.read_count(t.board_url, t.dat_name)
                unread = max(0, t.res_count - read) if read else 0
                # since: スレキー（作成時刻）から、勢い: レス/日
                since_text = ""
                ikioi_text = ""
                created = 0
                ikioi = 0.0
                if t.dat_name.isdigit():
                    created = int(t.dat_name)
                    try:
                        since_text = time_mod.strftime(
                            "%y/%m/%d %H:%M", time_mod.localtime(created))
                    except (OverflowError, OSError, ValueError):
                        # 外部板などキー体系の違う板では桁数の大きい数字が
                        # 来ることがあり、localtime が例外を投げて一覧表示
                        # ごと落ちる。日時として扱えないキーは空欄にする
                        # （検索側 _res_date と同じ扱い）
                        created = 0
                        since_text = ""
                    if created:
                        days = max((time_mod.time() - created) / 86400, 0.01)
                        # 並べ替えは表示用の小数1桁に丸めた値でなく生の値で。
                        # 丸めると 10.04 と 10.01 が同値になって順序が崩れる
                        ikioi = t.res_count / days
                        ikioi_text = f"{ikioi:.1f}"
                # 板名は現在の板だけでなく板レジストリから引く。
                # お気に入り一覧のように複数板が混ざる表示で
                # 「板」列が空になり、並べ替えも効かなかった
                board = getattr(self, "board_registry", {}).get(t.board_url)
                if board is not None:
                    board_name = board.name
                elif self.current_board and \
                        t.board_url == real_board_url(
                            self.current_board.url):
                    board_name = self.current_board.name.removesuffix(
                        "（過去ログ）")
                else:
                    board_name = ""
                past = bool(getattr(t, "past_log", False))
                last_fetch = self.read_state.opened_at(
                    t.board_url, t.dat_name)
                if past:
                    # 過去ログに勢い・増レス・最終書込推定・！は
                    # 付けない（現行スレの材料ではない）。材料の
                    # 取得自体も省く（数万件の過去ログ行で
                    # 捨てるだけの材料を引くと詰め直しが重い）
                    ikioi = 0.0
                    ikioi_text = ""
                    delta = None
                    est = 0
                    new_mark = False
                else:
                    # 増レス・最終書込（推定）・！は前回 subject
                    # との差分材料から。材料が無ければ空欄
                    meta = self._list_meta_store().meta(
                        t.board_url, t.dat_name)
                    delta = meta.get("delta") if meta else None
                    est = meta.get("est", 0) if meta else 0
                    new_mark = is_new_mark(
                        meta, created, int(time_mod.time()),
                        getattr(self.settings,
                                "new_thread_mark_hours", 24))
                # 過去ログも通常行として表示するが、番号は振らない
                title_text = t.title
                if past:
                    number_text = ""
                    number_value = None
                else:
                    current_number += 1
                    number_text = str(current_number)
                    number_value = current_number
                values = [number_text, title_text,
                          str(t.res_count or ""),
                          str(read or ""), str(unread or ""), since_text,
                          ikioi_text, board_name,
                          "" if delta is None else
                          (f"+{delta}" if delta > 0 else str(delta)),
                          format_epoch(last_fetch),
                          format_epoch(est),
                          "！" if new_mark else ""]
                sort_values = [number_value, None, t.res_count or 0, read or 0,
                               unread or 0, created, ikioi, None,
                               -1 if delta is None else delta,
                               last_fetch, est,
                               1 if new_mark else 0]
                # 過去ログは取得済み新着として上位・太字にしない
                fetched_unread = not past and has_fetched_unread(
                    read, t.res_count or 0)
                for col, value in enumerate(values):
                    item = _SortItem(value)
                    # 同値時のタイブレーク用に元の行順を持たせる
                    item.setData(Qt.ItemDataRole.UserRole + 2, row)
                    # 取得済み新着ありか（上位表示の判定。番号表示は
                    # 元の番号のまま、並び替えで振り直さない）
                    item.setData(Qt.ItemDataRole.UserRole + 3, fetched_unread)
                    if sort_values[col] is not None:
                        # 数値列は数値で並ぶよう比較値を保持する
                        # （文字列だと 9 > 10 になる）
                        item.setData(Qt.ItemDataRole.UserRole + 1,
                                     sort_values[col])
                    if col == 1:
                        item.setData(0x0100, t)
                    if col in (0, 2, 3, 4, 6, 8):
                        item.setTextAlignment(
                            Qt.AlignmentFlag.AlignRight
                            | Qt.AlignmentFlag.AlignVCenter)
                    if col == 11:
                        item.setTextAlignment(
                            Qt.AlignmentFlag.AlignCenter
                            | Qt.AlignmentFlag.AlignVCenter)
                    if col == 10 and est:
                        item.setToolTip(
                            "推定値です。レス数の増加を検知した時刻で、"
                            "実際の最終書込時刻ではありません")
                    if col == 8 and delta is not None:
                        item.setToolTip("前回の一覧取得からの増減")
                    if col == 11 and new_mark:
                        item.setToolTip(
                            "新規スレ、または作成から"
                            f"{getattr(self.settings, 'new_thread_mark_hours', 24)}"
                            "時間以内のスレ")
                    self.thread_table.setItem(row, col, item)
        finally:
            # 例外でも並べ替え無効のまま残さない
            self.thread_table.setSortingEnabled(True)
        # 現在のソート（起動時は番号昇順）で並んだ後、新着ありを上へ
        self._apply_unread_first()
        # 列幅は初期化時の固定値＋タイトル列Stretchに任せる。
        # 詰めるたび resizeColumnsToContents() すると全セル走査で
        # 重い上に、ユーザーが調整した列幅も毎回上書きされてしまう
        # 検索欄に文字が残っているのに一覧だけ全件表示に戻る
        # 不整合を避けるため、絞り込みを掛け直す。空の場合も
        # 前回の隠れた行が残らないよう全行表示に戻す
        search = getattr(self, "list_search", None)
        if search is not None and search.currentText() != getattr(
                self, "_thread_list_filtered_query", None):
            self._filter_thread_list(search.currentText())
        else:
            # 全件から絞り込み済みの表示（表示行は全て一致）
            self._refresh_thread_row_colors()
        if (selected or selected_current is not None) and not \
                self._restore_thread_selections(
                    selected, selected_current, selected_col,
                    scroll=False):
            # 選択していたスレが再読み込みで消えた／板切替で居ない／
            # 絞り込みで隠れた場合、行番号に残った選択が別のスレを
            # 指してしまうので外す（ソート後の後始末と同じ扱い）
            self.thread_table.clearSelection()
            self.thread_table.setCurrentCell(-1, -1)
        if pos is not None:
            self._restore_thread_list_scroll(pos)
        else:
            self.thread_table.verticalScrollBar().setValue(0)
            self.thread_table.horizontalScrollBar().setValue(0)

    def _note_server_date(self, date_header: str | None) -> None:
        """応答の Date ヘッダからサーバ時刻とのずれを記録する。"""
        if not date_header:
            return
        import email.utils
        import time as time_mod
        try:
            server_time = email.utils.parsedate_to_datetime(
                date_header).timestamp()
        except (TypeError, ValueError):
            return
        self.server_offset = int(server_time - time_mod.time())

    def server_now(self) -> int:
        """書き込み time 用のサーバ基準時刻（未来にならないよう少し引く）。"""
        import time as time_mod
        return int(time_mod.time()) + self.server_offset - 10

    def on_board_top(self, board: Board, result) -> None:
        new_url = parse_relocation(result.body) if result.status == 200 \
            else None
        if new_url and new_url != board.url:
            self.statusBar().showMessage(
                f"板が移転しています: {board.url} → {new_url}")
            board.url = new_url
            self.subject_modified.pop(new_url, None)
            self.load_board(board)
        else:
            self.statusBar().showMessage(
                "subject.txt を取得できませんでした（移転先も不明）")

    def show_board_info(self) -> None:
        """head.txt（ローカルルール）と SETTING.TXT（板設定）を表示。"""
        if self.current_board is None:
            QMessageBox.information(self, "板情報", "先に板を開いてください")
            return
        board = self.current_board
        if is_past_board(board):
            # 過去ログタブでも看板は実板のもの
            board = self._real_board_for_past(board) or board
        self.statusBar().showMessage(f"{board.name} の板情報を取得中…")

        def job():
            head = fetch(f"{board.url}head.txt")
            setting = fetch(f"{board.url}SETTING.TXT")
            return head, setting

        run_async(self, job, lambda r: self.on_board_info(board, r))

    def on_board_info(self, board: Board, payload) -> None:
        head, setting = payload
        lines = [f"■ {board.name} ({board.url})", ""]
        if setting.status == 200:
            settings = parse_setting_txt(setting.body)
            for key in ("BBS_TITLE", "BBS_MESSAGE_COUNT", "BBS_NAME_COUNT",
                        "BBS_MAIL_COUNT", "BBS_SUBJECT_COUNT",
                        "BBS_LINE_NUMBER", "BBS_UNICODE"):
                if key in settings:
                    lines.append(f"{key} = {settings[key]}")
            lines.append("")
        if head.status == 200:
            import re as _re
            text = _re.sub(r"<[^>]+>", "\n", decode(head.body))
            text = _re.sub(r"\n{3,}", "\n\n", text).strip()
            lines.append("■ ローカルルール (head.txt)")
            lines.append(text[:4000])
        from PySide6.QtWidgets import QPushButton

        from .dialogutil import (make_dialog_resizable,
                                 resize_dialog_clamped)
        dialog = QDialog(self)
        make_dialog_resizable(dialog, minimum=(420, 320))
        dialog.setWindowTitle(f"板情報 — {board.name}")
        resize_dialog_clamped(dialog, [640, 520], minimum=(420, 320))
        view = QPlainTextEdit(dialog)
        view.setReadOnly(True)
        view.setPlainText("\n".join(lines))
        layout = QVBoxLayout(dialog)
        layout.addWidget(view, 1)
        close_button = QPushButton("閉じる", dialog)
        close_button.clicked.connect(dialog.accept)
        layout.addWidget(close_button)
        dialog.exec()

    def _refresh_thread_row_colors(self, query: str | None = None) -> None:
        """スレ一覧の行背景を、見えている順の偶奇で当て直す。

        QSS の alternate-background-color は行番号基準なので、
        絞り込みで隠れた行があると見えている行同士で色が連続して
        しまう。セル背景で表示順基準に当てることで、ソート・
        絞り込み・再読み込みの後も偶奇が保たれる。未指定の行は
        ブラシを外してテーマの偶奇色分けに任せる。表示の優先順位は
        選択行（QSS の ::item:selected とパレット）＞ 絞り込み一致
        タイトル（設定色、未指定はテーマ既定）＞ 勢い着色
        （閾値以上の勢いセルだけ文字色＋太字）＞ 行の偶奇色。
        選択中は選択色で読め、勢い・新着の太字は保たれる。
        絞り込み一致はタイトル列だけなので勢い列とは競合しない。
        お気に入り一覧も同じ表・同じ経路なので同様に効く。

        query 省略時は絞り込み欄の現在値を使う。テーマ切替や
        設定保存（apply_area_styles）・Sキーソートから呼ぶときに
        ハイライトだけ消えて絞り込みと食い違わないようにするため。
        """
        from PySide6.QtGui import QBrush, QColor, QFont

        from .colors import (area_style, list_filter_match_colors,
                             resolved_row_background)
        style = area_style(
            getattr(self.settings, "area_styles", {}), "list")
        filter_bg, filter_fg = list_filter_match_colors(
            style, getattr(self.settings, "theme", "light"))
        if query is None:
            search = getattr(self, "list_search", None)
            query = search.currentText() if search is not None else ""
        matcher = self._find_matcher(query) if query.strip() else None
        # 取得済み新着ありは ChMate 式にタイトル太字＋新着列を
        # アクセント色にして、上位グループでなくても一目で分かる
        # ようにする。行背景・絞り込みハイライト・選択色は従来通り
        theme_name = getattr(self.settings, "theme", "light")
        unread_fg = QBrush(QColor(
            "#f2b8c6" if theme_name == "blackboard"
            else "#ff8a80" if theme_name == "dark" else "#c62828"))
        # 勢い着色（既定オン・10000以上・赤）。判定は表示用の
        # 丸め値でなくセルの比較値（生の勢い）で行う
        momentum_enabled = getattr(
            self.settings, "momentum_highlight_enabled", True) \
            is not False
        momentum_threshold = sanitize_momentum_threshold(getattr(
            self.settings, "momentum_highlight_threshold", 10000))
        momentum_fg = QBrush(QColor(sanitize_momentum_color(getattr(
            self.settings, "momentum_highlight_color", ""))))
        momentum_tip = f"勢い {momentum_threshold} 以上"
        base_font = self.thread_table.font()
        bold_font = QFont(base_font)
        bold_font.setBold(True)
        bold_font.setItalic(base_font.italic())
        plain_font = QFont(base_font)
        plain_font.setBold(base_font.bold())
        plain_font.setItalic(base_font.italic())
        brush_cache: dict[str, QBrush] = {}
        empty_brush = QBrush()
        visible_index = 0
        for row in range(self.thread_table.rowCount()):
            if self.thread_table.isRowHidden(row):
                continue
            # 未指定パリティもテーマ既定で確定色を塗る
            # （空ブラシだと物理行基準の alternate とずれる）
            color = resolved_row_background(
                style, visible_index,
                getattr(self.settings, "theme", "light"))
            visible_index += 1
            brush = brush_cache.get(color)
            if brush is None:
                brush = brush_cache[color] = QBrush(QColor(color))
            title_item = self.thread_table.item(row, 1)
            fetched_unread = bool(title_item is not None
                                  and title_item.data(
                                      Qt.ItemDataRole.UserRole + 3))
            momentum_item = self.thread_table.item(
                row, COL_MOMENTUM)
            momentum_hot = momentum_item is not None and \
                momentum_highlighted(
                    momentum_item.data(
                        Qt.ItemDataRole.UserRole + 1),
                    momentum_enabled, momentum_threshold)
            for col in range(self.thread_table.columnCount()):
                item = self.thread_table.item(row, col)
                if item is None:
                    continue
                if col == 1 and matcher is not None \
                        and matcher.matches(item.text()):
                    # 絞り込み一致色（設定色、未指定はテーマ既定。
                    # 背景だけ指定時は読める文字色を自動で選ぶ）
                    bg = QBrush(QColor(filter_bg))
                    fg = QBrush(QColor(filter_fg))
                else:
                    bg = brush
                    if fetched_unread and col == 4:
                        fg = unread_fg
                    elif momentum_hot and col == COL_MOMENTUM:
                        # 勢い着色。選択中は QSS の選択色が
                        # セル文字色より優先されるので読める
                        fg = momentum_fg
                    else:
                        fg = empty_brush
                # 変わっていないセルは触らない（絞り込みの
                # キー入力ごとに全セルへ当て直すと再描画が重い）
                if item.background() != bg:
                    item.setBackground(bg)
                if item.foreground() != fg:
                    item.setForeground(fg)
                if col in (1, 4, COL_MOMENTUM):
                    # 現在の表フォント基準で太字だけ切り替える
                    # （文字サイズ・種類の設定を凍らせない。
                    # 領域フォント自体が太字ならそれも保つ）
                    font = bold_font if (
                        base_font.bold() or (
                            momentum_hot if col == COL_MOMENTUM
                            else fetched_unread)) else plain_font
                    if item.font() != font:
                        item.setFont(font)
                if col == COL_MOMENTUM:
                    tip = momentum_tip if momentum_hot else ""
                    if item.toolTip() != tip:
                        item.setToolTip(tip)

    # --- 過去ログ検索 ---
    def _filter_thread_list(self, text: str,
                            announce: bool = False) -> None:
        """スレ一覧をタイトルで絞り込み、一致行をハイライトする。

        検索オプション（通常/正規表現/migemo・マルチワード・
        全半角一致）はスレビュー内検索と共有する。不正な正規表現
        のときは理由を表示して絞り込みを掛けない（全件表示）。
        """
        # 表示上限を超える一覧（過去ログ19万件級）は、表示中の
        # 行を隠すのではなく全件から探して詰め直す。表示外の
        # 古いスレも絞り込みで見つかるようにするため
        all_threads = getattr(self, "_thread_list_all", None)
        if all_threads is not None \
                and len(all_threads) > DISPLAY_ROW_LIMIT \
                and text != getattr(
                    self, "_thread_list_filtered_query", None):
            matcher = self._find_matcher(text)
            if matcher.error:
                if announce:
                    self.statusBar().showMessage(matcher.error)
                return
            if text.strip():
                matches = [t for t in all_threads
                           if matcher.matches(t.title)]
            else:
                matches = all_threads
            self._thread_list_filtered_query = text
            self._fill_thread_table(
                matches, preserve_scroll=True,
                source=getattr(self, "_thread_list_source", None),
                _full=False)
            if announce and text.strip():
                limit_note = self._display_limit_note()
                self.statusBar().showMessage(
                    f"スレ一覧絞り込み「{text.strip()}」: "
                    f"{len(matches)} 件"
                    + ("（一致なし）" if not matches else "")
                    + (f"／{limit_note}" if limit_note else ""))
            return
        pos = self._thread_list_scroll()
        matcher = self._find_matcher(text)
        if matcher.error and announce:
            self.statusBar().showMessage(matcher.error)
        visible = 0
        for row in range(self.thread_table.rowCount()):
            item = self.thread_table.item(row, 1)
            title = item.text() if item else ""
            match = not text.strip() or matcher.error \
                or matcher.matches(title)
            self.thread_table.setRowHidden(row, not match)
            visible += 1 if match else 0
        if announce and text.strip() and not matcher.error:
            self.statusBar().showMessage(
                f"スレ一覧絞り込み「{text.strip()}」: {visible} 件"
                + ("（一致なし）" if visible == 0 else ""))
        # 絞り込みで隠れた行の選択だけ外す（見えている複数選択は
        # 残す）。隠れたまま残ると Enter 等が見えないスレを開いて
        # しまう（ソート後・再読み込み後の後始末と同じ扱い）
        model = self.thread_table.selectionModel()
        if model is not None:
            flags = (QItemSelectionModel.SelectionFlag.Deselect
                     | QItemSelectionModel.SelectionFlag.Rows)
            for index in model.selectedRows():
                if self.thread_table.isRowHidden(index.row()):
                    model.select(index, flags)
        current = self.thread_table.currentRow()
        if current >= 0 and self.thread_table.isRowHidden(current):
            remaining = sorted(
                {index.row() for index in model.selectedRows()}
                if model is not None else [])
            if remaining:
                self.thread_table.setCurrentCell(
                    remaining[0], self.thread_table.currentColumn(),
                    QItemSelectionModel.SelectionFlag.NoUpdate)
            else:
                self.thread_table.clearSelection()
                self.thread_table.setCurrentCell(-1, -1)
        # 隠れた行を除いた表示順で偶奇色（と一致ハイライト）を当てる
        self._refresh_thread_row_colors(text)
        # 絞り込み・現在行整理で選択行へ飛ばないよう位置を保つ
        self._restore_thread_list_scroll(pos)
