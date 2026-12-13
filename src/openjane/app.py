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

from PySide6.QtCore import QObject, Qt, QThread, QTimer, QUrl, Signal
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
    """既定のログ保存先。Windows では %APPDATA%\\OpenJane-Py\\Log。"""
    if sys.platform == "win32":
        import os
        appdata = os.environ.get("APPDATA")
        if appdata:
            return Path(appdata) / "OpenJane-Py" / "Log"
    return Path("Log")


def _fail_reason(result) -> str:
    """取得失敗の表示用理由。接続失敗（status=0）は理由文を出す。"""
    return getattr(result, "error", "") or str(result.status)


class Worker(QObject):
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn())
        except Exception as e:  # noqa: BLE001 — UIに知らせて固まらせない
            # console=False の exe では stderr が見えないため、
            # 例外を握り潰さず failed で画面側へ渡す
            self.failed.emit(f"{type(e).__name__}: {e}")


def run_async(parent: QObject, fn, callback, on_error=None) -> None:
    thread = QThread(parent)
    worker = Worker(fn)
    # worker/thread の参照を保持しないとGCで消え、結果が返ってこない
    jobs = getattr(parent, "_async_jobs", None)
    if jobs is None:
        jobs = parent._async_jobs = []
    job = (thread, worker)
    jobs.append(job)
    thread.finished.connect(lambda: jobs.remove(job)
                            if job in jobs else None)
    worker.moveToThread(thread)
    thread.started.connect(worker.run)

    def safe_callback(result):
        try:
            callback(result)
        except Exception as e:  # noqa: BLE001 — GUIスレッドで落とさない
            import traceback
            log_dir = getattr(parent, "log_dir", None)
            if log_dir is not None:
                with open(log_dir / "crash.log", "a",
                          encoding="utf-8") as f:
                    f.write(traceback.format_exc() + "\n")
            status_bar = getattr(parent, "statusBar", None)
            if callable(status_bar):
                status_bar().showMessage(
                    f"エラー: {type(e).__name__}: {e}")

    worker.done.connect(safe_callback)
    worker.done.connect(thread.quit)
    if on_error is None:
        def on_error(message: str) -> None:
            status_bar = getattr(parent, "statusBar", None)
            if callable(status_bar):
                status_bar().showMessage(f"エラー: {message}")
            elif hasattr(parent, "status_label"):
                parent.status_label.setText(f"エラー: {message}")
                if hasattr(parent, "post_button"):
                    parent.post_button.setEnabled(True)
    worker.failed.connect(on_error)
    worker.failed.connect(thread.quit)
    thread.start()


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

    def closeEvent(self, event) -> None:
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
            "search_focus": self.focus_search,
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

    def find_in_thread(self, forward: bool) -> None:
        """F3/Shift+F3: 検索欄の語でスレッド内を次/前検索（Jane FAQ）。"""
        query = self.search_edit.currentText().strip()
        view = self.active_group.currentWidget()
        if not query or view is None:
            return
        from PySide6.QtGui import QTextDocument
        flags = (QTextDocument.FindFlag(0) if forward
                 else QTextDocument.FindFlag.FindBackward)
        view.find(query, flags)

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
            self.thread_tabs.addTab(view, title)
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
        dst_group.addTab(view, title)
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
        self.active_group.addTab(view, title)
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
        view_menu.addSeparator()
        light_act = QAction("ライトテーマ", self)
        light_act.triggered.connect(lambda: self.apply_theme("light"))
        dark_act = QAction("ダークテーマ", self)
        dark_act.triggered.connect(lambda: self.apply_theme("dark"))
        view_menu.addAction(light_act)
        view_menu.addAction(dark_act)

        tool_menu = menu_bar.addMenu("ツール(&O)")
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
        self.tabs[key] = (thread, view)
        index = self.active_group.addTab(
            view, thread.title[:24] or "スレッド")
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
            cache_dir=(self.log_dir / "VwCache")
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

    # --- 書き込み ---
    def open_write_dialog(self, new_thread: bool) -> None:
        if self.current_board is None:
            QMessageBox.information(self, "書き込み", "先に板を開いてください")
            return
        if not new_thread and self.current_thread is None:
            QMessageBox.information(self, "書き込み",
                                    "先にスレッドを開いてください")
            return
        dialog = WriteDialog(self, self.poster, self.current_board,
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
        self._step_log(f"setHtml len={len(html)}")
        view.setHtml(html)
        self._step_log("setHtml ok")

    # --- 過去ログ検索 ---
    def do_search(self) -> None:
        query = self.search_edit.currentText().strip()
        if query:
            self.search_history.add(query)
            self.search_history.save(self.log_dir / "SearchHistory.txt")
        self.open_search_dialog(query)

    def open_search_dialog(self, query: str = "") -> None:
        dialog = SearchDialog(self, self)
        if query:
            dialog.query_edit.setText(query)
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
        path = self.log_dir / hit.board / f"{hit.dat_name}.dat"
        if not path.exists():
            return
        thread = Thread(board_url=f"local://{hit.board}/",
                        dat_name=hit.dat_name, title=hit.title)
        thread.res_list = parse_dat(path.read_bytes())
        view = self.open_tab(thread)
        self.render_thread_tab(thread)
        view.scrollToAnchor(f"res{hit.res_number}")


class SearchDialog(QDialog):
    """Everything式ログ検索（datフォルダ内のみ）。

    入力するそばから即時検索。演算子: 空白=AND、|=OR、!=NOT、
    "フレーズ"、title:/board:/name:/id: フィールド指定、正規表現切替。
    """

    def __init__(self, parent, window: "MainWindow"):
        super().__init__(parent)
        self.window = window
        self.setWindowTitle("ログ検索（datフォルダ内）")
        self.resize(860, 560)
        self.query_edit = QLineEdit(self)
        self.query_edit.setPlaceholderText(
            "検索語（空白=AND、|=OR、!=NOT、title:〜、正規表現も可）")
        self.regex_check = QCheckBox("正規表現", self)
        self.case_check = QCheckBox("大文字小文字を区別", self)
        self.count_label = QLabel("", self)
        self.results = QListWidget(self)
        self.results.itemDoubleClicked.connect(self._open_hit)
        top = QHBoxLayout()
        top.addWidget(self.query_edit)
        top.addWidget(self.regex_check)
        top.addWidget(self.case_check)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.count_label)
        layout.addWidget(self.results)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self._run_search)
        self.query_edit.textChanged.connect(lambda _t: self._timer.start())
        self.regex_check.toggled.connect(lambda _c: self._timer.start())
        self.case_check.toggled.connect(lambda _c: self._timer.start())
        # 開いた時点で差分インデックスを更新しておく
        run_async(self, window.searcher.index_all,
                  lambda _n: self._timer.start())

    def _run_search(self) -> None:
        query = self.query_edit.text().strip()
        if not query:
            self.results.clear()
            self.count_label.setText("")
            return
        try:
            hits = self.window.searcher.instant_search(
                query, regex_mode=self.regex_check.isChecked(),
                case_sensitive=self.case_check.isChecked())
        except Exception as exc:  # 正規表現エラー等
            self.count_label.setText(f"検索エラー: {exc}")
            return
        self.results.clear()
        for hit in hits:
            item = QListWidgetItem(
                f"[{hit.board}] {hit.title} >>{hit.res_number} "
                f"{hit.name}: {hit.snippet}")
            item.setData(0x0100, hit)
            self.results.addItem(item)
        self.count_label.setText(f"{len(hits)} 件")

    def _open_hit(self, item) -> None:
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
        self.on_hover = lambda url: None
        self._digit_buffer = ""
        self.anchorClicked.connect(self._on_anchor)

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
                QDesktopServices.openUrl(url)

    def mouseMoveEvent(self, event) -> None:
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
        self.be_password.setEchoMode(QLineEdit.EchoMode.Password)
        add_page("基本", "User", form_page([
            ("●ユーザーID", self.account_id),
            ("●パスワード", self.account_password),
            ("セッションID (sid)", self.session_id),
            ("BEメール", self.be_mail),
            ("BEパスワード", self.be_password),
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
        add_page("機能", "接続", form_page([("Proxy", self.proxy_url)]))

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
        self.font_size.setRange(10, 28)
        self.font_size.setValue(settings.font_size)
        self.skin_name = QLineEdit(settings.skin_name, self)
        add_page("外観", "表示", form_page([
            ("レス表示フォントサイズ", self.font_size),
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
        settings.ng_transparent = self.transparent_check.isChecked()
        settings.proxy_url = self.proxy_url.text().strip()
        settings.hidden_columns = [
            col for col, check in self.column_checks.items()
            if not check.isChecked()]
        settings.font_size = self.font_size.value()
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
                 window=None):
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
        self.message_edit = QPlainTextEdit(self)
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

    def do_post(self) -> None:
        name = self.name_edit.currentText()
        mail = self.mail_edit.currentText()
        message = self.message_edit.toPlainText()
        if not message.strip():
            self.status_label.setText("本文が空です")
            return
        self.post_button.setEnabled(False)
        self.status_label.setText("送信中…")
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
        run_async(self, job, self.on_posted)

    def on_posted(self, result: PostResult) -> None:
        self.post_button.setEnabled(True)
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
                "書き込み確認画面です。内容を確認してもう一度押してください")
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="openjane")
    parser.add_argument("--log-dir", default=None,
                        help="dat ログの保存先"
                             "（既定: Windows は %%APPDATA%%\\OpenJane-Py\\Log、"
                             "他は ./Log）")
    parser.add_argument("--skin", default=str(DEFAULT_SKIN),
                        help="スキンフォルダ")
    args = parser.parse_args(argv)
    log_dir = Path(args.log_dir) if args.log_dir else default_log_dir()
    install_crash_log(log_dir)
    app = QApplication(sys.argv)
    window = MainWindow(log_dir, Path(args.skin))
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
