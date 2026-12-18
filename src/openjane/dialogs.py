"""ダイアログ群（検索/スレ表示/画像/NG/分離窓/下書き）。

設定/書き込み/ジェスチャ編集は各モジュールへ分割し、
ここから再エクスポートする。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
)

from .asyncutil import run_async
from .dialogutil import (guard_wheel_focus,
                         make_dialog_resizable,
                         resize_dialog_clamped)
from .ng import NGFilter
from .scroll_anchor import (ScrollAnchor, is_at_bottom,
                            pick_scroll_anchor,
                            resolve_scroll_anchor,
                            scrollbar_range_broken)
from .scrollspeed import (apply_wheel_scroll,
                          sanitize_wheel_scroll_multiplier)
from .skin import resolve_skin_resource

BBSMENU_URL = "https://menu.5ch.io/bbsmenu.html"

# 分割したダイアログの再エクスポート（互換用）
from .gesture_dialog import GestureCanvas, GestureDialog
from .image_viewer import ImageViewerDialog, ImageViewerWidget
from .settings_dialog import SettingsDialog
from .write_dialog import WriteDialog

__all__ = ["DetachedThreadWindow", "DraftDialog",
           "ExternalBoardDialog", "GestureCanvas", "GestureDialog",
           "ImageViewerDialog", "ImageViewerWidget",
           "NGDialog", "NGManagerDialog",
           "SearchDialog", "SettingsDialog", "ThreadView",
           "WriteDialog", "set_window_on_top"]


class SearchDialog(QDialog):
    """ログ検索（datフォルダ内のみ）。

    入力するそばから即時検索。演算子: 空白=AND、|=OR、!=NOT、
    "フレーズ"、title:/board:/name:/id: フィールド指定、正規表現切替。
    """

    def __init__(self, parent, window: "object"):
        super().__init__(parent)
        self.window = window
        self.setWindowTitle("ログ検索（datフォルダ内）")
        make_dialog_resizable(self, minimum=(520, 360))
        resize_dialog_clamped(self, [860, 560], minimum=(520, 360))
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
        self.results = QListWidget(self)
        self.results.itemDoubleClicked.connect(self._open_hit)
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
        self.period_combo.addItems(
            ["全期間", "年単位", "月単位", "日単位", "期間指定"])
        today = QDate.currentDate()
        self.date_from = QDateEdit(today.addMonths(-1), self)
        self.date_to = QDateEdit(today, self)
        for edit in (self.date_from, self.date_to):
            edit.setCalendarPopup(True)
            edit.setDisplayFormat("yyyy/MM/dd")
        period_row = QHBoxLayout()
        period_row.addWidget(QLabel("時期:", self))
        period_row.addWidget(self.period_combo)
        period_row.addWidget(self.date_from)
        period_row.addWidget(QLabel("〜", self))
        period_row.addWidget(self.date_to)
        period_row.addStretch(1)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addLayout(period_row)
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
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self._run_search)
        # 色・フォント設定（抽出）。メイン側の絞込み欄・検索結果と
        # 同じ領域で、ログ検索ダイアログだけ効かない状態にしない
        settings = getattr(window, "settings", None)
        # 結果項目ラベル（項目ウィジェット）へも抽出領域の
        # 文字色を当てるため保持する（暗い背景に暗い文字で
        # 読めなくならないように）
        self._extract_font_color = ""
        self._extract_theme = "light"
        if settings is not None:
            from .colors import apply_style_to_widget, area_style
            extract = area_style(settings.area_styles, "extract")
            self._extract_font_color = extract.get("font_color", "")
            self._extract_theme = getattr(settings, "theme", "light")
            apply_style_to_widget(self.query_edit, extract,
                                  "QComboBox")
            apply_style_to_widget(
                self.results, extract, "QListWidget",
                ("QListWidget::item",),
                theme=getattr(settings, "theme", "light"))
            apply_style_to_widget(self.count_label, extract,
                                  "QLabel")
        self.query_edit.editTextChanged.connect(lambda _t: self._timer.start())
        # 履歴は入力途中の部分文字列で汚さないよう、Enter確定時だけ記録
        self.query_edit.lineEdit().returnPressed.connect(
            self._record_history_and_search)
        self.regex_check.toggled.connect(lambda _c: self._timer.start())
        self.scope_combo.currentIndexChanged.connect(
            lambda _i: self._timer.start())
        self.case_check.toggled.connect(lambda _c: self._timer.start())
        self.period_combo.currentIndexChanged.connect(
            lambda _i: self._timer.start())
        self.date_from.dateChanged.connect(lambda _d: self._timer.start())
        self.date_to.dateChanged.connect(lambda _d: self._timer.start())
        # 開いた時点で差分インデックスを更新しておく
        guard_wheel_focus(self)
        run_async(self, window.searcher.index_all,
                  lambda _n: self._timer.start())

    def _period_range(self):
        """時期指定 → (date_from, date_to)。全期間は (None, None)。"""
        import calendar
        import datetime
        mode = self.period_combo.currentText()
        start = self.date_from.date().toPython()
        end = self.date_to.date().toPython()
        if mode == "全期間":
            return None, None
        if mode == "年単位":
            return (datetime.date(start.year, 1, 1),
                    datetime.date(start.year, 12, 31))
        if mode == "月単位":
            last = calendar.monthrange(start.year, start.month)[1]
            return (datetime.date(start.year, start.month, 1),
                    datetime.date(start.year, start.month, last))
        if mode == "日単位":
            return start, start
        return start, end

    def _run_search(self) -> None:
        query = self.query_edit.currentText().strip()
        if not query:
            self.results.clear()
            self.count_label.setText("")
            return
        try:
            date_from, date_to = self._period_range()
            hits = self.window.searcher.instant_search(
                query, regex_mode=self.regex_check.isChecked(),
                case_sensitive=self.case_check.isChecked(),
                date_from=date_from, date_to=date_to,
                scope=("all", "body", "title")[
                    self.scope_combo.currentIndex()])
        except Exception as exc:  # 正規表現エラー等
            # 前の検索結果を残すと、エラー表示の下で古い結果が
            # そのまま開けてしまう（空クエリ時と同じく消す）
            self.results.clear()
            self.count_label.setText(f"検索エラー: {exc}")
            return
        self.results.clear()
        import html as _html
        import re as _re
        terms = [t for t in _re.split(r"[\s|]+", query) if t]
        for hit in hits:
            snippet = " ".join(hit.snippet.split())
            text = (f"[{hit.board}] {hit.title} >>{hit.res_number} "
                    f"{hit.name}: {snippet}")
            item = QListWidgetItem(text)
            item.setData(0x0100, hit)
            self.results.addItem(item)
            label = QLabel(_html.escape(text), self.results)
            # 項目ウィジェットは一覧の QSS ::item が効かないので
            # フォントと文字色を直接当てる（抽出領域の指定に追随。
            # 文字色未指定はテーマ前景色）。フォントは QSS の
            # 後で当てる（polish で既定へ戻る経路に備える。
            # sizeHint を取る前に当てること）
            from .colors import table_theme_defaults
            foreground = getattr(self, "_extract_font_color", "") \
                or table_theme_defaults(
                    getattr(self, "_extract_theme", "light"))["foreground"]
            label.setStyleSheet(f"color:{foreground}")
            label.setFont(self.results.font())
            label.setWordWrap(True)
            for term in terms:
                label.setText(_re.sub(
                    _re.escape(_html.escape(term)),
                    lambda m: "<b style='background:#ffe58a;"
                              f"color:#1c1e21'>{m.group(0)}</b>",
                    label.text(), flags=_re.IGNORECASE))
            self.results.setItemWidget(item, label)
            item.setSizeHint(label.sizeHint())
        self.count_label.setText(f"{len(hits)} 件")

    def _record_history_and_search(self) -> None:
        self.window._record_search_history(
            self.query_edit.currentText())
        self._run_search()

    def _open_hit(self, item) -> None:
        # 結果を開いた検索語は確定済みとして履歴へ残す
        self.window._record_search_history(
            self.query_edit.currentText())
        self.window.on_hit_chosen(item)


class ThreadView(QTextBrowser):
    """スレッド表示。QTextBrowserでスキンHTMLを描画する。

    QtWebEngine(Chromium)はexe環境でネイティブクラッシュするため使わない。
    """

    IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".gif", ".webp")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setOpenExternalLinks(False)
        self.setOpenLinks(False)
        self.setMouseTracking(True)
        # スクロールバーは必要時のみ表示（既定だが明示する。
        # 範囲が壊れたときの自己修復でポリシーを当て直す基準）
        self.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._healing_scroll_range = False
        # ホイールスクロール倍率（設定→外観→表示。1.0=従来通り）
        self.wheel_scroll_multiplier = 1.0
        self._wheel_scroll_remainder = 0.0
        self.on_image = lambda url: None
        self.on_video = lambda url: None
        self.on_url_exec = lambda url: False
        # スレURLリンクを内部で開けたら True を返す
        self.on_thread_link = lambda url: False
        self.on_res_key = lambda payload: None
        self.on_font_size = lambda delta: None
        self.on_context_menu = lambda pos, anchor="": None
        self.on_escape = lambda: None
        self.on_gesture = lambda seq: None
        self.on_external = lambda url: QDesktopServices.openUrl(QUrl(url))
        # 見ていた位置が確定したときの通知（閲覧位置の記録用）。
        # スクロールが止まってから・意図的ジャンプ後に呼ばれる
        self.on_scroll_position = lambda anchor: None
        # 新規タブの初回描画で当てる前回閲覧位置（sessionops）
        self._restore_position_pending = None
        self._gesture_points: list = []
        self.on_hover = lambda url: None
        self._digit_buffer = ""
        # このタブで使っているスキンと、ローカル画像/CSSを
        # 読んでよいフォルダ（板別スキン＋既定スキン）。
        # render_thread_tab が描画のたびに設定する
        self.skin = None
        self.skin_dirs: list = []
        # Ctrl+ホイール時に非表示で、表示時に再描画が要るか
        self._font_rerender_pending = False
        self.anchorClicked.connect(self._on_anchor)
        # スクロール位置保持まわり。_pending は再描画後の当て直し待ち、
        # _snapshot はリサイズ（幅変更で折り返しが変わる）前の位置
        self._pending_scroll_anchor = None
        self._pending_defer_if_no_anchor = False
        self._scroll_snapshot = None
        # 最新レス固定中か。新着チェックで新着があったら末尾へ
        # 移動し、画像読み込みやレイアウト確定で文書が伸びても
        # 末尾に張り付く。ユーザーが自分でスクロールしたら解除
        self._pinned_latest = False
        self._snapshot_timer = QTimer(self)
        self._snapshot_timer.setSingleShot(True)
        self._snapshot_timer.timeout.connect(
            self._update_scroll_snapshot)
        bar = self.verticalScrollBar()
        bar.valueChanged.connect(self._schedule_scroll_snapshot)
        # ユーザーが自分でスクロールしたら、保留中の当て直しで
        # 引き戻さない（setValue では actionTriggered は出ない）
        bar.actionTriggered.connect(
            lambda _action: self.cancel_pending_scroll_anchor())
        # setHtml 直後はスクロール範囲（maximum）が未確定で、
        # その時点で当てた位置が切り詰められることがある。
        # 範囲が確定・拡大したら固定中は末尾へ当て直す
        # （rangeChanged は QAbstractSlider の実在シグナル）
        bar.rangeChanged.connect(self._on_scroll_range_changed)
        try:
            self.document().documentLayout().documentSizeChanged.connect(
                self._on_document_size_changed)
        except Exception:  # noqa: BLE001 - 無くても rangeChanged で足りる
            pass
        # 横バー操作は保留中の当て直しだけ取り消し、末尾固定は
        # 外さない（縦位置は動いていないため）
        self.horizontalScrollBar().actionTriggered.connect(
            lambda _action: self.cancel_pending_scroll_anchor(
                keep_pinned=True))
        # スクロールバー上でもホイール倍率を効かせる（バーは
        # 子ウィジェットが自前でホイールを処理するため、
        # wheelEvent には届かない）
        self.verticalScrollBar().installEventFilter(self)
        self.horizontalScrollBar().installEventFilter(self)

    def set_skin_dirs(self, dirs) -> None:
        seen: list = []
        for folder in dirs or []:
            if folder and folder not in seen:
                seen.append(folder)
        self.skin_dirs = seen

    def set_skin_colors(self, background: str = "",
                        foreground: str = "") -> None:
        """スキンの背景色・基本文字色をビュー自体にも当てる。

        文書側の body bgcolor だけでは、テーマ QSS の
        QWidget{background:...} がビューポートを塗ってしまい
        余白や短いスレで背景色が見えない。ウィジェット単位の
        スタイルシート＋パレットで上書きし、色が無いスキンでは
        解除してテーマに戻す。
        """
        import re as _re
        hex_color = _re.compile(r"^#[0-9a-fA-F]{6}$")
        background = background if background \
            and hex_color.match(background) else ""
        foreground = foreground if foreground \
            and hex_color.match(foreground) else ""
        if not background and not foreground:
            self.setStyleSheet("")
            self._reapply_thread_font()
            return
        rules = []
        if background:
            rules.append(f"background-color:{background}")
        if foreground:
            rules.append(f"color:{foreground}")
        self.setStyleSheet(
            "QTextBrowser{" + ";".join(rules) + "}")
        # QSS 適用でフォントが既定へ戻らないよう当て直す
        self._reapply_thread_font()
        try:
            from PySide6.QtGui import QColor, QPalette
            palette = self.palette()
            if background:
                palette.setColor(QPalette.ColorRole.Base,
                                 QColor(background))
            if foreground:
                palette.setColor(QPalette.ColorRole.Text,
                                 QColor(foreground))
            self.setPalette(palette)
            self.viewport().setPalette(palette)
        except Exception:  # noqa: BLE001 - 色が付かなくても表示は続ける
            pass

    def set_thread_font(self, family: str = "",
                        size: int = 15) -> None:
        """スレビューのフォント（種類・サイズ）を当てる。

        文書の既定フォントとウィジェット自体の両方へ当てる。
        スキンの <font face=...> 等の個別指定は残るが、本文の
        基準サイズ・種類は設定が優先される（描画時の注入CSSと
        同じ値を渡すこと）。種類未指定はアプリフォントへ戻す。
        """
        self._thread_font_family = family
        self._thread_font_size = size
        from PySide6.QtGui import QFont
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        font = QFont(app.font()) if app is not None \
            else QFont(self.font())
        if family:
            font.setFamily(family)
        try:
            size = int(size or 0)
        except (TypeError, ValueError):
            size = 0
        if size:
            font.setPixelSize(max(6, min(72, size)))
        self.setFont(font)
        try:
            self.document().setDefaultFont(font)
        except Exception:  # noqa: BLE001 - 描画は続ける
            pass

    def _reapply_thread_font(self) -> None:
        """set_skin_colors の QSS 適用後にフォントを当て直す。"""
        family = getattr(self, "_thread_font_family", None)
        size = getattr(self, "_thread_font_size", None)
        if family is not None and size is not None:
            self.set_thread_font(family, size)

    # --- スクロール位置の保持（レス番号アンカー基準） ---
    def _res_anchor_positions(self, target=None, upto_y=None):
        """表示中のレス番号アンカー (name="resN") のY座標一覧。

        表示順（ツリー表示では番号順とは限らない）で返す。
        target が見つかったら、upto_y を超えたアンカーを
        1つ含めたら、そこで打ち切る（全走査を避ける）。
        """
        import re as _re
        document = self.document()
        layout = document.documentLayout()
        positions = []
        seen: set = set()
        block = document.firstBlock()
        while block.isValid():
            block_top = layout.blockBoundingRect(block).top()
            iterator = block.begin()
            while not iterator.atEnd():
                fragment = iterator.fragment()
                for name in fragment.charFormat().anchorNames():
                    match = _re.fullmatch(r"res(\d+)", name)
                    if match is None:
                        continue
                    number = int(match.group(1))
                    if number in seen:
                        continue  # <NUMBER/> 重複スキンは最初の1つ
                    seen.add(number)
                    y = block_top
                    # 番号が行頭でないスキンでも行の位置で取る
                    line = block.layout().lineForTextPosition(
                        fragment.position() - block.position())
                    if line.isValid():
                        y += line.rect().top()
                    positions.append((number, y))
                    if number == target:
                        return positions
                    if upto_y is not None and y > upto_y:
                        return positions
                iterator += 1
            block = block.next()
        return positions

    def capture_scroll_anchor(self):
        """再描画・画像挿入の前に見ていた位置を覚える。

        空表示のときは None（戻す位置が無い）。ただし抽出0件や
        DAT落ち理由表示のようにレスが無い文書を挟んだ場合は、
        その前に覚えた位置を捨てずに引き継ぐ（全表示に戻した
        とき・取得し直したときに先頭へ飛ばないように）。
        """
        pending = getattr(self, "_pending_scroll_anchor", None)
        if pending is not None:
            # 保留中の当て直し先（前回位置の復元含む）がまだ
            # 当て切れていない。非表示タブだけでなく、表示直後
            # （showEventの当て直し前）にフォント再描画等が
            # 走った場合も、現在のスクロール値（先頭等）で
            # 上書きしない。ユーザーが自分で動いたら
            # cancel_pending_scroll_anchor で保留ごと消える
            return pending
        if getattr(self, "_pinned_latest", False):
            # 末尾固定中は再描画・画像挿入でも末尾を基準にする
            return ScrollAnchor(
                None, 0.0, 0, self.horizontalScrollBar().value(),
                bottom=True)
        if not self.toPlainText().strip():
            return pending
        try:
            # 表示直後・リサイズ直後でも古いレイアウトで掴まない
            self.document().documentLayout().documentSize()
        except Exception:  # noqa: BLE001 - 失敗しても現在値で取る
            pass
        bar = self.verticalScrollBar()
        scroll = bar.value()
        if is_at_bottom(scroll, bar.maximum()):
            # 末尾（最新レス）にいたら上端レスでなく末尾として
            # 覚える。上端レス（212番表示中の194番等）を覚えて
            # 戻すと新着分だけ最新が画面外へ押し出され、数十レス
            # 戻ったように見える（実機報告の主因）
            return ScrollAnchor(
                None, 0.0, 0, self.horizontalScrollBar().value(),
                bottom=True)
        positions = self._res_anchor_positions(upto_y=scroll)
        if not positions and pending is not None \
                and pending.number is not None:
            return pending
        anchor = pick_scroll_anchor(
            positions, scroll,
            self.horizontalScrollBar().value())
        if anchor.number is not None:
            self._scroll_snapshot = anchor
        return anchor

    def restore_scroll_anchor(self, anchor,
                              defer_if_no_anchor: bool = False) -> None:
        """覚えた位置へ戻す。レイアウト確定後にもう一度当てる。

        setHtml 直後はレイアウトが未確定で、スクロール値を
        そのまま戻すと最大値に切り詰められて数十レス戻って
        しまう。文書サイズを確定させてからアンカー基準で
        戻し、表示直後（幅が決まった後）にも再適用する。
        非表示タブでは表示されたときに当てる。

        defer_if_no_anchor は抽出0件・理由表示などレスの無い
        文書への再描画用。その文書では位置を当てず保留したままに
        し、レスのある文書に戻ったときに capture 側で引き継ぐ。
        """
        if anchor is None:
            return
        self._pinned_latest = bool(getattr(anchor, "bottom", False))
        generation = getattr(self, "_scroll_restore_generation", 0) + 1
        self._scroll_restore_generation = generation
        self._pending_scroll_anchor = anchor
        self._pending_defer_if_no_anchor = defer_if_no_anchor
        if anchor.number is not None or anchor.bottom:
            self._scroll_snapshot = anchor
        self._apply_scroll_anchor(anchor, defer_if_no_anchor)
        # setHtml 直後はレイアウト／スクロール範囲が未確定で、
        # 1回の当て直しでは最大値に切り詰められたまま終わる
        # ことがある。イベントループを跨いで複数回当てる
        # （世代が変わっていたら＝ユーザーが動いたら何もしない）
        for delay in (0, 50, 150, 400):
            QTimer.singleShot(
                delay, self,
                lambda: self._apply_pending_scroll_anchor(generation))

    def cancel_pending_scroll_anchor(
            self, keep_pinned: bool = False) -> None:
        """保留中の当て直しを取り消す。

        アンカージャンプ・検索ジャンプ・Home/End・ユーザー自身の
        スクロールのように意図的に動いた後に、再描画の当て直しが
        元の位置へ引き戻さないようにする。横スクロールだけの
        ときは keep_pinned=True で末尾固定（縦の状態）は外さない。
        """
        self._pending_scroll_anchor = None
        self._pending_defer_if_no_anchor = False
        if not keep_pinned:
            self._pinned_latest = False
        self._scroll_restore_generation = getattr(
            self, "_scroll_restore_generation", 0) + 1
        # レスが表示されている文書で自分で動いたら、保留中の
        # 前回位置復元（抽出中など）も取り消す。全表示へ
        # 戻したときに古い位置へ引き戻さないため。取得中・
        # DAT落ち理由表示（レス番号アンカー無し）での
        # スクロールでは取り消さない（過去ログ取得時に当てる）
        if getattr(self, "_restore_position_pending", None) \
                is not None and self._res_anchor_positions():
            self._restore_position_pending = None

    def scroll_to_latest(self,
                         defer_if_no_anchor: bool = False) -> None:
        """最新レス（末尾）へ移動してそのまま保持する。

        固定はユーザーが自分でスクロールするまで続くので、
        画像読み込み完了やレイアウト確定で文書が伸びても
        末尾からずれていかない。
        """
        self.restore_scroll_anchor(
            ScrollAnchor(None, 0.0, 0,
                         self.horizontalScrollBar().value(),
                         bottom=True),
            defer_if_no_anchor=defer_if_no_anchor)

    def _ensure_scrollable(self) -> None:
        """スクロール範囲が壊れていたら再計算させる（自己修復）。

        非表示タブ・ペイン切替・分離の最中の再描画や
        サムネイル一括挿入でレイアウトが変わると、範囲の
        再計算が古い文書サイズ基準のまま残り、最大値0で
        右のスクロールバーが消えホイールも効かなくなる
        ことがある（実機報告。原因は推定）。表示・リサイズ・
        文書サイズ確定・ホイールのたびに矛盾を検出し、
        レイアウト確定＋documentSizeChanged 再送で Qt に
        範囲を計算し直させる。それでも直らなければ
        ポリシーを当て直す（これも範囲再計算のきっかけ）。
        """
        if getattr(self, "_healing_scroll_range", False):
            return
        if not self.isVisible():
            return  # 表示時に showEvent から当てる
        viewport = self.viewport()
        if viewport is None or viewport.height() <= 0:
            return
        bar = self.verticalScrollBar()
        # 正常時（範囲がある）は文書サイズを測らずに済ませる
        # （ホイールのたびに全レイアウトを走らせない）
        if bar.maximum() > 0 and bar.isVisible():
            return
        try:
            layout = self.document().documentLayout()
            size = layout.documentSize()  # レイアウトを確定させる
        except Exception:  # noqa: BLE001 - 測れなければ何もしない
            return
        if not scrollbar_range_broken(
                size.height(), viewport.height(),
                bar.maximum(), bar.isVisible()):
            return  # 文書が画面に収まっているだけ
        self._healing_scroll_range = True
        try:
            # QTextEdit 内部の範囲再計算は documentSizeChanged と
            # リサイズで走る。確定済みサイズで再送して計算し直す
            layout.documentSizeChanged.emit(size)
            if bar.maximum() <= 0 or not bar.isVisible():
                self.setVerticalScrollBarPolicy(
                    Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            if bar.maximum() <= 0:
                # 最後の手段: 文書高さから範囲を直接当てる
                # （次の通常の再計算で上書きされてよい）
                bar.setRange(0, max(
                    0, int(size.height()) - viewport.height()))
                bar.setPageStep(viewport.height())
                bar.show()
        except Exception:  # noqa: BLE001 - 修復失敗でも表示は続ける
            pass
        finally:
            self._healing_scroll_range = False

    def _on_scroll_range_changed(self, _min, _max) -> None:
        if getattr(self, "_pinned_latest", False) and self.isVisible():
            bar = self.verticalScrollBar()
            if bar.value() != bar.maximum():
                bar.setValue(bar.maximum())

    def _on_document_size_changed(self, _size=None) -> None:
        # サムネイル挿入等で文書が伸びたのに範囲が0のまま
        # 残っていないか、次のイベントループで確かめる
        # （このシグナルの最中に再送すると再帰するため遅らせる）
        QTimer.singleShot(0, self, self._ensure_scrollable)
        if getattr(self, "_pinned_latest", False) and self.isVisible():
            # 文書が伸びた直後は maximum が追いついていない
            # ことがあるので、次のイベントループでも当て直す
            bar = self.verticalScrollBar()
            bar.setValue(bar.maximum())
            QTimer.singleShot(0, self, self._repin_latest)

    def _repin_latest(self) -> None:
        if getattr(self, "_pinned_latest", False) and self.isVisible():
            bar = self.verticalScrollBar()
            bar.setValue(bar.maximum())

    def _apply_pending_scroll_anchor(self, generation) -> None:
        if generation != getattr(
                self, "_scroll_restore_generation", None):
            return  # 新しい再描画・画像挿入に取って代わられた
        anchor = getattr(self, "_pending_scroll_anchor", None)
        if anchor is None or not self.isVisible():
            return  # 非表示なら showEvent で当てる
        defer = getattr(self, "_pending_defer_if_no_anchor", False)
        if self._apply_scroll_anchor(anchor, defer) \
                and not anchor.bottom:
            self._pending_scroll_anchor = None
            self._pending_defer_if_no_anchor = False
        # 末尾固定は保留を残し、複数回のタイマー・範囲確定の
        # たびに当て直す（ユーザーのスクロールで取り消される）。
        # 当てられなかった（レスの無い文書）場合も保留したまま

    def _apply_scroll_anchor(self, anchor,
                             defer_if_no_anchor: bool = False) -> bool:
        """アンカー位置へスクロールする。当てたら True。"""
        document = self.document()
        try:
            # レイアウトを確定させてから位置を決める
            document.documentLayout().documentSize()
        except Exception:  # noqa: BLE001 - 失敗しても現在値で戻す
            pass
        bar = self.verticalScrollBar()
        if getattr(anchor, "bottom", False):
            if defer_if_no_anchor and \
                    not self._res_anchor_positions():
                return False  # レスの無い文書では保留したまま
            # カーソルを文書末尾へ移して表示させる。スクロール
            # 範囲（maximum）が未確定でもレイアウトを末尾まで
            # 確定させるので、setValue(maximum) の切り詰めで
            # 1ページ分戻ることがない
            try:
                from PySide6.QtGui import QTextCursor
                cursor = self.textCursor()
                cursor.movePosition(
                    QTextCursor.MoveOperation.End)
                self.setTextCursor(cursor)
                self.ensureCursorVisible()
            except Exception:  # noqa: BLE001 - 失敗しても下で当てる
                pass
            bar.setValue(bar.maximum())
            h_bar = self.horizontalScrollBar()
            h_bar.setValue(min(max(anchor.h_pixel, 0),
                               h_bar.maximum()))
            return True
        positions = self._res_anchor_positions(target=anchor.number)
        if defer_if_no_anchor and anchor.number is not None \
                and not positions:
            return False
        bar.setValue(resolve_scroll_anchor(
            positions, anchor, bar.maximum()))
        h_bar = self.horizontalScrollBar()
        h_bar.setValue(min(max(anchor.h_pixel, 0), h_bar.maximum()))
        return True

    # --- リサイズ（幅変更）で見ていたレスがずれないように ---
    def _schedule_scroll_snapshot(self, _value=None) -> None:
        timer = getattr(self, "_snapshot_timer", None)
        if timer is not None:
            timer.start(200)

    def _update_scroll_snapshot(self) -> None:
        if not self.isVisible():
            return
        if getattr(self, "_pending_scroll_anchor", None) is not None:
            return  # 当て直し待ちの位置を古い表示で上書きしない
        anchor = self.capture_scroll_anchor()
        if anchor is not None and (anchor.number is not None
                                   or anchor.bottom):
            self._scroll_snapshot = anchor
            self.on_scroll_position(anchor)
            # ホイール・スクロールバーで自分で末尾まで行ったら
            # 末尾固定に戻す（画像読み込みで文書が伸びても
            # 最新レスからずれない）。末尾でなければ固定しない
            self._pinned_latest = bool(anchor.bottom)

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        # 高さだけの変更でも範囲再計算のきっかけにする
        # （ペイン切替・分離・窓リサイズ直後にバーが消えたまま
        # 残らないように）。レイアウト確定後に当てる
        QTimer.singleShot(0, self, self._ensure_scrollable)
        # 幅が変わると折り返しが変わり、ピクセル位置のままでは
        # 見ていたレスがずれる（分割・分離・ペイン切替・窓リサイズ）。
        # 高さだけの変更では上端は動かないので何もしない
        if event.oldSize().width() == event.size().width():
            return
        if getattr(self, "_pinned_latest", False):
            if self.isVisible():
                self.scroll_to_latest()
            return
        snapshot = getattr(self, "_scroll_snapshot", None)
        if snapshot is None or snapshot.number is None:
            return
        if getattr(self, "_pending_scroll_anchor", None) is not None:
            return  # 再描画の当て直しが新しい幅で当てる
        if not self.isVisible():
            return  # 非表示中の幅変更は表示時の resize で当てる
        self.restore_scroll_anchor(snapshot)

    def hideEvent(self, event):  # noqa: N802
        # タブ切替を挟んだ古い端数を次のスクロールへ混ぜない
        self._wheel_scroll_remainder = 0.0
        # 隠れる直前の位置を控える（表示時に幅が変わっていたら
        # resizeEvent がこの位置へ戻す）。当て直し待ちがある
        # ときはそちらが正なので上書きしない
        if getattr(self, "_pending_scroll_anchor", None) is None:
            anchor = self.capture_scroll_anchor()
            if anchor is not None and (anchor.number is not None
                                       or anchor.bottom):
                self._scroll_snapshot = anchor
                # タブ切替直後（スナップショット確定前）でも
                # 見ていた位置を記録しておく
                self.on_scroll_position(anchor)
        super().hideEvent(event)

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        # 非表示中に再描画されたタブは、表示直後にスクロール
        # 範囲が古いまま（最大値0・バー消失）残ることがある
        QTimer.singleShot(0, self, self._ensure_scrollable)
        if getattr(self, "_pinned_latest", False):
            QTimer.singleShot(0, self, self._repin_latest)
        generation = getattr(self, "_scroll_restore_generation", None)
        if generation is not None and getattr(
                self, "_pending_scroll_anchor", None) is not None:
            QTimer.singleShot(
                0, self,
                lambda: self._apply_pending_scroll_anchor(
                    generation))

    def set_wheel_scroll_multiplier(self, value) -> None:
        self.wheel_scroll_multiplier = \
            sanitize_wheel_scroll_multiplier(value)
        self._wheel_scroll_remainder = 0.0

    def eventFilter(self, obj, event):  # noqa: N802
        # 縦スクロールバー上のホイールも倍率経路へ回す
        if obj is self.verticalScrollBar() and \
                event.type() == QEvent.Type.Wheel:
            self.wheelEvent(event)
            return True
        # 横バー上も倍率を効かせる（縦へ化けさせず横移動。
        # 末尾固定は外さず、保留中の当て直しだけ取り消す）
        if obj is self.horizontalScrollBar() and \
                event.type() == QEvent.Type.Wheel:
            if event.modifiers() & \
                    Qt.KeyboardModifier.ControlModifier:
                self.wheelEvent(event)  # 文字サイズ変更
                return True
            from .scrollspeed import apply_wheel_scroll_horizontal
            h_bar = self.horizontalScrollBar()
            before = h_bar.value()
            if apply_wheel_scroll_horizontal(
                    self, event,
                    getattr(self, "wheel_scroll_multiplier", 1.0)):
                if h_bar.value() != before:
                    self.cancel_pending_scroll_anchor(
                        keep_pinned=True)
                return True
        return super().eventFilter(obj, event)

    def wheelEvent(self, event) -> None:
        # Ctrl+ホイールでスレ欄の文字サイズ変更。横ホイールや
        # 縦成分ゼロのイベントで縮小し続けないよう、縦成分が
        # あるときだけ効かせる（pixelDelta のみも拾う）
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._wheel_scroll_remainder = 0.0
            vertical = event.angleDelta().y() \
                or event.pixelDelta().y()
            if vertical:
                self.on_font_size(1 if vertical > 0 else -1)
            event.accept()
            return
        # 範囲が壊れている（最大値0）とホイールが効かないので、
        # このホイール自体が効くよう先に直す
        self._ensure_scrollable()
        bar = self.verticalScrollBar()
        h_bar = self.horizontalScrollBar()
        before = (bar.value(), h_bar.value())
        handled, remainder = apply_wheel_scroll(
            self, event,
            getattr(self, "wheel_scroll_multiplier", 1.0),
            getattr(self, "_wheel_scroll_remainder", 0.0))
        self._wheel_scroll_remainder = remainder
        if not handled:
            super().wheelEvent(event)
        # 実際に縦が動いたときだけ、保留中の当て直し・末尾固定を
        # 取り消す（0.5倍の端数だけ・末尾でさらに下・Shift/横
        # ホイールで画面が動いていないのに固定が外れると、
        # その後の新着・画像展開で末尾に追随しなくなる）。
        # 横だけ動いたら当て直しだけ取り消し固定は残す
        if bar.value() != before[0]:
            self.cancel_pending_scroll_anchor()
        elif h_bar.value() != before[1]:
            self.cancel_pending_scroll_anchor(keep_pinned=True)

    def contextMenuEvent(self, event):  # noqa: N802
        # ジェスチャ直後の右クリックメニューは出さない
        if getattr(self, "_gesture_done", False):
            self._gesture_done = False
            return
        # レス番号・ID上の右クリックもメニューにする（返信ツリー
        # 表示／NGネーム・NGID追加をメニューから選ぶ）。アンカー
        # 文字列を渡し、対象レスの特定はメニュー側で行う
        anchor = self.anchorAt(event.pos())
        self.on_context_menu(event.pos(), anchor)

    def loadResource(self, resource_type, url):  # noqa: N802
        # スキンフォルダ配下のローカル画像/CSSだけ読む
        # （<SKINPATH/> の file URI と相対パス）。外部URLは
        # 従来通り読み込まない（同期取得で固まるため）。
        # スキンフォルダ外へのパストラバーサルも不可。
        text = url.toString() if hasattr(url, "toString") else str(url)
        path = resolve_skin_resource(
            text, getattr(self, "skin_dirs", []))
        if path is None:
            return None
        if path.suffix.lower() == ".css":
            try:
                raw = path.read_bytes()
            except OSError:
                return None
            for enc in ("utf-8", "cp932"):
                try:
                    return raw.decode(enc)
                except UnicodeDecodeError:
                    continue
            return raw.decode("utf-8", errors="replace")
        pixmap = QPixmap(str(path))
        return pixmap if not pixmap.isNull() else None

    def _on_anchor(self, url: QUrl) -> None:
        text = url.toString()
        if text.startswith("treetoggle:"):
            try:
                self.on_res_key(f"treetoggle:{int(text[11:])}")
            except ValueError:
                pass
            return
        if text.startswith("resnum:"):
            # レス番号左クリック: アンカー元のレス表示
            try:
                self.on_res_key(f"refs:{int(text[7:])}")
            except ValueError:
                pass
            return
        # 外部URLの断片 #res123 をスレ内アンカーと誤認しない
        from .popup_chain import internal_res_number
        number = internal_res_number(text)
        if number is not None:
            self.on_res_key(f"jump:{number}")
            return
        if url.scheme().lower() in ("http", "https") \
                and url.path().lower().endswith(self.IMAGE_EXTS):
            self.on_image(text)
            return
        if url.scheme().lower() == "mailto":
            self.on_external(text)
            return
        if url.scheme().lower() in ("http", "https"):
            # URLExec の指定があればそちらを優先し、無ければ
            # 動画リンクは内部プレイヤーで開く
            if self.on_url_exec(text):
                return
            if self.on_thread_link(text):
                return
            from .video import is_video_url
            if is_video_url(text):
                self.on_video(text)
            else:
                self.on_external(text)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.RightButton:
            self._gesture_points = [event.pos()]
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.RightButton \
                and len(self._gesture_points) > 1:
            from .keyconf import gesture_sequence
            points = [(p.x(), p.y()) for p in self._gesture_points]
            self._gesture_points = []
            seq = gesture_sequence(points)
            if seq:
                self._gesture_done = True
                # ContextMenuイベントが来ない環境で次の右クリックを
                # 飲み込まないよう、少し待って解除する
                QTimer.singleShot(
                    200, lambda: setattr(self, "_gesture_done", False))
                self.on_gesture(seq)
                return
        self._gesture_points = []
        super().mouseReleaseEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._gesture_points and \
                event.buttons() & Qt.MouseButton.RightButton:
            self._gesture_points.append(event.pos())
        elif self._gesture_points:
            self._gesture_points = []
        anchor = self.anchorAt(event.pos())
        self.on_hover(QUrl(anchor) if anchor else QUrl(""))
        super().mouseMoveEvent(event)

    def note_scroll_position(self) -> None:
        """意図的に移動した直後の位置を控える。

        保留中の当て直しを取り消し、リサイズ時の復元先も
        移動後の位置にする（移動前の位置へ引き戻さない）。
        """
        self.cancel_pending_scroll_anchor()
        anchor = self.capture_scroll_anchor()
        if anchor is not None and (anchor.number is not None
                                   or anchor.bottom):
            self._scroll_snapshot = anchor
            self.on_scroll_position(anchor)
            # ジャンプ・キー移動で末尾に着いたら末尾固定にする
            self._pinned_latest = bool(anchor.bottom)

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key == Qt.Key.Key_Escape:
            # 重ねポップアップを閉じる（ポップアップ自体は
            # フォーカスを奪わないのでキー入力はここへ来る）
            self.on_escape()
            return
        if key == Qt.Key.Key_Home:
            self.cancel_pending_scroll_anchor()
            self.verticalScrollBar().setValue(0)
            self.note_scroll_position()
            return
        if key == Qt.Key.Key_End:
            # 末尾へ意図的に移動したら前回位置復元はやめる
            # （抽出解除・過去ログ取得で引き戻さない）
            self._restore_position_pending = None
            self.scroll_to_latest()
            return
        text = event.text()
        if text.isdigit():
            self._digit_buffer += text
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                self.on_res_key(f"popup:{self._digit_buffer}")
                self._digit_buffer = ""
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) \
                and self._digit_buffer:
            self.on_res_key(f"jump:{self._digit_buffer}")
            self._digit_buffer = ""
            return
        self._digit_buffer = ""
        if key in (Qt.Key.Key_PageUp, Qt.Key.Key_PageDown,
                   Qt.Key.Key_Up, Qt.Key.Key_Down,
                   Qt.Key.Key_Space):
            # ユーザーのスクロールを保留中の当て直しで引き戻さない
            self.cancel_pending_scroll_anchor()
            super().keyPressEvent(event)
            self.note_scroll_position()
            return
        super().keyPressEvent(event)


class ExternalBoardDialog(QDialog):
    """外部板登録ダイアログ（URL＋板名）。

    URLを入れると板名を自動取得して欄へ入れる（入力が止まって
    少し経ってから／URL欄から離れたとき／「板名を取得」ボタン）。
    取得はワーカースレッド、欄の更新はGUIスレッド（run_async）。
    手で直した板名は自動取得で上書きしない（ボタン明示なら
    上書きする）。取得失敗時は理由を表示し、手入力は従来通り。
    """

    def __init__(self, parent, proxy_url: str = ""):
        super().__init__(parent)
        make_dialog_resizable(self, minimum=(360, 160))
        self.setWindowTitle("外部板登録")
        self._proxy_url = proxy_url or ""
        self._auto_name = ""        # 自動取得で入れた板名
        self._name_manual = False   # 板名を手で直したか
        self._fetch_generation = 0  # 古い取得結果を捨てる用
        self._last_attempt_url = ""
        self._fetching: dict[int, list] = {}  # 世代->[入力, 明示か]
        self.url_edit = QLineEdit(self)
        self.url_edit.setPlaceholderText(
            "例: https://jbbs.shitaraba.net/game/12345/"
            "（スレURLでも可）")
        self.fetch_button = QPushButton("板名を取得", self)
        # EnterはOK確定用。取得ボタンが既定ボタンになると
        # URL欄でEnterを押しただけで取得が走ってしまう
        self.fetch_button.setAutoDefault(False)
        self.fetch_button.setDefault(False)
        self.name_edit = QLineEdit(self)
        self.name_edit.setPlaceholderText(
            "URLを入れると自動取得します（手入力も可）")
        self.status_label = QLabel("", self)
        self.status_label.setWordWrap(True)
        url_row = QHBoxLayout()
        url_row.addWidget(self.url_edit, 1)
        url_row.addWidget(self.fetch_button)
        form = QFormLayout()
        form.addRow("URL", url_row)
        form.addRow("板名", self.name_edit)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.status_label)
        layout.addStretch(1)
        layout.addWidget(buttons)
        hint = self.sizeHint()
        resize_dialog_clamped(
            self, [max(460, hint.width()), max(220, hint.height())],
            minimum=(360, 160))
        guard_wheel_focus(self)
        # 入力が止まってから自動取得する（打ちかけのURLで
        # 何度も取りに行かない）
        self._fetch_timer = QTimer(self)
        self._fetch_timer.setSingleShot(True)
        self._fetch_timer.setInterval(900)
        self._fetch_timer.timeout.connect(
            lambda: self._start_fetch(explicit=False))
        self.url_edit.textEdited.connect(self._on_url_edited)
        self.url_edit.editingFinished.connect(self._on_url_finished)
        self.name_edit.textEdited.connect(self._on_name_edited)
        self.fetch_button.clicked.connect(
            lambda: self._start_fetch(explicit=True))
        self.url_edit.setFocus()

    def _on_url_edited(self, _text: str) -> None:
        self.status_label.setText("")
        if self.url_edit.text().strip():
            self._fetch_timer.start()
        else:
            self._fetch_timer.stop()

    def _on_url_finished(self) -> None:
        self._fetch_timer.stop()
        # 同じURLで既に試した／取得中なら繰り返さない
        if self.url_edit.text().strip() == self._last_attempt_url:
            return
        self._start_fetch(explicit=False, show_reason=True)

    def _on_name_edited(self, text: str) -> None:
        # 自動で入れた値と違う入力は手入力として守る
        # （空にしたら自動取得で埋め直してよい）
        self._name_manual = bool(text.strip()) and \
            text.strip() != self._auto_name.strip()

    def _start_fetch(self, explicit: bool,
                     show_reason: bool = False) -> None:
        from .boardname import fetch_board_name, normalize_board_url
        text = self.url_edit.text().strip()
        if not text:
            if explicit or show_reason:
                self.status_label.setText(
                    "板URL（スレURLでも可）を入力してください")
            return
        board_url, reason = normalize_board_url(text)
        if not board_url:
            # 打ちかけの自動取得では騒がず、明示操作と
            # フォーカスアウト時だけ理由を出す
            if explicit or show_reason:
                self.status_label.setText(reason)
            return
        # 同じ入力で取得中なら二重に取りに行かない。
        # ボタンの明示操作は取得中の結果を「上書き可」に格上げする
        for state in self._fetching.values():
            if state[0] == text:
                if explicit:
                    state[1] = True
                return
        if not explicit and text == self._last_attempt_url:
            return
        self._last_attempt_url = text
        self._fetch_generation += 1
        generation = self._fetch_generation
        self._fetching[generation] = [text, explicit]
        self.status_label.setText(f"板名を取得中… ({board_url})")
        proxy = self._proxy_url
        # 取得中にダイアログを閉じてもスレッドが道連れにならない
        # よう、親（メイン窓）を非同期の持ち主にする。結果は
        # 閉じていれば _on_fetched 側で捨てる
        run_async(
            self.parent() or self,
            lambda: fetch_board_name(text, proxy=proxy),
            lambda result: self._on_fetched(
                result, generation, explicit),
            on_error=lambda message: self._on_fetch_error(
                message, generation))

    def _on_fetched(self, result, generation: int,
                    explicit: bool) -> None:
        # GUIスレッドで呼ばれる（run_async）。URLが変わった後の
        # 古い結果や、閉じた後の結果で欄を書き換えない
        state = self._fetching.pop(generation, None)
        if state is not None:
            explicit = explicit or state[1]
        if generation != self._fetch_generation or not self.isVisible():
            return
        from .boardname import (normalize_board_url,
                                should_apply_board_name)
        current_url, _reason = normalize_board_url(
            self.url_edit.text().strip())
        if result.board_url and current_url != result.board_url:
            return
        if not result.name:
            self.status_label.setText(result.reason)
            return
        if should_apply_board_name(self.name_edit.text(),
                                   self._auto_name,
                                   self._name_manual, explicit):
            self.name_edit.setText(result.name)
            self._auto_name = result.name
            self._name_manual = False
            self.status_label.setText(
                f"板名を取得しました: {result.name}"
                f"（{result.source}）")
        else:
            self.status_label.setText(
                f"板名「{result.name}」を取得しました"
                "（手入力済みのため上書きしていません。"
                "入れる場合は「板名を取得」を押してください）")
        # スレURL等で入れた場合は板URLへ寄せて見せる
        # （明示操作／フォーカスアウト相当のときだけ。
        # 入力途中の自動取得でURL欄を書き換えない）
        if explicit and result.board_url:
            self.url_edit.setText(result.board_url)
            self._last_attempt_url = result.board_url

    def _on_fetch_error(self, message: str, generation: int) -> None:
        self._fetching.pop(generation, None)
        if generation != self._fetch_generation or not self.isVisible():
            return
        self.status_label.setText(
            f"板名を取得できませんでした（{message}）。"
            "板名を手入力してください")

    def values(self) -> tuple[str, str]:
        return self.name_edit.text().strip(), self.url_edit.text().strip()


class NGDialog(QDialog):
    """NG ルール追加ダイアログ。"""

    KINDS = [("word", "NGワード（本文）"), ("name", "NGネーム"),
             ("mail", "NGメール"), ("id", "NG ID"), ("regex", "正規表現（本文）")]

    def __init__(self, parent):
        super().__init__(parent)
        make_dialog_resizable(self, minimum=(360, 160))
        self.setWindowTitle("NG追加")
        self.kind_combo = QComboBox(self)
        for _kind, label in self.KINDS:
            self.kind_combo.addItem(label)
        self.pattern_edit = QLineEdit(self)
        form = QFormLayout()
        form.addRow("種別", self.kind_combo)
        form.addRow("パターン", self.pattern_edit)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form, 1)
        layout.addWidget(buttons)
        hint = self.sizeHint()
        resize_dialog_clamped(
            self, [max(420, hint.width()), max(200, hint.height())],
            minimum=(360, 160))
        guard_wheel_focus(self)

    def rule(self) -> tuple[str, str]:
        kind = self.KINDS[self.kind_combo.currentIndex()][0]
        return kind, self.pattern_edit.text().strip()


class NGManagerDialog(QDialog):
    """NG管理（種別ごとの一覧・追加・削除、Jane txt 取り込み/書き出し）。"""

    KINDS = NGDialog.KINDS + [("thread", "NGThread（スレタイ）"),
                              ("ex", "NGEx（複合条件）")]

    def __init__(self, parent, ng_filter: NGFilter, log_dir: Path):
        super().__init__(parent)
        self.ng_filter = ng_filter
        self.log_dir = log_dir
        self.setWindowTitle("NG管理")
        make_dialog_resizable(self, minimum=(420, 360))
        resize_dialog_clamped(self, [560, 520], minimum=(420, 360))
        self.kind_combo = QComboBox(self)
        for _kind, label in self.KINDS:
            self.kind_combo.addItem(label)
        self.kind_combo.currentIndexChanged.connect(self.refresh)
        self.list_widget = QListWidget(self)
        self.pattern_edit = QLineEdit(self)
        self.pattern_edit.setPlaceholderText("追加するパターン")
        add_button = QPushButton("追加", self)
        add_button.clicked.connect(self.add_rule)
        delete_button = QPushButton("削除", self)
        delete_button.clicked.connect(self.delete_rule)
        import_button = QPushButton("NG*.txt 取り込み", self)
        import_button.clicked.connect(self.import_txt)
        export_button = QPushButton("NG*.txt 書き出し", self)
        export_button.clicked.connect(self.export_txt)
        close_button = QPushButton("閉じる", self)
        close_button.clicked.connect(self.accept)
        # Enterで意図しないボタン（先頭の追加等）が押されない
        # よう既定ボタン化を止め、パターン欄のEnterだけ追加に
        # 明示的につなぐ
        for button in (add_button, delete_button, import_button,
                       export_button, close_button):
            button.setAutoDefault(False)
            button.setDefault(False)
        self.pattern_edit.returnPressed.connect(self.add_rule)

        layout = QVBoxLayout(self)
        layout.addWidget(self.kind_combo)
        # 一覧だけ伸縮させ、追加・削除・閉じるは下部に固定する
        layout.addWidget(self.list_widget, 1)
        row = QHBoxLayout()
        row.addWidget(self.pattern_edit, 1)
        row.addWidget(add_button)
        row.addWidget(delete_button)
        layout.addLayout(row)
        row2 = QHBoxLayout()
        row2.addWidget(import_button)
        row2.addWidget(export_button)
        row2.addWidget(close_button)
        layout.addLayout(row2)
        guard_wheel_focus(self)
        self.refresh()

    def _kind(self) -> str:
        return self.KINDS[self.kind_combo.currentIndex()][0]

    def refresh(self) -> None:
        self.list_widget.clear()
        for rule in self.ng_filter.rules:
            if rule.kind == self._kind():
                label = rule.pattern
                if rule.hits:
                    label += f"  （あぼーん {rule.hits}回）"
                item = QListWidgetItem(label)
                # 削除対象は表示文字列の解析でなく実パターンで
                # 持つ（パターン自体に「  （」が含まれると
                # 表示からの切り出しでは消せなくなる）
                item.setData(Qt.ItemDataRole.UserRole, rule.pattern)
                self.list_widget.addItem(item)

    def add_rule(self) -> None:
        from .ng import (is_generic_ng_name, ng_pattern_broad,
                         ng_pattern_error, normalize_ng_pattern)
        kind = self._kind()
        pattern = normalize_ng_pattern(
            kind, self.pattern_edit.text())
        error = ng_pattern_error(kind, pattern)
        if error:
            QMessageBox.information(
                self, "NG追加", f"追加できません（{error}）")
            return
        if self.ng_filter.has(kind, pattern):
            QMessageBox.information(
                self, "NG追加", f"既に登録済みです: 「{pattern}」")
            return
        if (kind == "name" and is_generic_ng_name(pattern)) \
                or ng_pattern_broad(kind, pattern):
            reason = "名無し等の共通名です" if kind == "name" \
                else "短い／広く当たるパターンです"
            answer = QMessageBox.question(
                self, "NG追加",
                f"「{pattern}」は{reason}。登録すると"
                "多くのレスがあぼーんされます。登録しますか？",
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.ng_filter.add(kind, pattern)
        self.pattern_edit.clear()
        self.refresh()

    def delete_rule(self) -> None:
        item = self.list_widget.currentItem()
        if item is None:
            return
        pattern = item.data(Qt.ItemDataRole.UserRole)
        if pattern is None:
            pattern = item.text().split("  （")[0]
        self.ng_filter.rules = [
            r for r in self.ng_filter.rules
            if not (r.kind == self._kind() and r.pattern == pattern)]
        self.refresh()

    def import_txt(self) -> None:
        try:
            added = self.ng_filter.import_jane_txt(self.log_dir)
        except OSError as e:
            QMessageBox.warning(
                self, "NG取り込み", f"取り込めませんでした: {e}")
            return
        QMessageBox.information(self, "NG取り込み", f"{added} 件取り込みました")
        self.refresh()

    def export_txt(self) -> None:
        try:
            self.ng_filter.export_jane_txt(self.log_dir)
        except OSError as e:
            QMessageBox.warning(
                self, "NG書き出し", f"書き出せませんでした: {e}")
            return
        # 正規表現はJane形式に対応ファイルが無く書き出されない。
        # 移行したつもりで失わないよう件数を明示する
        regex_count = sum(
            1 for r in self.ng_filter.rules if r.kind == "regex")
        note = (f"（正規表現{regex_count}件は書き出されません）"
                if regex_count else "")
        QMessageBox.information(
            self, "NG書き出し",
            f"NGnames.txt 等に書き出しました{note}")


def set_window_on_top(window, on: bool) -> None:
    """最前面固定を切り替える。

    setWindowFlags はウィンドウを一旦隠すので、そのまま show() すると
    最大化・全画面が解除されてしまう。状態と位置・サイズを保存して
    復元する。
    """
    state = window.windowState()
    # 最大化・全画面・最小化中は geometry() がその矩形なので、
    # 通常サイズへ焼き込まないよう normalGeometry を使う
    geometry = window.normalGeometry() if state & (
        Qt.WindowState.WindowMaximized
        | Qt.WindowState.WindowFullScreen
        | Qt.WindowState.WindowMinimized) else window.geometry()
    flags = window.windowFlags()
    if on:
        window.setWindowFlags(
            flags | Qt.WindowType.WindowStaysOnTopHint)
    else:
        window.setWindowFlags(
            flags & ~Qt.WindowType.WindowStaysOnTopHint)
    window.setGeometry(geometry)
    window.show()
    if state & (Qt.WindowState.WindowMaximized
                | Qt.WindowState.WindowFullScreen):
        window.setWindowState(state)


class DetachedThreadWindow(QMainWindow):
    """分離したスレッドウィンドウ。閉じると元のタブに戻る。"""

    def __init__(self, main, view, title: str):
        super().__init__(None)  # 独立ウィンドウ（別モニタへ移動可能）
        self.main_window = main
        self.view = view
        self.title = title
        self.setWindowTitle(title)
        # 小さい画面で画面外へはみ出して開かない
        resize_dialog_clamped(self, [900, 700], minimum=(0, 0))
        self.setCentralWidget(view)
        view.show()
        menu = self.menuBar().addMenu("ウィンドウ(&W)")
        menu.addAction("タブに戻す(&T)", self.reattach)
        # 分離窓のスレを対象にする（無指定だとメイン側で
        # 表示中の別スレをチェックしてしまう）
        menu.addAction(
            "新着チェック(&N)",
            lambda: main.check_new_only(
                main._thread_for_view(self.view)))
        self._on_top = menu.addAction("最前面に固定")
        self._on_top.setCheckable(True)
        self._on_top.triggered.connect(self._toggle_on_top)
        menu.addAction("閉じる(&C)", self.close)

    def _toggle_on_top(self, checked: bool) -> None:
        set_window_on_top(self, checked)

    def reattach(self) -> None:
        """タブに戻す（閉じずに戻す）。"""
        if self in self.main_window.detached_windows:
            self.main_window.detached_windows.remove(self)
        self.main_window.reattach_view(self.view, self.title)
        self.view = None
        self.close()

    def closeEvent(self, event) -> None:
        if self.view is not None:
            if self in self.main_window.detached_windows:
                self.main_window.detached_windows.remove(self)
            self.main_window.reattach_view(self.view, self.title)
        super().closeEvent(event)


class DraftDialog(QDialog):
    """下書きリスト＋編集。入力のたび自動保存する。"""

    def __init__(self, parent, window, kind: str):
        super().__init__(parent)
        self.window = window
        self.kind = kind
        self.store = window.draft_store
        self.setWindowTitle(
            "スレ立て下書き" if kind == "thread" else "レス下書き")
        make_dialog_resizable(self, minimum=(480, 360))
        resize_dialog_clamped(self, [640, 480], minimum=(480, 360))
        from PySide6.QtWidgets import QListWidget
        self.list_widget = QListWidget(self)
        self.list_widget.currentRowChanged.connect(self._on_select)
        self.subject_edit = QLineEdit(self)
        self.subject_edit.setPlaceholderText("スレッドタイトル")
        self.subject_edit.setVisible(kind == "thread")
        # 名前・メールは履歴リストから選べる（書き込み画面と同じ）
        from .write_identity import (history_items, is_sage,
                                     is_sage_typing_prefix)
        self._is_sage = is_sage
        self._is_sage_typing_prefix = is_sage_typing_prefix
        settings = getattr(window, "settings", None)
        self.name_edit = QComboBox(self)
        self.name_edit.setEditable(True)
        self.name_edit.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.name_edit.lineEdit().setPlaceholderText("名前")
        self.name_edit.addItems(history_items(
            getattr(getattr(window, "name_history", None), "items", []),
            getattr(settings, "default_name", ""),
            getattr(settings, "last_name", "")))
        self.name_edit.setCurrentText("")
        self.mail_edit = QComboBox(self)
        self.mail_edit.setEditable(True)
        self.mail_edit.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.mail_edit.lineEdit().setPlaceholderText("メール")
        self.mail_edit.addItems(history_items(
            getattr(getattr(window, "mail_history", None), "items", []),
            "sage", getattr(settings, "default_mail", ""),
            getattr(settings, "last_mail", ""), sage_canonical=True))
        self.mail_edit.setCurrentText("")
        self.sage_check = QCheckBox("sage", self)
        self._mail_before_sage = ""
        self._syncing_sage = False
        self.sage_check.toggled.connect(self._on_sage_toggled)
        self.mail_edit.currentTextChanged.connect(
            self._on_mail_text_changed)
        self.message_edit = QPlainTextEdit(self)
        self.message_edit.setPlaceholderText("本文（自動保存）")
        self.subject_edit.textChanged.connect(
            lambda _t: self._autosave())
        # 名前・メールを触ったら「指定済み」にする（空にしたら
        # 名無し・メールなしの下書きとして投稿画面へ渡す。
        # 本文だけの下書きは固定・前回値へ委ねる）
        self.name_edit.currentTextChanged.connect(
            lambda _t: self._autosave(identity="name"))
        self.mail_edit.currentTextChanged.connect(
            lambda _t: self._autosave(identity="mail"))
        self.message_edit.textChanged.connect(self._autosave)
        new_button = QPushButton("新規下書き", self)
        new_button.clicked.connect(self._new)
        del_button = QPushButton("削除", self)
        del_button.clicked.connect(self._delete)
        post_button = QPushButton(
            "この下書きでスレ立て" if kind == "thread"
            else "この下書きで書き込む", self)
        post_button.clicked.connect(self._post)
        close_button = QPushButton("閉じる", self)
        close_button.clicked.connect(self.accept)
        # 名前・メール・タイトル欄でEnterを押しても、先頭の
        # 「新規下書き」等が既定ボタンとして押されないように
        for button in (new_button, del_button, post_button,
                       close_button):
            button.setAutoDefault(False)
            button.setDefault(False)
        # 一覧と編集欄はスプリッタで幅を調整できる
        from PySide6.QtWidgets import QSplitter, QWidget
        left_widget = QWidget(self)
        left = QVBoxLayout(left_widget)
        left.setContentsMargins(0, 0, 0, 0)
        left.addWidget(self.list_widget, 1)
        left.addWidget(new_button)
        left.addWidget(del_button)
        right_widget = QWidget(self)
        right = QVBoxLayout(right_widget)
        right.setContentsMargins(0, 0, 0, 0)
        right.addWidget(self.subject_edit)
        right.addWidget(self.name_edit)
        mail_row = QHBoxLayout()
        mail_row.addWidget(self.mail_edit, 1)
        mail_row.addWidget(self.sage_check)
        right.addLayout(mail_row)
        right.addWidget(self.message_edit, 1)
        # 投稿・閉じるボタンは右下に固定（本文だけ伸縮する）
        right.addWidget(post_button)
        right.addWidget(close_button)
        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(left_widget)
        splitter.addWidget(right_widget)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        layout = QVBoxLayout(self)
        layout.addWidget(splitter, 1)
        # 色・フォント設定（メモ欄・下書き）
        settings = getattr(window, "settings", None)
        if settings is not None:
            from .colors import apply_style_to_widget, area_style
            memo = area_style(settings.area_styles, "memo")
            apply_style_to_widget(self.message_edit, memo,
                                  "QPlainTextEdit")
            apply_style_to_widget(
                self.list_widget, memo, "QListWidget",
                ("QListWidget::item",),
                theme=getattr(settings, "theme", "light"))
        guard_wheel_focus(self)
        self._current = None
        self._refresh(select=0)

    def _on_sage_toggled(self, on: bool) -> None:
        if self._syncing_sage:
            return
        self._syncing_sage = True
        try:
            if on:
                if not self._is_sage(self.mail_edit.currentText()):
                    self._mail_before_sage = \
                        self.mail_edit.currentText()
                self.mail_edit.setCurrentText("sage")
            else:
                self.mail_edit.setCurrentText(self._mail_before_sage)
        finally:
            self._syncing_sage = False
        self._autosave(identity="mail")

    def _on_mail_text_changed(self, text: str) -> None:
        if self._syncing_sage:
            return
        # sage 手入力の途中（s/sa/sag）で上書きしない
        # （外したときに sag へ戻ってしまうため）
        if not self._is_sage(text) \
                and not self._is_sage_typing_prefix(text):
            self._mail_before_sage = text
        self._syncing_sage = True
        try:
            self.sage_check.setChecked(self._is_sage(text))
        finally:
            self._syncing_sage = False

    def _drafts(self):
        return self.store.of_kind(self.kind)

    def _refresh(self, select: int = -1) -> None:
        self.list_widget.blockSignals(True)
        self.list_widget.clear()
        for draft in self._drafts():
            self.list_widget.addItem(draft.label)
        self.list_widget.blockSignals(False)
        if self._drafts():
            row = select if 0 <= select < len(self._drafts()) else 0
            self.list_widget.setCurrentRow(row)
            self._load(self._drafts()[row])
        else:
            self._current = None
            for edit in (self.subject_edit, self.message_edit):
                edit.blockSignals(True)
                edit.clear()
                edit.blockSignals(False)
            for edit in (self.name_edit, self.mail_edit):
                edit.blockSignals(True)
                edit.setCurrentText("")
                edit.blockSignals(False)
            self.sage_check.blockSignals(True)
            self.sage_check.setChecked(False)
            self.sage_check.blockSignals(False)
            # 前の下書きのメールが sage 解除で戻ってこないように
            self._mail_before_sage = ""

    def _load(self, draft) -> None:
        self._current = draft
        self.subject_edit.blockSignals(True)
        self.subject_edit.setText(draft.subject)
        self.subject_edit.blockSignals(False)
        for edit, value in ((self.name_edit, draft.name),
                            (self.mail_edit, draft.mail)):
            edit.blockSignals(True)
            edit.setCurrentText(value)
            edit.blockSignals(False)
        self._mail_before_sage = "" if self._is_sage(draft.mail) \
            else draft.mail
        self.sage_check.blockSignals(True)
        self.sage_check.setChecked(self._is_sage(draft.mail))
        self.sage_check.blockSignals(False)
        self.message_edit.blockSignals(True)
        self.message_edit.setPlainText(draft.message)
        self.message_edit.blockSignals(False)

    def _on_select(self, row: int) -> None:
        drafts = self._drafts()
        if 0 <= row < len(drafts):
            self._load(drafts[row])

    def _autosave(self, identity: str | None = None) -> None:
        if self._current is None:
            # 下書き0件の画面で直接打ち始めても消えないよう新規作成する
            # （名前・メール・sageだけ先に入れた場合も消さない）
            if not (self.subject_edit.text().strip()
                    or self.message_edit.toPlainText().strip()
                    or self.name_edit.currentText().strip()
                    or self.mail_edit.currentText().strip()):
                return
            from .drafts import Draft
            board = self.window.current_board
            thread = self.window.current_thread
            self._current = Draft(
                kind=self.kind,
                board_url=board.url if board else "",
                board_name=board.name if board else "",
                dat_name=thread.dat_name
                if thread and self.kind == "reply" else "",
                thread_title=thread.title
                if thread and self.kind == "reply" else "")
            self.store.add(self._current)
            self.list_widget.blockSignals(True)
            self.list_widget.clear()
            for draft in self._drafts():
                self.list_widget.addItem(draft.label)
            self.list_widget.setCurrentRow(
                self._drafts().index(self._current))
            self.list_widget.blockSignals(False)
        from .write_identity import normalize_mail, normalize_name
        self._current.subject = self.subject_edit.text()
        self._current.name = normalize_name(
            self.name_edit.currentText())
        self._current.mail = normalize_mail(
            self.mail_edit.currentText())
        if identity == "name":
            self._current.name_set = True
        elif identity == "mail":
            self._current.mail_set = True
        self._current.message = self.message_edit.toPlainText()
        self.store.update(self._current)
        row = self.list_widget.currentRow()
        if row >= 0:
            self.list_widget.item(row).setText(self._current.label)

    def _new(self) -> None:
        from .drafts import Draft
        board = self.window.current_board
        thread = self.window.current_thread
        draft = Draft(
            kind=self.kind,
            board_url=board.url if board else "",
            board_name=board.name if board else "",
            dat_name=thread.dat_name if thread and self.kind == "reply"
            else "",
            thread_title=thread.title if thread else "")
        self.store.add(draft)
        self._refresh(select=0)
        self.message_edit.setFocus()

    def _delete(self) -> None:
        if self._current is not None:
            self.store.remove(self._current)
            self._current = None
            self._refresh(select=0)

    def _post(self) -> None:
        if self._current is None:
            return
        self._autosave()
        self.accept()
        self.window.open_draft(self._current)
