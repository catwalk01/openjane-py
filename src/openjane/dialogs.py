"""3ペインGUI — 板ツリー | スレッド一覧 | スレッド表示。

旧 OpenJane の Main.pas（3ペイン）に対応する現代版。
スレッド表示は QWebEngineView でスキンHTMLを描画するので、
絵文字はカラーフォントでそのまま表示される。

起動: python -m openjane.app [--log-dir DIR] [--skin DIR]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PySide6.QtCore import (QObject, Qt, QThread, QTimer, QUrl, Signal,
                            Slot)
from PySide6.QtGui import QAction, QCursor, QDesktopServices, QPixmap
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QDockWidget, QFormLayout,
                               QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMainWindow,
                               QMenu, QMessageBox,
                               QPlainTextEdit, QPushButton, QScrollArea, QTextBrowser,
                               QSpinBox, QSplitter, QTabWidget, QTableWidget,
                               QTableWidgetItem, QToolBar, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from .aa import load_aa_list
from .asyncutil import _fail_reason, run_async
from .bbsmenu import BbsMenuStore
from .boardcfg import BoardCustomize
from .brd import BrdStore
from .commands import CommandSet
from .config import Settings
from .dat import (decode, parse_bbsmenu, parse_dat, parse_relocation,
                  parse_setting_txt, parse_subject)
from .external import ExternalBoards
from .favorites import Favorite, Favorites
from .keyconf import KeyConf, load_gestures
from .loglayout import BoardLog, board_folder
from .model import Board, Thread
from .net import fetch, merge_diff
from .ng import NGFilter
from .post import Poster, PostResult, PostStatus
from .readstate import ReadState
from .render import body_to_html
from .replace import Replacer
from .samba import WriteWait
from .search import LogSearch
from .session import RecentList, Session, TextList, append_kakikomi
from .skin import Skin
from .susie import SusieLoader

BBSMENU_URL = "https://menu.5ch.io/bbsmenu.html"



class SearchDialog(QDialog):
    """ログ検索（datフォルダ内のみ）。

    入力するそばから即時検索。演算子: 空白=AND、|=OR、!=NOT、
    "フレーズ"、title:/board:/name:/id: フィールド指定、正規表現切替。
    """

    def __init__(self, parent, window: "object"):
        super().__init__(parent)
        self.window = window
        self.setWindowTitle("ログ検索（datフォルダ内）")
        self.resize(860, 560)
        self.query_edit = QComboBox(self)
        self.query_edit.setEditable(True)
        self.query_edit.addItems(window.search_history.items)
        self.query_edit.setCurrentText("")
        self.query_edit.lineEdit().setPlaceholderText(
            "検索語（空白=AND、|=OR、!=NOT、title:〜、正規表現も可）")
        self.scope_combo = QComboBox(self)
        self.scope_combo.addItems(["本文＋タイトル", "本文のみ", "タイトルのみ"])
        self.regex_check = QCheckBox("正規表現", self)
        self.case_check = QCheckBox("大文字小文字を区別", self)
        self.count_label = QLabel("", self)
        self.results = QListWidget(self)
        self.results.itemDoubleClicked.connect(self._open_hit)
        top = QHBoxLayout()
        top.addWidget(self.query_edit)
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
        layout.addWidget(self.results)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self._run_search)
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
            label.setWordWrap(True)
            for term in terms:
                label.setText(_re.sub(
                    _re.escape(_html.escape(term)),
                    lambda m: f"<b style='background:#ffe58a'>{m.group(0)}</b>",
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
        self.on_image = lambda url: None
        self.on_url_exec = lambda url: False
        self.on_res_key = lambda payload: None
        self.on_font_size = lambda delta: None
        self.on_context_menu = lambda pos: None
        self.on_gesture = lambda seq: None
        self.on_external = lambda url: QDesktopServices.openUrl(QUrl(url))
        self._gesture_points: list = []
        self.on_hover = lambda url: None
        self._digit_buffer = ""
        self.anchorClicked.connect(self._on_anchor)

    def wheelEvent(self, event) -> None:
        # Ctrl+ホイールでスレ欄の文字サイズ変更
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = 1 if event.angleDelta().y() > 0 else -1
            self.on_font_size(delta)
            event.accept()
            return
        super().wheelEvent(event)

    def contextMenuEvent(self, event):  # noqa: N802
        # ジェスチャ直後の右クリックメニューは出さない
        if getattr(self, "_gesture_done", False):
            self._gesture_done = False
            return
        self.on_context_menu(event.pos())

    def loadResource(self, resource_type, url):  # noqa: N802
        # 外部リソース（画像等）は読み込まない（同期取得で固まるため）
        return None

    def _on_anchor(self, url: QUrl) -> None:
        text = url.toString()
        if url.fragment().startswith("res"):
            try:
                self.on_res_key(f"jump:{int(url.fragment()[3:])}")
            except ValueError:
                pass
            return
        if url.path().lower().endswith(self.IMAGE_EXTS):
            self.on_image(text)
            return
        if url.scheme() in ("http", "https"):
            if not self.on_url_exec(text):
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

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key == Qt.Key.Key_Home:
            self.verticalScrollBar().setValue(0)
            return
        if key == Qt.Key.Key_End:
            bar = self.verticalScrollBar()
            bar.setValue(bar.maximum())
            return
        if key == Qt.Key.Key_Backspace:
            self.on_res_key(
                "forward" if event.modifiers()
                & Qt.KeyboardModifier.ShiftModifier else "back")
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
        super().keyPressEvent(event)


class ImageViewerDialog(QDialog):
    """画像ビューア。VwCache にキャッシュし、非同期に取得して表示する。"""

    def __init__(self, parent, url: str, cache_dir: Path | None = None,
                 proxy: str = "", decode=None):
        self._decode = decode
        super().__init__(parent)
        self.setWindowTitle(url)
        self.resize(800, 600)
        self.label = QLabel("読み込み中…", self)
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        scroll = QScrollArea(self)
        scroll.setWidget(self.label)
        scroll.setWidgetResizable(True)
        layout = QVBoxLayout(self)
        layout.addWidget(scroll)
        self.cache_path = None
        if cache_dir is not None:
            import hashlib
            cache_dir.mkdir(parents=True, exist_ok=True)
            digest = hashlib.sha256(url.encode()).hexdigest()
            self.cache_path = cache_dir / f"{digest}.vch"
            if self.cache_path.exists():
                self._show(self.cache_path.read_bytes())
                return
        run_async(self, lambda: fetch(url, proxy=proxy), self.on_loaded)

    def _show(self, body: bytes) -> bool:
        pixmap = self._decode(body) if self._decode else None
        if pixmap is None:
            pixmap = QPixmap()
            if not pixmap.loadFromData(body):
                pixmap = None
        if pixmap is None:
            self.label.setText("画像として読めませんでした")
            return False
        self.label.setPixmap(pixmap)
        self.label.resize(pixmap.size())
        return True

    def on_loaded(self, result) -> None:
        if result.status != 200:
            self.label.setText(f"取得に失敗（{_fail_reason(result)}）")
            return
        if self._show(result.body) and self.cache_path is not None:
            self.cache_path.write_bytes(result.body)


class ExternalBoardDialog(QDialog):
    """外部板登録ダイアログ（板名＋URL）。"""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("外部板登録")
        self.name_edit = QLineEdit(self)
        self.name_edit.setPlaceholderText("例: したらば・なんでも実況")
        self.url_edit = QLineEdit(self)
        self.url_edit.setPlaceholderText(
            "例: https://jbbs.shitaraba.net/game/12345/")
        form = QFormLayout()
        form.addRow("板名", self.name_edit)
        form.addRow("URL", self.url_edit)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def values(self) -> tuple[str, str]:
        return self.name_edit.text().strip(), self.url_edit.text().strip()


class NGDialog(QDialog):
    """NG ルール追加ダイアログ。"""

    KINDS = [("word", "NGワード（本文）"), ("name", "NGネーム"),
             ("mail", "NGメール"), ("id", "NG ID"), ("regex", "正規表現（本文）")]

    def __init__(self, parent):
        super().__init__(parent)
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
        layout.addLayout(form)
        layout.addWidget(buttons)

    def rule(self) -> tuple[str, str]:
        kind = self.KINDS[self.kind_combo.currentIndex()][0]
        return kind, self.pattern_edit.text().strip()


class SettingsDialog(QDialog):
    """設定ダイアログ（Jane Style式: 左ツリー＋右ページ）。

    [基本] 一般/書き込み/User
    [機能] あぼーん/接続
    [外観] スレ覧項目/表示
    [ビューア] キャッシュ
    """

    COLUMNS = ["番号", "タイトル", "レス", "取得", "新着", "since",
               "勢い", "板"]

    def __init__(self, parent, settings: Settings, window=None):
        super().__init__(parent)
        self.window = window
        self.setWindowTitle("設定")
        self.resize(720, 540)
        from PySide6.QtWidgets import QStackedWidget
        self.tree = QTreeWidget(self)
        self.tree.setHeaderHidden(True)
        self.tree.setFixedWidth(180)
        self.pages = QStackedWidget(self)
        self._page_index: dict[str, int] = {}

        def add_page(category: str, name: str, widget: QWidget) -> None:
            index = self.pages.addWidget(widget)
            self._page_index[f"{category}/{name}"] = index
            for i in range(self.tree.topLevelItemCount()):
                cat_item = self.tree.topLevelItem(i)
                if cat_item.text(0) == category:
                    break
            else:
                cat_item = QTreeWidgetItem([category])
                self.tree.addTopLevelItem(cat_item)
                cat_item.setExpanded(True)
            item = QTreeWidgetItem([name])
            item.setData(0, 0x0100, index)
            cat_item.addChild(item)

        def form_page(rows) -> QWidget:
            page = QWidget(self)
            form = QFormLayout(page)
            for label, widget in rows:
                if label:
                    form.addRow(label, widget)
                else:
                    form.addRow(widget)
            return page

        # [基本] 一般
        self.restore_check = QCheckBox(
            "終了時に開いていたスレ・板を次回起動時に開く", self)
        self.restore_check.setChecked(settings.restore_session)
        self.sound_check = QCheckBox("スレッド更新時に効果音を鳴らす", self)
        self.sound_check.setChecked(settings.sound_on_update)
        self.embed_check = QCheckBox("画像サムネイルを埋め込む", self)
        self.embed_check.setChecked(settings.embed_images)
        self.theme_combo = QComboBox(self)
        self.theme_combo.addItems(["ライト", "ダーク"])
        self.theme_combo.setCurrentIndex(
            1 if settings.theme == "dark" else 0)
        add_page("基本", "一般", form_page([
            ("", self.restore_check), ("", self.sound_check),
            ("", self.embed_check), ("テーマ", self.theme_combo)]))

        # [基本] 書き込み
        self.default_name = QLineEdit(settings.default_name, self)
        self.default_mail = QLineEdit(settings.default_mail, self)
        self.kakikomi_check = QCheckBox(
            "書き込み履歴を kakikomi.txt に保存する", self)
        self.kakikomi_check.setChecked(settings.record_kakikomi)
        self.wait_adjust = QSpinBox(self)
        self.wait_adjust.setRange(0, 600)
        self.wait_adjust.setValue(settings.write_wait_adjust)
        add_page("基本", "書き込み", form_page([
            ("既定の名前", self.default_name),
            ("既定のメール", self.default_mail),
            ("", self.kakikomi_check),
            ("Sambaカウント補正（秒）", self.wait_adjust)]))

        # [基本] User
        self.account_id = QLineEdit(settings.account_id, self)
        self.account_password = QLineEdit(settings.account_password, self)
        self.account_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.session_id = QLineEdit(settings.session_id, self)
        self.be_mail = QLineEdit(settings.be_mail, self)
        self.be_password = QLineEdit(settings.be_password, self)
        self.be_confirm = QCheckBox("BE付き書き込み前に確認する", self)
        self.be_confirm.setChecked(settings.be_confirm)
        self.be_checkout = QSpinBox(self)
        self.be_checkout.setRange(0, 1440)
        self.be_checkout.setSuffix(" 分（0=無効）")
        self.be_checkout.setValue(settings.be_checkout_minutes)
        self.be_password.setEchoMode(QLineEdit.EchoMode.Password)
        add_page("基本", "User", form_page([
            ("●ユーザーID", self.account_id),
            ("●パスワード", self.account_password),
            ("セッションID (sid)", self.session_id),
            ("BEメール", self.be_mail),
            ("BEパスワード", self.be_password),
            ("BE確認", self.be_confirm),
            ("BE自動チェックアウト", self.be_checkout),
            ("", QLabel("※パスワードは設定ファイルに平文で保存されます",
                        self))]))

        # [機能] あぼーん
        self.transparent_check = QCheckBox(
            "透明あぼーん（完全非表示）", self)
        self.transparent_check.setChecked(settings.ng_transparent)
        ng_button = QPushButton("NG管理を開く", self)
        ng_button.clicked.connect(
            lambda: window.manage_ng() if window else None)
        add_page("機能", "あぼーん", form_page([
            ("", self.transparent_check), ("", ng_button)]))

        # [機能] 接続
        self.proxy_url = QLineEdit(settings.proxy_url, self)
        self.proxy_url.setPlaceholderText("http://127.0.0.1:8080")
        self.external_browser = QLineEdit(settings.external_browser, self)
        self.external_browser.setPlaceholderText(
            r"C:\Program Files\...\chrome.exe（空=既定ブラウザ）")
        self.log_dir_path = QLineEdit(settings.log_dir_path, self)
        self.skin_path = QLineEdit(settings.skin_path, self)
        self.skin_path.setPlaceholderText(
            "空=実行ファイル直下のskin、無ければ既定（再起動後に反映）")
        self.log_dir_path.setPlaceholderText("空=既定（再起動後に反映）")
        self.image_cache_path = QLineEdit(settings.image_cache_path, self)
        self.image_cache_path.setPlaceholderText("空=ログフォルダ/VwCache")
        def with_browse(edit, directory=False):
            row = QWidget(self)
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            button = QPushButton("参照…", row)

            def pick():
                from PySide6.QtWidgets import QFileDialog
                if directory:
                    path = QFileDialog.getExistingDirectory(
                        self, "フォルダを選択", edit.text())
                else:
                    path, _ = QFileDialog.getOpenFileName(
                        self, "実行ファイルを選択", edit.text(),
                        "実行ファイル (*.exe);;すべて (*)")
                if path:
                    edit.setText(path)
            button.clicked.connect(pick)
            layout.addWidget(edit, 1)
            layout.addWidget(button)
            return row

        add_page("機能", "接続", form_page([
            ("Proxy", self.proxy_url),
            ("外部ブラウザのパス", with_browse(self.external_browser)),
            ("ログフォルダのパス",
             with_browse(self.log_dir_path, directory=True)),
            ("スキンフォルダ",
             with_browse(self.skin_path, directory=True)),
            ("画像キャッシュフォルダ",
             with_browse(self.image_cache_path, directory=True))]))

        # [外観] スレ覧項目
        self.column_checks: dict[str, QCheckBox] = {}
        column_rows = []
        for col in self.COLUMNS:
            check = QCheckBox(col, self)
            check.setChecked(col not in settings.hidden_columns)
            check.setEnabled(col != "タイトル")
            self.column_checks[col] = check
            column_rows.append(("", check))
        add_page("外観", "スレ覧項目", form_page(column_rows))

        # [外観] 表示
        self.font_size = QSpinBox(self)
        self.font_size.setRange(8, 40)
        self.font_size.setValue(settings.font_size)
        self.font_size_board = QSpinBox(self)
        self.font_size_board.setRange(8, 32)
        self.font_size_board.setValue(settings.font_size_board)
        self.font_size_list = QSpinBox(self)
        self.font_size_list.setRange(8, 32)
        self.font_size_list.setValue(settings.font_size_list)
        self.font_size_board_tab = QSpinBox(self)
        self.font_size_board_tab.setRange(8, 32)
        self.font_size_board_tab.setValue(settings.font_size_board_tab)
        self.font_size_thread_tab = QSpinBox(self)
        self.font_size_thread_tab.setRange(8, 32)
        self.font_size_thread_tab.setValue(settings.font_size_thread_tab)
        self.skin_name = QLineEdit(settings.skin_name, self)
        add_page("外観", "表示", form_page([
            ("スレ欄フォントサイズ", self.font_size),
            ("板一覧フォントサイズ", self.font_size_board),
            ("スレ一覧フォントサイズ", self.font_size_list),
            ("板タブフォントサイズ", self.font_size_board_tab),
            ("スレタブフォントサイズ", self.font_size_thread_tab),
            ("スキン名", self.skin_name)]))

        # [ビューア] キャッシュ
        self.cache_check = QCheckBox("画像ビューアのキャッシュを使う", self)
        self.cache_check.setChecked(settings.image_cache)
        add_page("ビューア", "キャッシュ", form_page([("", self.cache_check)]))

        self.tree.itemClicked.connect(self._on_tree_clicked)
        first = self.tree.topLevelItem(0).child(0)
        self.tree.setCurrentItem(first)
        self.pages.setCurrentIndex(0)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        body = QHBoxLayout()
        body.addWidget(self.tree)
        body.addWidget(self.pages)
        layout = QVBoxLayout(self)
        layout.addLayout(body)
        layout.addWidget(buttons)

    def _on_tree_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        index = item.data(0, 0x0100)
        if index is not None:
            self.pages.setCurrentIndex(index)

    def apply_to(self, settings: Settings) -> None:
        settings.restore_session = self.restore_check.isChecked()
        settings.sound_on_update = self.sound_check.isChecked()
        settings.embed_images = self.embed_check.isChecked()
        settings.theme = "dark" if self.theme_combo.currentIndex() else "light"
        settings.default_name = self.default_name.text()
        settings.default_mail = self.default_mail.text()
        settings.record_kakikomi = self.kakikomi_check.isChecked()
        settings.write_wait_adjust = self.wait_adjust.value()
        settings.account_id = self.account_id.text()
        settings.account_password = self.account_password.text()
        settings.session_id = self.session_id.text()
        settings.be_mail = self.be_mail.text()
        settings.be_password = self.be_password.text()
        settings.be_confirm = self.be_confirm.isChecked()
        settings.be_checkout_minutes = self.be_checkout.value()
        settings.ng_transparent = self.transparent_check.isChecked()
        settings.proxy_url = self.proxy_url.text().strip()
        settings.external_browser = self.external_browser.text().strip()
        settings.log_dir_path = self.log_dir_path.text().strip()
        settings.skin_path = self.skin_path.text().strip()
        settings.image_cache_path = self.image_cache_path.text().strip()
        settings.hidden_columns = [
            col for col, check in self.column_checks.items()
            if not check.isChecked()]
        settings.font_size = self.font_size.value()
        settings.font_size_board = self.font_size_board.value()
        settings.font_size_list = self.font_size_list.value()
        settings.font_size_board_tab = self.font_size_board_tab.value()
        settings.font_size_thread_tab = self.font_size_thread_tab.value()
        settings.skin_name = self.skin_name.text().strip() or "default"
        settings.image_cache = self.cache_check.isChecked()


class NGManagerDialog(QDialog):
    """NG管理（種別ごとの一覧・追加・削除、Jane txt 取り込み/書き出し）。"""

    KINDS = NGDialog.KINDS + [("thread", "NGThread（スレタイ）"),
                              ("ex", "NGEx（複合条件）")]

    def __init__(self, parent, ng_filter: NGFilter, log_dir: Path):
        super().__init__(parent)
        self.ng_filter = ng_filter
        self.log_dir = log_dir
        self.setWindowTitle("NG管理")
        self.resize(560, 520)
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

        layout = QVBoxLayout(self)
        layout.addWidget(self.kind_combo)
        layout.addWidget(self.list_widget)
        row = QHBoxLayout()
        row.addWidget(self.pattern_edit)
        row.addWidget(add_button)
        row.addWidget(delete_button)
        layout.addLayout(row)
        row2 = QHBoxLayout()
        row2.addWidget(import_button)
        row2.addWidget(export_button)
        row2.addWidget(close_button)
        layout.addLayout(row2)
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
                self.list_widget.addItem(label)

    def add_rule(self) -> None:
        pattern = self.pattern_edit.text().strip()
        if pattern:
            self.ng_filter.add(self._kind(), pattern)
            self.pattern_edit.clear()
            self.refresh()

    def delete_rule(self) -> None:
        item = self.list_widget.currentItem()
        if item is None:
            return
        pattern = item.text().split("  （")[0]
        self.ng_filter.rules = [
            r for r in self.ng_filter.rules
            if not (r.kind == self._kind() and r.pattern == pattern)]
        self.refresh()

    def import_txt(self) -> None:
        added = self.ng_filter.import_jane_txt(self.log_dir)
        QMessageBox.information(self, "NG取り込み", f"{added} 件取り込みました")
        self.refresh()

    def export_txt(self) -> None:
        self.ng_filter.export_jane_txt(self.log_dir)
        QMessageBox.information(self, "NG書き出し",
                                "NGnames.txt 等に書き出しました")


class WriteDialog(QDialog):
    """書き込み画面（旧 UWriteForm 相当）。

    確認画面フロー、名前・メール履歴（name.dat/mail.dat）、
    AA入力支援（AAList.txt）、Samba待ちカウントダウン（WriteWait.ini）対応。
    """

    def __init__(self, parent, poster: Poster, board: Board,
                 thread: Thread | None, time_value: int | None = None,
                 window=None, draft=None):
        super().__init__(parent)
        self.poster = poster
        self.board = board
        self.thread = thread
        self.window = window
        # 書き込み time はサーバ時刻基準（未来からの書き込み禁止対策）
        self.time_value = time_value
        self.confirm_fields: dict[str, str] | None = None
        self.setWindowTitle(
            "新規スレッド作成" if thread is None
            else f"書き込み — {thread.title}")
        self.resize(560, 460)

        settings = window.settings if window else Settings()
        custom = window.board_customize.for_board(board.url) \
            if window else None
        form = QFormLayout()
        self.subject_edit = QLineEdit(self)
        if thread is None:
            form.addRow("タイトル", self.subject_edit)
        else:
            self.subject_edit.hide()
        self.name_edit = QComboBox(self)
        self.name_edit.setEditable(True)
        if window:
            self.name_edit.addItems(window.name_history.items)
        self.name_edit.setCurrentText(
            (custom.name if custom and custom.name else "")
            or settings.default_name)
        form.addRow("名前", self.name_edit)
        self.mail_edit = QComboBox(self)
        self.mail_edit.setEditable(True)
        if window:
            self.mail_edit.addItems(window.mail_history.items)
        self.mail_edit.setCurrentText(
            (custom.mail if custom and custom.mail else "")
            or settings.default_mail)
        self.sage_check = QCheckBox("sage", self)
        self.sage_check.toggled.connect(
            lambda on: self.mail_edit.setCurrentText("sage" if on else ""))
        mail_row = QWidget(self)
        mail_layout = QHBoxLayout(mail_row)
        mail_layout.setContentsMargins(0, 0, 0, 0)
        mail_layout.addWidget(self.mail_edit)
        mail_layout.addWidget(self.sage_check)
        form.addRow("メール", mail_row)
        # BE（チェックで有効/無効、実行ファイルと同じフォルダのBEIDList.txtで複数アカウント切替）
        from .be import BEAccount, find_be_list, load_be_list
        self.be_accounts = []
        be_path = find_be_list(window.log_dir if window else None)
        if be_path is not None:
            self.be_accounts = load_be_list(be_path)
        if settings.be_mail and all(
                a.mail != settings.be_mail for a in self.be_accounts):
            self.be_accounts.insert(
                0, BEAccount(settings.be_mail, settings.be_password))
        self.be_check = QCheckBox("BE", self)
        be_on = bool(self.be_accounts)
        # 経過時間でBE自動チェックアウト。最終使用時刻は設定に保存するので
        # 再起動後も効く。ここで時刻を消すと次に開いたとき復活するので消さない。
        self._be_touched = False
        self._be_confirmed_label: str | None = None
        self._posted_with_be = False
        if be_on and self._be_checkout_due(settings):
            be_on = False
            from .be import clear_be_cookies
            clear_be_cookies(self.poster.jar)
            self.poster.save_cookies()
        self.be_check.setChecked(be_on)
        self.be_combo = QComboBox(self)
        self.be_combo.addItems([a.label for a in self.be_accounts])
        self.be_combo.setEnabled(self.be_check.isChecked())
        self.be_check.toggled.connect(self.be_combo.setEnabled)
        # 自分で触ったBE指定は自動チェックアウトで勝手に外さない
        self.be_check.toggled.connect(
            lambda _on: setattr(self, "_be_touched", True))
        self.be_combo.currentIndexChanged.connect(
            lambda _i: setattr(self, "_be_touched", True))
        be_row = QWidget(self)
        be_layout = QHBoxLayout(be_row)
        be_layout.setContentsMargins(0, 0, 0, 0)
        be_layout.addWidget(self.be_check)
        be_layout.addWidget(self.be_combo, 1)
        form.addRow("BE", be_row)
        self.message_edit = QPlainTextEdit(self)
        if draft is not None:
            self.subject_edit.setText(draft.subject)
            if draft.name:
                self.name_edit.setCurrentText(draft.name)
            if draft.mail:
                self.mail_edit.setCurrentText(draft.mail)
            self.message_edit.setPlainText(draft.message)
        form.addRow("本文", self.message_edit)

        self.status_label = QLineEdit(self)
        self.status_label.setReadOnly(True)
        self.aa_button = QPushButton("AA", self)
        self.aa_button.clicked.connect(self.pick_aa)
        self.post_button = QPushButton("書き込む", self)
        self.post_button.clicked.connect(self.do_post)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel, self)
        buttons.rejected.connect(self.reject)
        buttons.addButton(self.aa_button,
                          QDialogButtonBox.ButtonRole.ActionRole)
        buttons.addButton(self.post_button,
                          QDialogButtonBox.ButtonRole.AcceptRole)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.status_label)
        layout.addWidget(buttons)

        # Samba待ちカウントダウン
        self._countdown = QTimer(self)
        self._countdown.timeout.connect(self._tick_countdown)
        self._countdown.start(1000)
        self._tick_countdown()
        # Ctrl+Space でAAリスト（keyconf.ini の aa_list）
        from PySide6.QtGui import QKeySequence, QShortcut
        aa_key = "Ctrl+Space"
        if window is not None:
            aa_key = window.keyconf.keys.get("aa_list") or aa_key
        QShortcut(QKeySequence(aa_key), self, activated=self.pick_aa)

    def _tick_countdown(self) -> None:
        if self.window is None or self.confirm_fields is not None:
            return
        remaining = self.window.write_wait.remaining(
            self.board.url, self.window.settings.write_wait_adjust)
        if remaining > 0:
            self.post_button.setEnabled(False)
            self.post_button.setText(f"書き込む（あと{remaining}秒）")
        else:
            self.post_button.setEnabled(True)
            self.post_button.setText("書き込む")

    def pick_aa(self) -> None:
        if self.window is None:
            return
        entries = load_aa_list(self.window.log_dir / "AAList.txt")
        if not entries:
            QMessageBox.information(
                self, "AA入力支援",
                "AAList.txt がありません（ログフォルダに置いてください）")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("AA選択")
        dialog.resize(420, 480)
        list_widget = QListWidget(dialog)
        for entry in entries:
            list_widget.addItem(entry.title)
        layout = QVBoxLayout(dialog)
        layout.addWidget(list_widget)

        def choose(item):
            entry = entries[list_widget.row(item)]
            self.message_edit.insertPlainText(entry.body)
            dialog.accept()

        list_widget.itemDoubleClicked.connect(choose)
        dialog.exec()

    def _be_checkout_due(self, settings) -> bool:
        import time as _time
        from .be import be_checkout_due
        last = settings.be_last_used or (
            getattr(self.window, "be_last_used", 0) if self.window else 0)
        return be_checkout_due(last, settings.be_checkout_minutes,
                               _time.time())

    def _note_be_used(self) -> None:
        """BEで実際に書けた（確認画面まで進んだ）時刻を保存する。"""
        import time as _time
        now = _time.time()
        if self.window is not None:
            self.window.be_last_used = now
            self.window.settings.be_last_used = now
            self.window.settings.save(
                self.window.log_dir / "config.json")

    def do_post(self) -> None:
        name = self.name_edit.currentText()
        mail = self.mail_edit.currentText()
        message = self.message_edit.toPlainText()
        if not message.strip():
            self.status_label.setText("本文が空です")
            return
        self.post_button.setEnabled(False)
        self.status_label.setText("送信中…")
        be_account = None
        if self.be_check.isChecked() and self.be_accounts:
            be_account = self.be_accounts[self.be_combo.currentIndex()]
            settings = self.window.settings if self.window else None
            # 書き込み欄を開いたまま時間が経った場合もチェックアウトする。
            # 自分で触った指定は外さず、勝手にBEなしで書かずに一度止める。
            if settings is not None and not self._be_touched \
                    and self._be_checkout_due(settings):
                self.be_check.setChecked(False)
                from .be import clear_be_cookies
                clear_be_cookies(self.poster.jar)
                self.poster.save_cookies()
                self.post_button.setEnabled(True)
                self.status_label.setText(
                    "経過時間でBEを自動チェックアウトしました。"
                    "BEなしで書くならもう一度押してください")
                return
            # 確認画面のあとでアカウントを変えたらもう一度確認する
            if settings is not None and settings.be_confirm \
                    and self._be_confirmed_label != be_account.label:
                from PySide6.QtWidgets import QMessageBox
                answer = QMessageBox.question(
                    self, "BE確認",
                    f"BE（{be_account.label}）付きで書き込みますか？")
                if answer != QMessageBox.StandardButton.Yes:
                    self.post_button.setEnabled(True)
                    self.status_label.setText("キャンセルしました")
                    return
                self._be_confirmed_label = be_account.label
        self._posted_with_be = be_account is not None
        if self.confirm_fields is not None:
            job = lambda: self.poster.confirm(
                self.board.url, self.confirm_fields, name=name, mail=mail,
                message=message,
                dat_name=self.thread.dat_name if self.thread else None,
                subject=self.subject_edit.text() if self.thread is None
                else None)
        elif self.thread is None:
            job = lambda: self.poster.post_new_thread(
                self.board.url, subject=self.subject_edit.text(), name=name,
                mail=mail, message=message, time_value=self.time_value)
        else:
            job = lambda: self.poster.post_reply(
                self.board.url, self.thread.dat_name, name=name, mail=mail,
                message=message, time_value=self.time_value)
        from .be import be_login, clear_be_cookies
        inner_job = job
        if be_account is not None:
            def job(be_account=be_account, inner_job=inner_job):
                # 別アカウントのCookieが残ったまま失敗すると
                # 前のアカウントで書き込まれるので先に消す
                clear_be_cookies(self.poster.jar)
                self.poster.save_cookies()
                if not be_login(self.poster.opener, be_account,
                                jar=self.poster.jar):
                    return PostResult(
                        PostStatus.ERROR,
                        "BEログインに失敗しました（書き込みはしていません）")
                self.poster.save_cookies()
                return inner_job()
        else:
            def job(inner_job=inner_job):
                # チェックを外したら前回のBE Cookieも消してから書く
                clear_be_cookies(self.poster.jar)
                self.poster.save_cookies()
                return inner_job()
        run_async(self, job, self.on_posted)

    def on_posted(self, result: PostResult) -> None:
        self.post_button.setEnabled(True)
        if self._posted_with_be and result.status in (
                PostStatus.SUCCESS, PostStatus.CONFIRM):
            self._note_be_used()
        if result.status is PostStatus.SUCCESS:
            if self.window is not None:
                self.window.on_post_success(
                    self.board, self.thread,
                    self.name_edit.currentText(),
                    self.mail_edit.currentText(),
                    self.message_edit.toPlainText(),
                    subject=self.subject_edit.text()
                    if self.thread is None else "")
            self.accept()
        elif result.status is PostStatus.CONFIRM:
            self.confirm_fields = result.confirm_fields
            self.post_button.setText("全責任を負うことを承諾して書き込む")
            self.status_label.setText(
                "書き込み確認画面です。同意文を読んでから押してください")
            if result.confirm_text:
                from PySide6.QtWidgets import QTextBrowser as _TB
                view = _TB(self)
                view.setPlainText(result.confirm_text)
                view.setMaximumHeight(160)
                self.layout().insertWidget(1, view)
        else:
            # Samba規制なら待ち時間を学習して WriteWait.ini に追記
            if self.window is not None:
                learned = self.window.write_wait.learn_from_error(
                    self.board.url, result.message)
                if learned is not None:
                    self.window.write_wait.save(
                        self.window.log_dir / "WriteWait.ini")
                    self.window.write_wait.note_posted(self.board.url)
            self.status_label.setText(f"エラー: {result.message}")
            self._tick_countdown()




class GestureCanvas(QWidget):
    """ジェスチャを描いて方向列を記録するキャンバス（CrxMouse式）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(260, 200)
        self.points: list[tuple[int, int]] = []
        self._drawing = False
        self.on_sequence = lambda seq: None

    def mousePressEvent(self, event) -> None:
        self._drawing = True
        self.points = [(int(event.position().x()),
                        int(event.position().y()))]
        self.update()

    def mouseMoveEvent(self, event) -> None:
        # ボタンを離した後のホバーで軌跡が伸びないようにする
        if self._drawing and event.buttons():
            self.points.append((int(event.position().x()),
                                int(event.position().y())))
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        if not self._drawing:
            return
        self._drawing = False
        self.points.append((int(event.position().x()),
                            int(event.position().y())))
        self.update()
        from .keyconf import gesture_sequence
        seq = gesture_sequence(self.points, threshold=16)
        if seq:
            self.on_sequence(seq)

    def clear(self) -> None:
        self.points = []
        self._drawing = False
        self.update()

    def paintEvent(self, event) -> None:
        from PySide6.QtGui import QColor, QPainter, QPen
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(245, 245, 245))
        painter.setPen(QPen(QColor(180, 180, 180), 1))
        painter.drawRect(self.rect().adjusted(0, 0, -1, -1))
        if not self.points:
            painter.setPen(QColor(120, 120, 120))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                             "ここでドラッグして\nジェスチャを描く")
            return
        painter.setPen(QPen(QColor(30, 120, 220), 3))
        for a, b in zip(self.points, self.points[1:]):
            painter.drawLine(a[0], a[1], b[0], b[1])


