"""ログ削除の隣接監査（2026-12-21夜）回帰。

BoardLog.idx_path 欠落の同型漏れとして、板URL表記
（http/https・末尾スラッシュ・ホスト大小）や ".dat" 有無が
一覧側とタブ／履歴／既読側で食い違うと、削除済み印・
位置記録停止・履歴除去・既読消去が完全一致で外れて
消したはずのログ／既読／位置が復活する経路を固定する。
モックで属性を捏造せず、実BoardLog・実RecentList・
実ReadState・実ミックスインを通す。
"""

import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))


def _load_contextmenus():
    saved = {k: sys.modules.get(k) for k in
             ("PySide6.QtWidgets", "openjane.dialogs",
              "openjane.contextmenus")}
    qtwidgets = types.ModuleType("PySide6.QtWidgets")
    qtwidgets.QApplication = object
    dialogs = types.ModuleType("openjane.dialogs")
    dialogs.DetachedThreadWindow = object
    dialogs.ThreadView = object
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

from openjane.config import Settings  # noqa: E402
from openjane.logcleanops import LogCleanOpsMixin  # noqa: E402
from openjane.logdeleteconfirm import (  # noqa: E402
    LogDeleteConfirmMixin, add_thread_key, discard_thread_key,
    multi_delete_summary, thread_key_in)
from openjane.loglayout import BoardLog, board_folder  # noqa: E402
from openjane.model import Board, Thread  # noqa: E402
from openjane.readstate import ReadState  # noqa: E402
from openjane.scroll_anchor import ScrollAnchor  # noqa: E402
from openjane.session import RecentList  # noqa: E402
from openjane.sessionops import SessionOpsMixin  # noqa: E402

LIST_URL = "https://greta.5ch.io/poverty/"
TAB_URL = "http://GRETA.5ch.io/poverty"
KEY = "1797854824"


def test_thread_key_helpers_absorb_variants():
    keys = set()
    add_thread_key(keys, LIST_URL, KEY)
    assert thread_key_in(keys, TAB_URL, KEY + ".dat")
    assert not thread_key_in(keys, TAB_URL, "999")
    # 旧経路が生キーだけ入れた集合でも照合側で吸収する
    legacy = {(TAB_URL, KEY + ".dat")}
    assert thread_key_in(legacy, LIST_URL, KEY)
    # 手動で開き直したら表記ゆれ含め全部外れる
    discard_thread_key(keys, TAB_URL, KEY + ".dat")
    assert keys == set()
    discard_thread_key(legacy, LIST_URL, KEY)
    assert legacy == set()


def test_recent_list_remove_and_add_absorb_variants():
    recent = RecentList()
    recent.add(TAB_URL, KEY + ".dat", "テストスレ")
    recent.add(LIST_URL, "999", "別スレ")
    # 同じスレの別表記で追加しても二重に残らない
    recent.add(LIST_URL, KEY, "テストスレ")
    assert len(recent.entries) == 2
    assert recent.remove(LIST_URL, KEY) is True
    assert [e.dat_name for e in recent.entries] == ["999"]


def test_readstate_clear_read_absorbs_variants():
    state = ReadState()
    state.mark_read(TAB_URL, KEY + ".dat", 5)
    state.set_position(TAB_URL, KEY + ".dat", 3)
    state.mark_read(LIST_URL, "999", 2)
    state.clear_read(LIST_URL, KEY)
    assert state.read_count(TAB_URL, KEY + ".dat") == 0
    assert state.position(TAB_URL, KEY + ".dat") is None
    assert state.read_count(LIST_URL, "999") == 2


def test_readstate_clear_read_keep_marks_unions_variants():
    state = ReadState()
    state.set_my_post(TAB_URL, KEY + ".dat", 3)
    state.set_marked(LIST_URL, KEY, 7)
    state.clear_read(LIST_URL, KEY, keep_marks=True)
    assert state.my_posts(LIST_URL, KEY) == [3]
    assert state.marked(LIST_URL, KEY) == [7]
    assert state.read_count(LIST_URL, KEY) == 0


class _StatusBar:
    def __init__(self):
        self.messages = []

    def showMessage(self, text):
        self.messages.append(text)


class _Window(ContextMenuMixin, LogDeleteConfirmMixin,
              SessionOpsMixin):
    """実ミックスイン＋実ストア。Qt部品だけ最小限に置く。"""

    def __init__(self, tmp_path, board, folder, close_works=True):
        self.log_dir = tmp_path / "Log"
        self.config_dir = tmp_path / "config"
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self.settings = Settings(log_delete_confirm=False)
        self._status = _StatusBar()
        self.board_registry = {board.url: board}
        self.open_boards = [board]
        self.current_board = board
        self.external_boards = types.SimpleNamespace(boards=[])
        self.read_state = ReadState()
        self.recent_closed = RecentList()
        self.recent_read = RecentList()
        self.recent_wrote = RecentList()
        self.tabs = {}
        self.locked_views = set()
        self.closed_views = []
        self._folder = folder
        self._close_works = close_works
        self._position_suppressed = set()
        self._position_dirty = False

    def statusBar(self):
        return self._status

    def board_log(self, board_url):
        return BoardLog(self._folder, board_name="ニュー速(嫌儲)",
                        board_url=board_url)

    def _sync_thread_list_row(self, thread):
        pass

    def _group_of(self, view):
        return None

    def _schedule_session_save(self, *_args):
        pass

    def _close_thread_view(self, view):
        if not self._close_works:
            return  # 閉じられなかった場合を再現
        self.closed_views.append(view)
        self.tabs = {k: v for k, v in self.tabs.items()
                     if v[1] is not view}


