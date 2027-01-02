"""2027-01-02夕方push3件（非モーダル書き込み・検索方式・
リロード表示位置）の隣接監査で見つけた実バグの回帰テスト。

GUIはlibEGLなしで起動できないため、検索は実datで駆動し、
書き込みはQtをスタブしてミックスインを駆動し、残りは
配線の存在をソースで確かめる。
"""
import datetime
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from openjane.search import LogSearch  # noqa: E402


def _src(name):
    return (ROOT / "src" / "openjane" / name).read_text(
        encoding="utf-8")


def _board(tmp_path):
    board = tmp_path / "2ch" / "雑談系2" / "板A"
    board.mkdir(parents=True)
    return board


# --- 検索方式 -------------------------------------------------

def test_scan_finds_entity_encoded_body_and_title(tmp_path):
    board = _board(tmp_path)
    (board / "1700000000.dat").write_bytes((
        "名無し<>sage<>2026/01/01(木) ID:AAA<>"
        " &#12354;&#012356;&#12358;とa&gt;bです<>"
        "&#38988;&#21517;テスト\n").encode("cp932"))
    scan = LogSearch(tmp_path, tmp_path / "search.db", mode="scan")
    assert len(scan.instant_search("あいう")) == 1
    assert len(scan.instant_search("a>b")) == 1
    assert len(scan.instant_search("題名", scope="title")) == 1
    assert scan.search_threads("題名") == [
        ("板A", "1700000000", "題名テスト", 1)]


def test_scan_period_uses_res_date_not_dat_name(tmp_path):
    board = _board(tmp_path)
    # dat名は未来でもレス日付が2025年なら時期で当たる
    # （改名・持ち込みログ。索引方式と結果を揃える）
    (board / "1893456000.dat").write_bytes((
        "名無し<>sage<>2025/06/01(日) ID:AAA<>"
        "時期テスト本文<>題名\n").encode("cp932"))
    scan = LogSearch(tmp_path, tmp_path / "search.db", mode="scan")
    hits = scan.instant_search(
        "時期テスト",
        date_from=datetime.date(2025, 1, 1),
        date_to=datetime.date(2025, 12, 31))
    assert len(hits) == 1


def test_mode_switch_clear_all_keeps_index(tmp_path):
    board = _board(tmp_path)
    (board / "1700000000.dat").write_bytes((
        "名無し<>sage<>2026/01/01(木) ID:AAA<>"
        "本文です<>題名\n").encode("cp932"))
    searcher = LogSearch(tmp_path, tmp_path / "search.db")
    searcher.index_all()
    assert searcher.index_stats() == (1, 1)
    # 設定で走査へ切り替えた後のログ一括削除で、既存
    # search.db を空にしない（案内通り自動削除しない）
    searcher.set_mode("scan")
    searcher.clear_all()
    searcher.set_mode("index")
    assert searcher.index_stats() == (1, 1)
    # search_threads も方式引数・切替後の方式に従う
    assert searcher.search_threads("題名", mode="scan")
    searcher.set_mode("scan")
    assert searcher.search_threads("題名")


def test_scan_threads_counts_and_empty(tmp_path):
    board = _board(tmp_path)
    # 末尾改行なし2レス
    (board / "1700000000.dat").write_bytes((
        "名無し<>sage<>2026/01/01(木) ID:AAA<>本文<>題名\n"
        "名無し<>sage<>2026/01/01(木) ID:BBB<>本文<>")
        .encode("cp932"))
    (board / "1700001000.dat").write_bytes(b"")
    scan = LogSearch(tmp_path, tmp_path / "search.db", mode="scan")
    rows = scan.search_threads("題名")
    assert rows == [("板A", "1700000000", "題名", 2)]


