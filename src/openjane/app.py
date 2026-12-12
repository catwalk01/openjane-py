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

from PySide6.QtCore import QObject, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QAction, QCursor, QDesktopServices, QPixmap
from PySide6.QtWebEngineCore import QWebEnginePage
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QMainWindow,
                               QMessageBox, QPlainTextEdit, QPushButton,
                               QScrollArea, QSplitter, QTabWidget,
                               QTableWidget, QTableWidgetItem, QToolBar,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                               QWidget)

from .dat import (decode, parse_bbsmenu, parse_dat, parse_relocation,
                  parse_setting_txt, parse_subject)
from .external import ExternalBoards
from .favorites import Favorite, Favorites
from .model import Board, Thread
from .net import fetch, merge_diff
from .ng import NGFilter
from .post import Poster, PostResult, PostStatus
from .readstate import ReadState
from .render import body_to_html
from .search import LogSearch
from .skin import Skin

BBSMENU_URL = "https://menu.5ch.io/bbsmenu.html"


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


class Worker(QObject):
    done = Signal(object)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        self.done.emit(self.fn())


def run_async(parent: QObject, fn, callback) -> None:
    thread = QThread(parent)
    worker = Worker(fn)
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    worker.done.connect(callback)
    worker.done.connect(thread.quit)
    thread.start()