class GestureDialog(QDialog):
    """マウスジェスチャ編集（mouse.dat）。描いて割り当てる。"""

    def __init__(self, parent, gestures: dict[str, str]):
        super().__init__(parent)
        self.setWindowTitle("マウスジェスチャ編集")
        self.resize(640, 460)
        self.gestures = dict(gestures)
        self._current_seq = ""
        from PySide6.QtWidgets import (QAbstractItemView, QTableWidget,
                                       QTableWidgetItem)
        self.table = QTableWidget(0, 2, self)
        self.table.setHorizontalHeaderLabels(["ジェスチャ", "アクション"])
        self.table.horizontalHeader().setStretchLastSection(True)
        # セル直接編集は保存に反映されないので読み取り専用・行選択にする
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection)
        self.table.itemClicked.connect(self._on_row)
        self._refresh()
        self.canvas = GestureCanvas(self)
        self.canvas.on_sequence = self._on_drawn
        self.seq_label = QLabel("ジェスチャ: （未入力）", self)
        self.action_combo = QComboBox(self)
        from .keyconf import DEFAULT_ACTIONS
        for name, (_key, caption) in DEFAULT_ACTIONS.items():
            self.action_combo.addItem(f"{caption} ({name})", name)
        self.add_button = QPushButton("このジェスチャに割り当て", self)
        self.add_button.setEnabled(False)  # 描く/選ぶまでは押せない
        self.add_button.clicked.connect(self._add)
        del_button = QPushButton("選択を削除", self)
        del_button.clicked.connect(self._delete)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        right = QVBoxLayout()
        right.addWidget(QLabel(
            "右側でドラッグして描くと方向列になります", self))
        right.addWidget(self.canvas, 1)
        right.addWidget(self.seq_label)
        right.addWidget(self.action_combo)
        right.addWidget(self.add_button)
        right.addWidget(del_button)
        body = QHBoxLayout()
        body.addWidget(self.table, 1)
        body.addLayout(right, 1)
        layout = QVBoxLayout(self)
        layout.addLayout(body, 1)
        layout.addWidget(buttons)  # OK/キャンセルは下部に横並び

    def _on_drawn(self, seq: str) -> None:
        self._current_seq = seq
        self.seq_label.setText(f"ジェスチャ: {seq}")
        self.add_button.setEnabled(bool(seq))
        existing = self.gestures.get(seq)
        if existing:
            idx = self.action_combo.findData(existing)
            if idx >= 0:
                self.action_combo.setCurrentIndex(idx)

    def _on_row(self, item) -> None:
        seq = self.table.item(item.row(), 0).text()
        self.canvas.clear()  # 前の軌跡と選択中のジェスチャを混同しない
        self._on_drawn(seq)

    def _refresh(self) -> None:
        from PySide6.QtWidgets import QTableWidgetItem
        from .keyconf import DEFAULT_ACTIONS
        self.table.setRowCount(0)
        for seq, action in sorted(self.gestures.items()):
            caption = DEFAULT_ACTIONS.get(action, ("", action))[1]
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, 0, QTableWidgetItem(seq))
            self.table.setItem(row, 1, QTableWidgetItem(
                f"{caption} ({action})"))

    def _add(self) -> None:
        if self._current_seq:
            self.gestures[self._current_seq] = \
                self.action_combo.currentData()
            self._refresh()
            # 割り当てた行を選択状態にして結果が見えるようにする
            for row in range(self.table.rowCount()):
                if self.table.item(row, 0).text() == self._current_seq:
                    self.table.setCurrentCell(row, 0)
                    break

    def _delete(self) -> None:
        row = self.table.currentRow()
        if row >= 0 and self.table.item(row, 0) is not None:
            seq = self.table.item(row, 0).text()
            self.gestures.pop(seq, None)
            if seq == self._current_seq:
                self._current_seq = ""
                self.seq_label.setText("ジェスチャ: （未入力）")
                self.add_button.setEnabled(False)
            self._refresh()


