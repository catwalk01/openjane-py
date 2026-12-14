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
from .dialogs import (ExternalBoardDialog, GestureDialog,
                      ImageViewerDialog,
                      NGDialog, NGManagerDialog, SearchDialog,
                      SettingsDialog, ThreadView, WriteDialog)
from .loglayout import BoardLog, board_folder, migrate_legacy_log_dir
from .model import Board, Thread
from .net import fetch, merge_diff
from .ng import NGFilter
from .post import Poster, PostResult, PostStatus
from .readstate import ReadState
from .render import body_to_html, image_urls
from .replace import Replacer
from .samba import WriteWait
from .search import LogSearch
from .session import RecentList, Session, TextList, append_kakikomi
from .skin import Skin
from .susie import SusieLoader

BBSMENU_URL = "https://menu.5ch.io/bbsmenu.html"

# レス表示欄の固定キー＋マウスジェスチャ（mouse.dat）
RES_VIEW_JS = r"""
(function() {
  if (window.__ojInstalled) return;
  window.__ojInstalled = true;
  function resList() {
    return Array.from(document.querySelectorAll('.res[id^="res"]'));
  }
  window.__ojScrollRes = function(step) {
    const list = resList();
    if (!list.length) return;
    const y = window.scrollY + 4;
    let idx = 0;
    list.forEach((el, i) => { if (el.offsetTop <= y) idx = i; });
    const next = list[Math.min(list.length - 1, Math.max(0, idx + step))];
    next.scrollIntoView({block: 'start'});
  };
  let numBuf = '', numTimer = null;
  document.addEventListener('keydown', function(e) {
    if (/^[0-9]$/.test(e.key)) {
      numBuf += e.key;
      clearTimeout(numTimer);
      numTimer = setTimeout(function() {
        const n = parseInt(numBuf, 10);
        numBuf = '';
        if (n > 0) {
          if (e.ctrlKey) location.href = 'ojkey:popup:' + n;
          else location.href = 'ojkey:jump:' + n;
        }
      }, 600);
      return;
    }
    if (e.key === 'Backspace') {
      e.preventDefault();
      location.href = e.shiftKey ? 'ojkey:back' : 'ojkey:forward';
    } else if (e.key === 'Home') {
      window.scrollTo(0, 0);
    } else if (e.key === 'End') {
      window.scrollTo(0, document.body.scrollHeight);
    }
  });
  // 右ボタンドラッグのジェスチャ
  let points = null;
  document.addEventListener('contextmenu', function(e) {
    if (points && points.length > 2) e.preventDefault();
  });
  document.addEventListener('mousedown', function(e) {
    if (e.button === 2) points = [[e.clientX, e.clientY]];
  });
  document.addEventListener('mousemove', function(e) {
    if (points) points.push([e.clientX, e.clientY]);
  });
  document.addEventListener('mouseup', function(e) {
    if (e.button !== 2 || !points) return;
    const pts = points; points = null;
    let seq = [], ax = pts[0][0], ay = pts[0][1];
    for (const [x, y] of pts.slice(1)) {
      const dx = x - ax, dy = y - ay;
      if (Math.abs(dx) < 24 && Math.abs(dy) < 24) continue;
      const dir = Math.abs(dx) >= Math.abs(dy)
        ? (dx > 0 ? '→' : '←') : (dy > 0 ? '↓' : '↑');
      if (seq[seq.length - 1] !== dir) seq.push(dir);
      ax = x; ay = y;
    }
    if (seq.length) location.href = 'ojgesture:' + encodeURIComponent(seq.join(''));
  });
})();
"""


def _resource_root() -> Path:
    """同梱リソースのルート。PyInstaller 凍結時は _MEIPASS を指す。"""
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parents[2]


DEFAULT_SKIN = _resource_root() / "skins" / "default"