class MainWindow(QMainWindow):
    def __init__(self, log_dir: Path, skin_dir: Path):
        super().__init__()
        self.setWindowTitle("OpenJane-Py")
        self.resize(1400, 900)
        self.log_dir = log_dir
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.skin = Skin(skin_dir)
        self.searcher = LogSearch(log_dir, log_dir / "search.db")
        self.current_board: Board | None = None
        # スレッドタブ: key=(board_url, dat_name) → (Thread, QWebEngineView)
        self.tabs: dict[tuple[str, str], tuple[Thread, QWebEngineView]] = {}

        # --- ツールバー: URL / 過去ログ検索 ---
        toolbar = QToolBar(self)
        self.addToolBar(toolbar)
        self.url_edit = QLineEdit(self)
        self.url_edit.setPlaceholderText("板URL（例: https://hayabusa9.5ch.io/news4vip/）")
        self.url_edit.returnPressed.connect(self.open_board_url)
        toolbar.addWidget(self.url_edit)
        self.search_edit = QLineEdit(self)
        self.search_edit.setPlaceholderText("過去ログ検索（Enter）")
        self.search_edit.returnPressed.connect(self.do_search)
        toolbar.addWidget(self.search_edit)
        reload_act = QAction("再読込", self)
        reload_act.triggered.connect(self.reload_thread)
        toolbar.addAction(reload_act)
        write_act = QAction("書き込む", self)
        write_act.triggered.connect(lambda: self.open_write_dialog(False))
        toolbar.addAction(write_act)
        new_act = QAction("新規スレッド", self)
        new_act.triggered.connect(lambda: self.open_write_dialog(True))
        toolbar.addAction(new_act)
        fav_act = QAction("お気に入り追加", self)
        fav_act.triggered.connect(self.add_favorite)
        toolbar.addAction(fav_act)
        ng_act = QAction("NG追加", self)
        ng_act.triggered.connect(self.add_ng)
        toolbar.addAction(ng_act)
        ext_act = QAction("外部板登録", self)
        ext_act.triggered.connect(self.add_external_board)
        toolbar.addAction(ext_act)
        info_act = QAction("板情報", self)
        info_act.triggered.connect(self.show_board_info)
        toolbar.addAction(info_act)
        self.poster = Poster(cookie_file=str(log_dir / "cookies.txt"))
        self.ng_filter = NGFilter.load(log_dir / "ng.json")
        self.favorites = Favorites.load(log_dir / "favorites.json")
        self.read_state = ReadState.load(log_dir / "readstate.json")
        self.external_boards = ExternalBoards.load(
            log_dir / "external_boards.json")
        # subject.txt の If-Modified-Since 用キャッシュ
        self.subject_modified: dict[str, str] = {}
        # サーバ時刻とのずれ（書き込み time の未来判定回避用）
        self.server_offset = 0

        # --- 3ペイン ---
        splitter = QSplitter(self)
        self.board_tree = QTreeWidget(self)
        self.board_tree.setHeaderLabel("板一覧")
        self.board_tree.itemDoubleClicked.connect(self.on_board_chosen)
        self.thread_table = QTableWidget(0, 4, self)
        self.thread_table.setHorizontalHeaderLabels(
            ["タイトル", "レス数", "未読", "キー"])
        self.thread_table.itemDoubleClicked.connect(self.on_thread_chosen)
        self.thread_tabs = QTabWidget(self)
        self.thread_tabs.setTabsClosable(True)
        self.thread_tabs.tabCloseRequested.connect(self.close_tab)
        self.search_results = QListWidget(self)
        self.search_results.setVisible(False)
        self.search_results.itemDoubleClicked.connect(self.on_hit_chosen)
        # アンカーポップアップ
        self.popup = QLabel(self, Qt.WindowType.ToolTip)
        self.popup.setWordWrap(True)
        self.popup.setMaximumWidth(560)
        self.popup.hide()

        right = QWidget(self)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.addWidget(self.search_results)
        right_layout.addWidget(self.thread_tabs)

        splitter.addWidget(self.board_tree)
        splitter.addWidget(self.thread_table)
        splitter.addWidget(right)
        splitter.setSizes([260, 460, 680])
        self.setCentralWidget(splitter)
        self.statusBar().showMessage("板一覧を取得中…")
        run_async(self, lambda: fetch(BBSMENU_URL), self.on_bbsmenu)

    # --- 板一覧 ---
    def refresh_favorites_tree(self) -> None:
        # 先頭のお気に入りカテゴリを作り直す
        for i in range(self.board_tree.topLevelItemCount()):
            if self.board_tree.topLevelItem(i).text(0) == "お気に入り":
                self.board_tree.takeTopLevelItem(i)
                break
        if not self.favorites.items:
            return
        cat = QTreeWidgetItem(["お気に入り"])
        for fav in self.favorites.items:
            label = fav.name if fav.kind == "board" else f"★ {fav.name}"
            item = QTreeWidgetItem([label])
            item.setData(0, 0x0100, fav)
            cat.addChild(item)
        self.board_tree.insertTopLevelItem(0, cat)
        cat.setExpanded(True)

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
        self.refresh_favorites_tree()
        self.refresh_external_tree()
        if result.status != 200:
            self.statusBar().showMessage(
                f"板一覧の取得に失敗（{result.status}）。URLを直接入力してください")
            return
        boards = parse_bbsmenu(result.body)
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
        self.statusBar().showMessage(f"板 {len(boards)} 件")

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

    def load_board(self, board: Board) -> None:
        self.current_board = board
        self.statusBar().showMessage(f"{board.name} のスレッド一覧を取得中…")
        ims = self.subject_modified.get(board.url)
        run_async(self,
                  lambda: fetch(board.subject_url, if_modified_since=ims),
                  lambda r: self.on_subject(board, r))

    def on_subject(self, board: Board, result) -> None:
        self._note_server_date(result.date)
        if result.status == 304:
            self.statusBar().showMessage("スレッド一覧は更新されていません")
            return
        if result.status != 200:
            # 板移転の可能性: 板トップのHTMLに移転先が書いてある（仕様メモ）
            self.statusBar().showMessage(
                f"subject.txt の取得に失敗（{result.status}）。移転を確認中…")
            run_async(self, lambda: fetch(board.url),
                      lambda r: self.on_board_top(board, r))
            return
        if result.last_modified:
            self.subject_modified[board.url] = result.last_modified
        entries = parse_subject(result.body)
        board_url = self.current_board.url if self.current_board else ""
        self.thread_table.setRowCount(len(entries))
        for row, e in enumerate(entries):
            unread = self.read_state.unread(board_url, e.dat_name,
                                            e.res_count)
            self.thread_table.setItem(row, 0, QTableWidgetItem(e.title))
            self.thread_table.setItem(row, 1, QTableWidgetItem(str(e.res_count)))
            self.thread_table.setItem(
                row, 2, QTableWidgetItem(str(unread) if unread else ""))
            self.thread_table.setItem(row, 3, QTableWidgetItem(e.dat_name))
        self.thread_table.resizeColumnsToContents()
        self.statusBar().showMessage(f"スレッド {len(entries)} 件")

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
        view = self.thread_tabs.currentWidget()
        for thread, tab_view in self.tabs.values():
            if tab_view is view:
                return thread
        return None

    def open_tab(self, thread: Thread) -> QWebEngineView:
        key = (thread.board_url, thread.dat_name)
        if key in self.tabs:
            existing, view = self.tabs[key]
            thread.res_list = existing.res_list
            self.thread_tabs.setCurrentWidget(view)
            return view
        view = QWebEngineView(self)
        page = ThreadPage(self, view)
        page.on_image = self.open_image_viewer
        view.setPage(page)
        page.linkHovered.connect(
            lambda url: self.on_link_hovered(thread, url))
        self.tabs[key] = (thread, view)
        index = self.thread_tabs.addTab(view, thread.title[:24] or "スレッド")
        self.thread_tabs.setCurrentIndex(index)
        return view

    def close_tab(self, index: int) -> None:
        view = self.thread_tabs.widget(index)
        for key, (_thread, tab_view) in list(self.tabs.items()):
            if tab_view is view:
                del self.tabs[key]
        self.thread_tabs.removeTab(index)

    def on_link_hovered(self, thread: Thread, url) -> None:
        """アンカー >>N にホバーしたらレスをポップアップ表示。"""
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

    def open_image_viewer(self, url: str) -> None:
        dialog = ImageViewerDialog(self, url)
        dialog.show()

    # --- スレッド表示 ---
    def on_thread_chosen(self, item: QTableWidgetItem) -> None:
        if self.current_board is None:
            return
        row = item.row()
        title = self.thread_table.item(row, 0).text()
        dat_name = self.thread_table.item(row, 3).text()
        thread = Thread(board_url=self.current_board.url,
                        dat_name=dat_name, title=title)
        self.load_thread(thread)

    def log_path(self, thread: Thread) -> Path:
        board_name = thread.board_url.rstrip("/").rsplit("/", 1)[-1]
        return self.log_dir / board_name / f"{thread.dat_name}.dat"

    def load_thread(self, thread: Thread) -> None:
        self.open_tab(thread)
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
                             time_value=self.server_now())
        if dialog.exec() == QDialog.DialogCode.Accepted:
            if new_thread:
                self.load_board(self.current_board)
            else:
                self.reload_thread()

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
            self.statusBar().showMessage(f"dat の取得に失敗（{result.status}）")
            raw = old
        if raw:
            path = self.log_path(thread)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
        thread.res_list = parse_dat(raw)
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
        path = self.log_path(thread)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        thread.res_list = parse_dat(raw)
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
        view = self.open_tab(thread)
        visible = self.ng_filter.apply(thread.res_list)
        body_html = {r.number: body_to_html(r.body, embed_images=True)
                     for r in visible}
        view_thread = Thread(board_url=thread.board_url,
                             dat_name=thread.dat_name, title=thread.title,
                             res_list=visible)
        view.setHtml(self.skin.render_thread(view_thread, body_html,
                                             new_from=new_from))

    # --- 過去ログ検索 ---
    def do_search(self) -> None:
        query = self.search_edit.text().strip()
        if not query:
            return
        self.statusBar().showMessage("過去ログをインデックス中…")

        def job():
            self.searcher.index_all()
            return self.searcher.search(query)

        run_async(self, job, self.on_search_done)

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
        view.page().runJavaScript(
            f"document.getElementById('res{hit.res_number}')"
            ".scrollIntoView();")


