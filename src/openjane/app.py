"""3ペインGUI — 板ツリー | スレッド一覧 | スレッド表示。

旧 OpenJane の Main.pas（3ペイン）に対応する現代版。
スレッド表示は QTextBrowser でスキンHTMLを描画する。
メニュー/板/窓/表示/右クリックは各ミックスインに分割。

起動: python -m openjane.app [--log-dir DIR] [--skin DIR]
"""

from __future__ import annotations

import argparse
import html as _html
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QCursor, QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDockWidget,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QToolBar,
    QTreeWidget,
    QVBoxLayout,
    QWidget,
)

from .asyncutil import _fail_reason, run_async
from .bbsmenu import BbsMenuStore
from .boardcfg import BoardCustomize
from .brd import BrdStore
from .boardops import BoardOpsMixin
from .contextmenus import ContextMenuMixin
from .menus import MenuMixin
from .viewops import ViewOpsMixin
from .windowops import WindowOpsMixin
from .commands import CommandSet
from .config import Settings
from .dat import parse_dat
from .external import ExternalBoards
from .favorites import Favorites
from .dialogs import (
    GestureDialog,
    ImageViewerDialog,
    ImageViewerWidget,
    NGDialog,
    NGManagerDialog,
    SearchDialog,
    SettingsDialog,
    ThreadView,
    WriteDialog,
)
from .image_viewer import clamp_geometry
from .loglayout import migrate_legacy_log_dir
from .model import Board, Thread
from .net import fetch, merge_diff
from .ng import NGFilter
from .post import Poster
from .readstate import ReadState
from .render import body_to_html, image_urls
from .replace import Replacer
from .samba import WriteWait
from .search import LogSearch
from .session import RecentList, Session, TextList, append_kakikomi
from .skin import (Skin, clamp_popup_pos, count_ids, find_child_dir,
                   has_res_html, id_ordinals, id_popup_html,
                   inject_style_block, resolve_skin_dir,
                   skin_for_thread)
from .susie import SusieLoader


# レス表示欄の固定キー＋マウスジェスチャ（mouse.dat）


def _resource_root() -> Path:
    """同梱リソースのルート。PyInstaller 凍結時は _MEIPASS を指す。"""
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parents[2]


DEFAULT_SKIN = _resource_root() / "skins" / "default"


def exe_base_dir() -> Path:
    """実行ファイル直下（開発時はカレントフォルダ）。

    スキン名の探索先（skin/<名前> と <名前>）の基準。
    """
    return (Path(sys.executable).resolve().parent
            if getattr(sys, "frozen", False) else Path.cwd())


def exe_skin_dir() -> Path:
    """実行ファイル直下の skin フォルダ（無指定時の候補）。"""
    return exe_base_dir() / "skin"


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


