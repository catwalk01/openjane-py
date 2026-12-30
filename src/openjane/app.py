"""3ペインGUI — 板ツリー | スレッド一覧 | スレッド表示。

旧 OpenJane の Main.pas（3ペイン）に対応する現代版。
スレッド表示は QTextBrowser でスキンHTMLを描画する。
メニュー/板/窓/表示/右クリック/入力/ポップアップ/書き込み/スレは各ミックスインに分割。

起動: python -m openjane.app [--profile 名前] [--choose-profile]
      [--log-dir DIR] [--config-dir DIR] [--skin DIR]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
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
    QPushButton,
    QScrollArea,
    QSplitter,
    QTabWidget,
    QToolBar,
    QTreeWidget,
    QVBoxLayout,
    QWidget,
)

from .appicon import (apply_app_icon, make_app_icon,
                      set_windows_app_user_model_id)
from .bbsmenu import BbsMenuStore
from .boardcfg import BoardCustomize
from .brd import BrdStore
from .backupops import BackupOpsMixin
from .boardops import BoardOpsMixin
from .columnops import ColumnOpsMixin
from .contextmenus import ContextMenuMixin
from .menus import MenuMixin
from .viewops import ViewOpsMixin
from .windowops import WindowOpsMixin
from .inputops import InputOpsMixin
from .image_replace_ops import ImageReplaceOpsMixin
from .beprofile import BeProfileOpsMixin
from .popupops import PopupOpsMixin
from .cacheviewer import CacheViewerOpsMixin
from .resurlops import ResUrlOpsMixin
from .popup_widget import HoverPopupBrowser, HoverPopupLabel
from .threadops import ThreadOpsMixin
from .threadlist import ThreadListView
from .writeops import WriteOpsMixin
from .findops import FindOpsMixin
from .favpatrolops import FavPatrolMixin
from .logcleanops import LogCleanOpsMixin
from .logdeleteconfirm import LogDeleteConfirmMixin
from .nextthreadops import NextThreadMixin
from .pastlog import PastLogOpsMixin
from .pastfetchops import PastFetchOpsMixin
from .verticalbars import VerticalBarsMixin
from .boardhoverops import BoardHoverMixin
from .profileops import ProfileOpsMixin
from .leftpane import LeftPaneMixin
from .listcolumns import THREAD_COLUMNS
from .tabcolorops import TabColorOpsMixin
from .videoops import VideoOpsMixin
from .authviewops import AuthViewerOpsMixin
from .commands import CommandSet
from .commandops import CommandOpsMixin
from .janeimportops import JaneImportOpsMixin
from .config import Settings
from .dat import parse_dat
from .external import ExternalBoards
from .favorites import Favorites
from .dialogs import (
    ImageViewerDialog,
    ImageViewerWidget,
    NGManagerDialog,
    SearchDialog,
    SettingsDialog,
    ThreadView,
)
from .paths import (default_app_dir,
                    default_log_dir as _paths_default_log_dir,
                    migrate_default_log_dir,
                    normalized_log_dir_setting, prepare_paths,
                    resolve_configured_path)
from .model import Board, Thread
from .ng import NGFilter
from .pastdb import jane_board_db_warning
from .post import Poster
from .readstate import ReadState
from .replace import Replacer
from .samba import WriteWait
from .search import LogSearch
from .session import RecentBoardList, RecentList, TextList
from .sessionops import SessionOpsMixin
from .skin import Skin, resolve_skin_dir
from .susie import SusieLoader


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
    return default_app_dir()


def default_log_dir() -> Path:
    """既定のログ保存先。実行ファイル直下の Logs フォルダ。

    設定・状態ファイルは config フォルダへ分離し、Logs には
    スレログとログ寄りのキャッシュだけを置く（paths.py）。
    作業フォルダ（cwd）や %APPDATA% は見ない。
    """
    return _paths_default_log_dir()


def install_crash_log(log_dir: Path) -> None:
    """未捕捉例外を log_dir/crash.log に残す。

    console=False の exe は落ちてもトレースバックが見えないため、
    実機で問題が起きたときに内容を送ってもらえるようにする。
    """
    import threading

    from .crashlog import append_crash_log

    def write(exc_type, exc, tb) -> None:
        # 整形・書き込み失敗で空の見出しだけ大量に残らない
        # よう、チェーンを辿らない安全な記録経路を使う
        append_crash_log(log_dir, exc_type, exc, tb)

    def hook(exc_type, exc, tb) -> None:
        write(exc_type, exc, tb)
        try:
            sys.__excepthook__(exc_type, exc, tb)
        except Exception:  # noqa: BLE001 - 再帰例外の連鎖を止める
            pass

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


class MainWindow(MenuMixin, BoardOpsMixin, ColumnOpsMixin,
                 WindowOpsMixin,
                 ViewOpsMixin, ContextMenuMixin, InputOpsMixin,
                 PopupOpsMixin, ResUrlOpsMixin, BeProfileOpsMixin,
                 WriteOpsMixin,
                 ThreadOpsMixin,
                 FindOpsMixin, LeftPaneMixin, TabColorOpsMixin,
                 FavPatrolMixin, NextThreadMixin, PastLogOpsMixin,
                 PastFetchOpsMixin, VerticalBarsMixin,
                 BoardHoverMixin,
                 LogCleanOpsMixin,
                 LogDeleteConfirmMixin,
                 SessionOpsMixin, ImageReplaceOpsMixin,
                 CommandOpsMixin, BackupOpsMixin, ProfileOpsMixin,
                 JaneImportOpsMixin, VideoOpsMixin,
                 CacheViewerOpsMixin, AuthViewerOpsMixin,
                 QMainWindow):
    def __init__(self, log_dir: Path, skin_dir: Path,
                 config_dir: Path | None = None,
                 profile_id: str = "default",
                 profile_name: str = "既定",
                 profile_managed: bool = True):
        super().__init__()
        # タスクバーボタンのアイコン。QApplication 側でも
        # 設定するが、直接構築された場合も欠けないよう明示する。
        # 生成に失敗しても起動は止めない
        try:
            self.setWindowIcon(make_app_icon())
        except Exception:  # noqa: BLE001
            pass
        self.profile_id = profile_id
        self.profile_name = profile_name
        self.profile_managed = profile_managed
        self._launch_skin = ""
        self._update_profile_title()
        self.resize(1400, 900)
        # 設定・状態は config/、スレログ・キャッシュは Logs/。
        # 直接構築された場合も exe直下の旧配置から移行して
        # から読む。相対パスは作業フォルダではなく exe直下
        # 基準（prepare_paths が解決する）。
        # 追加プロファイルへは旧配置（既定プロファイルの
        # 中身）を移行しない。--config-dir 指定時は従来どおり
        paths = prepare_paths(
            log_dir, config_dir,
            migrate_legacy=not profile_managed
            or profile_id == "default")
        self.app_dir = paths.app_dir
        self.log_dir = paths.log_dir
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.config_dir = paths.config_dir
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self._path_migration_errors = paths.errors
        self.skin_dir = skin_dir
        self.settings = Settings.load(
            self.config_dir / "config.json")
        # 旧既定 Log を指す指定は Logs 表記へ寄せる
        self.settings.log_dir_path = normalized_log_dir_setting(
            self.settings.log_dir_path, self.app_dir)
        self.skin = Skin(skin_dir, theme=self.settings.theme)
        self.searcher = LogSearch(self.log_dir,
                                  self.log_dir / "search.db",
                                  config_dir=self.config_dir)
        self.current_board: Board | None = None
        # スレッドタブ: key=(board_url, dat_name) → (Thread, QWebEngineView)
        self.tabs: dict[tuple[str, str], tuple[Thread, "ThreadView"]] = {}
        # 各種ストア（Jane Style の設定ファイル群に対応）
        # 外部板Cookieだけ独立設定（既定オン）で残す
        _persist_external = getattr(
            self.settings, "external_cookie_persist", True) is not False
        if not _persist_external:
            try:
                (self.config_dir / "external_cookies.txt").unlink(
                    missing_ok=True)
            except OSError:
                pass
        self.poster = Poster(
            cookie_file=str(self.config_dir / "cookies.txt")
            if getattr(self.settings, "credential_storage",
                       "session") in ("os", "plain") else None,
            external_cookie_file=str(
                self.config_dir / "external_cookies.txt"),
            persist_external_cookies=_persist_external,
            proxy=self.settings.proxy_url,
            session_id=self.settings.session_id)
        self.ng_filter = NGFilter.load(self.config_dir / "ng.json")
        self.ng_filter.transparent = self.settings.ng_transparent
        self.ng_filter.chain_enabled = \
            self.settings.ng_chain_enabled is not False
        self.ng_filter.chain_depth = self.settings.ng_chain_depth
        self.favorites = Favorites.load(self.config_dir / "favorites.json")
        self.read_state = ReadState.load(self.config_dir / "readstate.json")
        self.external_boards = ExternalBoards.load(
            self.config_dir / "external_boards.json")
        self.write_wait = WriteWait.load(self.config_dir / "WriteWait.ini")
        self.replacer = Replacer.load(self.config_dir / "ReplaceStr.txt")
        # ImageViewURLReplace.dat（ビューアへ送るURLの補正）。
        # ファイル更新・設定OKで再読込する
        self._image_replacer = None
        self._image_replacer_stamp = None
        self._image_replacer_checked = 0.0
        self.ensure_image_replacer(force=True)
        # command.dat（外部コマンド）。ファイル更新・設定OKで再読込
        self.commands = CommandSet.load(self.config_dir)
        self._commands_stamp = None
        self._commands_checked = 0.0
        self._command_list_specs = {}
        self.board_customize = BoardCustomize.load(
            self.config_dir / "brdcustomize.ini")
        self.susie = SusieLoader(self.config_dir / "Susie",
                                 self.config_dir / "DeniedSPI.txt")
        # bbsmenu キャッシュはログ寄りなので Logs/2ch 側に残す
        self.bbsmenu_store = BbsMenuStore(self.log_dir)
        # jane2ch.brd は config フォルダ（旧: 実行ファイル直下）
        self.brd_store = BrdStore(self.config_dir)
        self.custom_categories: set[str] = set()
        self.board_registry: dict[str, Board] = {}
        self.name_history = TextList.load(self.config_dir / "name.dat")
        self.mail_history = TextList.load(self.config_dir / "mail.dat")
        self.search_history = TextList.load(self.config_dir / "SearchHistory.txt")
        from .drafts import DraftStore
        self.draft_store = DraftStore(self.config_dir / "drafts.json")
        self.recent_closed = RecentList.load(self.config_dir / "RecentlyClosed.dat")
        self.recent_closed_boards = RecentBoardList.load(
            self.config_dir / "RecentlyClosedBoards.dat")
        self.recent_read = RecentList.load(self.config_dir / "RecentlyRead.dat")
        self.recent_wrote = RecentList.load(self.config_dir / "RecentlyWrote.dat")
        # subject.txt の If-Modified-Since 用キャッシュ
        self.subject_modified: dict[str, str] = {}
        # サーバ時刻とのずれ（書き込み time の未来判定回避用）
        self.server_offset = 0
        self.board_threads: list[Thread] = []
        self.detached_windows: list[QMainWindow] = []
        self.locked_views: set = set()
        self.locked_boards: set[str] = set()
        # 更新中（取得中）のスレ/板。ダブルクリック連打や
        # オートリロードで二重取得しないためのガード
        self._refreshing_threads: set[tuple[str, str]] = set()
        self._loading_boards: set[str] = set()
        # 板タブ色用: 板URL -> 取得済み新着ありスレがあるか
        self._board_unread: dict[str, bool] = {}
        # 板タブ色用: 板URL -> subject の (dat_name, レス数) 一覧。
        # refresh のたびに既読の現在値で新着を再計算する材料
        self._board_thread_counts: dict[str, list[tuple[str, int]]] = {}
        # ネイティブタブバーのダブルクリックが×ボタン上/左以外
        # だったら更新を抑止する（eventFilterで判定）
        self._tab_dblclick_suppress = False
        # スレビュー検索の抽出状態（none/extract/extract_tree）
        self.find_extract_mode = "none"
        # 画像・動画レスのみ抽出（表示メニュー、全タブ共通）
        self.media_only = False
        # リンクを含むレスのみ抽出（表示メニュー、全タブ共通）
        self.link_only = False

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
        # 横メニューバーは上下だけ。縦は専用の縦バーを使う
        self.menubar_toolbar.setAllowedAreas(
            Qt.ToolBarArea.TopToolBarArea
            | Qt.ToolBarArea.BottomToolBarArea)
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
        # 右クリック（メニュー／ジェスチャ）と Shift/Ctrl 選択では
        # 開かないよう、クリック判定を挟む
        self.board_tree.itemClicked.connect(self._on_left_tree_clicked)
        self.fav_tree = QTreeWidget(self)
        self.fav_tree.setHeaderHidden(True)
        self.fav_tree.itemClicked.connect(self._on_left_tree_clicked)
        # Shift/Ctrl で複数選択してまとめて削除できるようにする
        from PySide6.QtWidgets import QAbstractItemView as _AIV
        self.fav_tree.setSelectionMode(
            _AIV.SelectionMode.ExtendedSelection)
        # 板一覧／お気に入りの検索窓（単純な部分一致のみ）
        board_pane, self.board_search_edit, \
            self.board_search_count = self._make_search_pane(
                self.board_tree, "板一覧を検索（部分一致）",
                self.apply_board_search)
        fav_pane, self.fav_search_edit, \
            self.fav_search_count = self._make_search_pane(
                self.fav_tree, "お気に入りを検索（部分一致）",
                self.apply_fav_search)
        self._board_search_saved = None
        left_tabs = QTabWidget(self)
        self.left_tabs = left_tabs
        left_tabs.addTab(board_pane, "板一覧")
        left_tabs.addTab(fav_pane, "お気に入り")
        # アクティブ/非アクティブで既定文字色が変わる
        # （定期タイマー任せだと最大1秒古い色が残る）
        left_tabs.currentChanged.connect(
            lambda _i: self.refresh_tab_colors())
        # 板一覧／お気に入りの切替で古いホイール端数を混ぜない
        left_tabs.currentChanged.connect(
            lambda _i: [setattr(w, "_wheel_scroll_remainder", 0.0)
                        for w in (self.board_tree, self.fav_tree)])

        self.board_tabs = QTabWidget(self)
        self.board_tabs.setTabsClosable(True)
        # 板タブはドラッグ並べ替え可（追随は tabMoved 側）
        self.board_tabs.setMovable(True)
        self.board_tabs.tabBar().tabMoved.connect(
            self._on_board_tab_moved)
        # 板タブはタブバーだけの高さに固定
        self.board_tabs.setMinimumHeight(40)
        self.board_tabs.setMaximumHeight(40)
        self.board_tabs.tabCloseRequested.connect(self.close_board_tab)
        self.board_tabs.currentChanged.connect(self.on_board_tab_changed)
        self.board_tabs.tabBarClicked.connect(
            self.on_board_tab_clicked)
        # 板タブのダブルクリックでスレ一覧を更新
        self.board_tabs.tabBarDoubleClicked.connect(
            self._on_board_tab_double_clicked)
        self.open_boards: list[Board] = []
        self.thread_table = ThreadListView(THREAD_COLUMNS, self)
        self.thread_table.setHorizontalHeaderLabels(THREAD_COLUMNS)
        # 最終書込は推定値であることを明記する
        _est_item = self.thread_table.horizontalHeaderItem(10)
        if _est_item is not None:
            _est_item.setToolTip(
                "推定値です。レス数の増加を検知した時刻で、"
                "実際の最終書込時刻ではありません")
        self.thread_table.setAlternatingRowColors(True)
        # カラム間の縦線が消えないようグリッド線は常に表示する
        # （色はテーマ既定か、色・フォント設定のグリッド線色）
        self.thread_table.setShowGrid(True)
        from PySide6.QtWidgets import QAbstractItemView
        self.thread_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers)
        self.thread_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        # Shift/Ctrlで複数選択できる。選択保持はスレ基準で行う
        self.thread_table.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection)
        self.thread_table.verticalHeader().setVisible(False)
        self.thread_table.setSortingEnabled(True)
        header = self.thread_table.horizontalHeader()
        # Qt既定の並べ替え表示は番号の降順で、起動直後の一覧が
        # 逆順になってしまう。番号の昇順（1番から）を既定にする
        header.setSortIndicator(0, Qt.SortOrder.AscendingOrder)
        # 見出しクリックの並べ替えで絞り込み（隠れた行）と選択が
        # ずれないよう、押した時点で選択を覚え、並べ替え後に戻す
        header.sectionPressed.connect(self._remember_thread_selection)
        header.sortIndicatorChanged.connect(self._on_thread_sort_changed)
        # 列幅（タイトル列含むドラッグ可・自動幅へ戻せる）は
        # columnops 側で設定する
        self._setup_thread_columns(header)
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
        self.thread_tabs.tabBarClicked.connect(
            lambda i: self.on_thread_tab_clicked(
                self.thread_tabs, i))
        # スレタブのダブルクリックでそのスレの新着チェック
        self.thread_tabs.tabBarDoubleClicked.connect(
            lambda i: self._on_thread_tab_double_clicked(
                self.thread_tabs, i))
        self._setup_context_menus()
        self.statusBar().installEventFilter(self)
        self.setAcceptDrops(True)

        self._update_status_bar_tooltip()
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
        # 中のリンクもホバーできるカスタムポップアップ
        # （Jane のように子ポップアップを重ねるため）
        self.popup = HoverPopupBrowser(self)
        self.image_popup = HoverPopupLabel(self)
        from .theme import image_popup_style
        self.image_popup.setStyleSheet(
            image_popup_style(self.settings.theme))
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
        self.board_multi_bar.installEventFilter(self)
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
            "スレ一覧を検索（タイトル絞り込み・オプションはスレビュー検索と共有）")
        self.list_search.editTextChanged.connect(
            self._on_list_search_text_changed)
        # 履歴は入力途中の部分文字列で汚さないよう、Enter確定時だけ記録
        self.list_search.lineEdit().returnPressed.connect(
            self._on_list_search_committed)
        self.list_search_bar.addWidget(self.list_search)
        # 検索オプションはスレビュー内検索と共有（設定も共通）
        _list_opts = self.build_find_option_widgets(self)
        for _key in ("mode", "multi", "incremental", "width"):
            self.list_search_bar.addWidget(_list_opts[_key])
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
        # スレタブのドラッグ&ドロップ受け付け
        self.thread_tabs.setAcceptDrops(True)
        self.thread_tabs.installEventFilter(self)
        self.thread_splitter.setAcceptDrops(True)
        self.thread_splitter.installEventFilter(self)
        lower = QWidget(self)
        lower_layout = QVBoxLayout(lower)
        lower_layout.setContentsMargins(0, 0, 0, 0)
        lower_layout.setSpacing(0)
        lower_layout.addWidget(self.search_results)
        # スレ内検索バー（Ctrl+Fで開閉）
        self.find_bar = QWidget(self)
        find_outer = QVBoxLayout(self.find_bar)
        find_outer.setContentsMargins(6, 4, 6, 4)
        find_outer.setSpacing(2)
        find_layout = QHBoxLayout()
        find_outer.addLayout(find_layout)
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
        self.find_extract_button = QPushButton("抽出", self.find_bar)
        self.find_extract_button.setCheckable(True)
        self.find_extract_button.setToolTip(
            "一致したレスだけを抽出表示（もう一度押すと解除）。"
            "設定→見つける・隠す→検索・抽出で別タブ抽出にもできます")
        self.find_extract_button.toggled.connect(
            lambda on: self._on_find_extract_toggled("extract", on))
        self.find_extract_tree_button = QPushButton(
            "抽出＋返信ツリー", self.find_bar)
        self.find_extract_tree_button.setCheckable(True)
        self.find_extract_tree_button.setToolTip(
            "一致レスと返信関係（祖先・子孫）をツリーで抽出表示")
        self.find_extract_tree_button.toggled.connect(
            lambda on: self._on_find_extract_toggled(
                "extract_tree", on))
        find_layout.addWidget(self.find_edit, 1)
        find_layout.addWidget(find_prev_button)
        find_layout.addWidget(find_next_button)
        find_layout.addWidget(self.find_extract_button)
        find_layout.addWidget(self.find_extract_tree_button)
        find_layout.addWidget(find_close_button)
        find_opts_layout = QHBoxLayout()
        find_opts_layout.setContentsMargins(0, 0, 0, 0)
        _find_opts = self.build_find_option_widgets(self.find_bar)
        for _key in ("mode", "multi", "incremental", "width"):
            find_opts_layout.addWidget(_find_opts[_key])
        find_opts_layout.addStretch(1)
        find_outer.addLayout(find_opts_layout)
        self.find_bar.hide()
        from .tabbar import MultiRowTabBar as _MRTB
        self.thread_multi_bar = _MRTB(self.thread_tabs, self)
        self.thread_multi_bar.setAcceptDrops(True)
        self.thread_multi_bar.installEventFilter(self)
        lower_layout.addWidget(self.thread_multi_bar)
        lower_layout.addWidget(self.find_bar)
        lower_layout.addWidget(self.thread_splitter, 1)
        # ペイン配置（2ペインの右側切替等）で表示を切り替える対象
        self.review_pane = lower
        # 中央（スレビュー）の最小幅が大きいと縦3列の境界を
        # ドラッグしても動かせないので下限を小さく保つ
        lower.setMinimumWidth(240)
        self.setCentralWidget(lower)
        # 縦3列は左ドック領域の中で板一覧とスレ一覧を横に並べる
        # 入れ子配置。入れ子ドックを許可しないと境界のドラッグで
        # 幅を変えられない
        self.setDockOptions(
            QMainWindow.DockOption.AnimatedDocks
            | QMainWindow.DockOption.AllowNestedDocks
            | QMainWindow.DockOption.AllowTabbedDocks)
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
        self.board_dock.setMinimumWidth(140)
        self.list_dock.setMinimumWidth(240)
        self.list_dock.setMinimumHeight(200)
        # 中身の最小幅（列幅の合計等）がドック幅の下限にならないように
        left_tabs.setMinimumWidth(0)
        upper.setMinimumWidth(0)
        self.thread_table.setMinimumWidth(0)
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
        self.viewer_label = QLabel(
            "画像・動画をクリックするとここに表示", self)
        self.viewer_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        viewer_scroll = QScrollArea(self)
        viewer_scroll.setWidget(self.viewer_label)
        viewer_scroll.setWidgetResizable(True)
        # 動画分離後などドックの中身が無くなったときに戻す
        # 理由表示として保持する（windowops 側で付け直す）
        self.viewer_placeholder = viewer_scroll
        self.viewer_dock.setWidget(viewer_scroll)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea,
                           self.viewer_dock)
        self.viewer_dock.hide()
        self._image_viewer: ImageViewerWidget | None = None
        self._image_dialog: ImageViewerDialog | None = None
        self._video_player = None
        self._video_dialog = None
        self.apply_column_visibility()
        # 固定キー操作（板一覧・スレッド一覧）
        self.board_tree.installEventFilter(self)
        # お気に入りの Enter/Delete/Esc（固定キー）用
        self.fav_tree.installEventFilter(self)
        self.thread_table.installEventFilter(self)
        self.board_tree.viewport().installEventFilter(self)
        self.thread_table.viewport().installEventFilter(self)
        # お気に入りもホイール倍率だけは同じに効かせる
        # （ジェスチャ対象にはしない。枠・スクロールバー上でも
        # 効くよう本体とバーにも付ける）
        self.fav_tree.installEventFilter(self)
        self.fav_tree.viewport().installEventFilter(self)
        for widget in (self.board_tree, self.thread_table,
                       self.fav_tree):
            widget.verticalScrollBar().installEventFilter(self)
            widget.horizontalScrollBar().installEventFilter(self)
        # 縦バー（縦メニュー・縦アイコン・縦アドレス／検索）。
        # window_state 復元前に作り、復元後に config を正として
        # 表示・左右・横バーの非表示を当て直す
        self._build_vertical_bars()
        # Ctrl+F を最後に触った面で振り分けるための記録
        self._install_search_surface_tracking()
        # 縦バーは window_state.txt 復元から外す。小さい窓で
        # 保存した分離・タブ化状態を復元すると、ウィンドウ外へ
        # 一瞬出て消えたり板一覧の裏へ回ったりするため、表示・
        # 左右は config を正として復元後に結合し直す
        self.detach_vertical_bars_for_restore()
        # 板一覧キャッシュ（jane2ch.brd 相当）を先に表示してから更新
        self._load_board_cache()
        self.statusBar().showMessage("板一覧を取得中…")
        # 板一覧の存在確認・更新取得は起動完了後（初回描画後）に
        # キューへ流す。キャッシュ表示でタブバー・一覧は成立する
        QTimer.singleShot(0, self._fetch_bbsmenu)
        state_file = self.config_dir / "window_state.txt"
        if state_file.exists():
            from PySide6.QtCore import QByteArray
            try:
                self.restoreState(QByteArray.fromBase64(
                    state_file.read_text(
                        encoding="ascii").encode()))
            except (OSError, UnicodeDecodeError):
                # 壊れた配置状態で起動できなくならないように。
                # ツールバー配置は直後の config 適用で戻る
                pass
        # スレ一覧検索バーの位置・表示状態（入れ子ウィンドウ側）
        list_state_file = self.config_dir / "window_state_list.txt"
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
        # 縦バーは config を正として寄せる。window_state.txt が
        # 無い・古い場合に復元側の表示状態で上書きしない
        self.apply_vertical_bars(startup=True)
        # メイン窓の位置・大きさ・最大化は config を正として
        # 復元する（window_state.txt はドック配置だけ）
        self._restore_main_window_geometry()
        # 手動のペイン表示/非表示（表示メニュー・ドックの×）を
        # 配置プリセットへ同期する。起動時の復元では発火させない
        self.board_dock.visibilityChanged.connect(
            self._on_pane_dock_visibility)
        self.list_dock.visibilityChanged.connect(
            self._on_pane_dock_visibility)
        self.init_thread_list_dock_title()
        # 板一覧の左端ホバー自動開閉・ピン留め（配置と縦バーの
        # 適用後に、固定表示だけを上乗せする）
        self.init_board_hover()
        # 表示メニューにペイン表示トグルを追加
        board_act = self.board_dock.toggleViewAction()
        board_act.setText("板一覧ペイン")
        list_act = self.list_dock.toggleViewAction()
        list_act.setText("スレッド一覧ペイン")
        self.view_menu.insertAction(
            self.view_menu.actions()[0], list_act)
        self.view_menu.insertAction(list_act, board_act)
        # メニュー構築後に足した項目にも MenuConfig の
        # 非表示／順序／文字を当てる（当てないと再起動の
        # たびに隠したはずのペイン表示トグルが戻る）
        self.apply_menu_customization()
        self.apply_font_sizes()
        self.apply_area_styles()
        self.apply_multi_row_tabs()
        self.apply_tab_size()
        self.refresh_tab_colors()
        # タブ色の状態材料（取得中・既読・新着等）は変わる場所が多い
        # ので定期的に再判定する（多段タブのポーリングと同じ間隔感）
        self._tab_color_timer = QTimer(self)
        self._tab_color_timer.timeout.connect(self.refresh_tab_colors)
        self._tab_color_timer.start(1000)
        self._init_session_restore()
        self._restore_session()
        self._open_startup_favorites()
        # 復元で作られたタブ・分割グループ・多段ボタンへも
        # フォント設定を当てる。さらに初回表示の polish で
        # setFont が既定へ戻る経路に備え、表示直後にも
        # もう一度当て直す（保存直後は効くのに再起動で
        # 戻って見える問題への対処）
        self.reapply_fonts_after_startup()
        QTimer.singleShot(0, self.reapply_fonts_after_startup)
        # 設定バックアップ（自動検知タイマー＋期間世代判定）。
        # セッション復元等の初期書き込みが終わってから基準を
        # 取る（起動直後の状態保存で自動世代を作らない）。
        # 期間世代の存在確認・指紋走査は起動完了後に回す
        QTimer.singleShot(0, self._init_config_backup)


    # --- ショートカット系ハンドラ ---
    def cycle_tab(self, step: int) -> None:
        # ジェスチャ元ビューがあればそのグループを巡回する
        # （分割の非アクティブ側で描いても反対側が切り替わらない。
        # 分離窓ではメイン側タブを勝手に切り替えず理由を出す）
        context = getattr(self, "_gesture_context", None) or {}
        view = context.get("view")
        if view is not None:
            group = self._group_of(view)
            if group is None:
                self.statusBar().showMessage(
                    "分離ウィンドウではタブを切り替えられません")
                return
        else:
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
        self.search_history.save(self.config_dir / "SearchHistory.txt")
        for combo in (getattr(self, "list_search", None),
                      getattr(self, "find_edit", None),
                      getattr(self, "search_edit", None),
                      getattr(self, "vertical_search_edit", None),
                      getattr(self, "vertical_list_search", None),
                      getattr(self, "vertical_find_edit", None)):
            if combo is None:
                continue
            current = combo.currentText()
            combo.blockSignals(True)
            combo.clear()
            combo.addItems(self.search_history.items)
            combo.setCurrentText(current)
            combo.blockSignals(False)

    def jump_url_dialog(self) -> None:
        url, ok = QInputDialog.getText(
            self, "URLにジャンプ", "アドレス（板／スレURL）")
        if ok:
            # 空でも open_board_url 側で理由を出す（無言にしない）
            self.url_edit.setText(url.strip())
            self.open_board_url()

    def scroll_res(self, step: int) -> None:
        # ジェスチャ元ビューがあればそちら（分離・分割の反対側）
        view = (getattr(self, "_gesture_context", None)
                or {}).get("view") \
            or self.active_group.currentWidget()
        if view is None:
            self.statusBar().showMessage(
                "開いているスレッドタブはありません")
            return
        if self._group_of(view) is not None:
            self.show_pane_right_side("review")
        # 意図的な移動を保留中の当て直しで引き戻さない
        if hasattr(view, "cancel_pending_scroll_anchor"):
            view.cancel_pending_scroll_anchor()
        bar = view.verticalScrollBar()
        bar.setValue(bar.value() + step * 400)
        if hasattr(view, "note_scroll_position"):
            view.note_scroll_position()

    def jump_to_res(self, number: int, view=None) -> None:
        # クリック元ビューが分かればそちらで飛ぶ（分離ウィンドウ・
        # 分割ビューの非アクティブ側でメイン側が動かないように）
        if view is None:
            view = self.active_group.currentWidget()
            if view is None or self.current_thread is None:
                return
        visible_numbers = getattr(
            view, "_visible_res_numbers", None)
        if visible_numbers is not None \
                and number not in visible_numbers:
            # 抽出・人気レス・返信ツリー・透明あぼーんで隠れた
            # レスへは飛べない。無言で無反応にしない
            self.statusBar().showMessage(
                f">>{number} は現在の表示（抽出・NG等）では"
                "表示されていません")
            return
        # 折りたたみ展開の再描画等で保留中の当て直しが残っていても
        # ジャンプ先から引き戻さない
        if hasattr(view, "cancel_pending_scroll_anchor"):
            view.cancel_pending_scroll_anchor()
        # 明示ジャンプ（検索・アンカー・数字キー）は前回位置
        # への復元より優先する
        self._cancel_view_position_restore(view)
        view.scrollToAnchor(f"res{number}")
        if hasattr(view, "note_scroll_position"):
            view.note_scroll_position()

    def open_favorites_board(self) -> None:
        """お気に入りを板として開く（スレッド一覧に表示）。"""
        self.ensure_thread_list_visible()
        self._board_list_display_pending = ""
        entries = [f for f in self.favorites.items if f.kind == "thread"]
        # レス数は巡回結果（無ければ listmeta）から
        patrol = {}
        store_fn = getattr(self, "_fav_patrol_store", None)
        if store_fn is not None:
            try:
                patrol = store_fn().entries
            except Exception:  # noqa: BLE001
                patrol = {}
        threads = []
        for f in entries:
            entry = patrol.get((f.board_url, f.dat_name))
            count = entry.total if entry is not None else 0
            if not count:
                meta = self._list_meta_store().meta(
                    f.board_url, f.dat_name)
                count = (meta or {}).get("count", 0) or 0
            threads.append(Thread(board_url=f.board_url,
                                  dat_name=f.dat_name,
                                  title=f.name, res_count=count))
        self._fill_thread_table(
            threads, preserve_scroll=False, source="")
        self.statusBar().showMessage(f"お気に入り {len(entries)} 件")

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


    def closeEvent(self, event) -> None:
        # 終了中を先に立てる（縦バードックの closeEvent を
        # ユーザーの×閉じと誤判定して設定を戻さないため）
        self._app_closing = True
        self.stop_past_fetch()
        hover_timer = getattr(self, "_board_hover_timer", None)
        if hover_timer is not None:
            hover_timer.stop()
        # バックアップ復元後はメモリ上の旧設定・セッションを
        # 書き戻さない（復元した config を上書きしてしまう）。
        # 再起動で復元内容が効く
        if getattr(self, "_backup_restored_pending", False):
            super().closeEvent(event)
            return
        self.close_cache_viewer_for_exit()
        # 開いている板/スレタブ・選択中・閲覧位置を保存する。
        # 次回開くかどうかは設定 restore_session が決める
        # （オフでも記録しておくと、オンに戻したとき最新の
        # 状態から復元できる）。保存失敗でも終了は止めない
        try:
            self._capture_all_view_positions()
            self._save_session_state(force=True)
        except Exception:  # noqa: BLE001 - 終了を妨げない
            pass
        # 縦3列等でドラッグしたペイン幅を設定へ取り込んでから保存
        self._capture_pane_sizes()
        # 分割したまま終了したときも境界比率を設定へ取り込む
        # （セッション復元がオフでも、次に手動で分割したとき
        # 同じ比率で開くように。解除時だけの取り込みでは
        # 分割中の終了で古い比率が残っていた）
        capture_split = getattr(
            self, "_capture_split_ratio", None)
        if capture_split is not None:
            capture_split()
        # メモ欄を開いたまま終了しても高さ・一覧幅・種類を覚える
        capture_memo = getattr(
            self, "_capture_memo_panel_state", None)
        if capture_memo is not None:
            capture_memo()
        # 列幅ドラッグ直後の終了でもデバウンス待ちで消えないよう
        # 現在の列幅を設定へ取り込んでから保存する
        capture_columns = getattr(
            self, "_capture_column_widths", None)
        if capture_columns is not None:
            capture_columns()
        # ドラッグで移したツールバー配置を設定へ取り込む
        # （window_state.txt と食い違わないように）
        capture_areas = getattr(
            self, "capture_vertical_bars", None)
        if capture_areas is not None:
            capture_areas()
        # メイン窓の位置・大きさ・最大化も取り込んでから保存する
        self._capture_main_window_geometry()
        # 別ウィンドウの動画／画像ビューアも閉じる。移動直後の
        # 位置・サイズ保存デバウンス待ちを取り込み、音を止め、
        # メイン窓だけ消えてビューア窓が残る／終了を妨げる
        # 経路を Qt の子窓処理任せにしない
        for dialog in (getattr(self, "_video_dialog", None),
                       getattr(self, "_image_dialog", None),
                       getattr(self, "_memo_window", None)):
            if dialog is not None and dialog.isVisible():
                try:
                    dialog.close()
                except Exception:  # noqa: BLE001 - 終了を妨げない
                    pass
        self.settings.save(self.config_dir / "config.json")
        state = self.saveState().toBase64().data().decode()
        (self.config_dir / "window_state.txt").write_text(
            state, encoding="ascii")
        list_state = self.list_pane.saveState().toBase64().data().decode()
        (self.config_dir / "window_state_list.txt").write_text(
            list_state, encoding="ascii")
        # 設定変更の静止待ちが残っていたら最後に自動世代を取る
        try:
            self.flush_pending_auto_backup()
        except Exception:  # noqa: BLE001 - 終了を妨げない
            pass
        super().closeEvent(event)

    def _play_sound(self, name: str = "new") -> None:
        """Sound/<name>.wav を鳴らす（Jane FAQ の命名規約）。

        new/no/error/reply/mark: スレッド更新時
        L_new/L_new2/L_no/L_error: スレッド一覧更新時
        """
        if not self.settings.sound_on_update:
            return
        wav = self.config_dir / "Sound" / f"{name}.wav"
        if not wav.exists():
            return
        try:
            import winsound
            winsound.PlaySound(str(wav),
                               winsound.SND_FILENAME | winsound.SND_ASYNC)
        except ImportError:
            pass  # Windows 以外では鳴らさない

    def open_settings(self, page=None) -> None:
        # 最前面ポップアップがモーダルを覆わないよう閉じる
        self.close_popups()
        # ドラッグで移した縦バーの左右を設定画面へ合わせる
        self.capture_vertical_bars()
        previous_vertical_bars = {
            "enabled": self.settings.vertical_bars_enabled,
            "side": self.settings.vertical_bars_side,
        }
        previous_board_pinned = self.settings.board_list_pinned
        dialog = None
        accepted = False
        for attempt in range(2):
            try:
                dialog = SettingsDialog(
                    self, self.settings, window=self)
                if page is not None:
                    dialog.show_page(*page)
                accepted = dialog.exec() == \
                    QDialog.DialogCode.Accepted
                break
            except Exception as e:  # noqa: BLE001
                # 生成・表示で例外になると「設定が開かない」
                # だけに見える。理由を残し、保存した大きさ等を
                # 既定へ戻して1回だけ再試行する
                from .crashlog import append_current_exception
                append_current_exception(self.log_dir)
                if attempt == 0:
                    self.settings.settings_dialog_size = [880, 600]
                    self.settings.settings_dialog_tree_width = 180
                    self.statusBar().showMessage(
                        f"設定画面を開けなかったため既定の大きさで"
                        f"再試行します: {e}")
                    continue
                self.statusBar().showMessage(
                    f"設定画面を開けませんでした: {e}"
                    "（詳細はログフォルダの crash.log）")
                from PySide6.QtWidgets import QMessageBox
                QMessageBox.warning(
                    self, "設定",
                    f"設定画面を開けませんでした: {e}\n"
                    "詳細はログフォルダの crash.log に記録しました。")
                return
        # 大きさと左ツリー幅はキャンセルでも覚える（次回も同じ
        # 大きさで開く。設定値そのものはキャンセルでは変えない）
        size, tree_width = dialog.capture_geometry()
        if not accepted and (
                size != self.settings.settings_dialog_size
                or tree_width
                != self.settings.settings_dialog_tree_width):
            self.settings.settings_dialog_size = size
            self.settings.settings_dialog_tree_width = tree_width
            try:
                self.settings.save(self.config_dir / "config.json")
            except OSError as e:
                # キャンセルで閉じただけで落ちない（大きさが
                # 次回へ残らないだけ。設定値自体は未変更）
                self.statusBar().showMessage(
                    f"設定画面の大きさを保存できませんでした: {e}")
        if accepted:
            memo_was_enabled = self._memo_panel_enabled(); pts = self.settings.thumbnail_size_px; prev_log = self.settings.log_dir_path
            _prev_mosaic = self._mosaic_settings_tuple()
            _prev_credential_storage = getattr(
                self.settings, "credential_storage", "session")
            _prev_external_cookie = getattr(
                self.settings, "external_cookie_persist", True) is not False
            dialog.apply_to(self.settings)
            # 保存に失敗しても表示への反映は止めない
            # （例外で止まるとタブサイズ等が旧表示のまま残り、
            # 理由も出ない）。失敗は最後のメッセージへ添える
            settings_error = ""
            try:
                self.settings.save(self.config_dir / "config.json")
            except OSError as e:
                settings_error = (
                    f"設定を保存できませんでした: {e}"
                    "（再起動で戻ります）")
            credential_error = getattr(
                self.settings, "_credential_save_error", "")
            if credential_error and not settings_error:
                settings_error = (
                    "認証情報をOS保護で保存できませんでした"
                    f"（セッション中のみ保持）: {credential_error}")
            self.ng_filter.transparent = self.settings.ng_transparent
            self.ng_filter.chain_enabled = \
                self.settings.ng_chain_enabled is not False
            self.ng_filter.chain_depth = \
                self.settings.ng_chain_depth
            # Cookie永続化も設定切替へ即追随
            _storage = getattr(self.settings,
                               "credential_storage", "session")
            _persist_external = getattr(
                self.settings, "external_cookie_persist", True) is not False
            self.poster.set_cookie_persistence(
                str(self.config_dir / "cookies.txt")
                if _storage in ("os", "plain") else None,
                delete_file=(_storage == "session" and
                             _prev_credential_storage != "session"),
                external_cookie_file=str(
                    self.config_dir / "external_cookies.txt"),
                persist_external_cookies=_persist_external,
                delete_external_file=(not _persist_external
                                      and _prev_external_cookie))
            self.poster.session_id = self.settings.session_id
            # 設定保存経路はこの後 reload_skin が再描画するので
            # テーマ切替側では再描画しない（二重描画回避）
            self.apply_theme(self.settings.theme, rerender=False)
            self.apply_font_sizes()
            self.apply_area_styles()
            # タブ幅・高さとタイトルバー表示を即反映
            self.apply_tab_size()
            self.apply_thread_list_dock_title_visibility()
            self.apply_board_tabs_auto_hide()
            self.apply_wheel_scroll_multiplier()
            self.apply_video_repeat_setting()
            self.apply_memo_panel_setting(memo_was_enabled)
            # 校正のオン／オフ・ルール変更を開いている
            # メモ欄等へ即反映し、メニューのチェックも同期
            self._sync_proofread_action()
            # 設定画面で変えた分をメニューのチェックへ同期
            for attr, checked in (
                    ("past_logs_action",
                     self.settings.show_past_logs_in_list is True),
                    ("list_sort_reset_action",
                     self.settings.list_sort_reset_on_reload
                     is not False),
                    ("follow_latest_action",
                     self.settings.follow_latest_on_update is True)):
                action = getattr(self, attr, None)
                if action is not None:
                    action.setChecked(checked)
            self.refresh_proofread_panels()
            # メニュー表示／順序（MenuConfig.ini）とアイコンを
            # 即反映。保存失敗でも他の設定は保存済みなので、
            # 理由だけ出してメニューは編集結果のままにする
            menu_config = dialog.menu_config_result()
            menu_error = ""
            if menu_config is not None:
                self.menu_config = menu_config
                try:
                    menu_config.save(
                        self.config_dir / "MenuConfig.ini")
                except OSError as e:
                    # 最後の「設定を保存しました」で上書きされ
                    # ないよう、最終メッセージへ添える
                    menu_error = (
                        f"MenuConfig.ini を保存できませんでした: {e}"
                        "（再起動でメニュー編集が戻ります）")
            # 外部コマンド（command.dat）編集の保存。未編集なら
            # ファイルを触らない。失敗しても他の設定は保存済み
            # なので理由を最終メッセージへ添える
            command_error = ""
            command_bytes = dialog.command_result()
            if command_bytes is not None:
                try:
                    from .paths import atomic_write_bytes
                    atomic_write_bytes(
                        self.config_dir / "command.dat",
                        command_bytes)
                except OSError as e:
                    command_error = (
                        f"command.dat を保存できませんでした: {e}"
                        "（外部コマンドの編集は反映されません）")
            # キーコンフィグ編集の保存・即反映（未編集なら無言）
            keyconf_error = self.save_keyconf_result(
                dialog.keyconf_result())
            self.apply_menu_customization()
            self.apply_vertical_bars(
                previous=previous_vertical_bars)
            self.apply_board_hover_settings(
                previous_pinned=previous_board_pinned)
            self.refresh_tab_colors()
            self.apply_column_visibility()
            # ！マークの時間設定等を現在の一覧へ即反映する
            # （指紋に時間が入っているので変わったときだけ詰め直す）
            self._refresh_thread_list_for_ng()
            self._past_turned_on_from_settings()
            self._sync_image_mosaic_settings(_prev_mosaic)
            if self._image_viewer is not None:
                self._image_viewer.two_page = self.settings.image_two_page
                self._image_viewer.right_to_left = \
                    self.settings.image_right_to_left
                self._image_viewer.fit = self.settings.image_fit
                self._image_viewer._refresh()
            self._thumb_resized(pts)
            # 高速モード切替は保持容量・同時取得枠へ即反映
            _apply_fast = getattr(
                self, "_apply_fast_mode_settings", None)
            if _apply_fast is not None:
                _apply_fast()
            # ImageViewURLReplace.dat は設定OKでも再読込する
            # （再描画はこの後の reload_skin がまとめて行う）
            self.ensure_image_replacer(
                force=True, rerender_on_change=False)
            # command.dat も設定OKで再読込する
            self.ensure_commands(force=True)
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
                # 現在タブは reload_skin の再描画で描き直し済み
                # （ここでも描くと設定保存のたびに二重描画になる）
            message = skin_message or (
                "設定を反映しました" if settings_error
                else "設定を保存しました")
            if menu_error:
                message = f"{menu_error}／{message}"
            if command_error:
                message = f"{command_error}／{message}"
            if keyconf_error:
                message = f"{keyconf_error}／{message}"
            if settings_error:
                message = f"{settings_error}／{message}"
            n = self._log_dir_note(prev_log); message = self._append_past_note((n + "／" if n else "") + message)
            self.statusBar().showMessage(message)
            self.note_backup_settings_changed()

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
            exe_dir=exe_base_dir(), default_skin=DEFAULT_SKIN,
            config_dir=self.config_dir)
        if resolved.fatal or resolved.folder is None:
            # スキンは維持でも色等の設定変更は全タブへ反映する
            self._rerender_all_tabs()
            return f"スキンを反映できません: {resolved.reason}"
        folder = resolved.folder
        skin = Skin(folder, theme=self.settings.theme)
        if not skin.is_valid:
            self._rerender_all_tabs()
            return f"スキンを反映できません: {skin.load_error}"
        changed = folder != self.skin_dir
        self.skin_dir = folder
        self.skin = skin
        # 開いているタブ全部に新しいスキンを当てる
        # （表示中だけ今描き、非表示タブは表示時に描く。
        # 理由表示タブも対象なのは _rerender_all_tabs 側）
        self._rerender_all_tabs()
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
        # 列を隠す／戻すと残り幅が変わるので自動幅を当て直す
        # （タイトル列を固定している場合は触らない）
        self._fit_title_column()

    def manage_ng(self) -> None:
        self.close_popups()
        _prev_url_ng = self._ng_url_patterns()
        NGManagerDialog(self, self.ng_filter, self.config_dir).exec()
        self._sync_ng_url_rules(_prev_url_ng)
        save_error = ""
        try:
            self.ng_filter.save(self.config_dir / "ng.json")
        except OSError as e:
            # 保存失敗で落とさず、メモリ上の変更は反映した上で
            # 再起動で消えることを知らせる
            save_error = f"NGを保存できませんでした: {e}"
        self._hide_ng_popup()
        # NGは全タブ・スレ一覧へ即反映（非表示は表示時に描く）
        try:
            self._rerender_all_tabs()
            self._refresh_thread_list_for_ng()
        except Exception as e:  # noqa: BLE001
            if not save_error:
                save_error = (
                    f"NGは保存しましたが再描画に失敗: "
                    f"{type(e).__name__}: {e}")
        if save_error:
            self.statusBar().showMessage(save_error)


    def log_path(self, thread: Thread) -> Path:
        return self.board_log(thread.board_url).dat_path(thread.dat_name)

    def _step_log(self, message: str) -> None:
        # 直接 open すると Log が書けないだけで load_thread／
        # 描画が例外で止まる。crashlog の安全な経路へ統一する
        from .crashlog import append_step_log
        append_step_log(getattr(self, "log_dir", None), message)

    # --- 右クリックコンテクストメニュー（Xeno参考） ---


    def do_search(self) -> None:
        query = self.search_edit.currentText().strip()
        self._record_search_history(query)
        self.open_search_dialog(query)

    def open_search_dialog(self, query: str = "") -> None:
        # triggered(bool) 等で文字列以外が来たら空として扱う
        if not isinstance(query, str):
            query = ""
        # ダイアログを複数開くと索引更新が並行し、板選択の
        # 保存も競合するので1つだけ使い回す。閉じた後に
        # 開き直したら候補・簡易選択を最新化する
        dialog = getattr(self, "_search_dialog", None)
        if dialog is not None:
            try:
                visible = dialog.isVisible()
            except RuntimeError:
                dialog = None
            else:
                if not visible:
                    dialog.refresh_on_reopen()
        if dialog is None:
            dialog = SearchDialog(self, self)
            self._search_dialog = dialog
        if query:
            dialog.query_edit.setCurrentText(query)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        dialog.query_edit.setFocus()

    def on_search_done(self, hits) -> None:
        from .ng import clean_ng_name
        self.search_results.clear()
        for hit in hits:
            # 名前欄の生タグ（ワッチョイ区切り等）は落として出す
            label = (f"[{hit.board}] {hit.title} >>{hit.res_number} "
                     f"{clean_ng_name(hit.name)}: {hit.snippet}")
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
        # 板選択で絞った結果は board_path で板フォルダが確定
        # する。同名板・同datでも別の板のログを開かない
        board_path = getattr(hit, "board_path", "")
        path = None
        if board_path:
            exact = self.log_dir / board_path / f"{hit.dat_name}.dat"
            if exact.exists():
                path = exact
            # board_path で確定しているのに実datが無いのは
            # 削除済み等の陳腐化ヒット。同dat番号の別板を
            # 開かず、見つからない理由を出す
        else:
            candidates = list(self.log_dir.rglob(f"{hit.dat_name}.dat"))
            path = next(
                (p for p in candidates if p.parent.name == hit.board),
                None)
        if path is None:
            self.statusBar().showMessage(
                "datファイルが見つかりません"
                "（削除済みの可能性があります）")
            return
        # local:// の後ろに board_path を残す（同名板・同datでも
        # タブが衝突せず、「アクティブなスレの板」でも
        # カテゴリ違いを取り違えない）
        local_key = board_path or hit.board
        thread = Thread(board_url=f"local://{local_key}/",
                        dat_name=hit.dat_name, title=hit.title)
        thread.res_list = parse_dat(path.read_bytes())
        thread.res_count = len(thread.res_list)
        view = self.open_tab(thread)
        self.render_thread_tab(thread)
        QTimer.singleShot(
            50, lambda: self.jump_to_res(hit.res_number, view=view))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="openjane")
    parser.add_argument("--profile", default=None,
                        help="使うプロファイル名（またはID）。"
                             "既定は前回使ったプロファイル")
    parser.add_argument("--choose-profile", action="store_true",
                        help="起動時にプロファイルを選ぶ")
    parser.add_argument("--log-dir", default=None,
                        help="dat ログの保存先"
                             "（既定: 実行ファイル直下の Log。"
                             "プロファイル間で共有）")
    parser.add_argument("--config-dir", default=None,
                        help="設定・状態ファイルの保存先を直接指定"
                             "（プロファイル管理は使えません）")
    parser.add_argument("--skin", default=None,
                        help="スキンフォルダ")
    args = parser.parse_args(argv)
    if args.config_dir and (args.profile or args.choose_profile):
        parser.error("--config-dir と --profile / "
                     "--choose-profile は同時に指定できません")
    # ポータブル徹底: 既定では exe直下の config/ と Logs/ だけを
    # 読む。%APPDATA%・ホーム・作業フォルダ（cwd）からは
    # 自動移行も自動探索もしない（さらの exe が旧ログを
    # 勝手に拾わない）。明示指定の相対パスも作業フォルダ
    # ではなく exe直下を基準に解決する。
    from .profiles import ProfileError, ProfileStore
    store = ProfileStore(default_app_dir())
    registry = store.load()
    profile = None
    profile_managed = not args.config_dir
    # タスクバーボタンが作られる前に識別子を固定し、
    # 窓を作る前にアプリ全体のアイコンを設定する
    set_windows_app_user_model_id()
    from .authviewops import initialize_webview
    initialize_webview()
    app = QApplication(sys.argv)
    # 標準ダイアログ等の日本語化（同梱は qt*_ja.qm のみ。
    # 読めなくても英語表示で起動を続ける）
    from .qttranslations import install_qt_translations
    install_qt_translations(app)
    apply_app_icon(app)
    if profile_managed:
        if args.profile:
            profile = store.find(registry, args.profile)
            if profile is None:
                names = "、".join(
                    p.name for p in registry.profiles)
                parser.error(
                    f"プロファイル「{args.profile}」は"
                    f"ありません（あるのは: {names}）")
        elif args.choose_profile or (
                registry.ask_on_startup
                and len(registry.profiles) > 1):
            from .profileops import ProfilePickerDialog
            picker = ProfilePickerDialog(store, registry)
            if picker.exec() != QDialog.DialogCode.Accepted:
                return 0
            profile = store.find(registry, picker.profile_id)
            try:
                store.set_ask_on_startup(
                    registry, picker.ask_check.isChecked())
            except ProfileError:
                pass
        if profile is None:
            profile = store.find(registry, registry.last_profile) \
                or registry.profiles[0]
        try:
            store.ensure_config(profile)
            store.remember(registry, profile.id)
        except (ProfileError, OSError):
            pass
        config_dir = store.config_dir_for(profile)
    else:
        config_dir = resolve_configured_path(args.config_dir)
    log_dir = (resolve_configured_path(args.log_dir)
               if args.log_dir else default_log_dir())
    # 旧既定 Log は Logs へ引き継いでから読む（旧Log直下の
    # config.json のカスタム指定も拾う）。--log-dir は尊重
    log_migration_errors: list[str] = []
    if not args.log_dir:
        log_dir, _notes, log_migration_errors = \
            migrate_default_log_dir(log_dir)
    # カスタムログフォルダの指定は、状態を移行する前に読む。
    # 先に既定Logsの古い状態を config へ移すと、カスタム側の
    # 新しい状態が「既にある」扱いで取り込まれず巻き戻る。
    # 指定の置き場は config 側、無ければ既定Logs直下の旧config。
    # 追加プロファイルでは旧config（既定プロファイルの
    # log_dir_path）を絶対に読まない
    migrate_legacy = not profile_managed or profile.is_default
    extra_old: list[Path] = []
    if not args.log_dir:
        try:
            pointer = ""
            candidates = [config_dir / "config.json"]
            if migrate_legacy:
                candidates.append(log_dir / "config.json")
            for candidate in candidates:
                if candidate.exists():
                    pointer = Settings.load(
                        candidate).log_dir_path.strip()
                    if pointer:
                        break
            if pointer:
                # 明示設定は尊重する。相対パスは exe直下基準。
                # ただし旧既定（Log／profiles/<id>/Log）を指す
                # 保存済み指定は Logs へ引き継いだ先を使う
                custom_log = resolve_configured_path(pointer)
                custom_log, _notes, errs = \
                    migrate_default_log_dir(custom_log)
                log_migration_errors += errs
                if custom_log != log_dir:
                    extra_old = [log_dir]
                    log_dir = custom_log
        except Exception:  # noqa: BLE001
            pass
    # 旧配置（exe直下のbrd/BEIDList、旧Log直下の設定・状態）を
    # config へコピー移行してから設定を読む。元は消さない。
    # カスタムログ側を先に見るので新しい状態が優先される。
    # 追加プロファイルへは移行しない（中身が漏れるため）
    paths = prepare_paths(log_dir, config_dir,
                          extra_old_log_dirs=extra_old,
                          migrate_legacy=migrate_legacy)
    log_dir = paths.log_dir
    config_dir = paths.config_dir
    install_crash_log(log_dir)
    # スキン: 設定のパス＋スキン名 > 実行ファイル直下の
    # skin フォルダ > --skin（既定スキン）。解決は設定画面からの
    # 反映（reload_skin）と共通。使えない設定でも従来
    # フォールバックで起動し、理由をステータスバーに出す。
    try:
        configured = Settings.load(config_dir / "config.json")
        configured_skin = configured.skin_path
        configured_name = configured.skin_name
    except Exception:  # noqa: BLE001
        configured_skin = ""
        configured_name = "default"
    default_skin = resolve_configured_path(
        args.skin or str(DEFAULT_SKIN))
    resolved = resolve_skin_dir(
        configured_skin, configured_name, exe_dir=exe_base_dir(),
        default_skin=default_skin, config_dir=config_dir)
    skin_dir = resolved.folder or default_skin
    skin_message = ""
    if resolved.reason:
        skin_message = (f"スキンを反映できません: {resolved.reason}"
                        if resolved.fatal else resolved.reason)
    window = MainWindow(
        log_dir, skin_dir, config_dir=config_dir,
        profile_id=profile.id if profile else "default",
        profile_name=profile.name if profile else "既定",
        profile_managed=profile_managed)
    window._launch_skin = args.skin or ""
    window.show()
    startup_notes = []
    if registry.error and profile_managed:
        startup_notes.append(registry.error)
    if paths.errors or log_migration_errors:
        startup_notes.append(
            "設定フォルダへの移行で問題がありました: "
            + "／".join([*log_migration_errors, *paths.errors]))
    if skin_message:
        startup_notes.append(skin_message)
    elif not window.skin.is_valid:
        startup_notes.append(
            f"スキンを反映できません: {window.skin.load_error}")
    # 既存Janeと Logs を共有している場合の注意。うちは
    # BoardDB.db に触らないが、同時共有は未保証。
    # 他の起動時メッセージと重なっても消さない
    board_db_note = jane_board_db_warning(log_dir)
    if board_db_note:
        startup_notes.append(board_db_note)
    if startup_notes:
        window.statusBar().showMessage(
            "／".join(startup_notes))
    return app.exec()

if __name__ == "__main__":
    raise SystemExit(main())