def _setup(tmp_path, close_works=True):
    board = Board(name="ニュー速(嫌儲)", url=LIST_URL,
                  category="雑談系２")
    folder = board_folder(tmp_path / "Log", board.category,
                          board.name, board.url)
    log = BoardLog(folder, board_name=board.name,
                   board_url=board.url)
    log.save_dat(KEY, b"dat-body", "テストスレ", 5, None)
    window = _Window(tmp_path, board, folder,
                     close_works=close_works)
    return board, log, window


def test_delete_variant_tab_history_readstate_no_resurrect(tmp_path):
    board, log, window = _setup(tmp_path)
    # タブ・履歴・既読は一覧と違う表記で持っている
    tab_thread = Thread(board_url=TAB_URL, dat_name=KEY + ".dat",
                        title="テストスレ")
    view = object()
    window.tabs = {("k", 1): (tab_thread, view)}
    window.recent_closed.add(TAB_URL, KEY + ".dat", "テストスレ")
    window.read_state.mark_read(TAB_URL, KEY + ".dat", 5)
    window.read_state.set_position(TAB_URL, KEY + ".dat", 3)

    thread = Thread(board_url=LIST_URL, dat_name=KEY,
                    title="テストスレ")
    assert window._delete_thread_log(thread) is True
    assert not log.dat_path(KEY).exists()
    assert not log.idx_path(KEY).exists()
    assert window.closed_views == [view]
    assert window.tabs == {}
    # 履歴・既読は表記ゆれ側も消えている（保存ファイルも空）
    assert window.recent_closed.entries == []
    saved = RecentList.load(
        window.config_dir / "RecentlyClosed.dat")
    assert saved.entries == []
    assert window.read_state.entries == {}
    # 削除済み印はタブ側表記でも効く（オートリロード・
    # 取得完了・セッション保存の照合が使う判定）
    assert thread_key_in(window._log_deleted_keys,
                         TAB_URL, KEY + ".dat")
    # 閉じる直前・定期保存の位置記録でも復活しない
    window._note_view_position(tab_thread, ScrollAnchor(4))
    assert window.read_state.entries == {}


def test_delete_tab_close_failure_is_reported(tmp_path):
    _board, log, window = _setup(tmp_path, close_works=False)
    tab_thread = Thread(board_url=LIST_URL, dat_name=KEY,
                        title="テストスレ")
    window.tabs = {("k", 1): (tab_thread, object())}
    thread = Thread(board_url=LIST_URL, dat_name=KEY,
                    title="テストスレ")
    assert window._delete_thread_log(thread) is True
    assert not log.dat_path(KEY).exists()
    assert any("タブ1件は閉じられませんでした" in m
               for m in window._status.messages)
    # 複数削除の最終表示にも残る
    text = multi_delete_summary(2, 2, {"failed_tabs": 1})
    assert "タブ1件は閉じられませんでした" in text


def test_delete_guard_reports_exception(tmp_path):
    # 右クリック直接経路でも例外が無反応にならない
    _board, _log, window = _setup(tmp_path)
    window.log_dir = 123  # フォルダ解決で TypeError
    thread = Thread(board_url=LIST_URL, dat_name=KEY,
                    title="テストスレ")
    assert window._delete_thread_log(thread) is False
    assert any("ログ削除で失敗しました" in m
               for m in window._status.messages)


def test_log_clean_guard_reports_exception(tmp_path):
    class _CleanWindow(LogCleanOpsMixin):
        def __init__(self):
            self.log_dir = tmp_path / "Log"
            self.log_dir.mkdir(parents=True, exist_ok=True)
            self._status = _StatusBar()

        def statusBar(self):
            return self._status

        def _clean_all_logs_action_inner(self):
            raise RuntimeError("boom")

    window = _CleanWindow()
    window.clean_all_logs_action()  # 例外を上げない
    assert any("datログ一括削除で失敗しました" in m
               and "一部削除済みの可能性" in m
               for m in window._status.messages)
    assert (tmp_path / "Log" / "crash.log").exists()


def test_deleted_key_readers_use_normalized_check():
    # 取得完了・オートリロード・セッション保存・全タブ
    # チェックが完全一致照合に戻っていないこと
    src = ROOT / "src/openjane"
    threadops = (src / "threadops.py").read_text(encoding="utf-8")
    assert threadops.count("thread_key_in(") >= 3
    assert "discard_thread_key(" in threadops
    sessionops = (src / "sessionops.py").read_text(
        encoding="utf-8")
    assert sessionops.count("thread_key_in(") >= 2
    ctx = (src / "contextmenus.py").read_text(encoding="utf-8")
    assert "thread_key_in(deleted" in ctx