class MainWindow(MenuMixin, BoardOpsMixin, WindowOpsMixin,
                 ViewOpsMixin, ContextMenuMixin, QMainWindow):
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
        from .drafts import DraftStore
        self.draft_store = DraftStore(log_dir / "drafts.json")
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
        self.locked_views: set = set()
        self.locked_boards: set[str] = set()
        # 更新中（取得中）のスレ/板。ダブルクリック連打や
        # オートリロードで二重取得しないためのガード
        self._refreshing_threads: set[tuple[str, str]] = set()
        self._loading_boards: set[str] = set()
        # ネイティブタブバーのダブルクリックが×ボタン上/左以外
        # だったら更新を抑止する（eventFilterで判定）
        self._tab_dblclick_suppress = False

        self.list_search_bar = QToolBar("スレ一覧検索バー", self)
        self.list_search_bar.setObjectName("list_search_toolbar")
        self.list_search_bar.setMovable(True)
        self.list_search_bar.setFloatable(True)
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
        self.left_tabs = left_tabs
        left_tabs.addTab(self.board_tree, "板一覧")
        left_tabs.addTab(self.fav_tree, "お気に入り")

        self.board_tabs = QTabWidget(self)
        self.board_tabs.setTabsClosable(True)
        # 板タブはタブバーだけの高さに固定（空き領域で一覧を圧迫しない）
        self.board_tabs.setMaximumHeight(40)
        self.board_tabs.tabCloseRequested.connect(self.close_board_tab)
        self.board_tabs.currentChanged.connect(self.on_board_tab_changed)
        # 板タブのダブルクリックでスレ一覧を更新
        # （tabBarDoubleClickedはQTabWidgetの実在シグナル）
        self.board_tabs.tabBarDoubleClicked.connect(
            self._on_board_tab_double_clicked)
        self.open_boards: list[Board] = []
        self.thread_table = QTableWidget(0, 8, self)
        self.thread_table.setHorizontalHeaderLabels(
            ["番号", "タイトル", "レス", "取得", "新着", "since", "勢い",
             "板"])
        self.thread_table.setAlternatingRowColors(True)
        # カラム間の縦線が消えないようグリッド線は常に表示する
        # （色はテーマ既定か、色・フォント設定のグリッド線色）
        self.thread_table.setShowGrid(True)
        from PySide6.QtWidgets import QAbstractItemView
        self.thread_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers)
        self.thread_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows)
        # Shift/Ctrlで複数選択できる（右クリックで選択分を全部
        # タブで開くため）。ソート・再読み込み・絞り込みでの
        # 選択保持は行番号でなくスレ（板URL+キー）基準で行う
        self.thread_table.setSelectionMode(
            QTableWidget.SelectionMode.ExtendedSelection)
        self.thread_table.verticalHeader().setVisible(False)
        self.thread_table.setSortingEnabled(True)
        # タイトル列を残り幅いっぱいに広げる
        from PySide6.QtWidgets import QHeaderView
        header = self.thread_table.horizontalHeader()
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        # Qt既定の並べ替え表示は番号の降順で、起動直後の一覧が
        # 逆順になってしまう。番号の昇順（1番から）を既定にする
        header.setSortIndicator(0, Qt.SortOrder.AscendingOrder)
        # 見出しクリックの並べ替えで絞り込み（隠れた行）と選択が
        # ずれないよう、押した時点で選択を覚え、並べ替え後に戻す
        header.sectionPressed.connect(self._remember_thread_selection)
        header.sortIndicatorChanged.connect(self._on_thread_sort_changed)
        for col, width in ((0, 48), (2, 56), (3, 56), (4, 56),
                           (5, 116), (6, 72), (7, 130)):
            self.thread_table.setColumnWidth(col, width)
        # スレ一覧はシングルクリックで開く。判定は eventFilter の
        # viewport 側で行う（itemClicked はボタン・修飾キーが分からず、
        # 右クリックや Shift/Ctrl の複数選択でも開いてしまうため）

        self.thread_tabs = QTabWidget(self)
        self.thread_tabs.setTabsClosable(True)
        self.thread_tabs.setDocumentMode(True)
        self.thread_tabs.tabCloseRequested.connect(
            lambda i: self.close_tab(i, self.thread_tabs))
        self.thread_tabs.currentChanged.connect(
            lambda _i: self._activate_group(self.thread_tabs))
        # スレタブのダブルクリックでそのスレの新着チェック
        self.thread_tabs.tabBarDoubleClicked.connect(
            lambda i: self._on_thread_tab_double_clicked(
                self.thread_tabs, i))
        self._setup_context_menus()
        self.statusBar().installEventFilter(self)
        self.setAcceptDrops(True)

        self.statusBar().setToolTip(
            "クリックで書き込み / Shift+クリックでレス下書き / "
            "Ctrl+右クリックでスレ立て下書き")
        self.auto_reload_timer = QTimer(self)
        self.auto_reload_timer.timeout.connect(
            lambda: self.check_new_only(notify_busy=False))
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
        # ホバー中のリンク（同じリンク上でのマウス移動のたびに
        # ポップアップを作り直さないためのキー）
        self._popup_hover_key = None

        # スレ一覧検索バーの移動・分離を効かせるため、スレ一覧ペインは
        # 入れ子の QMainWindow にする（QToolBar の movable/floatable は
        # QMainWindow のツールバー領域に入れたときだけ働く。通常の
        # レイアウトに置くとドラッグしても動かない）
        upper = QMainWindow(self)
        upper.setWindowFlags(Qt.WindowType.Widget)
        self.list_pane = upper
        upper_central = QWidget(upper)
        upper_layout = QVBoxLayout(upper_central)
        upper_layout.setContentsMargins(0, 0, 0, 0)
        upper_layout.setSpacing(0)
        from .tabbar import MultiRowTabBar
        self.board_multi_bar = MultiRowTabBar(self.board_tabs, self)
        upper_layout.addWidget(self.board_multi_bar)
        upper_layout.addWidget(self.board_tabs)
        self.list_search = QComboBox(self)
        from PySide6.QtWidgets import QSizePolicy
        self.list_search.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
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
        self.list_search_bar.addWidget(self.list_search)
        upper_layout.addWidget(self.thread_table, 1)
        upper.setCentralWidget(upper_central)
        upper.addToolBar(Qt.ToolBarArea.TopToolBarArea,
                         self.list_search_bar)
        # スレッド表示エリア（分割ビュー対応: タブグループを2つまで）
        self.thread_tabs_b: QTabWidget | None = None
        self.thread_multi_bar_b = None
        self.active_group = self.thread_tabs
        self.thread_splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.thread_splitter.addWidget(self.thread_tabs)
        lower = QWidget(self)
        lower_layout = QVBoxLayout(lower)
        lower_layout.setContentsMargins(0, 0, 0, 0)
        lower_layout.setSpacing(0)
        lower_layout.addWidget(self.search_results)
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
        self.find_bar.setMaximumHeight(40)
        from .tabbar import MultiRowTabBar as _MRTB
        self.thread_multi_bar = _MRTB(self.thread_tabs, self)
        lower_layout.addWidget(self.thread_multi_bar)
        lower_layout.addWidget(self.find_bar)
        lower_layout.addWidget(self.thread_splitter, 1)
        # ペイン配置（2ペインの右側切替等）で表示を切り替える対象
        self.review_pane = lower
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
        self._image_viewer: ImageViewerWidget | None = None
        self._image_dialog: ImageViewerDialog | None = None
        self.apply_column_visibility()
        # 固定キー操作（板一覧・スレッド一覧）
        self.board_tree.installEventFilter(self)
        self.thread_table.installEventFilter(self)
        self.board_tree.viewport().installEventFilter(self)
        self.thread_table.viewport().installEventFilter(self)
        # 板一覧キャッシュ（jane2ch.brd 相当）を先に表示してから更新
        self._load_board_cache()
        self.statusBar().showMessage("板一覧を取得中…")
        self._fetch_bbsmenu()
        state_file = self.log_dir / "window_state.txt"
        if state_file.exists():
            from PySide6.QtCore import QByteArray
            self.restoreState(QByteArray.fromBase64(
                state_file.read_text(encoding="ascii").encode()))
        # スレ一覧検索バーの位置・表示状態（入れ子ウィンドウ側）
        list_state_file = self.log_dir / "window_state_list.txt"
        if list_state_file.exists():
            from PySide6.QtCore import QByteArray
            try:
                self.list_pane.restoreState(QByteArray.fromBase64(
                    list_state_file.read_text(
                        encoding="ascii").encode()))
            except Exception:
                pass
        # ペイン配置プリセットを復元する。window_state.txt は
        # ドックの大きさ・ツールバー位置等の復元に使い、配置そのものは
        # 設定（pane_layout）を正とする（両者が食い違っても配置が勝つ）。
        # 分離中だったドックは引き戻さない
        self._apply_pane_layout()
        self._sync_pane_layout_menu()
        # 手動のペイン表示/非表示（表示メニュー・ドックの×）を
        # 配置プリセットへ同期する。起動時の復元では発火させない
        self.board_dock.visibilityChanged.connect(
            self._on_pane_dock_visibility)
        self.list_dock.visibilityChanged.connect(
            self._on_pane_dock_visibility)
        # 表示メニューにペイン表示トグルを追加
        board_act = self.board_dock.toggleViewAction()
        board_act.setText("板一覧ペイン")
        list_act = self.list_dock.toggleViewAction()
        list_act.setText("スレッド一覧ペイン")
        self.view_menu.insertAction(
            self.view_menu.actions()[0], list_act)
        self.view_menu.insertAction(list_act, board_act)
        self.apply_font_sizes()
        self.apply_area_styles()
        self.apply_multi_row_tabs()
        self.apply_tab_size()
        self._restore_session()
        self._open_startup_favorites()


    # --- ショートカット系ハンドラ ---
    def cycle_tab(self, step: int) -> None:
        group = self.active_group
        count = group.count()
        if count == 0:
            self.statusBar().showMessage(
                "開いているスレッドタブはありません")
        elif count == 1:
            self.statusBar().showMessage("スレッドタブは1つだけです")
        else:
            self.show_pane_right_side("review")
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

    def jump_url_dialog(self) -> None:
        url, ok = QInputDialog.getText(self, "URLにジャンプ", "アドレス")
        if ok and url.strip():
            self.url_edit.setText(url.strip())
            self.open_board_url()

    def scroll_res(self, step: int) -> None:
        view = self.active_group.currentWidget()
        if view is None:
            self.statusBar().showMessage(
                "開いているスレッドタブはありません")
            return
        self.show_pane_right_side("review")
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
            self.show_pane_right_side("review")
            self.jump_to_res(number, record=False)
        else:
            self.statusBar().showMessage("戻る履歴がありません")

    def jump_forward(self) -> None:
        if self.jump_index < len(self.jump_history) - 1:
            self.jump_index += 1
            _b, _d, number = self.jump_history[self.jump_index]
            self.show_pane_right_side("review")
            self.jump_to_res(number, record=False)
        else:
            self.statusBar().showMessage("進む履歴がありません")

    def open_favorites_board(self) -> None:
        """お気に入りを板として開く（スレッド一覧に表示）。"""
        self.show_pane_right_side("list")
        entries = [f for f in self.favorites.items if f.kind == "thread"]
        self._fill_thread_table(
            [Thread(board_url=f.board_url, dat_name=f.dat_name,
                    title=f.name) for f in entries])
        self.statusBar().showMessage(f"お気に入り {len(entries)} 件")

    def open_log_list(self) -> None:
        """ログ一覧を開く（保存済み dat の一覧）。"""
        self.show_pane_right_side("list")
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
                self.show_pane_right_side("review")
                self.load_thread(thread)
                return
        self.statusBar().showMessage("新着のあるスレッドはありません")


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
        list_state = self.list_pane.saveState().toBase64().data().decode()
        (self.log_dir / "window_state_list.txt").write_text(
            list_state, encoding="ascii")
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
            self.apply_font_sizes()
            self.apply_area_styles()
            self.apply_column_visibility()
            if self._image_viewer is not None:
                self._image_viewer.two_page = self.settings.image_two_page
                self._image_viewer.right_to_left = \
                    self.settings.image_right_to_left
                self._image_viewer.fit = self.settings.image_fit
                self._image_viewer._refresh()
            skin_message = self.reload_skin()
            if not skin_message:
                skin_message = f"スキン: {self.skin_dir}"
            if self.current_thread is not None:
                # 板別スキンが上書きしていると、全体のスキンを
                # 変えても表示が変わらず「反映されない」に見える
                board_skin = self.board_customize.for_board(
                    self.current_thread.board_url).skin
                if board_skin:
                    skin_message += (
                        f"（この板は板別スキン「{board_skin}」"
                        "が上書き中）")
                self.render_current_thread()
            self.statusBar().showMessage(
                skin_message or "設定を保存しました")

    def reload_skin(self) -> str:
        """設定のスキンフォルダ＋スキン名を再起動なしで反映する。

        反映できたら開いている全タブを再描画し、できなければ
        理由の文字列を返す（現在のスキンはそのまま維持する）。
        スキン名が見つからず従来へフォールバックした場合は
        反映した上で理由を返す。解決は起動時（main）と共通の
        resolve_skin_dir を使う。
        """
        resolved = resolve_skin_dir(
            self.settings.skin_path, self.settings.skin_name,
            exe_dir=exe_base_dir(), default_skin=DEFAULT_SKIN)
        if resolved.fatal or resolved.folder is None:
            return f"スキンを反映できません: {resolved.reason}"
        folder = resolved.folder
        skin = Skin(folder)
        if not skin.is_valid:
            return f"スキンを反映できません: {skin.load_error}"
        changed = folder != self.skin_dir
        self.skin_dir = folder
        self.skin = skin
        # 開いているタブ全部に新しいスキンを当てる。
        # render_thread_tab はタブを前面化するので、表示中タブを戻す
        groups = [g for g in (getattr(self, "thread_tabs", None),
                              getattr(self, "thread_tabs_b", None))
                  if g is not None]
        current_views = [(g, g.currentWidget()) for g in groups]
        active_group = self.active_group
        current = self.current_thread
        seen: set[int] = set()
        for thread, _view in list(self.tabs.values()):
            if id(thread) in seen or not thread.res_list:
                continue
            seen.add(id(thread))
            if thread is not current:
                self.render_thread_tab(thread)
        for group, view in current_views:
            if view is not None:
                group.setCurrentWidget(view)
        self.active_group = active_group
        if resolved.reason:
            # スキン名が見つからずフォールバックした等の理由表示
            return resolved.reason
        if changed:
            return f"スキンを反映しました: {folder}"
        return ""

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
        # タブのダブルクリック更新: ×ボタン上や中・右ボタンでは
        # 更新しない（×は閉じる操作、右はメニュー）。
        # tabBarDoubleClicked は位置・ボタンを渡さないので、
        # 先に届くここで判定してフラグに残す
        if event.type() in (QEvent.Type.MouseButtonPress,
                            QEvent.Type.MouseButtonDblClick):
            bars = [tabs.tabBar() for tabs in
                    (getattr(self, "board_tabs", None),
                     getattr(self, "thread_tabs", None),
                     getattr(self, "thread_tabs_b", None))
                    if tabs is not None]
            if obj in bars:
                from PySide6.QtWidgets import QTabBar
                pos = event.position().toPoint()
                index = obj.tabAt(pos)
                on_close = False
                if index >= 0:
                    for side in (QTabBar.ButtonPosition.LeftSide,
                                 QTabBar.ButtonPosition.RightSide):
                        button = obj.tabButton(index, side)
                        if button is not None and \
                                button.geometry().contains(pos):
                            on_close = True
                if event.type() == QEvent.Type.MouseButtonPress:
                    if on_close and event.button() == \
                            Qt.MouseButton.LeftButton:
                        # ×を押した直後のダブルクリックは、閉じた
                        # タブの隣を更新しないよう時刻を覚える
                        import time as _time
                        self._tab_close_press_at = _time.monotonic()
                else:
                    import time as _time
                    recent_close = _time.monotonic() - getattr(
                        self, "_tab_close_press_at", -10) < 0.6
                    self._tab_dblclick_suppress = (
                        event.button() != Qt.MouseButton.LeftButton
                        or on_close or recent_close)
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
            mods = event.modifiers()
            ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
            shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
            if event.button() == Qt.MouseButton.RightButton and ctrl:
                self.open_drafts("thread")
            elif event.button() == Qt.MouseButton.LeftButton and shift:
                self.open_drafts("reply")
            elif event.button() == Qt.MouseButton.LeftButton \
                    and not ctrl:
                self.open_write_dialog(False)
            return True
        # スレ一覧のシングルクリックで開く。左ボタン・修飾キーなしで
        # 押して、ほぼ動かさず同じ行で離したときだけ。見出しは
        # viewport 外なのでソートクリックでは開かず、右クリックと
        # Shift/Ctrl の複数選択、ドラッグでの範囲選択でも開かない。
        # 選択自体は Qt に任せるのでイベントは消費しない
        thread_viewport = getattr(self, "thread_table", None)
        if thread_viewport is not None and \
                obj is thread_viewport.viewport() and event.type() in (
                    QEvent.Type.MouseButtonPress,
                    QEvent.Type.MouseButtonRelease):
            plain_left = event.button() == Qt.MouseButton.LeftButton \
                and not event.modifiers() & (
                    Qt.KeyboardModifier.ShiftModifier
                    | Qt.KeyboardModifier.ControlModifier
                    | Qt.KeyboardModifier.MetaModifier)
            if event.type() == QEvent.Type.MouseButtonPress:
                item = self.thread_table.itemAt(
                    event.position().toPoint()) if plain_left else None
                self._list_click = (
                    (event.position().toPoint(), item.row())
                    if item is not None else None)
            elif event.type() == QEvent.Type.MouseButtonRelease:
                pressed = getattr(self, "_list_click", None)
                self._list_click = None
                if plain_left and pressed is not None:
                    pos, row = pressed
                    item = self.thread_table.itemAt(
                        event.position().toPoint())
                    moved = (event.position().toPoint() - pos) \
                        .manhattanLength()
                    if item is not None and item.row() == row and \
                            moved <= QApplication.startDragDistance():
                        self.on_thread_chosen(item)
        # 右ボタンドラッグのジェスチャ（板一覧・スレッド一覧の表示部だけ。
        # ステータスバーや検索欄の右ドラッグまで拾わない）
        gesture_views = tuple(
            w.viewport() for w in (getattr(self, "board_tree", None),
                                   getattr(self, "thread_table", None))
            if w is not None)
        if obj in gesture_views:
            if event.type() == QEvent.Type.MouseButtonPress and \
                    event.button() == Qt.MouseButton.RightButton:
                self._gesture_points = [event.position().toPoint()]
                return False
            if event.type() == QEvent.Type.MouseMove and \
                    getattr(self, "_gesture_points", None):
                if event.buttons() & Qt.MouseButton.RightButton:
                    self._gesture_points.append(
                        event.position().toPoint())
                else:
                    # 右ボタンを離したあとの移動で軌跡を伸ばさない
                    self._gesture_points = []
                return False
            if event.type() == QEvent.Type.MouseButtonRelease and \
                    event.button() == Qt.MouseButton.RightButton and \
                    getattr(self, "_gesture_points", None):
                from .keyconf import gesture_sequence
                points = [(p.x(), p.y()) for p in self._gesture_points]
                self._gesture_points = []
                seq = gesture_sequence(points)
                if seq:
                    self._gesture_done = True
                    # ContextMenuイベントが来ない場合に次の右クリックを
                    # 飲み込まないよう、少し待って解除する
                    QTimer.singleShot(
                        200,
                        lambda: setattr(self, "_gesture_done", False))
                    # 未割り当てでも右クリックメニューを出さず理由を表示
                    # （スレ表示欄のジェスチャと挙動をそろえる）
                    self.on_gesture(seq)
                    return True
                return False
        if event.type() == QEvent.Type.ContextMenu and \
                getattr(self, "_gesture_done", False):
            self._gesture_done = False
            return True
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
                self.show_pane_right_side("review")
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
        if text == "S":
            # 一覧全体の操作なので、スレ未選択（起動直後など）でも効く
            # 見出しクリックと同じく、押すたび昇順／降順を切り替える
            self._remember_thread_selection()
            header = self.thread_table.horizontalHeader()
            order = Qt.SortOrder.AscendingOrder
            if header.sortIndicatorSection() == 1 and \
                    header.sortIndicatorOrder() == \
                    Qt.SortOrder.AscendingOrder:
                order = Qt.SortOrder.DescendingOrder
            header.setSortIndicator(1, order)
            self.thread_table.sortItems(1, order)
            # 表示順が変わるので行の偶奇色を当て直す
            self._refresh_thread_row_colors()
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

    def _skin_for_thread(self, thread: Thread) -> Skin:
        """そのスレの描画に使ったスキン（板別スキン含む）。

        render_thread_tab が view.skin に保持する。まだ描画して
        いないスレは既定スキン。
        """
        return skin_for_thread(self.tabs.values(), thread, self.skin)

    def _id_color_rules(self) -> list:
        return list(zip(self.settings.id_color_thresholds,
                        self.settings.id_colors))

    def show_res_popup(self, number: int) -> None:
        """数字キー（Ctrl+数字）のレスポップアップ。

        PopupRes.html テンプレートで描く。NGは伏せる。
        """
        thread = self.current_thread
        if thread is None:
            return
        skin = self._skin_for_thread(thread)
        for res in thread.res_list:
            if res.number == number:
                if self.ng_filter.matches(res):
                    text = skin.popup_wrap(
                        f"<b>{res.number}</b> あぼーん")
                else:
                    text = skin.render_popup(
                        res, body_to_html(res.body),
                        id_color_rules=self._id_color_rules(),
                        id_counts=count_ids(thread.res_list),
                        id_ordinals=id_ordinals(thread.res_list))
                self._popup_hover_key = None
                self._show_popup(text, 560, skin=skin)
                QTimer.singleShot(4000, self.popup.hide)
                return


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


    def on_thread_tab_changed(self, _index: int) -> None:
        thread = self.current_thread
        if thread is not None:
            self.url_edit.setText(thread.thread_url)
            self.status_info.setText(
                f"{thread.title}  全{thread.res_count}レス")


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
            # 同じスレを一覧等から開き直すと Thread は別オブジェクトになる。
            # 空の新規側で既存表示（DAT落ち理由含む）を潰さず、取得済みの
            # 新規側は既存側へ反映する（再描画で古い／真っ白に戻らない）。
            if thread.res_list or thread.notice:
                existing.res_list = thread.res_list
                existing.res_count = thread.res_count
                existing.notice = thread.notice
                if thread.title:
                    existing.title = thread.title
            else:
                thread.res_list = existing.res_list
                thread.res_count = existing.res_count
                thread.notice = existing.notice
                if not thread.title:
                    thread.title = existing.title
            if thread.last_modified:
                existing.last_modified = thread.last_modified
            else:
                thread.last_modified = existing.last_modified
            group = self._group_of(view)
            if group is not None:
                group.setCurrentWidget(view)
                self.active_group = group
            return view
        view = ThreadView(self)
        view.on_image = self.open_image_viewer
        view.on_font_size = self.change_thread_font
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
                  group: QTabWidget | None = None) -> bool:
        group = group or self.active_group
        view = group.widget(index)
        if view in self.locked_views:
            self.statusBar().showMessage("ロックされたタブは閉じられません")
            return False
        for key, (thread, tab_view) in list(self.tabs.items()):
            if tab_view is view:
                self.recent_closed.add(thread.board_url, thread.dat_name,
                                       thread.title)
                self.recent_closed.save(
                    self.log_dir / "RecentlyClosed.dat")
                self._refresh_history_menu()
                del self.tabs[key]
        group.removeTab(index)
        return True

    @staticmethod
    def _id_ordinals(thread: Thread) -> dict[int, int]:
        """レス番号 → そのIDの何回目の書き込みか。"""
        return id_ordinals(thread.res_list)

    def _popup_avail(self):
        """カーソルのある画面の表示可能領域（取れなければ None）。"""
        from PySide6.QtGui import QGuiApplication
        screen = QGuiApplication.screenAt(QCursor.pos()) \
            or QGuiApplication.primaryScreen()
        return screen.availableGeometry() if screen else None

    def _show_popup(self, text: str, max_width: int,
                    skin: Skin | None = None) -> None:
        """ポップアップを画面内に収めて表示する。

        最大幅は表示のたびに設定し直す（IDポップアップの720が
        アンカーポップアップに残らないように）。スキンに背景色・
        基本文字色（attrib.ini）があればラベル自体にも付け、
        暗い背景スキンで白地に白文字等にならないようにする
        （本文側の popup_wrap と二重に効いても問題ない）。
        色が無いスキンではスタイルシートを外して既定に戻す。
        """
        from .colors import area_style, qss_rules
        hint = area_style(self.settings.area_styles, "hint")
        if hint["background"] or hint["font_color"]:
            rules = qss_rules({**hint, "font_family": "",
                               "font_size": 0})
            rules.append("border:1px solid #888888")
            rules.append("padding:6px")
            self.popup.setStyleSheet(";".join(rules) + ";")
        else:
            self.popup.setStyleSheet(
                skin.popup_stylesheet() if skin else "")
        self.popup.setMaximumWidth(max_width)
        avail = self._popup_avail()
        if avail is not None:
            self.popup.setMaximumHeight(avail.height())
        self.popup.setText(text)
        self.popup.adjustSize()
        cursor = QCursor.pos()
        if avail is not None:
            x, y = clamp_popup_pos(
                cursor.x(), cursor.y(),
                self.popup.width(), self.popup.height(),
                avail.x(), avail.y(), avail.width(), avail.height())
            self.popup.move(x, y)
        else:
            self.popup.move(cursor.x() + 12, cursor.y() + 16)
        self.popup.show()

    def show_id_popup(self, thread: Thread, ident: str) -> None:
        """IDホバーでそのIDのレス一覧をポップアップする。

        各レスはそのスレのスキン（板別含む）の PopupRes.html で
        描く。NGは伏せ、件数は画面に収まるまで減らす。
        """
        skin = self._skin_for_thread(thread)
        avail = self._popup_avail()
        # 画面に収まる件数まで減らす（収まらないと末尾の
        # 「…他 n 件」ごと画面外へ消えてしまう）
        for limit in (20, 10, 5, 2, 1):
            text = id_popup_html(thread.res_list, ident,
                                 self._id_color_rules(),
                                 is_ng=self.ng_filter.matches,
                                 limit=limit, skin=skin)
            if text is None:
                self.popup.hide()
                return
            self._show_popup(text, 720, skin=skin)
            if avail is None or self.popup.height() <= avail.height() \
                    or limit == 1:
                break

    def on_link_hovered(self, thread: Thread, url) -> None:
        """アンカー >>N はレス、IDはそのIDのレス一覧、
        画像リンクは画像をポップアップ表示。"""
        url_text = url.toString() if hasattr(url, "toString") else str(url)
        if url_text.lower().split("?")[0].endswith(
                ThreadView.IMAGE_EXTS):
            self.popup.hide()
            self._popup_hover_key = None
            self.show_image_popup(url_text)
            return
        self.image_popup.hide()
        self._popup_image_url = ""
        # mouseMove のたびに呼ばれるので、同じリンク上では
        # 作り直さない（IDポップアップは最大20レス分の再生成になる）
        key = (id(thread), url_text, len(thread.res_list))
        if key == self._popup_hover_key and self.popup.isVisible():
            return
        if url_text.startswith("id:"):
            self._popup_hover_key = key
            self.show_id_popup(thread, url_text[3:])
            return
        fragment = url.fragment() if hasattr(url, "fragment") else ""
        if not fragment.startswith("res"):
            self.popup.hide()
            self._popup_hover_key = None
            return
        try:
            number = int(fragment[3:])
        except ValueError:
            self.popup.hide()
            self._popup_hover_key = None
            return
        res = next((r for r in thread.res_list if r.number == number), None)
        if res is None:
            self.popup.hide()
            self._popup_hover_key = None
            return
        self._popup_hover_key = key
        # そのスレのスキン（板別含む）の PopupRes.html で描く。
        # 名前のエスケープ・ID色分け・[何回目/総数] は
        # テンプレート描画側で行う（数はスレ全体で数える）
        skin = self._skin_for_thread(thread)
        if self.ng_filter.matches(res):
            self._show_popup(
                skin.popup_wrap(f"<b>{number}</b> あぼーん"),
                560, skin=skin)
            return
        self._show_popup(
            skin.render_popup(
                res, body_to_html(res.body),
                id_color_rules=self._id_color_rules(),
                id_counts=count_ids(thread.res_list),
                id_ordinals=id_ordinals(thread.res_list)),
            560, skin=skin)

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

    def _ensure_image_viewer(self) -> ImageViewerWidget:
        """タブ式ビューアを1つだけ保持する（設定は config に保存）。"""
        if self._image_viewer is None:
            self._image_viewer = ImageViewerWidget(
                self,
                cache_dir=(Path(self.settings.image_cache_path)
                           if self.settings.image_cache_path
                           else self.log_dir / "VwCache")
                if self.settings.image_cache else None,
                proxy=self.settings.proxy_url,
                decode=lambda u, body: self.decode_image(u, body),
                open_external=self.open_external,
                two_page=self.settings.image_two_page,
                right_to_left=self.settings.image_right_to_left,
                fit=self.settings.image_fit,
                on_settings_changed=self._save_image_viewer_settings)
        return self._image_viewer

    def _save_image_viewer_settings(self, two_page: bool,
                                    right_to_left: bool,
                                    fit: bool) -> None:
        self.settings.image_two_page = two_page
        self.settings.image_right_to_left = right_to_left
        self.settings.image_fit = fit
        self.settings.save(self.log_dir / "config.json")

    def open_image_viewer(self, url: str) -> None:
        """画像をタブで開く。ビューアドック表示中はドックに、
        そうでなければビューア窓にタブ追加する。"""
        viewer = self._ensure_image_viewer()
        if self.viewer_dock.isVisible():
            # 窓へ移した後も dock.widget() が古い参照を返すことが
            # あるので、実際の親で判定して付け直す
            if viewer.parent() is not self.viewer_dock:
                self.viewer_dock.setWidget(viewer)
            viewer.open_image(url)
            viewer.setFocus()
            return
        if self._image_dialog is None:
            self._image_dialog = ImageViewerDialog(
                self, viewer=viewer)
            dialog = self._image_dialog
            from PySide6.QtGui import QGuiApplication
            screens = [(scr.availableGeometry().x(),
                        scr.availableGeometry().y(),
                        scr.availableGeometry().width(),
                        scr.availableGeometry().height())
                       for scr in QGuiApplication.screens()]
            geometry = clamp_geometry(
                self.settings.image_viewer_geometry, screens)
            if geometry is not None:
                dialog.setGeometry(*geometry)
            if self.settings.image_viewer_always_on_top:
                dialog.set_always_on_top(True)

            def save_geometry(values):
                self.settings.image_viewer_geometry = values
                self.settings.save(self.log_dir / "config.json")

            def save_top(on):
                self.settings.image_viewer_always_on_top = on
                self.settings.save(self.log_dir / "config.json")

            dialog._on_geometry_changed = save_geometry
            dialog._on_always_on_top_changed = save_top
        elif viewer.parent() is not self._image_dialog:
            # ドックへ移した後でも窓へ付け直す（同じオブジェクト
            # なので identity 判定では移し替えを検出できない）
            self._image_dialog.viewer = viewer
            self._image_dialog.layout().addWidget(viewer)
        self._image_dialog.open_image(url)

    # --- スレッド表示 ---
    def _existing_tab_thread(self, thread: Thread) -> Thread | None:
        """同じスレ（板URL+キー）で既に開いているタブの Thread。

        重複タブはキーが (板, キー, id(view)) になるので、
        self.tabs のキー一致だけでなく値側も探す。
        """
        for existing, _view in self.tabs.values():
            if existing.board_url == thread.board_url and \
                    existing.dat_name == thread.dat_name:
                return existing
        return None

    def _open_thread_from_list(self, thread: Thread) -> bool:
        """一覧からスレを開く。既に開いていればそのタブへ移動するだけ
        （重複タブを作らず、再取得もしない）。既存なら True。"""
        # 2ペイン時は右側をスレビューへ寄せる（Jane式）
        self.show_pane_right_side("review")
        existing = self._existing_tab_thread(thread)
        if existing is not None:
            self.open_tab(existing)
            return True
        self.load_thread(thread)
        return False

    def open_selected_threads(self, threads: list[Thread]) -> None:
        """選択したスレを全部タブで開く（表示順・重複なし）。"""
        seen: set[tuple[str, str]] = set()
        targets = []
        for thread in threads:
            key = (thread.board_url, thread.dat_name)
            if thread.board_url and thread.dat_name and key not in seen:
                seen.add(key)
                targets.append(thread)
        if not targets:
            self.statusBar().showMessage("開くスレが選択されていません")
            return
        existing = sum(1 for t in targets
                       if self._open_thread_from_list(t))
        note = f"（{existing}件は開いていたタブへ移動）" if existing else ""
        self.statusBar().showMessage(
            f"{len(targets)}件のスレをタブで開きました{note}")

    def on_thread_chosen(self, item: QTableWidgetItem) -> None:
        thread = self._table_thread(item.row())
        if thread is not None and thread.board_url and thread.dat_name:
            self._open_thread_from_list(thread)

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
        key = (thread.board_url, thread.dat_name)
        if key in self._refreshing_threads:
            self.statusBar().showMessage(
                f"{thread.title} は更新中です")
            return
        self._refreshing_threads.add(key)
        path = self.log_path(thread)
        old = path.read_bytes() if path.exists() else b""
        self.statusBar().showMessage(f"{thread.title} を取得中…")

        def job():
            # 差分取得: Range + If-Modified-Since（仕様メモ）
            result = fetch(thread.dat_url,
                           if_modified_since=thread.last_modified,
                           range_from=len(old) if old else None)
            return old, result

        run_async(self, job, lambda r: self.on_dat(thread, r),
                  on_error=lambda m: self._thread_refresh_failed(
                      thread, m))
        self._step_log("dat fetch started")

    def _consume_tab_dblclick_suppress(self, from_multi: bool) -> bool:
        """×上/左以外のダブルクリックなら True（更新しない）。"""
        if from_multi:
            return False
        suppress = getattr(self, "_tab_dblclick_suppress", False)
        self._tab_dblclick_suppress = False
        return suppress

    def _on_thread_tab_double_clicked(self, group, index: int,
                                      from_multi: bool = False) -> None:
        """スレタブのダブルクリックでそのスレの新着チェック。"""
        if self._consume_tab_dblclick_suppress(from_multi):
            return
        if group is None or not 0 <= index < group.count():
            self.statusBar().showMessage("更新するスレタブがありません")
            return
        view = group.widget(index)
        thread = next((t for t, v in self.tabs.values() if v is view),
                      None)
        if thread is None:
            self.statusBar().showMessage(
                "このタブのスレが見つからないため更新できません")
            return
        # 1回目のクリックで切替済みのはずだが、多段ボタンや
        # 分割ビューでも対象タブを前面にしてから更新する
        group.setCurrentIndex(index)
        self.active_group = group
        self.show_pane_right_side("review")
        self.check_new_only(thread)

    def _on_board_tab_double_clicked(self, index: int,
                                     from_multi: bool = False) -> None:
        """板タブのダブルクリックでその板のスレ一覧を更新。"""
        if self._consume_tab_dblclick_suppress(from_multi):
            return
        if not 0 <= index < len(self.open_boards):
            self.statusBar().showMessage("更新する板タブがありません")
            return
        board = self.open_boards[index]
        was_current = self.current_board is not None and \
            self.current_board.url == board.url
        self.show_pane_right_side("list")
        # 別板のタブなら1回目のクリックの切替で取得が始まっている
        # ので二重に取得しない。表示中の板だけ明示的に更新する
        self.board_tabs.setCurrentIndex(index)
        if not was_current:
            return
        if board.url in self._loading_boards:
            self.statusBar().showMessage(
                f"{board.name} のスレッド一覧を更新中です")
            return
        self.load_board(board)

    def _finish_thread_refresh(self, thread: Thread) -> None:
        self._refreshing_threads.discard(
            (thread.board_url, thread.dat_name))

    def _thread_refresh_failed(self, thread: Thread,
                               message: str) -> None:
        self._finish_thread_refresh(thread)
        self.statusBar().showMessage(
            f"{thread.title} の更新に失敗しました: {message}")

    def reload_thread(self) -> None:
        if self.current_thread is not None:
            self.load_thread(self.current_thread)
        else:
            self.statusBar().showMessage(
                "開いているスレッドはありません")

    def check_new_only(self, thread: Thread | None = None,
                       notify_busy: bool = True) -> None:
        """更新だけチェック: 差分取得し、新着がなければ再描画しない。
        新着があってもスクロール位置は保持する。

        thread 指定時はそのスレ（タブのダブルクリック更新）、
        無指定時は表示中のスレ。対象なし・更新中は理由を出す
        （オートリロード時は notify_busy=False で静かにする）。
        """
        thread = thread if thread is not None else self.current_thread
        if thread is None:
            self.statusBar().showMessage(
                "開いているスレッドはありません")
            return
        if not thread.board_url or not thread.dat_name:
            self.statusBar().showMessage(
                "このスレは更新できません（板URL/キーがありません）")
            return
        key = (thread.board_url, thread.dat_name)
        if key in self._refreshing_threads:
            if notify_busy:
                self.statusBar().showMessage(
                    f"{thread.title} は更新中です")
            return
        self._refreshing_threads.add(key)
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
            if result.status == 304 and old:
                self._finish_thread_refresh(thread)
                self.statusBar().showMessage("新着はありません")
                self._play_sound("no")
                return
            # 304でもローカルが無い場合は on_dat が取り直すので、
            # 終了判定（ガード解除）は on_dat 側に任せる
            self.on_dat(thread, payload)
            new_count = len(thread.res_list) - prev_count
            if new_count > 0:
                self.statusBar().showMessage(f"新着 {new_count} 件")

        run_async(self, job, done,
                  on_error=lambda m: self._thread_refresh_failed(
                      thread, m))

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
            self.show_pane_right_side("review")
            self.load_thread(Thread(board_url=board_url, dat_name=key,
                                    title=""))
            return
        board_m = _re.match(r"https://([^/]+)/([^/]+)/?$", url)
        if board_m and "5ch.io" in url:
            self.show_pane_right_side("list")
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
    def open_drafts(self, kind: str) -> None:
        from .dialogs import DraftDialog
        DraftDialog(self, self, kind).exec()

    def open_draft(self, draft) -> None:
        # 下書きに保存された板が正。開いている板へ流用すると
        # 別の板・別のスレに誤投稿しかねない
        if draft.board_url:
            board = self.board_registry.get(draft.board_url) or Board(
                name=draft.board_name, url=draft.board_url)
        else:
            board = self.current_board
        if board is None:
            QMessageBox.information(self, "下書き", "先に板を開いてください")
            return
        thread = None
        if draft.kind == "reply":
            if draft.dat_name:
                thread = next(
                    (t for t, _v in self.tabs.values()
                     if t.board_url == board.url
                     and t.dat_name == draft.dat_name), None)
                if thread is None:
                    thread = Thread(board_url=board.url,
                                    dat_name=draft.dat_name,
                                    title=draft.thread_title)
            else:
                thread = self.current_thread
                if thread is not None and draft.board_url and \
                        thread.board_url != draft.board_url:
                    thread = None
            if thread is None:
                QMessageBox.information(
                    self, "下書き", "先にスレッドを開いてください")
                return
        dialog = WriteDialog(self, self.poster, board, thread,
                             time_value=self.server_now(), window=self,
                             draft=draft)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.draft_store.remove(draft)
            if draft.kind == "thread":
                self.load_board(board)
        elif dialog.message_edit.toPlainText().strip() or \
                dialog.subject_edit.text().strip():
            # 投稿せず閉じても編集が消えないよう下書きへ書き戻す
            draft.subject = dialog.subject_edit.text()
            draft.name = dialog.name_edit.currentText()
            draft.mail = dialog.mail_edit.currentText()
            draft.message = dialog.message_edit.toPlainText()
            self.draft_store.update(draft)
            self.statusBar().showMessage("下書きに保存しました")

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
        elif dialog.message_edit.toPlainText().strip() or \
                dialog.subject_edit.text().strip():
            # 閉じても消えないよう下書きへ自動保存
            from .drafts import Draft
            thread = None if new_thread else self.current_thread
            self.draft_store.add(Draft(
                kind="thread" if new_thread else "reply",
                subject=dialog.subject_edit.text(),
                name=dialog.name_edit.currentText(),
                mail=dialog.mail_edit.currentText(),
                message=dialog.message_edit.toPlainText(),
                board_url=board.url, board_name=board.name,
                dat_name=thread.dat_name if thread else "",
                thread_title=thread.title if thread else ""))
            self.statusBar().showMessage("下書きに保存しました")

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
        fail_note = ""
        if result.status == 304 and not old and thread.last_modified:
            # ローカルに何も無いのに304（ログ削除後など）→ 条件なしで取り直す
            thread.last_modified = None
            run_async(self, lambda: fetch(thread.dat_url),
                      lambda r: self.on_dat(thread, (b"", r)),
                      on_error=lambda m: self._thread_refresh_failed(thread, m))
            return
        if result.status == 304:
            raw = old
        elif result.status in (200, 206):
            raw = merge_diff(old, result.body) if old else result.body
            if raw is None:  # あぼーん等で dat が作り直された → 全取得し直す
                thread.last_modified = None
                run_async(self, lambda: fetch(thread.dat_url),
                          lambda r: self.on_dat(thread, (b"", r)),
                      on_error=lambda m: self._thread_refresh_failed(thread, m))
                return
            if result.last_modified:
                thread.last_modified = result.last_modified
        elif result.status == 416:
            # あぼーんでローカルDAT＞リモートDAT（仕様メモ）→ 全取得し直す
            thread.last_modified = None
            run_async(self, lambda: fetch(thread.dat_url),
                      lambda r: self.on_dat(thread, (b"", r)),
                      on_error=lambda m: self._thread_refresh_failed(thread, m))
            return
        elif result.status in (302, 403, 404, 410) and not old:
            # DAT落ち → 過去ログ倉庫（kako）を探す（仕様メモ）
            self.statusBar().showMessage("DAT落ちのため過去ログを探しています…")
            run_async(self, lambda: self._fetch_kako(thread),
                      lambda r: self.on_kako(thread, r),
                      on_error=lambda m: self._thread_refresh_failed(
                          thread, m))
            return
        elif result.status in (302, 403, 404, 410):
            # DAT落ちだがローカルログがある → それを表示し、状態を明示する
            fail_note = "DAT落ち（ローカルログを表示中）"
            raw = old
        elif not old:
            # 取得失敗で表示できるものが無い → 真っ白にせず理由をスレ欄に出す
            thread.res_list = []
            thread.res_count = 0
            thread.notice = \
                f"スレッドを取得できませんでした（{_fail_reason(result)}）"
            self._finish_thread_refresh(thread)
            self.render_thread_tab(thread)
            self.statusBar().showMessage(thread.notice)
            return
        else:
            fail_note = (f"dat の取得に失敗（{_fail_reason(result)}）"
                         "— ローカルログを表示中")
            raw = old
        thread.res_list = parse_dat(raw)
        if not thread.res_list:
            # 空／datでない応答を保存してログを汚さない
            thread.res_count = 0
            thread.notice = "レスが見つかりませんでした"
            self._finish_thread_refresh(thread)
            self.render_thread_tab(thread)
            self.statusBar().showMessage(thread.notice)
            return
        thread.notice = ""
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
        # 一覧の取得・新着と上位表示を再読み込みなしで最新にする
        self._sync_thread_list_row(thread)
        self.recent_read.add(thread.board_url, thread.dat_name, thread.title)
        self.recent_read.save(self.log_dir / "RecentlyRead.dat")
        self._refresh_history_menu()
        self._play_sound("new" if new_from else "no")
        self.setWindowTitle(f"{thread.title} — OpenJane-Py")
        unread_note = (f"（新着 {thread.res_count - prev_read}）"
                       if new_from else "")
        self._finish_thread_refresh(thread)
        self.statusBar().showMessage(
            fail_note or f"{thread.res_count} レス{unread_note}")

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
                    except Exception:  # noqa: BLE001 — 壊れたgzip(EOF/zlib含む)は次候補へ
                        continue
                return body
        return None

    def on_kako(self, thread: Thread, raw: bytes | None) -> None:
        self._finish_thread_refresh(thread)
        thread.res_list = parse_dat(raw) if raw else []
        if not thread.res_list:
            # 真っ白のままだと描画不良と誤解するので、理由を保持して出す
            # （datでない応答を保存してログを汚すことも避ける）
            thread.res_count = 0
            thread.notice = ("DAT落ちスレッド — "
                             "過去ログ倉庫にも見つかりませんでした")
            self.render_thread_tab(thread)
            self.statusBar().showMessage(
                "過去ログも見つかりませんでした（DAT落ち・倉庫なし）")
            return
        thread.notice = ""
        title = (thread.res_list[0].title
                 if thread.res_list and thread.res_list[0].title
                 else thread.title)
        self.board_log(thread.board_url).save_dat(
            thread.dat_name, raw, title, len(thread.res_list), None)
        if thread.res_list and thread.res_list[0].title:
            thread.title = thread.res_list[0].title
        thread.res_count = len(thread.res_list)
        self.render_thread_tab(thread)
        # 過去ログで読んだ分も既読に数える（通常取得と同じ扱い。
        # でないと次回一覧で未取得／新着ありの判定が古いままになる）
        self.read_state.mark_read(thread.board_url, thread.dat_name,
                                  thread.res_count)
        self.read_state.save(self.log_dir / "readstate.json")
        self._sync_thread_list_row(thread)
        self.statusBar().showMessage(
            f"過去ログから取得: {thread.res_count} レス")

    def render_current_thread(self) -> None:
        if self.current_thread is not None:
            self.render_thread_tab(self.current_thread)

    def _set_board_skin(self, board: Board, skin: str) -> None:
        self.board_customize.set_skin(board.url, skin)
        self.board_customize.save(self.log_dir / "brdcustomize.ini")
        self.statusBar().showMessage(
            f"板別スキン: {skin or '既定'}（次に開くスレから反映）")
        if self.current_thread is not None:
            self.render_thread_tab(self.current_thread)

    def render_thread_tab(self, thread: Thread,
                          new_from: int | None = None) -> None:
        self._step_log(f"render start res={len(thread.res_list)}")
        view = self.open_tab(thread)
        if not thread.res_list and thread.notice:
            view.skin = self.skin
            view.set_skin_dirs([self.skin.folder, self.skin_dir])
            from .colors import thread_view_background
            _bg, _fg = self.skin.base_colors()
            view.set_skin_colors(
                thread_view_background(self.settings.area_styles)
                or _bg, _fg)
            view.setHtml(
                "<html><body><div style='padding:16px'>"
                f"<h3>{_html.escape(thread.notice)}</h3>"
                f"<p>{_html.escape(thread.title)}</p>"
                "</div></body></html>")
            return
        visible = self.ng_filter.apply(thread.res_list)
        if getattr(self, "popular_only", False):
            from .tree import anchor_counts
            counts = anchor_counts(thread.res_list)
            threshold = self.settings.popular_threshold
            visible = [r for r in visible
                       if counts.get(r.number, 0) >= threshold]
        body_html = {}
        for r in visible:
            body = self.replacer.apply(r.body)  # ReplaceStr.txt
            body_html[r.number] = body_to_html(
                body, embed_images=self.settings.embed_images)
        view_thread = Thread(board_url=thread.board_url,
                             dat_name=thread.dat_name, title=thread.title,
                             res_list=visible)
        # 板別スキン（brdcustomize.ini の skin=）。
        # CustomSkin.ini のセクション名（大文字小文字違い可）か、
        # スキンフォルダの兄弟フォルダ（Res.html あり）。
        skin = self.skin
        custom = self.board_customize.for_board(thread.board_url)
        if custom.skin:
            from .skin import load_custom_skins
            custom_skins = load_custom_skins(self.skin_dir)
            section = next(
                (name for name in custom_skins
                 if name.lower() == custom.skin.lower()), None)
            if section is not None:
                skin = custom_skins[section]
            else:
                sibling = find_child_dir(
                    self.skin_dir.parent, custom.skin)
                if sibling is not None and has_res_html(sibling):
                    candidate = Skin(sibling)
                    if candidate.is_valid:
                        skin = candidate
        # ポップアップ（PopupRes）とスキン内ローカル画像で
        # このスレに効いているスキンを使えるよう保持する
        view.skin = skin
        view.set_skin_dirs([skin.folder, self.skin.folder,
                            self.skin_dir])
        # 背景色・基本文字色は文書だけでなくビューにも当てる
        # （テーマ QSS にビューポートを塗り戻されないように）
        from .colors import thread_view_background
        view_bg = thread_view_background(self.settings.area_styles)
        skin_bg, skin_fg = skin.base_colors()
        view.set_skin_colors(view_bg or skin_bg, skin_fg)
        prev_read = self.read_state.read_count(thread.board_url,
                                               thread.dat_name)
        html = skin.render_thread(
            view_thread, body_html, new_from=new_from,
            bookmark_at=prev_read if 0 < prev_read < thread.res_count
            else None, view_mode=self.settings.res_view_mode,
            total_count=max(thread.res_count, len(thread.res_list)),
            id_color_rules=self._id_color_rules(),
            id_counts=count_ids(thread.res_list),
            id_ordinals=self._id_ordinals(thread))
        if getattr(self, "popular_only", False) and not visible:
            html = html.replace(
                "</body></html>",
                f'<div class="res-body">人気レス抽出: '
                f'{self.settings.popular_threshold}アンカー以上のレスは'
                f'ありません（表示メニューで閾値を下げられます）</div>'
                "</body></html>", 1)
        if view_bg:
            # 背景色だけ設定で上書き（文字色はスキンのまま）。
            # スキンの body スタイルより後に効くよう最後に差し込む
            html = inject_style_block(
                html, f"<style>body{{background-color:{view_bg}}}"
                      "</style>")
        if self.settings.font_size != 15:
            # </head> が無い Jane 系 Header でも <head> を作って
            # 入れる（背景色注入と同じ inject_style_block）
            style = (f"<style>body{{font-size:"
                     f"{self.settings.font_size}px}}</style>")
            html = inject_style_block(html, style)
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
            self.search_results.addItem(label)
            self.search_results.item(self.search_results.count() - 1) \
                .setData(0x0100, hit)
        if hits:
            # 検索結果はスレビュー側にあるので、2ペイン時はそちらを出す
            self.show_pane_right_side("review")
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
    # スキン: 設定のパス＋スキン名 > 実行ファイル直下の
    # skin フォルダ > --skin（既定スキン）。解決は設定画面からの
    # 反映（reload_skin）と共通。使えない設定でも従来
    # フォールバックで起動し、理由をステータスバーに出す。
    try:
        configured = Settings.load(log_dir / "config.json")
        configured_skin = configured.skin_path
        configured_name = configured.skin_name
    except Exception:  # noqa: BLE001
        configured_skin = ""
        configured_name = "default"
    resolved = resolve_skin_dir(
        configured_skin, configured_name, exe_dir=exe_base_dir(),
        default_skin=Path(args.skin))
    skin_dir = resolved.folder or Path(args.skin)
    skin_message = ""
    if resolved.reason:
        skin_message = (f"スキンを反映できません: {resolved.reason}"
                        if resolved.fatal else resolved.reason)
    window = MainWindow(log_dir, skin_dir)
    window.show()
    if skin_message:
        window.statusBar().showMessage(skin_message)
    elif not window.skin.is_valid:
        window.statusBar().showMessage(
            f"スキンを反映できません: {window.skin.load_error}")
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