def test_scan_stats_distinguish_no_dat(tmp_path):
    scan = LogSearch(tmp_path / "無い", tmp_path / "search.db",
                     mode="scan")
    assert scan.instant_search("何か") == []
    assert scan.last_scan_stats == (0, 0)
    board = _board(tmp_path)
    (board / "1700000000.dat").write_bytes((
        "名無し<>sage<>2026/01/01(木) ID:AAA<>本文<>題名\n")
        .encode("cp932"))
    scan = LogSearch(tmp_path, tmp_path / "search.db", mode="scan")
    assert scan.instant_search("当たらない語") == []
    assert scan.last_scan_stats == (1, 0)


def test_search_dialog_mode_refresh_and_research_wiring():
    dialog = _src("search_dialog.py")
    assert "def refresh_search_mode" in dialog
    assert "_research_after_board_load" in dialog
    assert "対象datがありません" in dialog
    assert "読めなかったdat" in dialog
    app = _src("app.py")
    assert "apply_search_mode_setting" in app
    findops = _src("findops.py")
    assert "searcher.set_mode" in findops
    assert "refresh_search_mode" in findops


# --- 非モーダル書き込み ---------------------------------------

def _load_writeops():
    names = ("PySide6", "PySide6.QtCore", "PySide6.QtWidgets",
             "openjane.dialogs", "openjane.model",
             "openjane.session", "openjane.writeops")
    saved = {k: sys.modules.get(k) for k in names}
    core = types.ModuleType("PySide6.QtCore")

    class _Qt:
        class WindowState:
            WindowMinimized = 1

    core.Qt = _Qt
    core.QTimer = object
    widgets = types.ModuleType("PySide6.QtWidgets")

    class _QDialog:
        class DialogCode:
            Accepted = 1
            Rejected = 0

    widgets.QDialog = _QDialog
    widgets.QDockWidget = object
    widgets.QMessageBox = object
    dialogs = types.ModuleType("openjane.dialogs")
    dialogs.WriteDialog = object
    model = types.ModuleType("openjane.model")
    model.Board = object
    model.Thread = object
    session = types.ModuleType("openjane.session")
    session.append_kakikomi = lambda *a, **k: None
    sys.modules["PySide6"] = types.ModuleType("PySide6")
    sys.modules["PySide6.QtCore"] = core
    sys.modules["PySide6.QtWidgets"] = widgets
    sys.modules["openjane.dialogs"] = dialogs
    sys.modules["openjane.model"] = model
    sys.modules["openjane.session"] = session
    sys.modules.pop("openjane.writeops", None)
    try:
        module = __import__("openjane.writeops",
                            fromlist=["WriteOpsMixin"])
        return module.WriteOpsMixin
    finally:
        for key, value in saved.items():
            if value is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = value


WriteOpsMixin = _load_writeops()


class _Window(WriteOpsMixin):
    def __init__(self):
        self.tabs = {}
        self.current_board = None
        self.open_boards = []
        self.settings = types.SimpleNamespace(
            follow_latest_on_update=False)
        self.loaded_threads = []
        self.loaded_boards = []
        self.messages = []

    def load_thread(self, thread, **kwargs):
        self.loaded_threads.append((thread, kwargs))

    def load_board(self, board):
        self.loaded_boards.append(board)

    def statusBar(self):
        return types.SimpleNamespace(
            showMessage=self.messages.append)


def _thread(dat="1700000000"):
    return types.SimpleNamespace(
        board_url="https://example.5ch.io/board/",
        dat_name=dat, title="スレ")


def _board_obj(url="https://example.5ch.io/board/"):
    return types.SimpleNamespace(url=url, name="板")


def test_reload_after_post_only_open_tab_in_background():
    window = _Window()
    thread = _thread()
    # 閉じたタブは復活させない
    window._reload_after_post(_board_obj(), thread)
    assert window.loaded_threads == []
    # 開いているタブだけ裏で取り直す
    window.tabs[("u", "d")] = (thread, object())
    window._reload_after_post(_board_obj(), thread)
    assert len(window.loaded_threads) == 1
    assert window.loaded_threads[0][1]["activate"] is False
    # ログ削除済みは取り直さない
    from openjane.logdeleteconfirm import add_thread_key
    window._log_deleted_keys = set()
    add_thread_key(window._log_deleted_keys,
                   thread.board_url, thread.dat_name)
    window._reload_after_post(_board_obj(), thread)
    assert len(window.loaded_threads) == 1