def default_log_dir() -> Path:
    """既定のログ保存先。実行ファイル直下の Log フォルダ。

    中のカテゴリ/板名サブフォルダ構造は従来どおり。
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "Log"
    return Path("Log")


def install_crash_log(log_dir: Path) -> None:
    """未捕捉例外を log_dir/crash.log に残す。

    console=False の exe は落ちてもトレースバックが見えないため、
    実機で問題が起きたときに内容を送ってもらえるようにする。
    """
    import threading
    import traceback
    from datetime import datetime

    def write(exc_type, exc, tb) -> None:
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
            with open(log_dir / "crash.log", "a", encoding="utf-8") as f:
                f.write(f"\n=== {datetime.now().isoformat()} ===\n")
                traceback.print_exception(exc_type, exc, tb, file=f)
        except OSError:
            pass

    def hook(exc_type, exc, tb) -> None:
        write(exc_type, exc, tb)
        sys.__excepthook__(exc_type, exc, tb)

    sys.excepthook = hook
    threading.excepthook = lambda args: write(
        args.exc_type, args.exc_value, args.exc_traceback)
    # ネイティブクラッシュ（segfault等）は excepthook を通らないため、
    # faulthandler で全スレッドの Python スタックを crash.log に残す。
    # ファイルは開いたまま保持する必要がある。
    try:
        import faulthandler
        log_dir.mkdir(parents=True, exist_ok=True)
        fault_file = open(log_dir / "crash.log", "a", encoding="utf-8")
        faulthandler.enable(file=fault_file, all_threads=True)
        install_crash_log._fault_file = fault_file  # 参照を保持
    except (OSError, RuntimeError):
        pass


class DetachedThreadWindow(QMainWindow):
    """分離したスレッドウィンドウ。閉じると元のタブに戻る。"""

    def __init__(self, main: "MainWindow", view, title: str):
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
        menu.addAction("閉じる(&C)", self.close)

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


class MainWindow(QMainWindow):
    def __init__(self, log_dir: Path, skin_dir: Path):
        super().__init__()
        self.setWindowTitle("OpenJane-Py")
        self.resize(1400, 900)
        self.log_dir = log_dir
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.skin_dir = skin_dir
        self.settings = Settings.load(log_dir / "config.json")
        self.skin = Skin(skin_dir)
        self.searcher = LogSearch(log_dir, log_dir / "search.db")
        self.current_board: Board | None = None
        # スレッドタブ: key=(board_url, dat_name) → (Thread, QWebEngineView)
        self.tabs: dict[tuple[str, str], tuple[Thread, "ThreadView"]] = {}
        # 各種ストア（Jane Style の設定ファイル群に対応）
        self.poster = Poster(cookie_file=str(log_dir / "cookies.txt"),
                             proxy=self.settings.proxy_url,
                             session_id=self.settings.session_id)
        self.ng_filter = NGFilter.load(log_dir / "ng.json")
        self.ng_filter.transparent = self.settings.ng_transparent
        self.favorites = Favorites.load(log_dir / "favorites.json")
        self.read_state = ReadState.load(log_dir / "readstate.json")
        self.external_boards = ExternalBoards.load(
            log_dir / "external_boards.json")
        self.write_wait = WriteWait.load(log_dir / "WriteWait.ini")
        self.replacer = Replacer.load(log_dir / "ReplaceStr.txt")
        self.commands = CommandSet.load(log_dir)
        self.board_customize = BoardCustomize.load(
            log_dir / "brdcustomize.ini")
        self.susie = SusieLoader(log_dir / "Susie",
                                 log_dir / "DeniedSPI.txt")
        self.bbsmenu_store = BbsMenuStore(log_dir)
        # jane2ch.brd は実行ファイルと同じフォルダ（Jane仕様）
        app_dir = (Path(sys.executable).parent
                   if getattr(sys, "frozen", False) else Path.cwd())
        self.brd_store = BrdStore(app_dir)
        self.custom_categories: set[str] = set()
        self.board_registry: dict[str, Board] = {}
        self.name_history = TextList.load(log_dir / "name.dat")
        self.mail_history = TextList.load(log_dir / "mail.dat")
        self.search_history = TextList.load(log_dir / "SearchHistory.txt")
        self.recent_closed = RecentList.load(log_dir / "RecentlyClosed.dat")
        self.recent_read = RecentList.load(log_dir / "RecentlyRead.dat")
        self.recent_wrote = RecentList.load(log_dir / "RecentlyWrote.dat")
        # subject.txt の If-Modified-Since 用キャッシュ
        self.subject_modified: dict[str, str] = {}
        # サーバ時刻とのずれ（書き込み time の未来判定回避用）
        self.server_offset = 0
        self.board_threads: list[Thread] = []
        self.jump_history: list[tuple[str, str, int]] = []
        self.jump_index = -1
        self.detached_windows: list[QMainWindow] = []

        self._build_actions()
        self._build_menus()
        self._build_toolbar()
        # メニューバーも移動・分離・非表示可能にする（ツールバーに格納）
        self.menubar_toolbar = QToolBar("メニューバー", self)
        self.menubar_toolbar.setObjectName("menubar_toolbar")
        self.menubar_toolbar.setMovable(True)
        self.menubar_toolbar.setFloatable(True)
        self.menubar_toolbar.addWidget(self.menu_bar)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea,
                        self.menubar_toolbar)
        self.insertToolBar(self.main_toolbar, self.menubar_toolbar)
        self.apply_theme(self.settings.theme)

        # --- レイアウト（JaneXeno式を現代化） ---
        # 左: 板一覧/お気に入りタブ、右上: 板タブ+スレッド一覧、
        # 右下: スレッドタブ+レス表示
        self.board_tree = QTreeWidget(self)
        self.board_tree.setHeaderHidden(True)
        self.board_tree.itemClicked.connect(self.on_board_chosen)
        self.fav_tree = QTreeWidget(self)
        self.fav_tree.setHeaderHidden(True)
        self.fav_tree.itemClicked.connect(self.on_board_chosen)
        left_tabs = QTabWidget(self)
        left_tabs.addTab(self.board_tree, "板一覧")
        left_tabs.addTab(self.fav_tree, "お気に入り")

        self.board_tabs = QTabWidget(self)
        self.board_tabs.setTabsClosable(True)
        # 板タブはタブバーだけの高さに固定（空き領域で一覧を圧迫しない）
        self.board_tabs.setMaximumHeight(40)
        self.board_tabs.tabCloseRequested.connect(self.close_board_tab)
        self.board_tabs.currentChanged.connect(self.on_board_tab_changed)
        self.open_boards: list[Board] = []
        self.thread_table = QTableWidget(0, 8, self)
        self.thread_table.setHorizontalHeaderLabels(
            ["番号", "タイトル", "レス", "取得", "新着", "since", "勢い",
             "板"])
        self.thread_table.setAlternatingRowColors(True)
        self.thread_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows)
        self.thread_table.verticalHeader().setVisible(False)
        # タイトル列を残り幅いっぱいに広げる
        from PySide6.QtWidgets import QHeaderView
        header = self.thread_table.horizontalHeader()
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for col, width in ((0, 48), (2, 56), (3, 56), (4, 56),
                           (5, 76), (6, 72), (7, 130)):
            self.thread_table.setColumnWidth(col, width)
        self.thread_table.itemDoubleClicked.connect(self.on_thread_chosen)

        self.thread_tabs = QTabWidget(self)
        self.thread_tabs.setTabsClosable(True)
        self.thread_tabs.setDocumentMode(True)
        self.thread_tabs.tabCloseRequested.connect(
            lambda i: self.close_tab(i, self.thread_tabs))
        self.thread_tabs.currentChanged.connect(
            lambda _i: self._activate_group(self.thread_tabs))
        self._setup_context_menus()
        self.statusBar().installEventFilter(self)
        self.setAcceptDrops(True)

        self.statusBar().setToolTip("クリックで書き込み")
        self.auto_reload_timer = QTimer(self)
        self.auto_reload_timer.timeout.connect(self.check_new_only)
        if self.settings.auto_reload:
            self.auto_reload_timer.start(
                max(5, self.settings.auto_reload_interval) * 1000)
        self.search_results = QListWidget(self)
        self.search_results.setVisible(False)
        self.search_results.itemDoubleClicked.connect(self.on_hit_chosen)
        # アンカーポップアップ
        self.popup = QLabel(self, Qt.WindowType.ToolTip)
        self.image_popup = QLabel(self, Qt.WindowType.ToolTip)
        self.image_popup.setStyleSheet(
            "background:#ffffff;border:1px solid #d8dce3;"
            "border-radius:10px;padding:6px;")
        self.image_popup.hide()
        self._popup_image_url = ""
        self.popup.setWordWrap(True)
        self.popup.setMaximumWidth(560)
        self.popup.hide()

        upper = QWidget(self)
        upper_layout = QVBoxLayout(upper)
        upper_layout.setContentsMargins(0, 0, 0, 0)
        upper_layout.setSpacing(0)
        upper_layout.addWidget(self.board_tabs)
        self.list_search = QComboBox(self)
        self.list_search.setEditable(True)
        self.list_search.addItems(self.search_history.items)
        self.list_search.setCurrentText("")
        self.list_search.lineEdit().setPlaceholderText(
            "スレ一覧を検索（タイトル絞り込み・履歴あり）")
        self.list_search.editTextChanged.connect(
            self._filter_thread_list)
        # 履歴は入力途中の部分文字列で汚さないよう、Enter確定時だけ記録
        self.list_search.lineEdit().returnPressed.connect(
            lambda: self._record_search_history(
                self.list_search.currentText()))
        self.list_search_bar = QToolBar("スレ一覧検索バー", self)
        self.list_search_bar.setObjectName("list_search_toolbar")
        self.list_search_bar.setMovable(True)
        self.list_search_bar.setFloatable(True)
        self.list_search_bar.addWidget(self.list_search)
        upper_layout.addWidget(self.list_search_bar)
        upper_layout.addWidget(self.thread_table, 1)
        # スレッド表示エリア（分割ビュー対応: タブグループを2つまで）
        self.thread_tabs_b: QTabWidget | None = None
        self.active_group = self.thread_tabs
        self.thread_splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.thread_splitter.addWidget(self.thread_tabs)
        lower = QWidget(self)
        lower_layout = QVBoxLayout(lower)
        lower_layout.setContentsMargins(0, 0, 0, 0)
        lower_layout.setSpacing(0)
        lower_layout.addWidget(self.search_results)
        lower_layout.addWidget(self.thread_splitter)
        # スレ内検索バー（Ctrl+Fで開閉）
        self.find_bar = QWidget(self)
        find_layout = QHBoxLayout(self.find_bar)
        find_layout.setContentsMargins(6, 4, 6, 4)
        self.find_edit = QComboBox(self.find_bar)
        self.find_edit.setEditable(True)
        self.find_edit.addItems(self.search_history.items)
        self.find_edit.setCurrentText("")
        self.find_edit.lineEdit().setPlaceholderText(
            "スレ内検索（Enter=次、Shift+Enter=前、Esc=閉じる）")
        self.find_edit.lineEdit().returnPressed.connect(
            lambda: self.find_in_thread(True))
        self.find_edit.editTextChanged.connect(
            self._on_find_text_changed)
        self.find_edit.lineEdit().installEventFilter(self)
        find_next_button = QPushButton("次へ", self.find_bar)
        find_next_button.clicked.connect(lambda: self.find_in_thread(True))
        find_prev_button = QPushButton("前へ", self.find_bar)
        find_prev_button.clicked.connect(lambda: self.find_in_thread(False))
        find_close_button = QPushButton("閉じる", self.find_bar)
        find_close_button.clicked.connect(self.toggle_find_bar)
        find_layout.addWidget(self.find_edit, 1)
        find_layout.addWidget(find_prev_button)
        find_layout.addWidget(find_next_button)
        find_layout.addWidget(find_close_button)
        self.find_bar.hide()
        lower_layout.addWidget(self.find_bar)
        self.setCentralWidget(lower)
        # 板一覧・スレッド一覧はドック（ドラッグで分離して別モニタへ）
        self.board_dock = QDockWidget("板一覧", self)
        self.board_dock.setObjectName("board_dock")
        self.board_dock.setWidget(left_tabs)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea,
                           self.board_dock)
        self.list_dock = QDockWidget("スレッド一覧", self)
        self.list_dock.setObjectName("list_dock")
        self.list_dock.setWidget(upper)
        self.addDockWidget(Qt.DockWidgetArea.TopDockWidgetArea,
                           self.list_dock)
        self.setCorner(Qt.Corner.TopLeftCorner,
                       Qt.DockWidgetArea.LeftDockWidgetArea)
        self.board_dock.setMinimumWidth(180)
        self.list_dock.setMinimumHeight(200)
        self.resizeDocks([self.board_dock], [260],
                         Qt.Orientation.Horizontal)
        self.resizeDocks([self.list_dock], [420],
                         Qt.Orientation.Vertical)
        # ステータスバー右側: スレッド情報
        self.status_info = QLabel("", self)
        self.statusBar().addPermanentWidget(self.status_info)
        # ビューア（Ctrl+I で表示・非表示）
        self.viewer_dock = QDockWidget("ビューア", self)
        self.viewer_dock.setObjectName("viewer_dock")
        self.viewer_label = QLabel("画像をクリックするとここに表示", self)
        self.viewer_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        viewer_scroll = QScrollArea(self)
        viewer_scroll.setWidget(self.viewer_label)
        viewer_scroll.setWidgetResizable(True)
        self.viewer_dock.setWidget(viewer_scroll)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea,
                           self.viewer_dock)
        self.viewer_dock.hide()
        self.apply_column_visibility()
        # 固定キー操作（板一覧・スレッド一覧）
        self.board_tree.installEventFilter(self)
        self.thread_table.installEventFilter(self)
        # 板一覧キャッシュ（jane2ch.brd 相当）を先に表示してから更新
        self._load_board_cache()
        self.statusBar().showMessage("板一覧を取得中…")
        self._fetch_bbsmenu()
        state_file = self.log_dir / "window_state.txt"
        if state_file.exists():
            from PySide6.QtCore import QByteArray
            self.restoreState(QByteArray.fromBase64(
                state_file.read_text(encoding="ascii").encode()))
        # 板一覧・スレッド一覧ペインは必ず表示する
        for dock, area in (
                (self.board_dock, Qt.DockWidgetArea.LeftDockWidgetArea),
                (self.list_dock, Qt.DockWidgetArea.TopDockWidgetArea)):
            if dock.isFloating():
                dock.setFloating(False)
            self.addDockWidget(area, dock)
            dock.show()
            dock.raise_()
        # 表示メニューにペイン表示トグルを追加
        board_act = self.board_dock.toggleViewAction()
        board_act.setText("板一覧ペイン")
        list_act = self.list_dock.toggleViewAction()
        list_act.setText("スレッド一覧ペイン")
        self.view_menu.insertAction(
            self.view_menu.actions()[0], list_act)
        self.view_menu.insertAction(list_act, board_act)
        if self.board_dock.width() < 180:
            self.resizeDocks([self.board_dock], [260],
                             Qt.Orientation.Horizontal)
        if self.list_dock.height() < 200:
            self.resizeDocks([self.list_dock], [420],
                             Qt.Orientation.Vertical)
        if self.settings.restore_session:
            self._restore_session()
        self._open_startup_favorites()

    # --- アクション・メニュー・ツールバー ---
    def _build_actions(self) -> None:
        """keyconf.ini の割り当てで全アクションを作る。"""
        self.keyconf = KeyConf.load(self.log_dir / "keyconf.ini")
        self.gestures = load_gestures(self.log_dir / "mouse.dat")
        handlers = {
            "close_tab": lambda: self.close_tab(
                self.active_group.currentIndex(), self.active_group),
            "check_new": self.reload_thread,
            "jump_url": self.jump_url_dialog,
            "next_pane": lambda: self.cycle_pane(1),
            "prev_pane": lambda: self.cycle_pane(-1),
            "back": self.jump_back,
            "forward": self.jump_forward,
            "favorites_board": self.open_favorites_board,
            "log_list": self.open_log_list,
            "open_one_new": self.open_one_new,
            "next_res": lambda: self.scroll_res(1),
            "prev_res": lambda: self.scroll_res(-1),
            "toggle_viewer": self.toggle_viewer,
            "search_focus": self.toggle_find_bar,
            "next_tab": lambda: self.cycle_tab(1),
            "prev_tab": lambda: self.cycle_tab(-1),
            "cascade": lambda: self.arrange_windows("cascade"),
            "tile_h": lambda: self.arrange_windows("tile_h"),
            "tile_v": lambda: self.arrange_windows("tile_v"),
            "restore_windows": lambda: self.arrange_windows("restore"),
            "maximize_windows": lambda: self.arrange_windows("maximize"),
            "detach_tab": self.detach_tab,
            "split_h": lambda: self.split_view(Qt.Orientation.Horizontal),
            "split_v": lambda: self.split_view(Qt.Orientation.Vertical),
            "unsplit": self.unsplit_view,
            "move_tab_other": self.move_tab_other,
            "detach_board_pane": lambda: self.board_dock.setFloating(
                not self.board_dock.isFloating()),
            "detach_list_pane": lambda: self.list_dock.setFloating(
                not self.list_dock.isFloating()),
            "reattach_all": self.reattach_all,
            "toggle_menubar": lambda: self.menubar_toolbar.setVisible(
                not self.menubar_toolbar.isVisible()),
            "toggle_toolbar": lambda: self.main_toolbar.setVisible(
                not self.main_toolbar.isVisible()),
            "toggle_address": lambda: self.address_toolbar.setVisible(
                not self.address_toolbar.isVisible()),
            "search_dialog": self.open_search_dialog,
            "find_next": lambda: self.find_in_thread(True),
            "find_prev": lambda: self.find_in_thread(False),
            "reload": self.reload_thread,
            "write": lambda: self.open_write_dialog(False),
            "new_thread": lambda: self.open_write_dialog(True),
            "favorite": self.add_favorite,
            "ng_add": self.add_ng,
            "ng_manage": self.manage_ng,
            "external": self.add_external_board,
            "board_info": self.show_board_info,
            "board_reload": self.reload_bbsmenu,
            "settings": self.open_settings,
            "keyconf_update": self.update_keyconf,
            "about": self.show_about,
            "quit": self.close,
            "aa_list": lambda: None,  # 書き込み画面内で処理
        }
        self.actions: dict[str, QAction] = {}
        for name, handler in handlers.items():
            action = QAction(self.keyconf.captions[name], self)
            action.triggered.connect(handler)
            key = self.keyconf.keys.get(name, "")
            if key:
                action.setShortcut(key)
            self.actions[name] = action
            self.addAction(action)  # ウィンドウ全体で効かせる

    def update_keyconf(self) -> None:
        """ツール→keyconf.ini更新: 現在の割り当てを書き出す。"""
        self.keyconf.save(self.log_dir / "keyconf.ini")
        self.statusBar().showMessage(
            "keyconf.ini を書き出しました（編集後は再起動で反映）")

    def run_action(self, name: str) -> None:
        action = self.actions.get(name)
        if action is not None:
            action.trigger()

    # --- ショートカット系ハンドラ ---
    def cycle_pane(self, step: int) -> None:
        panes = [self.board_tree, self.thread_table, self.active_group]
        current = QApplication.focusWidget()
        index = next((i for i, p in enumerate(panes)
                      if p is current or p.isAncestorOf(current)), -1)
        panes[(index + step) % len(panes)].setFocus()

    def cycle_tab(self, step: int) -> None:
        group = self.active_group
        count = group.count()
        if count:
            group.setCurrentIndex((group.currentIndex() + step) % count)

    def _record_search_history(self, query: str) -> None:
        """確定した検索語だけを履歴へ記録し、各検索欄の候補を更新する。"""
        query = query.strip()
        if not query:
            return
        self.search_history.add(query)
        self.search_history.save(self.log_dir / "SearchHistory.txt")
        for combo in (getattr(self, "list_search", None),
                      getattr(self, "find_edit", None),
                      getattr(self, "search_edit", None)):
            if combo is None:
                continue
            current = combo.currentText()
            combo.blockSignals(True)
            combo.clear()
            combo.addItems(self.search_history.items)
            combo.setCurrentText(current)
            combo.blockSignals(False)

    def _on_find_text_changed(self, text: str) -> None:
        view = self.active_group.currentWidget()
        if view is None:
            return
        if text.strip():
            self._highlight_thread_matches(view, text.strip())
        else:
            view.setExtraSelections([])

    def toggle_find_bar(self) -> None:
        if self.find_bar.isVisible():
            self.find_bar.hide()
            view = self.active_group.currentWidget()
            if view is not None:
                view.setExtraSelections([])
                view.setFocus()
        else:
            self.find_bar.show()
            self.find_edit.setFocus()
            self.find_edit.lineEdit().selectAll()

    def find_in_thread(self, forward: bool) -> None:
        """F3/Shift+F3: 検索欄の語でスレッド内を次/前検索（Jane FAQ）。"""
        query = (self.find_edit.currentText().strip()
                 if self.find_bar.isVisible()
                 else self.search_edit.currentText().strip())
        view = self.active_group.currentWidget()
        if not query or view is None:
            return
        self._record_search_history(query)
        from PySide6.QtGui import QTextDocument
        flags = (QTextDocument.FindFlag(0) if forward
                 else QTextDocument.FindFlag.FindBackward)
        view.find(query, flags)
        self._highlight_thread_matches(view, query)

    def _highlight_thread_matches(self, view, query: str) -> None:
        """スレッド欄の検索ワードを全件ハイライトする。"""
        from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
        from PySide6.QtWidgets import QTextEdit
        selections = []
        fmt = QTextCharFormat()
        fmt.setBackground(QColor("#ffe58a"))
        doc = view.document()
        cursor = QTextCursor(doc)
        capped = False
        while True:
            cursor = doc.find(query, cursor)
            if cursor.isNull():
                break
            if len(selections) >= 500:
                capped = True
                break
            selection = QTextEdit.ExtraSelection()
            selection.cursor = cursor
            selection.format = fmt
            selections.append(selection)
        view.setExtraSelections(selections)
        if selections:
            suffix = "件以上（先頭500件をハイライト）" if capped else "件"
            self.statusBar().showMessage(
                f"「{query}」{len(selections)} {suffix}")

    def focus_search(self) -> None:
        self.search_edit.setFocus()
        self.search_edit.lineEdit().selectAll()

    def jump_url_dialog(self) -> None:
        url, ok = QInputDialog.getText(self, "URLにジャンプ", "アドレス")
        if ok and url.strip():
            self.url_edit.setText(url.strip())
            self.open_board_url()

    def scroll_res(self, step: int) -> None:
        view = self.active_group.currentWidget()
        if view is None:
            return
        bar = view.verticalScrollBar()
        bar.setValue(bar.value() + step * 400)

    def jump_to_res(self, number: int, record: bool = True) -> None:
        view = self.active_group.currentWidget()
        thread = self.current_thread
        if view is None or thread is None:
            return
        if record:
            self.jump_history.append(
                (thread.board_url, thread.dat_name, number))
            self.jump_index = len(self.jump_history) - 1
        view.scrollToAnchor(f"res{number}")

    def jump_back(self) -> None:
        if self.jump_index > 0:
            self.jump_index -= 1
            _b, _d, number = self.jump_history[self.jump_index]
            self.jump_to_res(number, record=False)

    def jump_forward(self) -> None:
        if self.jump_index < len(self.jump_history) - 1:
            self.jump_index += 1
            _b, _d, number = self.jump_history[self.jump_index]
            self.jump_to_res(number, record=False)

    def open_favorites_board(self) -> None:
        """お気に入りを板として開く（スレッド一覧に表示）。"""
        entries = [f for f in self.favorites.items if f.kind == "thread"]
        self._fill_thread_table(
            [Thread(board_url=f.board_url, dat_name=f.dat_name,
                    title=f.name) for f in entries])
        self.statusBar().showMessage(f"お気に入り {len(entries)} 件")

    def open_log_list(self) -> None:
        """ログ一覧を開く（保存済み dat の一覧）。"""
        threads: list[Thread] = []
        for dat_file in sorted(self.log_dir.rglob("*.dat")):
            if dat_file.name in ("session.dat", "RecentlyClosed.dat",
                                 "RecentlyRead.dat", "RecentlyWrote.dat"):
                continue
            threads.append(Thread(board_url="", dat_name=dat_file.stem,
                                  title=str(dat_file.relative_to(
                                      self.log_dir))))
        self._fill_thread_table(threads)
        self.statusBar().showMessage(f"ログ {len(threads)} 件")

    def open_one_new(self) -> None:
        """新着のあるスレッドを一件開く（現在の板一覧から）。"""
        for thread in self.board_threads:
            unread = thread.res_count - self.read_state.read_count(
                thread.board_url, thread.dat_name)
            if unread > 0 and (thread.board_url,
                               thread.dat_name) not in self.tabs:
                self.load_thread(thread)
                return
        self.statusBar().showMessage("新着のあるスレッドはありません")

    def toggle_viewer(self) -> None:
        self.viewer_dock.setVisible(not self.viewer_dock.isVisible())

    # --- 分割ビュー・ウィンドウ分離（マルチモニタ対応） ---
    def _activate_group(self, group: QTabWidget) -> None:
        self.active_group = group
        self.on_thread_tab_changed(group.currentIndex())

    def _group_of(self, view) -> QTabWidget | None:
        for group in (self.thread_tabs, self.thread_tabs_b):
            if group is not None and group.indexOf(view) >= 0:
                return group
        return None

    def split_view(self, orientation) -> None:
        """スレッド表示を左右／上下に分割し、現在のタブを反対側へ。"""
        if self.thread_tabs_b is not None:
            self.thread_splitter.setOrientation(orientation)
            return
        group_b = QTabWidget(self)
        group_b.setTabsClosable(True)
        group_b.setDocumentMode(True)
        group_b.tabCloseRequested.connect(
            lambda i: self.close_tab(i, group_b))
        group_b.currentChanged.connect(
            lambda _i: self._activate_group(group_b))
        self.thread_tabs_b = group_b
        self.thread_splitter.setOrientation(orientation)
        self.thread_splitter.addWidget(group_b)
        self.move_tab_other()
        sizes = self.thread_splitter.sizes()
        total = sum(sizes) or 800
        self.thread_splitter.setSizes([total // 2, total // 2])

    def unsplit_view(self) -> None:
        if self.thread_tabs_b is None:
            return
        group_b = self.thread_tabs_b
        while group_b.count():
            view = group_b.widget(0)
            title = group_b.tabText(0)
            group_b.removeTab(0)
            idx = self.thread_tabs.addTab(view, title)
            self.thread_tabs.setTabToolTip(idx, title)
        self.thread_splitter.widget(1).setParent(None)
        self.thread_tabs_b = None
        self.active_group = self.thread_tabs

    def move_tab_other(self) -> None:
        if self.thread_tabs_b is None:
            self.split_view(Qt.Orientation.Horizontal)
            return
        src_group = self.active_group
        dst_group = self.thread_tabs_b \
            if src_group is self.thread_tabs else self.thread_tabs
        index = src_group.currentIndex()
        if index < 0:
            return
        view = src_group.widget(index)
        title = src_group.tabText(index)
        src_group.removeTab(index)
        idx = dst_group.addTab(view, title)
        dst_group.setTabToolTip(idx, title)
        dst_group.setCurrentWidget(view)
        self.active_group = dst_group

    def reattach_all(self) -> None:
        """分離したドックとスレッドウィンドウをすべて戻す。"""
        for dock in (self.board_dock, self.list_dock, self.viewer_dock):
            dock.setFloating(False)
            dock.show()
        for window in list(self.detached_windows):
            window.close()  # closeEvent でタブに戻る

    def detach_tab(self) -> None:
        """現在のタブを別ウィンドウで開く（閉じるとタブに戻る）。"""
        group = self.active_group
        index = group.currentIndex()
        if index < 0:
            return
        view = group.widget(index)
        title = group.tabText(index)
        group.removeTab(index)
        window = DetachedThreadWindow(self, view, title)
        window.show()
        self.detached_windows.append(window)

    def reattach_view(self, view, title: str) -> None:
        idx = self.active_group.addTab(view, title)
        self.active_group.setTabToolTip(idx, title)
        self.active_group.setCurrentWidget(view)

    def arrange_windows(self, mode: str) -> None:
        """別ウィンドウのスレッドを重ねて/並べて/最大化表示。"""
        windows = [w for w in self.detached_windows if w.isVisible()]
        if not windows:
            self.statusBar().showMessage(
                "別ウィンドウのスレッドがありません"
                "（タブを別ウィンドウで開いてください）")
            return
        screen = QApplication.primaryScreen().availableGeometry()
        if mode == "cascade":
            for i, w in enumerate(windows):
                w.showNormal()
                w.setGeometry(screen.x() + i * 32, screen.y() + i * 32,
                              900, 700)
        elif mode in ("tile_h", "tile_v"):
            n = len(windows)
            for i, w in enumerate(windows):
                w.showNormal()
                if mode == "tile_h":
                    width = screen.width() // n
                    w.setGeometry(screen.x() + i * width, screen.y(),
                                  width, screen.height())
                else:
                    height = screen.height() // n
                    w.setGeometry(screen.x(), screen.y() + i * height,
                                  screen.width(), height)
        elif mode == "maximize":
            for w in windows:
                w.showMaximized()
        elif mode == "restore":
            for w in windows:
                w.showNormal()

    def _build_menus(self) -> None:
        """JaneXeno式メニュー: 板覧/スレ覧/スレ/お気に入り/検索/更新/
        表示/ツール/窓/ヘルプ"""
        from PySide6.QtWidgets import QMenuBar
        self.menu_bar = QMenuBar(self)
        menu_bar = self.menu_bar
        a = self.actions

        board_menu = menu_bar.addMenu("板覧(&B)")
        board_menu.addAction(a["board_reload"])
        board_menu.addAction(a["external"])
        board_menu.addAction(a["board_info"])
        board_menu.addSeparator()
        board_menu.addAction(a["quit"])

        list_menu = menu_bar.addMenu("スレ覧(&L)")
        list_menu.addAction(a["new_thread"])
        list_menu.addAction(a["favorites_board"])
        list_menu.addAction(a["log_list"])
        list_menu.addAction(a["open_one_new"])

        thread_menu = menu_bar.addMenu("スレ(&T)")
        thread_menu.addAction(a["write"])
        thread_menu.addAction(a["check_new"])
        thread_menu.addAction(a["close_tab"])
        thread_menu.addAction(a["detach_tab"])
        thread_menu.addSeparator()
        thread_menu.addAction(a["next_res"])
        thread_menu.addAction(a["prev_res"])
        thread_menu.addAction(a["back"])
        thread_menu.addAction(a["forward"])

        fav_menu = menu_bar.addMenu("お気に入り(&F)")
        fav_menu.addAction(a["favorite"])
        fav_menu.addAction(a["favorites_board"])

        search_menu = menu_bar.addMenu("検索(&S)")
        search_menu.addAction(a["search_dialog"])
        search_menu.addAction(a["search_focus"])
        search_menu.addAction(a["jump_url"])

        update_menu = menu_bar.addMenu("更新(&U)")
        update_menu.addAction(a["check_new"])
        update_menu.addAction("更新だけチェック", self.check_new_only)
        self.auto_reload_action = update_menu.addAction(
            "オートリロード", self.toggle_auto_reload)
        self.auto_reload_action.setCheckable(True)
        self.auto_reload_action.setChecked(self.settings.auto_reload)
        interval_menu = update_menu.addMenu("オートリロード間隔")
        for seconds in (10, 15, 30, 60, 120):
            interval_menu.addAction(
                f"{seconds}秒",
                lambda s=seconds: self.set_auto_reload_interval(s))
        update_menu.addAction(a["board_reload"])

        view_menu = menu_bar.addMenu("表示(&V)")
        self.view_menu = view_menu
        view_menu.addAction(a["toggle_viewer"])
        view_menu.addAction(a["next_pane"])
        view_menu.addAction(a["prev_pane"])
        view_menu.addSeparator()
        for name in ("split_h", "split_v", "unsplit", "move_tab_other",
                     "detach_board_pane", "detach_list_pane",
                     "reattach_all"):
            view_menu.addAction(a[name])
        view_menu.addSeparator()
        for name in ("toggle_menubar", "toggle_toolbar",
                     "toggle_address"):
            view_menu.addAction(a[name])
        view_menu.addAction(self.list_search_bar.toggleViewAction())
        find_act = QAction("スレ内検索バー (Ctrl+F)", self)
        find_act.triggered.connect(self.toggle_find_bar)
        view_menu.addAction(find_act)
        view_menu.addSeparator()
        light_act = QAction("ライトテーマ", self)
        light_act.triggered.connect(lambda: self.apply_theme("light"))
        dark_act = QAction("ダークテーマ", self)
        dark_act.triggered.connect(lambda: self.apply_theme("dark"))
        view_menu.addAction(light_act)
        view_menu.addAction(dark_act)

        tool_menu = menu_bar.addMenu("ツール(&O)")
        tool_menu.addAction("マウスジェスチャ編集", self.edit_gestures)
        for name in ("ng_add", "ng_manage", "settings", "keyconf_update"):
            tool_menu.addAction(a[name])
        if self.commands.commands:
            cmd_menu = tool_menu.addMenu("外部コマンド")
            for cmd in self.commands.commands:
                action = QAction(cmd.name, self)
                action.triggered.connect(
                    lambda _=False, c=cmd: self._run_command(c))
                cmd_menu.addAction(action)

        window_menu = menu_bar.addMenu("窓(&W)")
        for name in ("next_tab", "prev_tab", "cascade", "tile_h",
                     "tile_v", "restore_windows", "maximize_windows"):
            window_menu.addAction(a[name])

        self.history_menu = menu_bar.addMenu("履歴")
        self._refresh_history_menu()

        help_menu = menu_bar.addMenu("ヘルプ(&H)")
        help_menu.addAction(a["about"])

    def apply_theme(self, theme: str) -> None:
        from .theme import THEMES
        self.settings.theme = theme if theme in THEMES else "light"
        QApplication.instance().setStyleSheet(THEMES[self.settings.theme])

    def _refresh_history_menu(self) -> None:
        self.history_menu.clear()
        for label, recent in (("最近閉じたスレ", self.recent_closed),
                              ("最近読んだスレ", self.recent_read),
                              ("最近書いたスレ", self.recent_wrote)):
            sub = self.history_menu.addMenu(label)
            if not recent.entries:
                sub.addAction("（なし）").setEnabled(False)
            for entry in recent.entries[:20]:
                action = QAction(entry.title or entry.dat_name, self)
                action.triggered.connect(
                    lambda _=False, e=entry: self.load_thread(Thread(
                        board_url=e.board_url, dat_name=e.dat_name,
                        title=e.title)))
                sub.addAction(action)

    def _run_command(self, cmd) -> None:
        thread = self.current_thread
        url = thread.thread_url if thread else (
            self.current_board.url if self.current_board else "")
        title = thread.title if thread else ""
        cmd.run(url=url, title=title)

    def _build_toolbar(self) -> None:
        toolbar = QToolBar("ツールバー", self)
        toolbar.setObjectName("main_toolbar")
        toolbar.setMovable(True)
        toolbar.setFloatable(True)
        self.main_toolbar = toolbar
        self.addToolBar(toolbar)
        # mtoolbar.txt（1行1アクション名）でツールバー構成を変更できる
        names = ["check_new", "write", "new_thread", "favorite",
                 "ng_add", "external", "board_info", "settings"]
        mtoolbar = self.log_dir / "mtoolbar.txt"
        if mtoolbar.exists():
            listed = [line.strip() for line in
                      mtoolbar.read_text(encoding="utf-8",
                                         errors="replace").splitlines()
                      if line.strip() in self.actions]
            if listed:
                names = listed
        for name in names:
            toolbar.addAction(self.actions[name])
        toolbar.addSeparator()
        self.search_edit = QComboBox(self)
        self.search_edit.setEditable(True)
        self.search_edit.addItems(self.search_history.items)
        self.search_edit.setCurrentText("")
        self.search_edit.lineEdit().setPlaceholderText("過去ログ検索（Enter）")
        self.search_edit.lineEdit().returnPressed.connect(self.do_search)
        toolbar.addWidget(self.search_edit)
        # アドレスバー（ツールバーの下段、移動・分離・非表示可能）
        address_bar = QToolBar("アドレスバー", self)
        address_bar.setObjectName("address_toolbar")
        address_bar.setMovable(True)
        address_bar.setFloatable(True)
        self.address_toolbar = address_bar
        self.addToolBarBreak()
        self.addToolBar(address_bar)
        self.url_edit = QLineEdit(self)
        self.url_edit.setPlaceholderText(
            "アドレス（例: https://hayabusa9.5ch.io/news4vip/）")
        self.url_edit.returnPressed.connect(self.open_board_url)
        from PySide6.QtWidgets import QSizePolicy
        self.url_edit.setSizePolicy(QSizePolicy.Policy.Expanding,
                                    QSizePolicy.Policy.Fixed)
        address_bar.addWidget(self.url_edit)

    # --- セッション・板一覧キャッシュ ---
    def _load_board_cache(self) -> None:
        boards, custom = self.brd_store.load()
        self.custom_categories = custom
        if not boards:
            boards = self.bbsmenu_store.load_boards()
        if boards:
            self._fill_board_tree(boards)

    def _open_startup_favorites(self) -> None:
        """お気に入りの「スタートアップ/」配下を起動時に開く（Jane FAQ）。"""
        for fav in self.favorites.items:
            if not fav.name.startswith("スタートアップ/"):
                continue
            if fav.kind == "board":
                self.load_board(Board(name=fav.name.split("/", 1)[1],
                                      url=fav.board_url))
            else:
                self.load_thread(Thread(
                    board_url=fav.board_url, dat_name=fav.dat_name,
                    title=fav.name.split("/", 1)[1]))

    def _restore_session(self) -> None:
        session = Session.load(self.log_dir / "session.dat")
        if session.board_url:
            self.load_board(Board(name=session.board_name or session.board_url,
                                  url=session.board_url))
        for tab in session.tabs:
            self.load_thread(Thread(board_url=tab["board_url"],
                                    dat_name=tab["dat_name"],
                                    title=tab.get("title", "")))

    def closeEvent(self, event) -> None:
        if self.settings.restore_session:
            session = Session(
                board_url=self.current_board.url if self.current_board else "",
                board_name=self.current_board.name if self.current_board else "",
                tabs=[{"board_url": t.board_url, "dat_name": t.dat_name,
                       "title": t.title} for t, _v in self.tabs.values()],
                active_tab=self.active_group.currentIndex())
            session.save(self.log_dir / "session.dat")
        self.settings.save(self.log_dir / "config.json")
        state = self.saveState().toBase64().data().decode()
        (self.log_dir / "window_state.txt").write_text(
            state, encoding="ascii")
        super().closeEvent(event)

    def _play_sound(self, name: str = "new") -> None:
        """Sound/<name>.wav を鳴らす（Jane FAQ の命名規約）。

        new/no/error/reply/mark: スレッド更新時
        L_new/L_new2/L_no/L_error: スレッド一覧更新時
        """
        if not self.settings.sound_on_update:
            return
        wav = self.log_dir / "Sound" / f"{name}.wav"
        if not wav.exists():
            return
        try:
            import winsound
            winsound.PlaySound(str(wav),
                               winsound.SND_FILENAME | winsound.SND_ASYNC)
        except ImportError:
            pass  # Windows 以外では鳴らさない

    def open_settings(self) -> None:
        dialog = SettingsDialog(self, self.settings, window=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            dialog.apply_to(self.settings)
            self.settings.save(self.log_dir / "config.json")
            self.ng_filter.transparent = self.settings.ng_transparent
            self.poster.session_id = self.settings.session_id
            self.apply_theme(self.settings.theme)
            self.apply_column_visibility()
            if self.current_thread is not None:
                self.render_current_thread()
            self.statusBar().showMessage("設定を保存しました")

    def apply_column_visibility(self) -> None:
        for col, name in enumerate(SettingsDialog.COLUMNS):
            self.thread_table.setColumnHidden(
                col, name in self.settings.hidden_columns)

    def manage_ng(self) -> None:
        dialog = NGManagerDialog(self, self.ng_filter, self.log_dir)
        dialog.exec()
        self.ng_filter.save(self.log_dir / "ng.json")
        if self.current_thread is not None:
            self.render_current_thread()

    # --- 固定キー・マウスジェスチャ ---
    def eventFilter(self, obj, event) -> bool:
        from PySide6.QtCore import QEvent
        if obj is getattr(getattr(self, "find_edit", None),
                          "lineEdit", lambda: None)() \
                and event.type() == QEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_Escape:
                self.toggle_find_bar()
                return True
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) \
                    and event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self.find_in_thread(False)
                return True
        if obj is self.statusBar() \
                and event.type() == QEvent.Type.MouseButtonRelease:
            self.open_write_dialog(False)
            return True
        # 右ボタンドラッグのジェスチャ（板一覧・スレッド一覧）
        if event.type() == QEvent.Type.MouseButtonPress and \
                event.button() == Qt.MouseButton.RightButton:
            self._gesture_points = [event.position().toPoint()]
            return False
        if event.type() == QEvent.Type.MouseMove and \
                getattr(self, "_gesture_points", None):
            self._gesture_points.append(event.position().toPoint())
            return False
        if event.type() == QEvent.Type.MouseButtonRelease and \
                event.button() == Qt.MouseButton.RightButton and \
                getattr(self, "_gesture_points", None):
            from .keyconf import gesture_sequence
            points = [(p.x(), p.y()) for p in self._gesture_points]
            self._gesture_points = []
            seq = gesture_sequence(points)
            if seq and seq in self.gestures:
                self.run_action(self.gestures[seq])
                return True
            return False
        if event.type() != QEvent.Type.KeyPress:
            return super().eventFilter(obj, event)
        key = event.key()
        if obj is self.board_tree:
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                item = self.board_tree.currentItem()
                if item is not None:
                    self.on_board_chosen(item, 0)
                return True
        if obj is self.thread_table:
            return self._thread_table_key(event)
        return super().eventFilter(obj, event)

    def _thread_table_key(self, event) -> bool:
        """スレッド一覧の固定キー: Enter/Delete/Esc/A/M/O/N/H/L/T/S"""
        row = self.thread_table.currentRow()
        thread = self._table_thread(row) if row >= 0 else None
        key = event.key()
        text = event.text().upper()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_O,
                   Qt.Key.Key_N, Qt.Key.Key_H):
            if thread is not None and thread.board_url:
                self.load_thread(thread)
            return True
        if key == Qt.Key.Key_Delete:
            if thread is not None:
                path = self.log_path(thread)
                if path.exists():
                    path.unlink()
                    self.statusBar().showMessage("ログを削除しました")
            return True
        if key == Qt.Key.Key_Escape:
            self.thread_table.clearSelection()
            return True
        if thread is None:
            return False
        if text == "A":
            self.favorites.add_thread(thread.title, thread.board_url,
                                      thread.dat_name)
            self.favorites.save(self.log_dir / "favorites.json")
            self.refresh_favorites_tree()
            self.statusBar().showMessage("お気に入りに追加しました")
            return True
        if text == "M":
            item = self.thread_table.item(row, 1)
            item.setText("● " + item.text().removeprefix("● "))
            return True
        if text in ("L", "T"):
            clipboard = QApplication.clipboard()
            clipboard.setText(
                thread.thread_url if text == "L"
                else f"{thread.title}\n{thread.thread_url}")
            self.statusBar().showMessage("コピーしました")
            return True
        if text == "S":
            self.thread_table.sortItems(1)
            return True
        return False

    def on_gesture(self, seq: str) -> None:
        action = self.gestures.get(seq)
        if action:
            self.run_action(action)
        else:
            self.statusBar().showMessage(f"ジェスチャ {seq} は未割り当て")

    def on_res_key(self, payload: str) -> None:
        """レス表示欄の固定キー（JSから ojkey: で通知）。"""
        if payload.startswith("jump:"):
            self.jump_to_res(int(payload[5:]))
        elif payload.startswith("popup:"):
            self.show_res_popup(int(payload[6:]))
        elif payload == "back":
            self.jump_back()
        elif payload == "forward":
            self.jump_forward()

    def show_res_popup(self, number: int) -> None:
        thread = self.current_thread
        if thread is None:
            return
        for res in thread.res_list:
            if res.number == number:
                from .ng import body_to_text
                self.popup.setText(
                    f"{res.number} {res.name}\n{body_to_text(res.body)}")
                self.popup.adjustSize()
                self.popup.move(QCursor.pos())
                self.popup.show()
                QTimer.singleShot(4000, self.popup.hide)
                return

    def reload_bbsmenu(self) -> None:
        self.statusBar().showMessage("板一覧を取得中…")
        self._fetch_bbsmenu()

    def _fetch_bbsmenu(self) -> None:
        ims = self.bbsmenu_store.last_modified()
        run_async(self,
                  lambda: fetch(BBSMENU_URL, if_modified_since=ims,
                                proxy=self.settings.proxy_url),
                  self.on_bbsmenu)

    def show_about(self) -> None:
        QMessageBox.about(
            self, "OpenJane-Py",
            "OpenJane-Py 0.1.0\n"
            "dat互換・3ペイン・スキン対応の現代版2ch/5chブラウザ\n"
            "Delphi製OpenJaneのPython置き換え")

    # --- 板一覧 ---
    def refresh_favorites_tree(self) -> None:
        self.fav_tree.clear()
        for fav in self.favorites.items:
            label = fav.name if fav.kind == "board" else f"★ {fav.name}"
            item = QTreeWidgetItem([label])
            item.setData(0, 0x0100, fav)
            self.fav_tree.addTopLevelItem(item)

    def refresh_external_tree(self) -> None:
        for i in range(self.board_tree.topLevelItemCount()):
            if self.board_tree.topLevelItem(i).text(0) == "外部板":
                self.board_tree.takeTopLevelItem(i)
                break
        if not self.external_boards.boards:
            return
        cat = QTreeWidgetItem(["外部板"])
        for board in self.external_boards.boards:
            item = QTreeWidgetItem([board.name])
            item.setData(0, 0x0100, board)
            cat.addChild(item)
        # お気に入りの直後に入れる
        index = 1 if (self.board_tree.topLevelItemCount() > 0
                      and self.board_tree.topLevelItem(0).text(0)
                      == "お気に入り") else 0
        self.board_tree.insertTopLevelItem(index, cat)
        cat.setExpanded(True)

    def add_external_board(self) -> None:
        dialog = ExternalBoardDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        name, url = dialog.values()
        board = self.external_boards.add(name, url)
        if board is None:
            QMessageBox.warning(self, "外部板登録",
                                "板名と http(s):// で始まるURLを入力してください")
            return
        self.external_boards.save(self.log_dir / "external_boards.json")
        self.refresh_external_tree()
        self.statusBar().showMessage(f"外部板を登録: {board.name} ({board.url})")
        self.load_board(board)

    def on_bbsmenu(self, result) -> None:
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

    def board_log(self, board_url: str) -> BoardLog:
        board = self.board_registry.get(board_url)
        if board is None and self.current_board \
                and self.current_board.url == board_url:
            board = self.current_board
        category = board.category if board else ""
        name = board.name if board else ""
        folder = board_folder(self.log_dir, category, name, board_url)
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

    def on_board_chosen(self, item: QTreeWidgetItem, _col: int) -> None:
        data = item.data(0, 0x0100)
        if isinstance(data, Board):
            self.load_board(data)
        elif isinstance(data, Favorite):
            board = Board(name=data.name, url=data.board_url)
            self.current_board = board
            if data.kind == "thread":
                self.load_thread(Thread(board_url=data.board_url,
                                        dat_name=data.dat_name,
                                        title=data.name))
            else:
                self.load_board(board)

    def add_favorite(self) -> None:
        if self.current_thread is not None and self.current_board is not None:
            self.favorites.add_thread(self.current_thread.title,
                                      self.current_board.url,
                                      self.current_thread.dat_name)
            label = self.current_thread.title
        elif self.current_board is not None:
            self.favorites.add_board(self.current_board.name,
                                     self.current_board.url)
            label = self.current_board.name
        else:
            QMessageBox.information(self, "お気に入り",
                                    "先に板かスレッドを開いてください")
            return
        self.favorites.save(self.log_dir / "favorites.json")
        self.refresh_favorites_tree()
        self.statusBar().showMessage(f"お気に入りに追加: {label}")

    def add_ng(self) -> None:
        dialog = NGDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            kind, pattern = dialog.rule()
            if pattern:
                self.ng_filter.add(kind, pattern)
                self.ng_filter.save(self.log_dir / "ng.json")
                self.statusBar().showMessage(f"NG追加: {kind}「{pattern}」")
                if self.current_thread is not None:
                    self.render_current_thread()

    def open_board_url(self) -> None:
        url = self.url_edit.text().strip()
        if url:
            if not url.endswith("/"):
                url += "/"
            self.load_board(Board(name=url, url=url))

    def close_board_tab(self, index: int) -> None:
        if 0 <= index < len(self.open_boards):
            del self.open_boards[index]
        self.board_tabs.removeTab(index)

    def on_board_tab_changed(self, index: int) -> None:
        if 0 <= index < len(self.open_boards):
            board = self.open_boards[index]
            if self.current_board is None or \
                    board.url != self.current_board.url:
                self.load_board(board)

    def on_thread_tab_changed(self, _index: int) -> None:
        thread = self.current_thread
        if thread is not None:
            self.url_edit.setText(thread.thread_url)
            self.status_info.setText(
                f"{thread.title}  全{thread.res_count}レス")

    def load_board(self, board: Board) -> None:
        self.current_board = board
        self.url_edit.setText(board.url)
        self.setWindowTitle(f"OpenJane-Py [{board.name}]")
        # 板タブ（開いた板をタブで保持）
        urls = [b.url for b in self.open_boards]
        if board.url in urls:
            self.board_tabs.setCurrentIndex(urls.index(board.url))
        else:
            self.open_boards.append(board)
            index = self.board_tabs.addTab(QWidget(), board.name)
            self.board_tabs.setTabToolTip(index, f"{board.name}\n{board.url}")
            self.board_tabs.setCurrentIndex(index)
        self.board_registry[board.url] = board
        cached = self.board_log(board.url).load_subject()
        if cached:
            self._show_subject(board, cached)
        self.statusBar().showMessage(f"{board.name} のスレッド一覧を取得中…")
        ims = (self.subject_modified.get(board.url)
               or self.board_log(board.url).subject_last_modified())
        run_async(self,
                  lambda: fetch(board.subject_url, if_modified_since=ims,
                                proxy=self.settings.proxy_url),
                  lambda r: self.on_subject(board, r))

    def on_subject(self, board: Board, result) -> None:
        self._note_server_date(result.date)
        if result.status == 304:
            self.statusBar().showMessage("スレッド一覧は更新されていません")
            return
        if result.status == 0:
            # 接続失敗は移転ではないので移転確認はしない
            self.statusBar().showMessage(
                f"subject.txt の取得に失敗（{_fail_reason(result)}）")
            return
        if result.status != 200:
            # 板移転の可能性: 板トップのHTMLに移転先が書いてある（仕様メモ）
            self.statusBar().showMessage(
                f"subject.txt の取得に失敗（{_fail_reason(result)}）。移転を確認中…")
            run_async(self, lambda: fetch(board.url),
                      lambda r: self.on_board_top(board, r))
            return
        if result.last_modified:
            self.subject_modified[board.url] = result.last_modified
        self.board_log(board.url).save_subject(result.body,
                                               result.last_modified)
        self._fetch_board_files(board)
        count = self._show_subject(board, result.body)
        self._play_sound("L_new")
        self.statusBar().showMessage(f"スレッド {count} 件")

    def _fetch_board_files(self, board: Board) -> None:
        """head.txt / SETTING.TXT を取得して保存する（条件付き）。"""
        log = self.board_log(board.url)

        def job():
            head = fetch(f"{board.url}head.txt",
                         if_modified_since=log.head_last_modified(),
                         proxy=self.settings.proxy_url)
            setting = fetch(f"{board.url}SETTING.TXT",
                            if_modified_since=log.setting_last_modified(),
                            proxy=self.settings.proxy_url)
            return head, setting

        def done(pair):
            head, setting = pair
            if head.status == 200:
                log.save_head(head.body, head.last_modified)
            if setting.status == 200:
                log.save_setting(setting.body, setting.last_modified)

        run_async(self, job, done)

    def _show_subject(self, board: Board, raw: bytes) -> int:
        """subject.txt の生データをスレッド一覧に表示する。"""
        entries = parse_subject(raw)
        # NGThread: タイトルがNGのスレッドは一覧から除く
        entries = [e for e in entries
                   if not self.ng_filter.is_ng_thread(e.title)]
        threads = [Thread(board_url=board.url, dat_name=e.dat_name,
                          title=e.title, res_count=e.res_count)
                   for e in entries]
        if self.current_board and self.current_board.url == board.url:
            self.board_threads = threads
            self._fill_thread_table(threads)
        return len(entries)

    def _fill_thread_table(self, threads: list[Thread]) -> None:
        import time as time_mod
        self.thread_table.setRowCount(len(threads))
        for row, t in enumerate(threads):
            read = self.read_state.read_count(t.board_url, t.dat_name)
            unread = max(0, t.res_count - read) if read else 0
            # since: スレキー（作成時刻）から、勢い: レス/日
            since_text = ""
            ikioi_text = ""
            if t.dat_name.isdigit():
                created = int(t.dat_name)
                since_text = time_mod.strftime(
                    "%y/%m/%d", time_mod.localtime(created))
                days = max((time_mod.time() - created) / 86400, 0.01)
                ikioi_text = f"{t.res_count / days:.1f}"
            board_name = self.current_board.name \
                if self.current_board and \
                t.board_url == self.current_board.url else ""
            values = [str(row + 1), t.title, str(t.res_count or ""),
                      str(read or ""), str(unread or ""), since_text,
                      ikioi_text, board_name]
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                if col == 1:
                    item.setData(0x0100, t)
                if col in (0, 2, 3, 4, 6):
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight
                        | Qt.AlignmentFlag.AlignVCenter)
                self.thread_table.setItem(row, col, item)
        self.thread_table.resizeColumnsToContents()
        self.thread_table.setColumnWidth(1, 520)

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
        dialog = QDialog(self)
        dialog.setWindowTitle(f"板情報 — {board.name}")
        dialog.resize(640, 520)
        view = QPlainTextEdit(dialog)
        view.setReadOnly(True)
        view.setPlainText("\n".join(lines))
        layout = QVBoxLayout(dialog)
        layout.addWidget(view)
        dialog.exec()

    # --- スレッドタブ ---
    @property
    def current_thread(self) -> Thread | None:
        view = self.active_group.currentWidget()
        for thread, tab_view in self.tabs.values():
            if tab_view is view:
                return thread
        return None

    def open_tab(self, thread: Thread) -> "ThreadView":
        for existing, view in self.tabs.values():
            if existing is thread:
                group = self._group_of(view)
                if group is not None:
                    group.setCurrentWidget(view)
                    self.active_group = group
                return view
        key = (thread.board_url, thread.dat_name)
        if key in self.tabs:
            existing, view = self.tabs[key]
            thread.res_list = existing.res_list
            group = self._group_of(view)
            if group is not None:
                group.setCurrentWidget(view)
                self.active_group = group
            return view
        view = ThreadView(self)
        view.on_image = self.open_image_viewer
        view.on_url_exec = self.commands.run_url_exec
        view.on_res_key = self.on_res_key
        view.on_hover = lambda url: self.on_link_hovered(thread, url)
        view.on_context_menu = lambda pos: self.thread_view_menu(
            view, thread, pos)
        view.on_gesture = self.on_gesture
        view.on_external = self.open_external
        self.tabs[key] = (thread, view)
        index = self.active_group.addTab(
            view, thread.title[:24] or "スレッド")
        self.active_group.setTabToolTip(index, thread.title)
        self.active_group.setCurrentIndex(index)
        return view

    def close_tab(self, index: int,
                  group: QTabWidget | None = None) -> None:
        group = group or self.active_group
        view = group.widget(index)
        for key, (thread, tab_view) in list(self.tabs.items()):
            if tab_view is view:
                self.recent_closed.add(thread.board_url, thread.dat_name,
                                       thread.title)
                self.recent_closed.save(
                    self.log_dir / "RecentlyClosed.dat")
                self._refresh_history_menu()
                del self.tabs[key]
        group.removeTab(index)

    def on_link_hovered(self, thread: Thread, url) -> None:
        """アンカー >>N はレス、画像リンクは画像をポップアップ表示。"""
        url_text = url.toString() if hasattr(url, "toString") else str(url)
        if url_text.lower().split("?")[0].endswith(
                ThreadView.IMAGE_EXTS):
            self.popup.hide()
            self.show_image_popup(url_text)
            return
        self.image_popup.hide()
        self._popup_image_url = ""
        fragment = url.fragment() if hasattr(url, "fragment") else ""
        if not fragment.startswith("res"):
            self.popup.hide()
            return
        try:
            number = int(fragment[3:])
        except ValueError:
            self.popup.hide()
            return
        res = next((r for r in thread.res_list if r.number == number), None)
        if res is None:
            self.popup.hide()
            return
        body = body_to_html(res.body)
        self.popup.setText(
            f"<b>{number} {res.name}</b> {res.date_id}<br>{body}")
        self.popup.adjustSize()
        self.popup.move(QCursor.pos() + self.popup.rect().topLeft()
                        + type(self.popup.pos())(12, 16))
        self.popup.show()

    def show_image_popup(self, url: str) -> None:
        """画像リンクのホバーでポップアップビューアを表示する。"""
        if url == self._popup_image_url and self.image_popup.isVisible():
            return
        self._popup_image_url = url
        self.image_popup.setText("読み込み中…")
        self.image_popup.adjustSize()
        self.image_popup.move(QCursor.pos() + self._popup_offset())
        self.image_popup.show()
        run_async(self, lambda: fetch(url, proxy=self.settings.proxy_url),
                  lambda r: self._on_popup_image(url, r))

    @staticmethod
    def _popup_offset():
        from PySide6.QtCore import QPoint
        return QPoint(16, 16)

    def _on_popup_image(self, url: str, result) -> None:
        if url != self._popup_image_url:
            return  # 既に別のリンクへ移動済み
        pixmap = self.decode_image(url, result.body) \
            if result.status == 200 else None
        if pixmap is None:
            self.image_popup.setText("画像として読めませんでした")
        else:
            scaled = pixmap.scaled(
                480, 360, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation)
            self.image_popup.setPixmap(scaled)
        self.image_popup.adjustSize()
        self.image_popup.move(QCursor.pos() + self._popup_offset())
        self.image_popup.show()

    def decode_image(self, url: str, body: bytes) -> QPixmap | None:
        """Qtで読めなければSusieプラグインでデコードする。"""
        pixmap = QPixmap()
        if pixmap.loadFromData(body):
            return pixmap
        filename = url.split("?")[0].rsplit("/", 1)[-1]
        bmp = self.susie.decode(filename, body)
        if bmp and pixmap.loadFromData(bmp):
            return pixmap
        return None

    def open_image_viewer(self, url: str) -> None:
        if self.viewer_dock.isVisible():
            self.viewer_label.setText("読み込み中…")
            run_async(self,
                      lambda: fetch(url, proxy=self.settings.proxy_url),
                      lambda r: self._show_in_viewer(url, r))
            return
        dialog = ImageViewerDialog(
            self, url,
            cache_dir=(Path(self.settings.image_cache_path)
                       if self.settings.image_cache_path
                       else self.log_dir / "VwCache")
            if self.settings.image_cache else None,
            proxy=self.settings.proxy_url,
            decode=lambda body: self.decode_image(url, body))
        dialog.show()

    def _show_in_viewer(self, url: str, result) -> None:
        pixmap = self.decode_image(url, result.body) \
            if result.status == 200 else None
        if pixmap is not None:
            self.viewer_label.setPixmap(pixmap)
            self.viewer_label.resize(pixmap.size())
        else:
            self.viewer_label.setText("画像として読めませんでした")

    # --- スレッド表示 ---
    def on_thread_chosen(self, item: QTableWidgetItem) -> None:
        thread = self._table_thread(item.row())
        if thread is not None and thread.board_url:
            self.load_thread(thread)

    def _table_thread(self, row: int) -> Thread | None:
        item = self.thread_table.item(row, 1)
        if item is None:
            return None
        thread = item.data(0x0100)
        if isinstance(thread, Thread):
            return thread
        if self.current_board is None:
            return None
        return Thread(board_url=self.current_board.url,
                      dat_name="", title=item.text())

    def log_path(self, thread: Thread) -> Path:
        return self.board_log(thread.board_url).dat_path(thread.dat_name)

    def _step_log(self, message: str) -> None:
        import datetime
        with open(self.log_dir / "crash.log", "a", encoding="utf-8") as f:
            f.write(f"[{datetime.datetime.now().isoformat()}] {message}\n")

    # --- 右クリックコンテクストメニュー（Xeno参考） ---

    def _setup_context_menus(self) -> None:
        from PySide6.QtCore import Qt
        for tabs in (self.board_tabs, self.thread_tabs):
            tabs.tabBar().setContextMenuPolicy(
                Qt.ContextMenuPolicy.CustomContextMenu)
        self.board_tabs.tabBar().customContextMenuRequested.connect(
            self._board_tab_menu)
        self.thread_tabs.tabBar().customContextMenuRequested.connect(
            lambda pos: self._thread_tab_menu(self.thread_tabs, pos))
        self.thread_table.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu)
        self.thread_table.customContextMenuRequested.connect(
            self._thread_list_menu)

    def _copy_text(self, text: str) -> None:
        QApplication.clipboard().setText(text)
        self.statusBar().showMessage("コピーしました")

    def _thread_url(self, thread: Thread) -> str:
        board = self.board_registry.get(thread.board_url)
        key = thread.dat_name.removesuffix(".dat")
        if board is not None:
            host = thread.board_url.split("/")[2]
            board_key = thread.board_url.rstrip("/").rsplit("/", 1)[-1]
            return f"https://{host}/test/read.cgi/{board_key}/{key}/"
        return thread.board_url

    def _board_tab_menu(self, pos) -> None:
        from PySide6.QtWidgets import QMenu
        index = self.board_tabs.tabBar().tabAt(pos)
        if index < 0 or index >= len(self.open_boards):
            return
        board = self.open_boards[index]
        menu = QMenu(self)
        menu.addAction("このタブを閉じる(&C)",
                       lambda: self.close_board_tab(index))
        others = menu.addMenu("複数のタブを閉じる(&N)")
        others.addAction("他のタブを全て閉じる",
                         lambda: self._close_other_board_tabs(index))
        others.addAction("右側のタブを閉じる",
                         lambda: self._close_board_tabs_from(index + 1))
        menu.addSeparator()
        menu.addAction("新着を1つ開く(&O)", self.open_one_new)
        menu.addSeparator()
        menu.addAction("お気に入りに追加(&A)",
                       lambda: self._add_board_favorite(board))
        menu.addAction("スレッド新規作成(&B)",
                       lambda: (self.load_board(board), self.open_write_dialog(True)))
        menu.addSeparator()
        menu.addAction("ブラウザで開く(&Z)",
                       lambda: self.open_external(board.url))
        menu.addAction("看板を表示(&V)", lambda: (self.load_board(board), self.show_board_info()))
        copy_menu = menu.addMenu("コピー(&L)")
        copy_menu.addAction("板名をコピー",
                            lambda: self._copy_text(board.name))
        copy_menu.addAction("URLをコピー",
                            lambda: self._copy_text(board.url))
        menu.addSeparator()
        menu.addAction("再読み込み(&R)", lambda: self.load_board(board))
        menu.exec(self.board_tabs.tabBar().mapToGlobal(pos))

    def _close_other_board_tabs(self, keep: int) -> None:
        for i in range(len(self.open_boards) - 1, -1, -1):
            if i != keep:
                self.close_board_tab(i)

    def _close_board_tabs_from(self, start: int) -> None:
        for i in range(len(self.open_boards) - 1, start - 1, -1):
            self.close_board_tab(i)

    def _add_board_favorite(self, board: Board) -> None:
        self.favorites.add_board(board.name, board.url)
        self.favorites.save(self.log_dir / "favorites.json")
        self.refresh_favorites_tree()
        self.statusBar().showMessage(f"お気に入りに追加: {board.name}")

    def _thread_tab_menu(self, group, pos) -> None:
        from PySide6.QtWidgets import QMenu
        index = group.tabBar().tabAt(pos)
        if index < 0:
            return
        view = group.widget(index)
        thread = next((t for t, v in self.tabs.values() if v is view), None)
        menu = QMenu(self)
        menu.addAction("このタブを閉じる(&C)",
                       lambda: self.close_tab(index, group))
        menu.addAction("未読として閉じる(&Q)",
                       lambda: self._close_tab_unread(index, group, thread))
        others = menu.addMenu("複数のタブを閉じる(&U)")
        others.addAction("他のタブを全て閉じる",
                         lambda: self._close_other_thread_tabs(group, index))
        others.addAction("右側のタブを閉じる",
                         lambda: self._close_thread_tabs_from(
                             group, index + 1))
        others.addAction("重複スレッドを閉じる",
                         self.close_duplicate_tabs)
        menu.addSeparator()
        if thread is not None:
            menu.addAction("新しいタブで開く",
                           lambda: self.open_thread_new_tab(thread))
            menu.addAction("このタブを新しいウィンドウで開く",
                           lambda: self._detach_tab_at(group, index))
            menu.addAction("お気に入りに追加(&A)",
                           lambda: self._add_thread_favorite(thread))
            menu.addSeparator()
            menu.addAction("新着チェック(&N)",
                           lambda: self.load_thread(thread))
            menu.addAction("全タブの新着チェック(&X)", self.check_all_tabs_new)
            self._auto_reload_submenu(menu)
            menu.addAction("レス(&R)...",
                           lambda: self.open_write_dialog(False))
            menu.addSeparator()
            menu.addAction("ブラウザで開く(&Z)", lambda:
                           self.open_external(self._thread_url(thread)))
            copy_menu = menu.addMenu("コピー(&L)")
            copy_menu.addAction("スレタイをコピー",
                                lambda: self._copy_text(thread.title))
            copy_menu.addAction("URLをコピー", lambda:
                                self._copy_text(self._thread_url(thread)))
            menu.addSeparator()
            menu.addAction("この板を開く(&B)",
                           lambda: self._open_thread_board(thread))
            menu.addAction("このログ削除(&D)",
                           lambda: self._delete_thread_log(thread))
            menu.addAction("再読み込み(&O)",
                           lambda: self.load_thread(thread))
        menu.exec(group.tabBar().mapToGlobal(pos))

    def _close_tab_unread(self, index, group, thread) -> None:
        if thread is not None:
            self.read_state.mark_read(thread.board_url, thread.dat_name, 0)
            self.read_state.save(self.log_dir / "readstate.json")
        self.close_tab(index, group)

    def _close_other_thread_tabs(self, group, keep: int) -> None:
        for i in range(group.count() - 1, -1, -1):
            if i != keep:
                self.close_tab(i, group)

    def _close_thread_tabs_from(self, group, start: int) -> None:
        for i in range(group.count() - 1, start - 1, -1):
            self.close_tab(i, group)

    def _detach_tab_at(self, group, index: int) -> None:
        view = group.widget(index)
        title = group.tabText(index)
        group.removeTab(index)
        window = DetachedThreadWindow(self, view, title)
        window.show()
        self.detached_windows.append(window)

    def _add_thread_favorite(self, thread: Thread) -> None:
        board = self.board_registry.get(thread.board_url)
        self.favorites.add_thread(thread.title, thread.board_url,
                                  thread.dat_name)
        self.favorites.save(self.log_dir / "favorites.json")
        self.refresh_favorites_tree()
        self.statusBar().showMessage(f"お気に入りに追加: {thread.title}")

    def _open_thread_board(self, thread: Thread) -> None:
        board = self.board_registry.get(thread.board_url)
        if board is not None:
            self.load_board(board)

    def _delete_thread_log(self, thread: Thread) -> None:
        log = self.board_log(thread.board_url)
        for path in (log.dat_path(thread.dat_name),
                     log.idx_path(thread.dat_name)):
            path.unlink(missing_ok=True)
        self.statusBar().showMessage(f"ログを削除: {thread.title}")

    def _thread_list_menu(self, pos) -> None:
        from PySide6.QtWidgets import QMenu
        item = self.thread_table.itemAt(pos)
        if item is None:
            return
        thread = self._table_thread(item.row())
        if thread is None or not thread.dat_name:
            return
        menu = QMenu(self)
        menu.addAction("開く(&O)", lambda: self.load_thread(thread))
        menu.addAction("新しいタブで開く",
                       lambda: self.open_thread_new_tab(thread))
        menu.addAction("新しいウィンドウで開く",
                       lambda: self._open_thread_window(thread))
        menu.addSeparator()
        menu.addAction("お気に入りに追加(&A)",
                       lambda: self._add_thread_favorite(thread))
        menu.addAction("ブラウザで開く(&Z)", lambda:
                       self.open_external(self._thread_url(thread)))
        copy_menu = menu.addMenu("コピー(&L)")
        copy_menu.addAction("スレタイをコピー",
                            lambda: self._copy_text(thread.title))
        copy_menu.addAction("URLをコピー", lambda:
                            self._copy_text(self._thread_url(thread)))
        menu.addSeparator()
        menu.addAction("このログ削除(&D)",
                       lambda: self._delete_thread_log(thread))
        menu.exec(self.thread_table.viewport().mapToGlobal(pos))

    def _open_thread_window(self, thread: Thread) -> None:
        self.load_thread(thread)
        group = self.active_group
        self._detach_tab_at(group, group.currentIndex())

    def thread_view_menu(self, view, thread: Thread, pos) -> None:
        """スレッド表示欄の右クリックメニュー。"""
        from PySide6.QtWidgets import QMenu
        menu = QMenu(self)
        selected = view.textCursor().selectedText()
        if selected:
            menu.addAction("コピー(&C)", view.copy)
            menu.addSeparator()
        menu.addAction("レス(&R)...", lambda: self.open_write_dialog(False))
        menu.addAction("新着チェック(&N)", lambda: self.load_thread(thread))
        menu.addAction("更新だけチェック(&U)", self.check_new_only)
        self._auto_reload_submenu(menu)
        menu.addSeparator()
        menu.addAction("お気に入りに追加(&A)",
                       lambda: self._add_thread_favorite(thread))
        menu.addAction("ブラウザで開く(&Z)", lambda:
                       self.open_external(self._thread_url(thread)))
        copy_menu = menu.addMenu("コピー(&L)")
        copy_menu.addAction("スレタイをコピー",
                            lambda: self._copy_text(thread.title))
        copy_menu.addAction("URLをコピー", lambda:
                            self._copy_text(self._thread_url(thread)))
        menu.addSeparator()
        menu.addAction("この板を開く(&B)",
                       lambda: self._open_thread_board(thread))
        menu.addAction("このタブを閉じる(&C)",
                       lambda: self.close_tab(
                           self.active_group.currentIndex()))
        menu.exec(view.mapToGlobal(pos))


    def open_thread_new_tab(self, thread: Thread) -> None:
        """同じスレを新しいタブでも開く（重複タブ）。"""
        dup = Thread(board_url=thread.board_url, dat_name=thread.dat_name,
                     title=thread.title, res_list=list(thread.res_list))
        view = ThreadView(self)
        view.on_image = self.open_image_viewer
        view.on_url_exec = self.commands.run_url_exec
        view.on_res_key = self.on_res_key
        view.on_hover = lambda url: self.on_link_hovered(dup, url)
        view.on_context_menu = lambda pos: self.thread_view_menu(
            view, dup, pos)
        view.on_gesture = self.on_gesture
        view.on_external = self.open_external
        key = (dup.board_url, dup.dat_name, id(view))
        self.tabs[key] = (dup, view)
        index = self.active_group.addTab(view, dup.title[:24] or "スレッド")
        self.active_group.setTabToolTip(index, dup.title)
        self.active_group.setCurrentIndex(index)
        if dup.res_list:
            self.render_thread_tab(dup)
        else:
            self.load_thread(dup)

    def close_duplicate_tabs(self) -> None:
        """同じスレの重複タブを閉じて1つだけ残す。"""
        seen: set[tuple[str, str]] = set()
        closed = 0
        for group in (self.thread_tabs, self.thread_tabs_b):
            if group is None:
                continue
            for i in range(group.count() - 1, -1, -1):
                view = group.widget(i)
                thread = next((t for t, v in self.tabs.values()
                               if v is view), None)
                if thread is None:
                    continue
                key = (thread.board_url, thread.dat_name)
                if key in seen:
                    self.close_tab(i, group)
                    closed += 1
                else:
                    seen.add(key)
        self.statusBar().showMessage(f"重複タブを{closed}件閉じました")

    def check_all_tabs_new(self) -> None:
        for thread, _view in list(self.tabs.values()):
            self.load_thread(thread)

    def load_thread(self, thread: Thread) -> None:
        self._step_log(f"load_thread {thread.board_url} {thread.dat_name}")
        try:
            self.open_tab(thread)
            self._step_log("open_tab ok")
        except Exception as e:  # noqa: BLE001
            import traceback
            with open(self.log_dir / "crash.log", "a",
                      encoding="utf-8") as f:
                f.write(traceback.format_exc() + "\n")
            self.statusBar().showMessage(
                f"スレッドを開けませんでした: {type(e).__name__}: {e}")
            return
        path = self.log_path(thread)
        old = path.read_bytes() if path.exists() else b""
        self.statusBar().showMessage(f"{thread.title} を取得中…")

        def job():
            # 差分取得: Range + If-Modified-Since（仕様メモ）
            result = fetch(thread.dat_url,
                           if_modified_since=thread.last_modified,
                           range_from=len(old) if old else None)
            return old, result

        run_async(self, job, lambda r: self.on_dat(thread, r))
        self._step_log("dat fetch started")

    def reload_thread(self) -> None:
        if self.current_thread is not None:
            self.load_thread(self.current_thread)

    def check_new_only(self) -> None:
        """更新だけチェック: 差分取得し、新着がなければ再描画しない。
        新着があってもスクロール位置は保持する。"""
        thread = self.current_thread
        if thread is None:
            return
        path = self.log_path(thread)
        old = path.read_bytes() if path.exists() else b""
        prev_count = len(thread.res_list)
        self.statusBar().showMessage(f"{thread.title} の新着をチェック中…")

        def job():
            return old, fetch(thread.dat_url,
                              if_modified_since=thread.last_modified,
                              range_from=len(old) if old else None)

        def done(payload):
            _old, result = payload
            if result.status == 304:
                self.statusBar().showMessage("新着はありません")
                self._play_sound("no")
                return
            self.on_dat(thread, payload)
            new_count = len(thread.res_list) - prev_count
            if new_count > 0:
                self.statusBar().showMessage(f"新着 {new_count} 件")

        run_async(self, job, done)

    def open_external(self, url: str) -> None:
        """外部ブラウザで開く（設定パス優先、失敗時は既定ブラウザ）。"""
        browser = self.settings.external_browser.strip()
        if browser:
            import subprocess
            try:
                subprocess.Popen([browser, url])
                return
            except OSError as e:
                self.statusBar().showMessage(
                    f"外部ブラウザを起動できません: {e}")
        if not QDesktopServices.openUrl(QUrl(url)):
            import webbrowser
            webbrowser.open(url)

    def _auto_reload_submenu(self, menu) -> None:
        sub = menu.addMenu("オートリロード")
        action = sub.addAction("有効にする", self.toggle_auto_reload)
        action.setCheckable(True)
        action.setChecked(self.settings.auto_reload)
        sub.addSeparator()
        for seconds in (10, 15, 30, 60, 120):
            item = sub.addAction(
                f"{seconds}秒",
                lambda s=seconds: self.set_auto_reload_interval(s))
            item.setCheckable(True)
            item.setChecked(
                self.settings.auto_reload_interval == seconds)

    def edit_gestures(self) -> None:
        dialog = GestureDialog(self, self.gestures)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.gestures = dialog.gestures
            from .keyconf import save_gestures
            save_gestures(self.log_dir / "mouse.dat", self.gestures)
            self.statusBar().showMessage("マウスジェスチャを保存しました")

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls() or event.mimeData().hasText():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        mime = event.mimeData()
        text = ""
        if mime.hasUrls() and mime.urls():
            text = mime.urls()[0].toString()
        elif mime.hasText():
            text = mime.text().strip()
        if not text:
            return
        event.acceptProposedAction()
        self.handle_dropped_text(text)

    def handle_dropped_text(self, text: str) -> None:
        """ドロップされたURL/テキストを開く。"""
        import re as _re
        m = _re.search(r"https?://\S+", text)
        url = m.group(0) if m else ""
        thread_m = _re.match(
            r"https://([^/]+)/test/read\.cgi/([^/]+)/(\d+)", url)
        if thread_m:
            host, board_key, key = thread_m.groups()
            board_url = f"https://{host}/{board_key}/"
            self.load_thread(Thread(board_url=board_url, dat_name=key,
                                    title=""))
            return
        board_m = _re.match(r"https://([^/]+)/([^/]+)/?$", url)
        if board_m and "5ch.io" in url:
            self.load_board(Board(name=board_m.group(2), url=url.rstrip("/")
                                  + "/"))
            return
        if url:
            self.open_external(url)
            return
        # テキストはログ検索へ
        self.open_search_dialog(text)

    def toggle_auto_reload(self) -> None:
        self.settings.auto_reload = not self.settings.auto_reload
        if hasattr(self, "auto_reload_action"):
            self.auto_reload_action.setChecked(self.settings.auto_reload)
        self.settings.save(self.log_dir / "config.json")
        if self.settings.auto_reload:
            self.auto_reload_timer.start(
                max(5, self.settings.auto_reload_interval) * 1000)
            self.statusBar().showMessage(
                f"オートリロードON（{self.settings.auto_reload_interval}秒間隔）")
        else:
            self.auto_reload_timer.stop()
            self.statusBar().showMessage("オートリロードOFF")

    def set_auto_reload_interval(self, seconds: int) -> None:
        self.settings.auto_reload_interval = seconds
        self.settings.save(self.log_dir / "config.json")
        if self.auto_reload_timer.isActive():
            self.auto_reload_timer.start(max(5, seconds) * 1000)
        self.statusBar().showMessage(f"オートリロード間隔: {seconds}秒")

    # --- 書き込み ---
    def open_write_dialog(self, new_thread: bool) -> None:
        if not new_thread and self.current_thread is None:
            QMessageBox.information(self, "書き込み",
                                    "先にスレッドを開いてください")
            return
        # 書き込み先はスレの板URLから決める（お気に入り等から開いた場合も正確に）
        board = self.current_board
        if not new_thread and self.current_thread is not None:
            board = self.board_registry.get(
                self.current_thread.board_url, board)
            if board is None or board.url != self.current_thread.board_url:
                board = Board(name="", url=self.current_thread.board_url)
        if board is None:
            QMessageBox.information(self, "書き込み", "先に板を開いてください")
            return
        dialog = WriteDialog(self, self.poster, board,
                             None if new_thread else self.current_thread,
                             time_value=self.server_now(), window=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            if new_thread:
                self.load_board(self.current_board)
            else:
                self.reload_thread()

    def on_post_success(self, board: Board, thread: Thread | None,
                        name: str, mail: str, message: str,
                        subject: str = "") -> None:
        """書き込み成功時の履歴記録（kakikomi.txt / RecentlyWrote 等）。"""
        self.name_history.add(name)
        self.name_history.save(self.log_dir / "name.dat")
        self.mail_history.add(mail)
        self.mail_history.save(self.log_dir / "mail.dat")
        title = subject or (thread.title if thread else "")
        dat_name = thread.dat_name if thread else ""
        if self.settings.record_kakikomi:
            append_kakikomi(self.log_dir / "kakikomi.txt", board.url,
                            dat_name, title, name, mail, message)
        if thread is not None:
            self.recent_wrote.add(board.url, dat_name, title)
            self.recent_wrote.save(self.log_dir / "RecentlyWrote.dat")
            self._refresh_history_menu()
        self.write_wait.note_posted(board.url)

    def on_dat(self, thread: Thread, payload) -> None:
        old, result = payload
        self._note_server_date(result.date)
        if result.status == 304:
            raw = old
        elif result.status in (200, 206):
            raw = merge_diff(old, result.body) if old else result.body
            if raw is None:  # あぼーん等で dat が作り直された → 全取得し直す
                thread.last_modified = None
                run_async(self, lambda: fetch(thread.dat_url),
                          lambda r: self.on_dat(thread, (b"", r)))
                return
            if result.last_modified:
                thread.last_modified = result.last_modified
        elif result.status == 416:
            # あぼーんでローカルDAT＞リモートDAT（仕様メモ）→ 全取得し直す
            thread.last_modified = None
            run_async(self, lambda: fetch(thread.dat_url),
                      lambda r: self.on_dat(thread, (b"", r)))
            return
        elif result.status in (302, 404) and not old:
            # DAT落ち → 過去ログ倉庫（kako）を探す（仕様メモ）
            self.statusBar().showMessage("DAT落ちのため過去ログを探しています…")
            run_async(self, lambda: self._fetch_kako(thread),
                      lambda r: self.on_kako(thread, r))
            return
        else:
            self.statusBar().showMessage(f"dat の取得に失敗（{_fail_reason(result)}）")
            raw = old
        thread.res_list = parse_dat(raw)
        if raw:
            title = (thread.res_list[0].title
                     if thread.res_list and thread.res_list[0].title
                     else thread.title)
            self.board_log(thread.board_url).save_dat(
                thread.dat_name, raw, title, len(thread.res_list),
                thread.last_modified)
        if thread.res_list and thread.res_list[0].title:
            thread.title = thread.res_list[0].title
        thread.res_count = len(thread.res_list)
        # 既読管理: 前回既読+1 以降を新着として描き、既読を更新
        prev_read = self.read_state.read_count(thread.board_url,
                                               thread.dat_name)
        new_from = prev_read + 1 if 0 < prev_read < thread.res_count else None
        self.render_thread_tab(thread, new_from=new_from)
        self.read_state.mark_read(thread.board_url, thread.dat_name,
                                  thread.res_count)
        self.read_state.save(self.log_dir / "readstate.json")
        self.recent_read.add(thread.board_url, thread.dat_name, thread.title)
        self.recent_read.save(self.log_dir / "RecentlyRead.dat")
        self._refresh_history_menu()
        self._play_sound("new" if new_from else "no")
        self.setWindowTitle(f"{thread.title} — OpenJane-Py")
        unread_note = (f"（新着 {thread.res_count - prev_read}）"
                       if new_from else "")
        self.statusBar().showMessage(f"{thread.res_count} レス{unread_note}")

    def _fetch_kako(self, thread: Thread):
        """過去ログ倉庫から dat を探す（.dat.gz → .dat の順）。"""
        for url in thread.kako_urls():
            result = fetch(url)
            if result.status == 200 and result.body:
                body = result.body
                if body[:2] == b"\x1f\x8b":  # gzip マジック
                    import gzip as _gzip
                    try:
                        body = _gzip.decompress(body)
                    except OSError:
                        continue
                return body
        return None

    def on_kako(self, thread: Thread, raw: bytes | None) -> None:
        if not raw:
            self.statusBar().showMessage(
                "過去ログも見つかりませんでした（DAT落ち・倉庫なし）")
            return
        thread.res_list = parse_dat(raw)
        title = (thread.res_list[0].title
                 if thread.res_list and thread.res_list[0].title
                 else thread.title)
        self.board_log(thread.board_url).save_dat(
            thread.dat_name, raw, title, len(thread.res_list), None)
        if thread.res_list and thread.res_list[0].title:
            thread.title = thread.res_list[0].title
        thread.res_count = len(thread.res_list)
        self.render_thread_tab(thread)
        self.statusBar().showMessage(
            f"過去ログから取得: {thread.res_count} レス")

    def render_current_thread(self) -> None:
        if self.current_thread is not None:
            self.render_thread_tab(self.current_thread)

    def render_thread_tab(self, thread: Thread,
                          new_from: int | None = None) -> None:
        self._step_log(f"render start res={len(thread.res_list)}")
        view = self.open_tab(thread)
        visible = self.ng_filter.apply(thread.res_list)
        body_html = {}
        for r in visible:
            body = self.replacer.apply(r.body)  # ReplaceStr.txt
            body_html[r.number] = body_to_html(
                body, embed_images=self.settings.embed_images)
        view_thread = Thread(board_url=thread.board_url,
                             dat_name=thread.dat_name, title=thread.title,
                             res_list=visible)
        # 板別スキン（brdcustomize.ini の skin=）
        skin = self.skin
        custom = self.board_customize.for_board(thread.board_url)
        if custom.skin:
            skin_path = self.skin_dir.parent / custom.skin
            if skin_path.is_dir():
                skin = Skin(skin_path)
        prev_read = self.read_state.read_count(thread.board_url,
                                               thread.dat_name)
        html = skin.render_thread(
            view_thread, body_html, new_from=new_from,
            bookmark_at=prev_read if 0 < prev_read < thread.res_count
            else None)
        if self.settings.font_size != 15:
            html = html.replace(
                "</head>",
                f"<style>body{{font-size:{self.settings.font_size}px}}"
                "</style></head>", 1)
        bar = view.verticalScrollBar()
        scroll_pos = bar.value()
        had_content = bool(view.toPlainText())
        view.setHtml(html)
        if had_content and scroll_pos:
            bar.setValue(scroll_pos)
        if self.settings.embed_images:
            self._load_inline_thumbnails(view, thread)

    def _load_inline_thumbnails(self, view, thread: Thread) -> None:
        """画像サムネイルを非同期取得してインライン表示する。"""
        urls: list[str] = []
        for res in thread.res_list:
            for url in image_urls(res.body):
                if url not in urls:
                    urls.append(url)
        for url in urls[:30]:
            run_async(
                self,
                lambda u=url: fetch(u, proxy=self.settings.proxy_url),
                lambda r, u=url: self._on_thumbnail(view, u, r))

    def _on_thumbnail(self, view, url: str, result) -> None:
        if result.status != 200:
            return
        pixmap = self.decode_image(url, result.body)
        if pixmap is None:
            return
        if pixmap.width() > 320:
            pixmap = pixmap.scaledToWidth(
                320, Qt.TransformationMode.SmoothTransformation)
        from PySide6.QtGui import QTextDocument
        view.document().addResource(
            QTextDocument.ResourceType.ImageResource, QUrl(url), pixmap)
        view.document().markContentsDirty(0, view.document().characterCount())

    # --- 過去ログ検索 ---
    def _filter_thread_list(self, text: str) -> None:
        """スレ一覧をタイトルで絞り込み、一致行をハイライトする。"""
        from PySide6.QtGui import QBrush, QColor
        query = text.strip().lower()
        for row in range(self.thread_table.rowCount()):
            item = self.thread_table.item(row, 1)
            title = item.text().lower() if item else ""
            match = not query or query in title
            self.thread_table.setRowHidden(row, not match)
            if item is not None:
                item.setBackground(
                    QBrush(QColor("#ffe58a")) if query and match
                    else QBrush())

    def do_search(self) -> None:
        query = self.search_edit.currentText().strip()
        self._record_search_history(query)
        self.open_search_dialog(query)

    def open_search_dialog(self, query: str = "") -> None:
        dialog = SearchDialog(self, self)
        if query:
            dialog.query_edit.setCurrentText(query)
        dialog.show()
        dialog.query_edit.setFocus()

    def on_search_done(self, hits) -> None:
        self.search_results.clear()
        for hit in hits:
            label = (f"[{hit.board}] {hit.title} >>{hit.res_number} "
                     f"{hit.name}: {hit.snippet}")
            item = self.search_results.addItem(label)
            self.search_results.item(self.search_results.count() - 1) \
                .setData(0x0100, hit)
        self.search_results.setVisible(bool(hits))
        self.statusBar().showMessage(f"検索結果 {len(hits)} 件")

    def on_hit_chosen(self, item) -> None:
        hit = item.data(0x0100)
        candidates = list(self.log_dir.rglob(f"{hit.dat_name}.dat"))
        path = next((p for p in candidates if p.parent.name == hit.board),
                    candidates[0] if candidates else None)
        if path is None:
            self.statusBar().showMessage("datファイルが見つかりません")
            return
        thread = Thread(board_url=f"local://{hit.board}/",
                        dat_name=hit.dat_name, title=hit.title)
        thread.res_list = parse_dat(path.read_bytes())
        view = self.open_tab(thread)
        self.render_thread_tab(thread)
        QTimer.singleShot(
            50, lambda: view.scrollToAnchor(f"res{hit.res_number}"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="openjane")
    parser.add_argument("--log-dir", default=None,
                        help="dat ログの保存先"
                             "（既定: 実行ファイル直下の Log）")
    parser.add_argument("--skin", default=str(DEFAULT_SKIN),
                        help="スキンフォルダ")
    args = parser.parse_args(argv)
    log_dir = Path(args.log_dir) if args.log_dir else default_log_dir()
    if not args.log_dir:
        # 旧既定（%APPDATA%\OpenJane-Py\Log）から初回だけ引き継ぐ
        migrate_legacy_log_dir(log_dir)
        # 設定で指定されたログフォルダ（config.json は既定ログ側にある）
        try:
            configured = Settings.load(
                log_dir / "config.json").log_dir_path.strip()
            if configured:
                log_dir = Path(configured)
        except Exception:  # noqa: BLE001
            pass
    install_crash_log(log_dir)
    app = QApplication(sys.argv)
    window = MainWindow(log_dir, Path(args.skin))
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
