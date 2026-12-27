"""実BoardLogでログ削除がdat/idx削除→タブクローズまで進む回帰。

実機traceback: _delete_thread_log が BoardLog.idx_path を
呼んで AttributeError（dat_path はあるが idx_path が無かった）。
モックで属性を捏造せず、実BoardLog・実ファイル・実
ContextMenuMixin._delete_thread_log を通す。QtWidgets は
このVMで import できないため、QApplication と dialogs
だけ最小スタブに差し替える（削除経路自体は実物）。
"""

import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))


def _load_contextmenus():
    saved = {k: sys.modules.get(k) for k in
             ("PySide6", "PySide6.QtWidgets", "openjane.dialogs",
              "openjane.contextmenus")}
    qtwidgets = types.ModuleType("PySide6.QtWidgets")
    qtwidgets.QApplication = object
    dialogs = types.ModuleType("openjane.dialogs")
    dialogs.DetachedThreadWindow = object
    dialogs.ThreadView = object
    sys.modules["PySide6"] = types.ModuleType("PySide6")
    sys.modules["PySide6.QtWidgets"] = qtwidgets
    sys.modules["openjane.dialogs"] = dialogs
    sys.modules.pop("openjane.contextmenus", None)
    try:
        from openjane.contextmenus import ContextMenuMixin
        return ContextMenuMixin
    finally:
        for key, value in saved.items():
            if value is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = value


ContextMenuMixin = _load_contextmenus()

from openjane.logdeleteconfirm import LogDeleteConfirmMixin  # noqa: E402
from openjane.loglayout import BoardLog, board_folder  # noqa: E402
from openjane.model import Board, Thread  # noqa: E402
from openjane.readstate import ReadState  # noqa: E402


class _StatusBar:
    def __init__(self):
        self.messages = []

    def showMessage(self, text):
        self.messages.append(text)


class _Settings:
    log_delete_confirm = False  # 確認非表示（実機条件）


class _Window(ContextMenuMixin, LogDeleteConfirmMixin):
    def __init__(self, tmp_path, board, folder):
        self.log_dir = tmp_path / "Log"
        self.config_dir = tmp_path / "config"
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self.settings = _Settings()
        self._status = _StatusBar()
        self.board_registry = {board.url: board}
        self.open_boards = [board]
        self.current_board = board
        self.external_boards = types.SimpleNamespace(boards=[])
        self.read_state = ReadState()
        self.tabs = {}
        self.locked_views = set()
        self.closed_views = []
        self._folder = folder

    def statusBar(self):
        return self._status

    def board_log(self, board_url):
        # 実BoardLog（属性を捏造しない）
        return BoardLog(self._folder, board_name="ニュー速(嫌儲)",
                        board_url=board_url)

    def _suppress_position_recording(self, thread):
        pass

    def _sync_thread_list_row(self, thread):
        pass

    def _group_of(self, view):
        return None

    def _close_thread_view(self, view):
        self.closed_views.append(view)
        self.tabs = {k: v for k, v in self.tabs.items()
                     if v[1] is not view}


def test_boardlog_idx_path_pairs_dat_path(tmp_path):
    log = BoardLog(tmp_path)
    assert log.dat_path("1797854824") == tmp_path / "1797854824.dat"
    assert log.idx_path("1797854824") == tmp_path / "1797854824.idx"
    log.save_dat("1797854824", b"dat", "title", 5,
                 "Mon, 21 Dec 2026 00:00:00 GMT")
    assert log.idx_path("1797854824").exists()
    assert log.dat_last_modified("1797854824") == \
        "Mon, 21 Dec 2026 00:00:00 GMT"


def test_delete_thread_log_real_files_and_tab_close(tmp_path):
    board = Board(name="ニュー速(嫌儲)",
                  url="https://greta.5ch.io/poverty/",
                  category="雑談系２")
    folder = board_folder(tmp_path / "Log", board.category,
                          board.name, board.url)
    log = BoardLog(folder, board_name=board.name,
                   board_url=board.url)
    log.save_dat("1797854824", b"dat-body", "テストスレ", 5, None)
    assert log.dat_path("1797854824").exists()
    assert log.idx_path("1797854824").exists()

    window = _Window(tmp_path, board, folder)
    thread = Thread(board_url=board.url, dat_name="1797854824",
                    title="テストスレ")
    view = object()
    window.tabs = {("k", 1): (thread, view)}

    assert window._delete_thread_log(thread) is True
    assert not log.dat_path("1797854824").exists()
    assert not log.idx_path("1797854824").exists()
    assert window.closed_views == [view]
    assert window.tabs == {}
    assert any("タブ1件を閉じました" in m
               for m in window._status.messages)


def test_all_entries_route_to_delete_thread_log():
    src = ROOT / "src/openjane"
    ctx = ((src / "contextmenus.py").read_text(encoding="utf-8") + (src / "logdeleteops.py").read_text(encoding="utf-8"))
    # 右クリック（lambda）とジェスチャ/メインメニュー
    # （delete_log_action）・Deleteキーが同じ共通経路
    assert "lambda: self._delete_thread_log(thread)" in ctx
    assert "def delete_log_action" in ctx
    assert "self._delete_thread_log(thread)" in ctx
    menus = (src / "menus.py").read_text(encoding="utf-8")
    assert '"delete_log": self.delete_log_action' in menus
    ops = (src / "inputops.py").read_text(encoding="utf-8")
    assert "_delete_selected_logs()" in ops
    # BoardLog の実メソッドで消す（属性捏造・直接組み立てに戻さない）
    assert "board_log.idx_path(dat_key)" in ctx
    assert "board_log.dat_path(dat_key)" in ctx