def test_reload_after_post_board_only_when_current():
    window = _Window()
    board = _board_obj()
    window._reload_after_post(board, None)
    assert window.loaded_boards == []
    window.current_board = board
    window._reload_after_post(board, None)
    assert window.loaded_boards == [board]


def test_direct_post_refused_while_same_dest_dialog_open():
    window = _Window()
    board, thread = _board_obj(), _thread()
    dialog = types.SimpleNamespace(
        board=board, thread=thread, _oj_draft=None,
        _oj_write_key=("write", "x"), _posting=False)
    from openjane.postguard import thread_key
    dialog._oj_dest = thread_key(board.url, thread.dat_name)
    window._open_write_dialogs = [dialog]
    window._raise_write_dialog = lambda d, **k: None
    window._resolve_draft_target = lambda draft: (
        board, thread, "")
    draft = types.SimpleNamespace(kind="reply")
    done = []
    window.post_draft_direct(
        draft, lambda ok, msg: done.append((ok, msg)))
    assert done and done[0][0] is False
    assert "同じ宛先の書き込み画面" in done[0][1]


def test_write_posting_and_refresh_helpers():
    window = _Window()
    calls = []
    dialog = types.SimpleNamespace(
        _posting=False,
        refresh_be_accounts=lambda: calls.append("be"),
        refresh_shortcuts=lambda: calls.append("key"))
    posting = types.SimpleNamespace(
        _posting=True,
        refresh_be_accounts=lambda: calls.append("ng"),
        refresh_shortcuts=lambda: calls.append("ng"))
    window._open_write_dialogs = [dialog, posting]
    window._raise_write_dialog = lambda d, **k: None
    assert window.write_posting_in_progress() is True
    window.refresh_open_write_dialogs()
    assert calls == ["be", "key"]  # 送信中は触らない


def test_write_adjacent_wiring():
    editor = _src("draft_editor.py")
    assert "_sync_write_dialog_lock" in editor
    assert "アンカーはそちらへ入れました" in editor
    profile = _src("profileops.py")
    # 送信中確認と画面閉鎖は起動（startDetached）より前
    assert profile.index("write_posting_in_progress") < \
        profile.index("startDetached")
    assert profile.index("close_write_dialogs_for_exit") < \
        profile.index("startDetached")
    auth = _src("authviewops.py")
    assert "parent = self" in auth
    assert "dialog.parent() is not parent" not in auth
    write = _src("write_dialog.py")
    assert "_clear_be_cookies_if_idle" in write
    assert "parent=self.window" in write
    # Samba再確認はロック取得後のジョブ内
    job = write[write.index("_final_job = job"):]
    assert "Samba待ち中です" in job
    assert "note_posted" in job
    assert "def refresh_be_accounts" in write
    assert "def refresh_shortcuts" in write


# --- リロード表示位置 -----------------------------------------

def test_scroll_retry_chain_and_deliberate_move_wiring():
    dialogs = _src("dialogs.py")
    # 再試行チェーン・通知予約は世代印で1本に畳む
    assert "_pending_scroll_retry_scheduled" in dialogs
    assert "_pending_scroll_apply_scheduled" in dialogs
    schedule = dialogs[dialogs.index(
        "def _schedule_pending_scroll_anchor_apply"):]
    schedule = schedule[:schedule.index(
        "def _on_scroll_range_changed")]
    assert "_pending_scroll_apply_scheduled" in schedule
    # ドラッグ選択オートスクロール・カーソルキー移動でも
    # 保留を取り消す
    mouse = dialogs[dialogs.index("def mouseMoveEvent"):]
    mouse = mouse[:mouse.index("def select_all_body")]
    assert "cancel_pending_scroll_anchor" in mouse
    key = dialogs[dialogs.index("def keyPressEvent"):]
    key = key[:key.index("class ExternalBoardDialog")]
    assert key.count("cancel_pending_scroll_anchor") >= 3
