"""ログ検索ダイアログ — 板選択で横断検索できる。

Jane系「ログから検索」相当: 左に板ツリー（追加候補）、中央に
検索対象リスト、右に簡易選択（アクティブな板／タブで開いて
いる板／お気に入りの板／全取得ログ／アクティブなスレの板）。
検索範囲（本文＋タイトル等）・日付指定・正規表現・履歴は従来
通りで、対象板の絞り込みと併用できる。対象が空のときは
全件検索へ広げず理由を表示する。
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QTextBrowser,
    QPushButton,
    QRadioButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .asyncutil import run_async, run_async_cancellable
from .dialogutil import (guard_wheel_focus,
                         make_dialog_resizable,
                         resize_dialog_clamped)
from .model import Board
from .searchboards import (EMPTY_REASONS, MODE_ALL, MODE_CUSTOM,
                           SIMPLE_MODES, BoardChoice,
                           build_board_panel, dedupe_choices,
                           target_keys)
from .searchperiod import PERIOD_FORMATS, PERIOD_MODES, period_label
from .searchperiod import period_range as _period_range_of

__all__ = ["SearchDialog"]


class SearchDialog(QDialog):
    """ログ検索（datフォルダ内のみ、板選択で横断可）。

    入力するそばから即時検索。演算子: 空白=AND、|=OR、!=NOT、
    "フレーズ"、title:/board:/name:/id: フィールド指定、正規表現切替。
    対象板は簡易選択（アクティブな板／開いている板／お気に入り
    の板／全取得ログ／アクティブなスレの板）か、板ツリーから
    追加／削除して手動で決める。既定は従来通り全取得ログ。
    """

    def __init__(self, parent, window: "object"):
        super().__init__(parent)
        self.window = window
        self.setWindowTitle("ログ検索（datフォルダ内）")
        make_dialog_resizable(self, minimum=(640, 480))
        resize_dialog_clamped(self, [980, 700], minimum=(640, 480))
        # 板選択の状態。_target_choices=None は全取得ログ、
        # 空リストは対象なし（理由表示して検索しない）
        self._board_mode = MODE_ALL
        self._target_choices = None
        # 板ツリー・簡易選択の材料は窓を出した後にワーカースレッド
        # で作る（全板・全ログの走査を表示前にやると窓が出ない）
        self._boards_loading = True
        self._board_tree_ready = False
        self._board_load_generation = 0
        self._board_load_scheduled = False
        self._pending_simple_mode = None
        self._board_load_error = ""
        self._index_start_pending = \
            self._search_mode() != "scan"
        self._last_index_done_at = 0.0
        self._board_rescan_pending = False
        self._search_record_pending = False
        self._defer_search_until_indexed = False
        self._log_choices_cache = None
        self._log_choice_by_url_cache = None
        self._panel_categories = None
        self.query_edit = QComboBox(self)
        self.query_edit.setEditable(True)
        self.query_edit.addItems(window.search_history.items)
        self.query_edit.setCurrentText("")
        self.query_edit.lineEdit().setPlaceholderText(
            "検索語（空白=AND、|=OR、!=NOT、title:〜／"
            "正規表現チェック時は全体が1つの正規表現）")
        self.scope_combo = QComboBox(self)
        self.scope_combo.addItems(["本文＋タイトル", "本文のみ", "タイトルのみ"])
        self.regex_check = QCheckBox("正規表現", self)
        self.case_check = QCheckBox("大文字小文字を区別", self)
        self.count_label = QLabel("", self)
        # 検索エラー・索引エラーの文面はここに出る。報告に
        # 貼れるよう選択・コピーできるようにする。空き容量
        # 不足の文面は長く、折り返さないと窓からはみ出して
        # 読めない／選択できない部分が出る
        self.count_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        self.count_label.setWordWrap(True)
        # 索引更新の進捗は専用欄に出す。検索結果の件数表示へ
        # 上書きすると、更新中に検索するたび結果が消えて見える
        self.index_progress_label = QLabel("", self)
        self.index_progress_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        self.index_progress_label.setWordWrap(True)
        self.index_progress_label.setVisible(False)
        self._index_generation = 0
        # 結果はスレビュー形式（見出し＋本文、改行保持）で出す。
        # 1行リストは改行が潰れて読みにくかった。見出しリンク
        # （hit:<番号>）のクリックでそのレスを開く
        self.results = QTextBrowser(self)
        self.results.setOpenLinks(False)
        self.results.anchorClicked.connect(self._on_result_anchor)
        self._hits: list = []
        self.query_edit.setMinimumWidth(0)
        top = QHBoxLayout()
        top.addWidget(self.query_edit, 1)
        top.addWidget(self.scope_combo)
        top.addWidget(self.regex_check)
        top.addWidget(self.case_check)
        # 時期の絞り込み（年/月/日/期間）
        from PySide6.QtCore import QDate
        from PySide6.QtWidgets import QDateEdit
        self.period_combo = QComboBox(self)
        self.period_combo.addItems(PERIOD_MODES)
        today = QDate.currentDate()
        # 既定は今日。年単位なら今年、月単位なら今月から始まる
        # （1か月前だと年明けに前年を指してしまう）
        self.date_from = QDateEdit(today, self)
        self.date_to = QDateEdit(today, self)
        for edit in (self.date_from, self.date_to):
            edit.setCalendarPopup(True)
            edit.setDisplayFormat("yyyy/MM/dd")
        # 実際に絞る範囲（2025年なら2025/01/01〜2025/12/31）を
        # 入力欄の横に出し、単位と範囲が食い違って見えないように
        self.period_range_label = QLabel("", self)
        self.period_tilde = QLabel("〜", self)
        period_row = QHBoxLayout()
        period_row.addWidget(QLabel("時期:", self))
        period_row.addWidget(self.period_combo)
        period_row.addWidget(self.date_from)
        period_row.addWidget(self.period_tilde)
        period_row.addWidget(self.date_to)
        period_row.addWidget(self.period_range_label)
        period_row.addStretch(1)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addLayout(period_row)
        layout.addWidget(self._build_board_panel())
        layout.addWidget(self.count_label)
        layout.addWidget(self.index_progress_label)
        # 結果だけ伸縮させ、閉じるボタンは下部に固定する
        layout.addWidget(self.results, 1)
        close_button = QPushButton("閉じる", self)
        # Enterは検索確定用。閉じるが既定ボタンになると
        # チェック欄等でEnterを押しただけで閉じてしまう
        close_button.setAutoDefault(False)
        close_button.setDefault(False)
        close_button.clicked.connect(self.accept)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        bottom.addWidget(close_button)
        layout.addLayout(bottom)
        self._search_generation = 0
        self._search_cancel = None
        self._indexing = False
        self._index_pending = False
        self._index_error = ""
        self._choice_cache: dict = {}
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self._run_search)
        # 色・フォント設定（抽出）。メイン側の絞込み欄・検索結果と
        # 同じ領域で、ログ検索ダイアログだけ効かない状態にしない。
        # ダイアログは使い回すので、開き直し時にも当て直す
        # （設定変更前の色・フォントのまま残らないように）
        self._extract_font_color = ""
        self._extract_theme = "light"
        self._apply_extract_style()
        self.query_edit.editTextChanged.connect(
            self._on_query_text_changed)
        # 履歴は入力途中の部分文字列で汚さないよう、Enter確定時だけ記録
        self.query_edit.lineEdit().returnPressed.connect(
            self._record_history_and_search)
        self.regex_check.toggled.connect(lambda _c: self._timer.start())
        self.scope_combo.currentIndexChanged.connect(
            lambda _i: self._timer.start())
        self.case_check.toggled.connect(lambda _c: self._timer.start())
        self.period_combo.currentIndexChanged.connect(
            lambda _i: (self._sync_period_edits(),
                        self._timer.start()))
        self._sync_period_edits()
        self.date_from.dateChanged.connect(
            lambda _d: (self._sync_period_label(),
                        self._timer.start()))
        self.date_to.dateChanged.connect(
            lambda _d: (self._sync_period_label(),
                        self._timer.start()))
        # 前回開いたときの板選択を引き継ぐ（無ければ全取得ログ）
        saved = getattr(window, "_search_board_selection", None)
        if isinstance(saved, tuple) and len(saved) == 2:
            mode, choices = saved
            if mode == MODE_CUSTOM:
                self._set_targets(list(choices), MODE_CUSTOM)
                self._schedule_board_load()
            elif mode in dict(SIMPLE_MODES):
                self._apply_simple_mode(mode)
            else:
                self._apply_simple_mode(MODE_ALL)
        else:
            self._apply_simple_mode(MODE_ALL)
        # 差分インデックスの更新は板一覧の読み込み後（窓が出て
        # から）。表示前に全板走査と索引走査を重ねない
        guard_wheel_focus(self)
        self._executed_query = ""
        self._last_search_query = ""
        self._query_cleared_after_search = False

    def _set_index_progress(self, text: str) -> None:
        label = getattr(self, "index_progress_label", None)
        if label is None:
            return
        label.setText(text)
        label.setVisible(bool(text))

    def _search_mode(self) -> str:
        from .searchmode import log_search_mode
        return log_search_mode(
            getattr(self.window, "settings", None))

    def _scan_mode_note(self) -> str:
        return ("走査方式（索引なし）で検索します。"
                "索引の容量はゼロで構築待ちはありませんが、"
                "検索のたびにdatを走査します")

    def _start_indexing(self) -> None:
        # 索引失敗を無言にしない（古い索引のまま0件に見える）。
        # 完了したら現在の条件で検索し直す。実行中に開き直した
        # 分は完了後にもう一度だけ回す（並行させてロック待ちの
        # 山にしない）
        if self._search_mode() == "scan":
            # 走査方式は索引を作らない。進捗欄に方式を出し、
            # 検索は待たせない
            self._index_start_pending = False
            self._index_pending = False
            self._defer_search_until_indexed = False
            self._set_index_progress(self._scan_mode_note())
            self._maybe_board_rescan()
            return
        if getattr(self, "_indexing", False):
            self._index_pending = True
            return
        self._index_start_pending = False
        self._indexing = True
        self._index_error = ""
        self._index_generation = \
            getattr(self, "_index_generation", 0) + 1
        generation = self._index_generation
        self._set_index_progress(
            "索引を更新中… 走査を開始しています")

        def on_progress(event) -> None:
            if generation != self._index_generation:
                return  # 前回の更新の遅れた通知は出さない
            from .search import format_index_progress
            self._set_index_progress(format_index_progress(event))

        def done(changed) -> None:
            import time
            self._indexing = False
            self._last_index_done_at = time.monotonic()
            errors = getattr(
                self.window.searcher, "last_index_errors", [])
            if errors:
                self._index_error = (
                    f"索引できないdatが{len(errors)}件あります"
                    f"（{errors[0]}）")
            # 終わったことが分かるよう、更新件数を残す
            # （開き直し・次の更新で消える）。旧形式の索引を
            # 捨てて作り直した場合は、その案内も1回だけ添える
            notice = getattr(
                self.window.searcher, "migration_notice", "")
            if notice:
                self.window.searcher.migration_notice = ""
                notice = f"{notice}。"
            if changed:
                self._set_index_progress(
                    f"{notice}索引の更新が終わりました"
                    f"（更新 {changed:,}件）")
            else:
                self._set_index_progress(
                    f"{notice}索引の更新が終わりました（更新なし）")
            if not self._index_pending:
                self._defer_search_until_indexed = False
            if self.isVisible():
                self._timer.start()
            if self._index_pending:
                self._index_pending = False
                self._start_indexing()
            else:
                self._maybe_board_rescan()

        def failed(message: str) -> None:
            from .search import format_index_error
            self._indexing = False
            # 理由はコピーできる件数欄へ（進捗欄は畳む）。
            # fullは空き容量・WALの大きさ付きで切り分け可能に
            self._set_index_progress("")
            notice = getattr(
                self.window.searcher, "migration_notice", "")
            if notice:
                self.window.searcher.migration_notice = ""
                notice = f"{notice}。"
            self._index_error = notice + format_index_error(
                message,
                getattr(self.window.searcher, "db_path", None))
            if not self._index_pending:
                self._defer_search_until_indexed = False
            if self.isVisible():
                self._timer.start()
            if self._index_pending:
                self._index_pending = False
                self._start_indexing()
            else:
                self._maybe_board_rescan()

        def work(progress, _is_cancelled):
            # 走査方式で起動した後に索引方式へ切り替えた場合も
            # 索引を作れるよう、方式を明示して渡す
            return self.window.searcher.index_all(
                progress=progress, mode="index")

        run_async_cancellable(
            self, work, done, on_error=failed,
            on_progress=on_progress)

    def refresh_search_mode(self) -> None:
        """設定で検索方式が変わったとき、開いている窓へ反映する。

        走査→索引では索引更新を始めないと「索引がまだ
        ありません」のまま閉じて開き直すまで進まず、索引→
        走査では古い進捗表示が残る。どちらも現在の条件で
        検索し直す（索引側は完了時にもう一度検索する）。
        """
        if self._search_mode() == "scan":
            self._index_start_pending = False
            self._index_pending = False
            self._defer_search_until_indexed = False
            if not getattr(self, "_indexing", False):
                self._set_index_progress(self._scan_mode_note())
        else:
            self._index_start_pending = True
            if self.isVisible() and not getattr(
                    self, "_boards_loading", False):
                self._start_indexing()
        if self.isVisible():
            self._timer.start()

    def _maybe_board_rescan(self) -> None:
        """開き直し時の板一覧の読み直しを、落ち着いてから回す。

        前回の取得済みログ一覧で先に窓と検索を使えるようにし、
        索引更新と競合しないタイミングで実フォルダを読み直す
        （新しく取得した板もここでツリーへ入る）。
        """
        if not getattr(self, "_board_rescan_pending", False):
            return
        if not self.isVisible() or self._boards_loading \
                or getattr(self, "_indexing", False) \
                or self._index_start_pending:
            return
        self._board_rescan_pending = False
        self._log_choices_cache = None
        self._log_choice_by_url_cache = None
        self._schedule_board_load()

    def refresh_on_reopen(self) -> None:
        """閉じてから開き直したときに候補・簡易選択を最新化する。

        手動選択はそのまま残し、簡易選択は現在の板／タブ／
        お気に入りで作り直す。取得済みログの一覧は前回の
        キャッシュで先に出し、実フォルダの読み直しは索引更新の
        後へ回す（開くたび全板フォルダを走査し直すと、窓は
        出ても検索と競合して重く感じる）。索引の差分走査も
        直近30秒以内に終わっていれば省く。
        """
        import time
        self._choice_cache = {}
        self._board_load_error = ""
        self._board_rescan_pending = \
            self._log_choices_cache is not None
        self._index_start_pending = (
            self._search_mode() != "scan" and time.monotonic()
            - getattr(self, "_last_index_done_at", 0.0) >= 30)
        if self._search_mode() == "scan" \
                and not getattr(self, "_indexing", False):
            self._set_index_progress(self._scan_mode_note())
        elif not getattr(self, "_indexing", False):
            if self._index_start_pending:
                self._set_index_progress("")
            else:
                # 省略したことを出さないと、直前に取得した
                # ログが当たらない0件が「一致なし」に見える
                self._set_index_progress(
                    "索引の差分更新は直近の完了から30秒以内の"
                    "ため省略しました（その間に取得したログは、"
                    "30秒後に開き直すと反映されます）")
        # 前回の結果と「上限で打ち切り」表示を、どの対象
        # モードでも開き直しの時点では残さない。簡易選択は
        # 読み込み待ちで消していたが、全取得ログ・手動選択は
        # 再検索が終わるまで前回の表示（閉じている間に上限
        # 設定を変えた場合は古い上限の表示）が残っていた。
        # 閉じる前に走っていた検索の完了もここで捨てる
        self._clear_results()
        # 開き直しは新しい検索として始める（検索後に空にした
        # 前回の語を、欄が空のまま勝手に検索し直さない）
        self._last_search_query = ""
        self._query_cleared_after_search = False
        self.count_label.setText(self._index_note())
        self._apply_extract_style()
        # 走査は窓を出した後にワーカースレッドで。手動選択・
        # 全取得ログは対象が既に決まっているので検索を止めない。
        # 簡易選択だけ、現在の板／タブで作り直すまで検索を待つ
        if self._board_mode == MODE_CUSTOM:
            self._schedule_board_load()
            # 対象は決まっているので、閉じている間に索引が
            # 進んだ分も含めて検索し直す（他のモードは
            # 対象の作り直しで検索が走るが、手動選択は
            # ここで走らせないと前回の結果が残る）
            self._timer.start()
        else:
            self._apply_simple_mode(self._board_mode)

    def _hit_colors(self):
        """結果HTMLの文字色・補助色・名前色（現在の設定から）。

        名前色を緑固定にすると暗いテーマ・暗い抽出背景で
        読めなくなるため、背景の明暗で切り替える。
        """
        from .colors import (_readable_foreground, area_style,
                             sanitize_area_styles,
                             table_theme_defaults)
        settings = getattr(self.window, "settings", None)
        theme = getattr(settings, "theme", "light") \
            if settings is not None else "light"
        extract = area_style(
            sanitize_area_styles(
                getattr(settings, "area_styles", None)),
            "extract") if settings is not None else {}
        background = extract.get("background", "")
        foreground = extract.get("font_color", "")
        if not foreground and background:
            foreground = _readable_foreground(background)
        if not foreground:
            foreground = table_theme_defaults(theme)["foreground"]
        if background:
            dark = _readable_foreground(background) == "#ffffff"
        else:
            dark = theme in ("dark", "blackboard")
        muted = "#a8adb5" if dark else "#5a6068"
        name_color = "#81c995" if dark else "#137333"
        return foreground, muted, name_color

    def _render_results(self) -> None:
        from .searchhits import render_hits_html
        foreground, muted, name_color = self._hit_colors()
        self.results.setHtml(render_hits_html(
            self._hits, getattr(self, "_executed_query", ""),
            foreground=foreground, muted=muted,
            name_color=name_color))

    def _apply_extract_style(self) -> None:
        settings = getattr(self.window, "settings", None)
        if settings is None:
            return
        from .colors import (apply_style_to_widget, area_style,
                             sanitize_area_styles)
        extract = area_style(
            sanitize_area_styles(settings.area_styles), "extract")
        self._extract_font_color = extract.get("font_color", "")
        self._extract_theme = getattr(settings, "theme", "light")
        apply_style_to_widget(self.query_edit, extract, "QComboBox")
        apply_style_to_widget(
            self.results, extract, "QTextBrowser",
            theme=self._extract_theme)
        apply_style_to_widget(self.count_label, extract, "QLabel")
        apply_style_to_widget(
            self.index_progress_label, extract, "QLabel")
        # 表示中の結果も新しい色で描き直す（スクロール位置保持）
        if getattr(self, "_hits", None):
            bar = self.results.verticalScrollBar()
            position = bar.value()
            self._render_results()
            bar.setValue(position)

    # --- 板選択（追加候補ツリー／検索対象／簡易選択） ---
    def _cached_log_choices(self) -> list[BoardChoice]:
        # GUIスレッドでは走査しない。読み込み済みの分だけ返す
        return list(getattr(self, "_log_choices_cache", None) or [])

    def _log_choice_by_url(self) -> dict[str, BoardChoice]:
        cached = getattr(self, "_log_choice_by_url_cache", None)
        if cached is None:
            from .postguard import normalize_board_url
            cached = {}
            for choice in self._cached_log_choices():
                if choice.url:
                    cached.setdefault(
                        normalize_board_url(choice.url), choice)
            self._log_choice_by_url_cache = cached
        return cached

    def _board_panel_snapshot(self) -> dict:
        """ワーカースレッドへ渡す材料（GUI側で写し取るだけ）。

        板オブジェクトは写しを作り、走査中にメイン側で板一覧が
        差し替わっても読み込み側が壊れないようにする。
        """
        from dataclasses import replace

        def copies(boards):
            result = []
            for board in boards or []:
                try:
                    result.append(replace(board))
                except Exception:  # noqa: BLE001 - 写せない板は飛ばす
                    continue
            return result

        def copy(board):
            if board is None:
                return None
            try:
                return replace(board)
            except Exception:  # noqa: BLE001
                return None

        window = self.window
        registry = getattr(window, "board_registry", {}) or {}
        external = getattr(
            getattr(window, "external_boards", None), "boards", [])
        favorites = getattr(window, "favorites", None)
        favorite_boards = [
            Board(name=getattr(fav, "name", "")
                  if getattr(fav, "kind", "") == "board" else "",
                  url=getattr(fav, "board_url", "") or "")
            for fav in (getattr(favorites, "items", []) or [])]
        thread = getattr(window, "current_thread", None)
        return dict(
            log_dir=getattr(window, "log_dir", None),
            config_dir=getattr(window, "config_dir", None),
            registry_boards=copies(list(registry.values())),
            external_boards=copies(external),
            favorite_boards=favorite_boards,
            active_board=copy(getattr(window, "current_board", None)),
            open_boards=copies(getattr(window, "open_boards", [])),
            current_board=copy(getattr(window, "current_board", None)),
            thread_board_url=getattr(thread, "board_url", "") or "")

    def _schedule_board_load(self) -> None:
        # 窓を先に出すため、走査開始はイベントループへ回す。
        # ラジオの toggled＋clicked 等の重複依頼は1回にまとめる。
        # 前回の読み込み失敗の文面はここで捨てる（残すと、後で
        # 手動選択を空にしたときの理由表示に古い失敗が出る）
        self._board_load_error = ""
        if getattr(self, "_index_start_pending", False) \
                and not getattr(self, "_indexing", False):
            self._set_index_progress(
                "索引の更新を待っています"
                "（板一覧の読み込み後に開始します）")
        self._boards_loading = True
        self._set_panel_loading(True)
        if not self._board_tree_ready:
            self._show_board_placeholder("板一覧を読み込み中…")
        if self._board_load_scheduled:
            return
        self._board_load_scheduled = True
        QTimer.singleShot(0, self._start_board_load)

    def _start_board_load(self) -> None:
        self._board_load_scheduled = False
        self._board_load_generation += 1
        generation = self._board_load_generation
        snapshot = self._board_panel_snapshot()
        # 取得済みログの走査は開き直し・ログ削除のときだけ。
        # 簡易選択の切り替えでは前回の走査結果を再利用し、
        # 現在の板／タブ／お気に入りだけ作り直す（切り替えの
        # たびに全ログ走査＋索引更新を回さない）
        cached = getattr(self, "_log_choices_cache", None)
        snapshot["log_choices"] = \
            list(cached) if cached is not None else None
        # キャッシュ無し＝実フォルダを走査し直した分。完了時に
        # 簡易選択の対象もこの材料で作り直すか判断する
        fresh_scan = cached is None

        def done(data) -> None:
            if generation != self._board_load_generation:
                return  # 開き直し等で古くなった読み込みは捨てる
            self._boards_loading = False
            self._board_load_error = ""
            self._log_choices_cache = list(data.log_choices)
            self._log_choice_by_url_cache = None
            # 中身が変わっていなければツリーを作り直さない
            # （選択・展開・絞り込みを保つ）
            if data.categories != getattr(
                    self, "_panel_categories", None) \
                    or not self._board_tree_ready:
                self._fill_board_tree(data.categories)
            self._panel_categories = data.categories
            self._set_panel_loading(False)
            pending = self._pending_simple_mode
            if pending is not None:
                self._apply_simple_mode(pending, panel_data=data)
            elif fresh_scan and self._board_mode not in (
                    MODE_CUSTOM, MODE_ALL):
                # 読み直しで実フォルダが変わっていたら、簡易
                # 選択の対象も新しい材料で作り直す（ツリーだけ
                # 新しくなって、検索は古いフォルダを指したまま
                # 0件になる経路を断つ）。変わっていなければ
                # 検索を回し直さない
                choices = list(data.simple.get(self._board_mode)
                               or [])
                if choices != list(self._target_choices or []) \
                        or self.count_label.text().startswith(
                            "板一覧を読み込めませんでした"):
                    # 後者は読み直しで回復したのに失敗文面が
                    # 残る場合（対象が空のままでも検索し直して
                    # 理由表示へ戻す）
                    self._set_targets(choices, self._board_mode)
            # 索引更新は板一覧の後、開き直し・ログ削除の分だけ。
            # 検索自体は古い索引で先に走っており、完了後に
            # 自動で検索し直す
            if self._index_start_pending:
                self._start_indexing()
            else:
                self._maybe_board_rescan()
            if getattr(self, "_research_after_board_load", False):
                # 走査方式のログ一括削除後。索引完了時の再検索
                # 経路が無いので、板読み直しの完了で検索し直す
                # （全取得ログ・手動選択でも0件表示のまま
                # 残らないように）
                self._research_after_board_load = False
                if self.isVisible():
                    self._timer.start()

        def failed(message: str) -> None:
            if generation != self._board_load_generation:
                return
            self._boards_loading = False
            self._research_after_board_load = False
            self._board_load_error = (
                f"板一覧を読み込めませんでした: {message}")
            self._set_panel_loading(False)
            if not self._board_tree_ready:
                self._show_board_placeholder(self._board_load_error)
            pending = self._pending_simple_mode
            if pending is not None:
                # 対象が決まらないまま全件検索へ広げない。
                # 読み込み中にEnterで確定した分も、失敗した
                # 検索として履歴に残さない（後の無関係な検索で
                # 記録されてしまうため）
                self._pending_simple_mode = None
                self._search_record_pending = False
                self._set_targets([], pending)
                self._timer.stop()
                # 索引更新の失敗（空き容量不足等）を上書きで
                # 消さない
                self.count_label.setText(
                    self._with_index_note(self._board_load_error))
            elif not getattr(self, "_hits", None):
                self.count_label.setText(
                    self._with_index_note(self._board_load_error))
            if self._index_start_pending:
                self._start_indexing()
            else:
                # 読み直し待ちが残っていたらここで回す。回さ
                # ないと古い板一覧キャッシュが残り続け、簡易
                # 選択の切り替えでも古い材料で作り直される
                # （読み直し自体が失敗したら待ちは消えている
                # ので繰り返しにはならない）
                self._maybe_board_rescan()

        run_async(self, lambda: build_board_panel(**snapshot),
                  done, on_error=failed)

    def _invalidate_board_panel(self) -> None:
        """ログ一括削除等で板一覧の材料が古くなったとき。"""
        # 表示中の結果と実行中の検索も捨てる（呼び出し側でも
        # 消しているが、ここ単体でも消した本文が戻らない）
        self._clear_results()
        self._board_load_generation += 1
        self._log_choices_cache = None
        self._log_choice_by_url_cache = None
        self._board_rescan_pending = False
        # 索引が消した分を掃除するまで検索しない（消した本文が
        # 古い索引から結果へ戻らないように）
        # 走査方式は索引が無いので、消した分はそのまま
        # 当たらなくなる（検索を待たせる必要がない）
        self._defer_search_until_indexed = \
            self._search_mode() != "scan"
        self._index_start_pending = \
            self._search_mode() != "scan"
        self._research_after_board_load = \
            self._search_mode() == "scan"
        if not getattr(self, "_indexing", False):
            self._set_index_progress(
                self._scan_mode_note()
                if self._search_mode() == "scan" else "")
        if self.isVisible():
            self._schedule_board_load()
        else:
            # 閉じている間は走査しない。開き直しで読み直す
            self._boards_loading = False
            self._board_tree_ready = False

    def _set_panel_loading(self, loading: bool) -> None:
        # 読み込み中は古いツリー・ラジオを触らせない（対象が
        # 読み込み完了で差し替わるため）。検索語の入力は止めない
        for widget in (getattr(self, "board_tree", None),
                       getattr(self, "board_filter_edit", None),
                       getattr(self, "add_board_button", None),
                       getattr(self, "remove_board_button", None)):
            if widget is not None:
                widget.setEnabled(not loading)
        for radio in getattr(self, "_simple_radios", {}).values():
            radio.setEnabled(not loading)
        if not loading:
            self._sync_board_buttons()

    def _show_board_placeholder(self, text: str) -> None:
        self._board_tree_ready = False
        self.board_tree.clear()
        item = QTreeWidgetItem([text])
        item.setFlags(item.flags()
                      & ~Qt.ItemFlag.ItemIsSelectable
                      & ~Qt.ItemFlag.ItemIsEnabled)
        self.board_tree.addTopLevelItem(item)

    def _build_board_panel(self) -> QWidget:
        panel = QWidget(self)
        row = QHBoxLayout(panel)
        row.setContentsMargins(0, 0, 0, 0)
        # 左: 追加候補（板ツリー）
        left = QVBoxLayout()
        left.addWidget(QLabel("追加候補(S)", panel))
        self.board_filter_edit = QLineEdit(panel)
        self.board_filter_edit.setPlaceholderText("板名で絞り込み")
        self.board_filter_edit.setClearButtonEnabled(True)
        self.board_filter_edit.textChanged.connect(
            lambda _t: self._filter_board_tree())
        left.addWidget(self.board_filter_edit)
        self.board_tree = QTreeWidget(panel)
        self.board_tree.setHeaderHidden(True)
        self.board_tree.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection)
        self.board_tree.itemDoubleClicked.connect(
            self._on_board_tree_double_clicked)
        self.board_tree.itemSelectionChanged.connect(
            self._sync_board_buttons)
        left.addWidget(self.board_tree, 1)
        self.add_board_button = QPushButton("追加(A)", panel)
        self.add_board_button.setAutoDefault(False)
        self.add_board_button.clicked.connect(
            lambda _checked=False: self._add_selected_boards())
        left.addWidget(self.add_board_button)
        row.addLayout(left, 2)
        # 中央: 検索対象リスト
        middle = QVBoxLayout()
        self.target_label = QLabel("検索対象(L)", panel)
        middle.addWidget(self.target_label)
        self.target_list = QListWidget(panel)
        self.target_list.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection)
        self.target_list.itemDoubleClicked.connect(
            lambda _item: self._remove_selected_boards())
        self.target_list.itemSelectionChanged.connect(
            self._sync_board_buttons)
        middle.addWidget(self.target_list, 1)
        self.remove_board_button = QPushButton("削除(D)", panel)
        self.remove_board_button.setAutoDefault(False)
        self.remove_board_button.clicked.connect(
            lambda _checked=False: self._remove_selected_boards())
        middle.addWidget(self.remove_board_button)
        row.addLayout(middle, 2)
        # 右: 簡易選択
        simple_box = QGroupBox("簡易選択", panel)
        simple_layout = QVBoxLayout(simple_box)
        self._simple_group = QButtonGroup(self)
        self._simple_radios: dict[str, QRadioButton] = {}
        for mode, label in SIMPLE_MODES:
            radio = QRadioButton(label, simple_box)
            radio.toggled.connect(
                lambda checked, m=mode: checked
                and self._apply_simple_mode(m))
            # チェック済みラジオの再クリックで現在の板／タブ／
            # お気に入りに合わせて作り直せるようにする
            # （非モーダルで開いたまま状態が変わるため）
            radio.clicked.connect(
                lambda _checked=False, m=mode:
                self._apply_simple_mode(m))
            self._simple_group.addButton(radio)
            self._simple_radios[mode] = radio
            simple_layout.addWidget(radio)
        simple_layout.addStretch(1)
        row.addWidget(simple_box, 1)
        self._show_board_placeholder("板一覧を読み込み中…")
        panel.setMaximumHeight(260)
        return panel

    def _fill_board_tree(self, categories) -> None:
        # 材料はワーカースレッドで作成済み。ここでは表示だけ
        self.board_tree.setUpdatesEnabled(False)
        try:
            self.board_tree.clear()
            for title, choices in categories:
                choices = dedupe_choices(choices)
                if not choices:
                    continue
                cat = QTreeWidgetItem([title])
                for choice in choices:
                    item = QTreeWidgetItem([choice.name])
                    item.setData(0, 0x0100, choice)
                    item.setToolTip(
                        0, choice.url or choice.board_path)
                    cat.addChild(item)
                self.board_tree.addTopLevelItem(cat)
            if self.board_tree.topLevelItemCount() == 0:
                item = QTreeWidgetItem(
                    ["選べる板がありません（板一覧・取得済みログなし）"])
                item.setFlags(item.flags()
                              & ~Qt.ItemFlag.ItemIsSelectable
                              & ~Qt.ItemFlag.ItemIsEnabled)
                self.board_tree.addTopLevelItem(item)
        finally:
            self.board_tree.setUpdatesEnabled(True)
        self._board_tree_ready = True
        self._filter_board_tree()

    def _filter_board_tree(self) -> None:
        query = self.board_filter_edit.text().strip().lower()
        for i in range(self.board_tree.topLevelItemCount()):
            cat = self.board_tree.topLevelItem(i)
            cat_match = bool(query) and query in cat.text(0).lower()
            visible = 0
            for j in range(cat.childCount()):
                item = cat.child(j)
                choice = item.data(0, 0x0100)
                haystack = " ".join([
                    item.text(0),
                    getattr(choice, "category", ""),
                    getattr(choice, "url", ""),
                    getattr(choice, "board_path", "")]).lower()
                show = not query or cat_match or query in haystack
                item.setHidden(not show)
                visible += bool(show)
            cat.setHidden(visible == 0)
            if query and visible:
                cat.setExpanded(True)
        sync = getattr(self, "_sync_board_buttons", None)
        if sync is not None and hasattr(self, "add_board_button"):
            sync()

    def _sync_board_buttons(self) -> None:
        if getattr(self, "_boards_loading", False):
            self.add_board_button.setEnabled(False)
            self.remove_board_button.setEnabled(False)
            return
        self.add_board_button.setEnabled(
            bool(self._selected_tree_choices()))
        self.remove_board_button.setEnabled(
            self._target_choices is not None
            and bool(self.target_list.selectedItems()))

    def _set_targets(self, choices, mode: str) -> None:
        """対象リストを差し替え、表示・保存・再検索まで行う。"""
        # 前の対象で走っていた検索の完了が、新しい対象の
        # 表示へ古い結果・打ち切り表示を戻さないようにする
        # （再検索は下のタイマーで走る）
        self._invalidate_search()
        self._board_mode = mode
        self._target_choices = (None if choices is None
                                else dedupe_choices(choices))
        self._sync_simple_radios(mode)
        selected_keys = {
            item.data(0x0100).key
            for item in self.target_list.selectedItems()
            if isinstance(item.data(0x0100), BoardChoice)}
        self.target_list.clear()
        if self._target_choices is None:
            item = QListWidgetItem("全取得ログ（全板）")
            item.setFlags(item.flags()
                          & ~Qt.ItemFlag.ItemIsSelectable)
            self.target_list.addItem(item)
            self.target_label.setText("検索対象(L): 全取得ログ")
        elif not self._target_choices:
            self.target_label.setText(
                f"検索対象(L): {EMPTY_REASONS.get(mode, '対象なし')}")
        else:
            for choice in self._target_choices:
                item = QListWidgetItem(choice.label)
                item.setData(0x0100, choice)
                item.setToolTip(choice.url or choice.board_path)
                self.target_list.addItem(item)
            self.target_label.setText(
                f"検索対象(L): {len(self._target_choices)}板")
            for i in range(self.target_list.count()):
                item = self.target_list.item(i)
                choice = item.data(0x0100)
                if isinstance(choice, BoardChoice) \
                        and choice.key in selected_keys:
                    item.setSelected(True)
        # 次に開いたときも同じ対象で探せるよう窓側へ覚える
        self.window._search_board_selection = (
            mode, list(self._target_choices or []))
        self._sync_board_buttons()
        timer = getattr(self, "_timer", None)
        if timer is not None:
            timer.start()

    def _sync_simple_radios(self, mode: str) -> None:
        # ラジオのチェック状態をモードへ合わせる（手動選択は
        # どれも選ばれていない状態にする）。setChecked の
        # toggled で _apply_simple_mode が再入しないよう止める
        self._simple_group.setExclusive(False)
        for radio_mode, radio in self._simple_radios.items():
            radio.blockSignals(True)
            radio.setChecked(radio_mode == mode)
            radio.blockSignals(False)
        self._simple_group.setExclusive(True)

    def _apply_simple_mode(self, mode: str, panel_data=None) -> None:
        if panel_data is not None:
            self._pending_simple_mode = None
            self._set_targets(panel_data.simple.get(mode), mode)
            return
        if mode == MODE_ALL:
            # 全取得ログは対象が決まっているので、板一覧の
            # 読み込みを待たずに検索できる
            self._pending_simple_mode = None
            self._set_targets(None, MODE_ALL)
            self._schedule_board_load()
            return
        # 簡易選択は現在の板／タブ／お気に入りで作り直す。
        # 材料がそろうまで検索を待ち、古い対象や全件で探さない。
        # 読み込み中・読み込み失敗時に前回の結果と「上限で
        # 打ち切り」表示が残らないよう、ここで消しておく
        # （設定変更後の開き直しでも古い上限の表示を残さない）
        self._pending_simple_mode = mode
        self._board_mode = mode
        self._sync_simple_radios(mode)
        self.target_label.setText("検索対象(L): 読み込み中…")
        self._clear_results()
        self.count_label.setText(
            "板一覧を読み込み中です"
            "（読み込み後に自動で検索します）")
        self._schedule_board_load()

    def _selected_tree_choices(self) -> list[BoardChoice]:
        choices: list[BoardChoice] = []
        for item in self.board_tree.selectedItems():
            if item.isHidden():
                continue  # フィルタで隠れた選択は混入させない
            choice = item.data(0, 0x0100)
            if isinstance(choice, BoardChoice):
                choices.append(choice)
            else:
                # カテゴリ選択は表示中の子板を全部追加する
                for j in range(item.childCount()):
                    child = item.child(j)
                    if child.isHidden():
                        continue
                    child_choice = child.data(0, 0x0100)
                    if isinstance(child_choice, BoardChoice):
                        choices.append(child_choice)
        return dedupe_choices(choices)

    def _add_selected_boards(self) -> None:
        if getattr(self, "_boards_loading", False):
            return
        picked = self._selected_tree_choices()
        if not picked:
            return
        # 全取得ログから1板足したら、その板だけが対象になる
        base = list(self._target_choices or [])
        if self._board_mode == MODE_CUSTOM and all(
                c.key in {b.key for b in base} for c in picked):
            return  # 既に対象にある板の再追加で作り直さない
        self._set_targets(base + picked, MODE_CUSTOM)

    def _on_board_tree_double_clicked(self, item, _column) -> None:
        if getattr(self, "_boards_loading", False):
            return
        choice = item.data(0, 0x0100)
        if isinstance(choice, BoardChoice):
            base = list(self._target_choices or [])
            self._set_targets(base + [choice], MODE_CUSTOM)
        else:
            self._add_selected_boards()

    def _remove_selected_boards(self) -> None:
        if getattr(self, "_boards_loading", False):
            return
        if self._target_choices is None:
            return
        remove_keys = {
            item.data(0x0100).key
            for item in self.target_list.selectedItems()
            if isinstance(item.data(0x0100), BoardChoice)}
        if not remove_keys:
            return
        self._set_targets(
            [c for c in self._target_choices
             if c.key not in remove_keys], MODE_CUSTOM)

    def _empty_target_reason(self) -> str:
        if self._target_choices is not None \
                and not self._target_choices:
            return EMPTY_REASONS.get(
                self._board_mode, EMPTY_REASONS[MODE_CUSTOM])
        return ""

    def keyPressEvent(self, event) -> None:
        # 検索対象リストでDelete＝削除ボタンと同じ
        if event.key() == Qt.Key.Key_Delete \
                and self.target_list.hasFocus():
            self._remove_selected_boards()
            event.accept()
            return
        super().keyPressEvent(event)

    def _sync_period_edits(self) -> None:
        # 入力欄は単位に合わせる。年単位は年だけ、月単位は
        # 年月だけを選ばせ（日まで選ばされると月単位に
        # 見えない）、使わない欄は隠す。実際に絞る範囲は
        # 横のラベルに出す（2025年→2025/01/01〜2025/12/31）
        from PySide6.QtWidgets import QDateTimeEdit
        mode = self.period_combo.currentText()
        if mode == "期間指定" \
                and self.date_from.date() == self.date_to.date():
            # 同じ日同士の期間から始めない（直近1か月に広げる）
            self.date_from.setDate(self.date_to.date().addMonths(-1))
        self.date_from.setVisible(mode != "全期間")
        self.date_from.setDisplayFormat(
            PERIOD_FORMATS.get(mode, "yyyy/MM/dd"))
        # 年・月単位でカレンダー（日選択）を出すと単位がぼやける
        self.date_from.setCalendarPopup(mode in ("日単位", "期間指定"))
        if mode == "年単位":
            self.date_from.setSelectedSection(
                QDateTimeEdit.Section.YearSection)
        elif mode == "月単位":
            self.date_from.setSelectedSection(
                QDateTimeEdit.Section.MonthSection)
        self.period_tilde.setVisible(mode == "期間指定")
        self.date_to.setVisible(mode == "期間指定")
        self._sync_period_label()

    def _sync_period_label(self) -> None:
        mode = self.period_combo.currentText()
        self.period_range_label.setText(period_label(
            mode,
            self.date_from.date().toPython(),
            self.date_to.date().toPython()))

    def _period_range(self):
        """時期指定 → (date_from, date_to)。全期間は (None, None)。"""
        return _period_range_of(
            self.period_combo.currentText(),
            self.date_from.date().toPython(),
            self.date_to.date().toPython())

    def _index_note(self) -> str:
        """索引の状態（0件が索引未完成なのか分かるように）。"""
        if self._search_mode() == "scan":
            return ""  # 走査方式に索引の状態は無い
        if getattr(self, "_index_error", ""):
            return self._index_error
        if getattr(self, "_indexing", False) \
                or getattr(self, "_index_start_pending", False):
            return "索引を更新中です（完了後に自動で再検索します）"
        return ""

    def _with_index_note(self, text: str) -> str:
        """理由表示に索引の状態を添える（上書きで消さない）。

        対象なし・検索エラーの表示で件数欄を上書きすると、
        索引更新の失敗（空き容量不足等）が消えて、直し方が
        分からないまま0件だけが残る。
        """
        note = self._index_note()
        if not note or note in text:
            return text
        return f"{text}／{note}"

    def _on_query_text_changed(self, _text: str) -> None:
        if not getattr(self, "_clearing_query_box", False):
            # 手で書き換えたら実行済み語の引き継ぎは終わり
            self._query_cleared_after_search = False
        self._timer.start()

    def _run_search(self, record_history: bool = False) -> bool:
        """検索を始めたら True。対象待ち・空語・理由表示は False。"""
        # 検索はワーカースレッドで実行する。GUIスレッドで
        # 同期実行していたため、入力のたびに全レス走査が
        # 走って検索バーへ入れるだけで固まっていた。
        # 入力が進んだ古い検索はキャンセルし、結果も捨てる
        self._search_generation += 1
        generation = self._search_generation
        if self._search_cancel is not None:
            self._search_cancel.set()
            self._search_cancel = None
        if record_history:
            self._search_record_pending = True
        query = self.query_edit.currentText().strip()
        if not query and getattr(
                self, "_query_cleared_after_search", False):
            # 検索後に欄を空にした分は、範囲・時期等の変更でも
            # 実行済みの語で検索し直す（結果だけ消えないように）
            query = getattr(self, "_last_search_query", "")
        if getattr(self, "_pending_simple_mode", None) is not None:
            # 簡易選択の対象がまだ決まっていない。古い対象や
            # 全件で探さず、読み込み完了後に自動で検索する
            self._clear_results()
            self.count_label.setText(
                "板一覧を読み込み中です"
                "（読み込み後に自動で検索します）")
            return False
        if getattr(self, "_defer_search_until_indexed", False) \
                and query:
            self._clear_results()
            self.count_label.setText(self._index_note())
            return False
        # 対象板が空なら全件検索へ広げず理由を出す
        reason = self._empty_target_reason()
        if reason and getattr(self, "_board_load_error", ""):
            reason = self._board_load_error
        if reason:
            self._search_record_pending = False
            self._clear_results()
            self.count_label.setText(self._with_index_note(reason))
            return False
        if not query:
            self._search_record_pending = False
            self._clear_results()
            self.count_label.setText(self._index_note())
            return False
        date_from, date_to = self._period_range()
        if date_from is not None and date_to is not None \
                and date_from > date_to:
            # 逆転した期間は黙って0件にせず理由を出す
            self._search_record_pending = False
            self._clear_results()
            self.count_label.setText(
                "時期の開始日が終了日より後になっています")
            return False
        record_history = record_history or \
            getattr(self, "_search_record_pending", False)
        self._search_record_pending = False
        kwargs = dict(
            regex_mode=self.regex_check.isChecked(),
            case_sensitive=self.case_check.isChecked(),
            date_from=date_from, date_to=date_to,
            scope=("all", "body", "title")[
                self.scope_combo.currentIndex()],
            boards=target_keys(self._target_choices))
        target_count = (None if self._target_choices is None
                        else len(self._target_choices))
        from .searchlimit import log_search_limit
        limit = log_search_limit(
            getattr(self.window, "settings", None))
        # 上限ちょうどで終わったのか、まだ先があるのかを
        # 区別するため1件だけ余分に集める。表示・描画は
        # 上限件数までで、余分な1件は出さない
        kwargs["limit"] = limit + 1
        mode = self._search_mode()
        kwargs["mode"] = mode
        self.count_label.setText("検索中…")

        def work(_progress, is_cancelled):
            searcher = self.window.searcher
            hits = searcher.instant_search(
                query, is_cancelled=is_cancelled, **kwargs)
            # 索引済み件数は0件の理由表示にだけ要る。当たった
            # 検索のたび files／threads を数え直さない
            if not hits and mode == "scan":
                # 0件が「対象datが無い」のか「一致なし」なのか
                # 区別する（読めなかったdat数も添える）
                stats = getattr(
                    searcher, "last_scan_stats", (0, 0))
            elif mode != "scan" and not hits \
                    and hasattr(searcher, "index_stats"):
                stats = searcher.index_stats()
            else:
                stats = (0, 0)
            return hits, stats

        def done(result) -> None:
            if generation != self._search_generation:
                return  # 入力が進んだ古い結果は出さない
            self._search_cancel = None
            hits, stats = result
            self._show_hits(query, hits, stats, target_count,
                            limit=limit, mode=mode)
            if record_history:
                # 完了までに編集された未実行の語ではなく、
                # 実際に検索した語を履歴へ残す
                self.window._record_search_history(query)

        def failed(message: str) -> None:
            if generation != self._search_generation:
                return
            self._search_cancel = None
            # 前の検索結果を残すと、エラー表示の下で古い結果が
            # そのまま開けてしまう（空クエリ時と同じく消す）
            self._clear_results()
            self.count_label.setText(self._with_index_note(
                f"検索エラー: {message}"))

        self._last_search_query = query
        self._search_cancel = run_async_cancellable(
            self, work, done, on_error=failed)
        return True

    def _invalidate_search(self) -> None:
        """実行中の検索を古いものとして捨てる。

        結果を消した後・対象を差し替えた後に、前の条件で
        走っていた検索が完了して前回の結果と「上限で
        打ち切り」表示を戻さないようにする（簡易選択の
        読み込み待ち・読み込み失敗・開き直しで起きていた）。
        """
        self._search_generation = \
            getattr(self, "_search_generation", 0) + 1
        cancel = getattr(self, "_search_cancel", None)
        if cancel is not None:
            cancel.set()
            self._search_cancel = None

    def _clear_results(self) -> None:
        self._invalidate_search()
        self._hits = []
        self._executed_query = ""
        self.results.clear()

    def _show_hits(self, query, hits, stats, target_count,
                   limit=None, mode=None) -> None:
        from .searchlimit import sanitize_log_search_limit
        if limit is None:
            from .searchlimit import log_search_limit
            limit = log_search_limit(
                getattr(self.window, "settings", None))
        limit = sanitize_log_search_limit(limit)
        truncated = len(hits) > limit
        self._executed_query = query
        self._hits = list(hits)[:limit]
        self._render_results()
        self.results.verticalScrollBar().setValue(0)
        # 上限で打ち切られたら、その旨を出す（上限ちょうどで
        # 全件終わった場合は出さない）。0件のときは索引が
        # 空／更新中なのか、本当に一致が無いのかを区別して
        # 出す（索引未完成の0件を「一致なし」と見せるとDBが
        # 切れたように見える）
        shown = len(self._hits)
        limit_note = (f"（上限{limit}件で打ち切り）"
                      if truncated else "")
        if target_count is None:
            text = f"{shown} 件{limit_note}"
        elif hits:
            text = (f"{shown} 件{limit_note}"
                    f"（対象 {target_count}板）")
        else:
            text = f"0 件（対象 {target_count}板に一致なし）"
        indexed = stats[1] if stats else 0
        if mode is None:
            mode = self._search_mode()
        note = self._index_note() if mode != "scan" else ""
        if mode == "scan":
            if not hits:
                scanned, unreadable = (stats or (0, 0))[:2] \
                    if stats else (0, 0)
                if not scanned:
                    text += ("／対象datがありません"
                             "（走査方式・索引なし）")
                elif unreadable:
                    text += (f"／走査{scanned}datに一致なし"
                             f"（読めなかったdat {unreadable}件）"
                             "／走査方式（索引なし）")
                else:
                    text += (f"／走査{scanned}datに一致なし"
                             "／走査方式（索引なし）")
        elif not hits and not indexed and not note:
            note = ("索引がまだありません"
                    "（datを取得済みの板が対象か確認してください）")
        if note:
            text += f"／{note}"
        elif mode != "scan" and not hits:
            text += f"／索引済み{indexed}スレ"
        self.count_label.setText(text)

    def _record_history_and_search(self) -> None:
        # 対象なし・検索エラーの語は履歴に残さない
        # （検索成功のコールバック側で記録する）
        if not self._run_search(record_history=True):
            return
        settings = getattr(self.window, "settings", None)
        if getattr(settings, "clear_search_box_after_search",
                   False) is not True:
            return
        # 検索を始めたら欄だけ空にする。結果は実行済みの語で
        # 残り、範囲・時期等の変更でもその語で検索し直す。
        # 消去で editTextChanged の自動検索が走って結果を
        # 消さないようシグナルを止める
        self._query_cleared_after_search = True
        self._clearing_query_box = True
        try:
            self.query_edit.blockSignals(True)
            try:
                self.query_edit.setCurrentText("")
            finally:
                self.query_edit.blockSignals(False)
        finally:
            self._clearing_query_box = False

    def _on_result_anchor(self, url) -> None:
        text = url.toString() if hasattr(url, "toString") else str(url)
        if not text.startswith("hit:"):
            return
        try:
            index = int(text[4:])
        except ValueError:
            return
        hits = getattr(self, "_hits", [])
        if 0 <= index < len(hits):
            self._open_hit(hits[index])

    def _open_hit(self, hit) -> None:
        # 結果を開いた検索語は確定済みとして履歴へ残す。
        # 結果表示後に編集した未実行の語ではなく、実際に
        # 検索した語を残す
        executed = getattr(self, "_executed_query", "")
        if executed:
            self.window._record_search_history(executed)

        class _Item:
            def data(self, _role):
                return hit

        self.window.on_hit_chosen(_Item())