def set_window_on_top(window, on: bool) -> None:
    """最前面固定を切り替える。

    setWindowFlags はウィンドウを一旦隠すので、そのまま show() すると
    最大化・全画面が解除されてしまう。状態と位置・サイズを保存して
    復元する。
    """
    state = window.windowState()
    geometry = window.geometry()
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
        self.resize(900, 700)
        self.setCentralWidget(view)
        view.show()
        menu = self.menuBar().addMenu("ウィンドウ(&W)")
        menu.addAction("タブに戻す(&T)", self.reattach)
        menu.addAction("新着チェック(&N)",
                       lambda: main.check_new_only())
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
        self.resize(640, 480)
        from PySide6.QtWidgets import QListWidget
        self.list_widget = QListWidget(self)
        self.list_widget.currentRowChanged.connect(self._on_select)
        self.subject_edit = QLineEdit(self)
        self.subject_edit.setPlaceholderText("スレッドタイトル")
        self.subject_edit.setVisible(kind == "thread")
        self.name_edit = QLineEdit(self)
        self.name_edit.setPlaceholderText("名前")
        self.mail_edit = QLineEdit(self)
        self.mail_edit.setPlaceholderText("メール")
        self.message_edit = QPlainTextEdit(self)
        self.message_edit.setPlaceholderText("本文（自動保存）")
        for edit in (self.subject_edit, self.name_edit, self.mail_edit):
            edit.textChanged.connect(self._autosave)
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
        left = QVBoxLayout()
        left.addWidget(self.list_widget, 1)
        left.addWidget(new_button)
        left.addWidget(del_button)
        right = QVBoxLayout()
        right.addWidget(self.subject_edit)
        right.addWidget(self.name_edit)
        right.addWidget(self.mail_edit)
        right.addWidget(self.message_edit, 1)
        right.addWidget(post_button)
        right.addWidget(close_button)
        layout = QHBoxLayout(self)
        layout.addLayout(left, 1)
        layout.addLayout(right, 2)
        self._current = None
        self._refresh(select=0)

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
            for edit in (self.subject_edit, self.name_edit,
                         self.mail_edit, self.message_edit):
                edit.blockSignals(True)
                edit.clear()
                edit.blockSignals(False)

    def _load(self, draft) -> None:
        self._current = draft
        for edit, value in ((self.subject_edit, draft.subject),
                            (self.name_edit, draft.name),
                            (self.mail_edit, draft.mail)):
            edit.blockSignals(True)
            edit.setText(value)
            edit.blockSignals(False)
        self.message_edit.blockSignals(True)
        self.message_edit.setPlainText(draft.message)
        self.message_edit.blockSignals(False)

    def _on_select(self, row: int) -> None:
        drafts = self._drafts()
        if 0 <= row < len(drafts):
            self._load(drafts[row])

    def _autosave(self) -> None:
        if self._current is None:
            # 下書き0件の画面で直接打ち始めても消えないよう新規作成する
            if not (self.subject_edit.text().strip()
                    or self.message_edit.toPlainText().strip()):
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
        self._current.subject = self.subject_edit.text()
        self._current.name = self.name_edit.text()
        self._current.mail = self.mail_edit.text()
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
