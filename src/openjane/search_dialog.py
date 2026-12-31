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
                           SIMPLE_MODES, BoardChoice, choice_for_board,
                           dedupe_choices, log_board_choices,
                           simple_selection, target_keys)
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
        # 貼れるよう選択・コピーできるようにする
        self.count_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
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
        self.query_edit.editTextChanged.connect(lambda _t: self._timer.start())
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
            elif mode in dict(SIMPLE_MODES):
                self._apply_simple_mode(mode)
            else:
                self._apply_simple_mode(MODE_ALL)
        else:
            self._apply_simple_mode(MODE_ALL)
        # 開いた時点で差分インデックスを更新しておく
        guard_wheel_focus(self)
        self._executed_query = ""
        self._start_indexing()

    def _start_indexing(self) -> None:
        # 索引失敗を無言にしない（古い索引のまま0件に見える）。
        # 完了したら現在の条件で検索し直す。実行中に開き直した
        # 分は完了後にもう一度だけ回す（並行させてロック待ちの
        # 山にしない）
        if getattr(self, "_indexing", False):
            self._index_pending = True
            return
        self._indexing = True
        self._index_error = ""

        def done(_n) -> None:
            self._indexing = False
            errors = getattr(
                self.window.searcher, "last_index_errors", [])
            if errors:
                self._index_error = (
                    f"索引できないdatが{len(errors)}件あります"
                    f"（{errors[0]}）")
            self._timer.start()
            if self._index_pending:
                self._index_pending = False
                self._start_indexing()

        def failed(message: str) -> None:
            self._indexing = False
            self._index_error = (
                f"索引の更新に失敗しました: {message}"
                "（古い索引で検索します）")
            self._timer.start()
            if self._index_pending:
                self._index_pending = False
                self._start_indexing()

        run_async(self, self.window.searcher.index_all,
                  done, on_error=failed)

    def refresh_on_reopen(self) -> None:
        """閉じてから開き直したときに候補・簡易選択を最新化する。

        手動選択はそのまま残し、簡易選択は現在の板／タブ／
        お気に入りで作り直す。板ツリーと取得済みログの
        キャッシュも捨てて読み直す。
        """
        self._log_choices_cache = None
        self._log_choice_by_url_cache = None
        self._choice_cache = {}
        self._apply_extract_style()
        self._fill_board_tree()
        if self._board_mode != MODE_CUSTOM:
            self._apply_simple_mode(self._board_mode)
        self._start_indexing()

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
        # 表示中の結果も新しい色で描き直す（スクロール位置保持）
        if getattr(self, "_hits", None):
            bar = self.results.verticalScrollBar()
            position = bar.value()
            self._render_results()
            bar.setValue(position)

    # --- 板選択（追加候補ツリー／検索対象／簡易選択） ---
    def _choice(self, board) -> BoardChoice | None:
        if board is not None and getattr(board, "url", ""):
            cache = getattr(self, "_choice_cache", None)
            if cache is None:
                cache = self._choice_cache = {}
            key = (board.url, getattr(board, "name", ""),
                   getattr(board, "category", ""))
            if key in cache:
                return cache[key]
            result = self._choice_uncached(board)
            cache[key] = result
            return result
        return self._choice_uncached(board)

    def _choice_uncached(self, board) -> BoardChoice | None:
        if board is None or not getattr(board, "url", ""):
            # URLの無い壊れたお気に入り等を幻の板として
            # 対象に入れない（対象なし理由を出す）
            return None
        from .pastlog import is_past_board
        if is_past_board(board):
            # 過去ログタブは実板のログとして検索対象にする
            real = getattr(
                self.window, "_real_board_for_past", None)
            if callable(real):
                board = real(board) or board
        resolve = getattr(self.window, "_resolve_board", None)
        if callable(resolve):
            try:
                board = resolve(board)
            except Exception:  # noqa: BLE001 - 仮Boardのまま使う
                pass
        log_dir = getattr(self.window, "log_dir", None)
        if log_dir is None:
            return BoardChoice(name=board.name, category=board.category,
                               url=board.url)
        choice = choice_for_board(board, log_dir)
        if (log_dir / choice.board_path).is_dir():
            return choice
        # カテゴリ・正式名が欠けた仮Board（お気に入りのスレ等）は
        # 計算フォルダが実在しないことがある。板URLが一致する
        # 取得済みログのフォルダへ寄せる（寄せられないと対象に
        # 入れてもその板のログだけ当たらない）
        from .postguard import normalize_board_url
        log_choice = self._log_choice_by_url().get(
            normalize_board_url(board.url))
        if log_choice is not None:
            return BoardChoice(
                name=board.name or log_choice.name,
                category=log_choice.category, url=board.url,
                board_path=log_choice.board_path)
        return choice

    def _cached_log_choices(self) -> list[BoardChoice]:
        cached = getattr(self, "_log_choices_cache", None)
        if cached is None:
            log_dir = getattr(self.window, "log_dir", None)
            cached = log_board_choices(
                log_dir,
                config_dir=getattr(self.window, "config_dir", None),
            ) if log_dir else []
            self._log_choices_cache = cached
            self._log_choice_by_url_cache = None
        return cached

    def _log_choice_by_url(self) -> dict[str, BoardChoice]:
        # 板一覧の全板×取得済み板の線形走査にしない。
        # http/https・ホスト大小・末尾スラッシュ違いは同一板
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

    def _favorite_choices(self) -> list[BoardChoice]:
        """お気に入りの板（板お気に入り＋スレお気に入りの板）。"""
        favorites = getattr(self.window, "favorites", None)
        items = getattr(favorites, "items", []) or []
        choices = []
        for fav in items:
            board = Board(
                name=fav.name if fav.kind == "board" else "",
                url=fav.board_url)
            choice = self._choice(board)
            if choice is not None:
                choices.append(choice)
        return dedupe_choices(choices)

    def _thread_board_choice(self) -> BoardChoice | None:
        thread = getattr(self.window, "current_thread", None)
        if thread is None or not getattr(thread, "board_url", ""):
            return None
        if thread.board_url.startswith("local://"):
            # ログ検索結果タブは board_path を local:// の後ろに
            # 持つ（同名板・カテゴリ違いを取り違えない）。
            # 板名だけの旧形式は、同名が1つだけのときだけ寄せる
            key = thread.board_url[len("local://"):].strip("/")
            choices = self._cached_log_choices()
            for choice in choices:
                if choice.board_path == key:
                    return choice
            same_name = [c for c in choices if c.name == key]
            return same_name[0] if len(same_name) == 1 else None
        return self._choice(Board(name="", url=thread.board_url))

    def _simple_choices(self, mode: str):
        # 使わないモード分まで計算しない（お気に入り寄せ等が
        # 板ツリー構築のたびに走って開くのが遅くなる）
        from .searchboards import (MODE_ACTIVE, MODE_FAVORITES,
                                   MODE_OPEN, MODE_THREAD_BOARD)
        kwargs = {}
        if mode == MODE_ACTIVE:
            kwargs["active"] = self._choice(
                getattr(self.window, "current_board", None))
        elif mode == MODE_OPEN:
            kwargs["open_boards"] = [
                self._choice(b) for b in
                getattr(self.window, "open_boards", []) or []]
        elif mode == MODE_FAVORITES:
            kwargs["favorite_boards"] = self._favorite_choices()
        elif mode == MODE_THREAD_BOARD:
            kwargs["thread_board"] = self._thread_board_choice()
        return simple_selection(mode, **kwargs)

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
        self._fill_board_tree()
        panel.setMaximumHeight(260)
        return panel

    def _fill_board_tree(self) -> None:
        self.board_tree.clear()
        registry = getattr(self.window, "board_registry", {}) or {}
        known_keys: set[str] = set()

        def add_category(title: str, choices) -> None:
            choices = dedupe_choices(choices)
            if not choices:
                return
            cat = QTreeWidgetItem([title])
            self.board_tree.addTopLevelItem(cat)
            for choice in choices:
                known_keys.add(choice.key)
                item = QTreeWidgetItem([choice.name])
                item.setData(0, 0x0100, choice)
                item.setToolTip(0, choice.url or choice.board_path)
                cat.addChild(item)

        # お気に入りは先頭（Janeの板ツリーと同じ並び）
        add_category("お気に入り", self._favorite_choices())
        categories: dict[str, list[BoardChoice]] = {}
        external = getattr(
            getattr(self.window, "external_boards", None),
            "boards", []) or []
        for board in list(registry.values()) + list(external):
            choice = self._choice(board)
            if choice is not None:
                categories.setdefault(
                    board.category or "その他", []).append(choice)
        for title, choices in categories.items():
            add_category(title, choices)
        # 板一覧に無い取得済みログ（外部板・消えた板）も選べる
        rest = [c for c in self._cached_log_choices()
                if c.key not in known_keys]
        add_category("取得済みログ", rest)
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
        self.add_board_button.setEnabled(
            bool(self._selected_tree_choices()))
        self.remove_board_button.setEnabled(
            self._target_choices is not None
            and bool(self.target_list.selectedItems()))

    def _set_targets(self, choices, mode: str) -> None:
        """対象リストを差し替え、表示・保存・再検索まで行う。"""
        self._board_mode = mode
        self._target_choices = (None if choices is None
                                else dedupe_choices(choices))
        # ラジオのチェック状態をモードへ合わせる（手動選択は
        # どれも選ばれていない状態にする）
        # setChecked の toggled で _apply_simple_mode が再入して
        # 対象を作り直さないよう、反映中はシグナルを止める
        self._simple_group.setExclusive(False)
        for radio_mode, radio in self._simple_radios.items():
            radio.blockSignals(True)
            radio.setChecked(radio_mode == mode)
            radio.blockSignals(False)
        self._simple_group.setExclusive(True)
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

    def _apply_simple_mode(self, mode: str) -> None:
        self._set_targets(self._simple_choices(mode), mode)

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
        choice = item.data(0, 0x0100)
        if isinstance(choice, BoardChoice):
            base = list(self._target_choices or [])
            self._set_targets(base + [choice], MODE_CUSTOM)
        else:
            self._add_selected_boards()

    def _remove_selected_boards(self) -> None:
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
        if getattr(self, "_index_error", ""):
            return self._index_error
        if getattr(self, "_indexing", False):
            return "索引を更新中です（完了後に自動で再検索します）"
        return ""

    def _run_search(self, record_history: bool = False) -> None:
        # 検索はワーカースレッドで実行する。GUIスレッドで
        # 同期実行していたため、入力のたびに全レス走査が
        # 走って検索バーへ入れるだけで固まっていた。
        # 入力が進んだ古い検索はキャンセルし、結果も捨てる
        self._search_generation += 1
        generation = self._search_generation
        if self._search_cancel is not None:
            self._search_cancel.set()
            self._search_cancel = None
        query = self.query_edit.currentText().strip()
        # 対象板が空なら全件検索へ広げず理由を出す
        reason = self._empty_target_reason()
        if reason:
            self._clear_results()
            self.count_label.setText(reason)
            return
        if not query:
            self._clear_results()
            self.count_label.setText(self._index_note())
            return
        date_from, date_to = self._period_range()
        if date_from is not None and date_to is not None \
                and date_from > date_to:
            # 逆転した期間は黙って0件にせず理由を出す
            self._clear_results()
            self.count_label.setText(
                "時期の開始日が終了日より後になっています")
            return
        kwargs = dict(
            regex_mode=self.regex_check.isChecked(),
            case_sensitive=self.case_check.isChecked(),
            date_from=date_from, date_to=date_to,
            scope=("all", "body", "title")[
                self.scope_combo.currentIndex()],
            boards=target_keys(self._target_choices))
        target_count = (None if self._target_choices is None
                        else len(self._target_choices))
        self.count_label.setText("検索中…")

        def work(_progress, is_cancelled):
            searcher = self.window.searcher
            hits = searcher.instant_search(
                query, is_cancelled=is_cancelled, **kwargs)
            stats = searcher.index_stats() \
                if hasattr(searcher, "index_stats") else (0, 0)
            return hits, stats

        def done(result) -> None:
            if generation != self._search_generation:
                return  # 入力が進んだ古い結果は出さない
            self._search_cancel = None
            hits, stats = result
            self._show_hits(query, hits, stats, target_count)
            if record_history:
                self.window._record_search_history(
                    self.query_edit.currentText())

        def failed(message: str) -> None:
            if generation != self._search_generation:
                return
            self._search_cancel = None
            # 前の検索結果を残すと、エラー表示の下で古い結果が
            # そのまま開けてしまう（空クエリ時と同じく消す）
            self._clear_results()
            self.count_label.setText(f"検索エラー: {message}")

        self._search_cancel = run_async_cancellable(
            self, work, done, on_error=failed)

    def _clear_results(self) -> None:
        self._hits = []
        self.results.clear()

    def _show_hits(self, query, hits, stats, target_count) -> None:
        self._executed_query = query
        self._hits = list(hits)
        self._render_results()
        self.results.verticalScrollBar().setValue(0)
        # 上限300件で打ち切られた可能性を正確な件数のように
        # 見せない。0件のときは索引が空／更新中なのか、
        # 本当に一致が無いのかを区別して出す（索引未完成の
        # 0件を「一致なし」と見せるとDBが切れたように見える）
        limit_note = "（上限300件）" if len(hits) >= 300 else ""
        if target_count is None:
            text = f"{len(hits)} 件{limit_note}"
        elif hits:
            text = (f"{len(hits)} 件{limit_note}"
                    f"（対象 {target_count}板）")
        else:
            text = f"0 件（対象 {target_count}板に一致なし）"
        indexed = stats[1] if stats else 0
        note = self._index_note()
        if not hits and not indexed and not note:
            note = ("索引がまだありません"
                    "（datを取得済みの板が対象か確認してください）")
        if note:
            text += f"／{note}"
        elif not hits:
            text += f"／索引済み{indexed}スレ"
        self.count_label.setText(text)

    def _record_history_and_search(self) -> None:
        # 対象なし・検索エラーの語は履歴に残さない
        # （検索成功のコールバック側で記録する）
        self._run_search(record_history=True)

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