class ThreadPage(QWebEnginePage):
    """スレッド表示ページ。画像リンクはビューアへ、外部リンクはブラウザへ。"""

    IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".gif", ".webp")

    def __init__(self, parent, view):
        super().__init__(parent)
        self.on_image = lambda url: None

    def acceptNavigationRequest(self, url: QUrl, nav_type, is_main_frame):
        if nav_type == QWebEnginePage.NavigationType.NavigationTypeLinkClicked:
            path = url.path().lower()
            if path.endswith(self.IMAGE_EXTS):
                self.on_image(url.toString())
                return False
            if url.scheme() in ("http", "https"):
                QDesktopServices.openUrl(url)
                return False
        return True


class ImageViewerDialog(QDialog):
    """画像ビューア。非同期に取得して表示する。"""

    def __init__(self, parent, url: str):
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
        run_async(self, lambda: fetch(url), self.on_loaded)

    def on_loaded(self, result) -> None:
        if result.status != 200:
            self.label.setText(f"取得に失敗（{result.status}）")
            return
        pixmap = QPixmap()
        if not pixmap.loadFromData(result.body):
            self.label.setText("画像として読めませんでした")
            return
        self.label.setPixmap(pixmap)
        self.label.resize(pixmap.size())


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


class WriteDialog(QDialog):
    """書き込み画面（旧 UWriteForm 相当）。確認画面フローに対応。"""

    def __init__(self, parent, poster: Poster, board: Board,
                 thread: Thread | None, time_value: int | None = None):
        super().__init__(parent)
        self.poster = poster
        self.board = board
        self.thread = thread
        # 書き込み time はサーバ時刻基準（未来からの書き込み禁止対策）
        self.time_value = time_value
        self.confirm_fields: dict[str, str] | None = None
        self.setWindowTitle(
            "新規スレッド作成" if thread is None
            else f"書き込み — {thread.title}")
        self.resize(560, 420)

        form = QFormLayout()
        self.subject_edit = QLineEdit(self)
        if thread is None:
            form.addRow("タイトル", self.subject_edit)
        self.name_edit = QLineEdit(self)
        form.addRow("名前", self.name_edit)
        self.mail_edit = QLineEdit(self)
        self.sage_check = QCheckBox("sage", self)
        self.sage_check.toggled.connect(
            lambda on: self.mail_edit.setText("sage" if on else ""))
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
        self.post_button = QPushButton("書き込む", self)
        self.post_button.clicked.connect(self.do_post)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel, self)
        buttons.rejected.connect(self.reject)
        buttons.addButton(self.post_button,
                          QDialogButtonBox.ButtonRole.AcceptRole)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.status_label)
        layout.addWidget(buttons)

    def do_post(self) -> None:
        name = self.name_edit.text()
        mail = self.mail_edit.text()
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
            self.accept()
        elif result.status is PostStatus.CONFIRM:
            self.confirm_fields = result.confirm_fields
            self.post_button.setText("全責任を負うことを承諾して書き込む")
            self.status_label.setText(
                "書き込み確認画面です。内容を確認してもう一度押してください")
        else:
            self.status_label.setText(f"エラー: {result.message}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="openjane")
    parser.add_argument("--log-dir", default=None,
                        help="dat ログの保存先"
                             "（既定: Windows は %%APPDATA%%\\OpenJane-Py\\Log、"
                             "他は ./Log）")
    parser.add_argument("--skin", default=str(DEFAULT_SKIN),
                        help="スキンフォルダ")
    args = parser.parse_args(argv)
    app = QApplication(sys.argv)
    log_dir = Path(args.log_dir) if args.log_dir else default_log_dir()
    window = MainWindow(log_dir, Path(args.skin))
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
