"""過去ログ取得は手動選択時のみ＋一覧反映＋軽量化。"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.config import Settings
from openjane.model import Board, Res, Thread
from openjane.pastfetchops import PastFetchOpsMixin

ROOT = Path(__file__).resolve().parents[1] / "src" / "openjane"
BOARD = "https://bbs.jpnkn.com/hololiveneet/"


class _Bar:
    def __init__(self):
        self.messages = []

    def showMessage(self, message):
        self.messages.append(message)


class _Window(PastFetchOpsMixin):
    def __init__(self, tmp_path):
        self.settings = Settings()
        self.tabs = {}
        self.root = tmp_path
        self._bar = _Bar()
        self.current_board = Board(
            name="hololive", url=BOARD, category="外部板")
        self.invalidated = []
        self.ensured = []

    def statusBar(self):
        return self._bar

    def log_path(self, thread):
        return self.root / f"{thread.dat_name}.dat"

    def _invalidate_past_cache(self, board_url="", database=True):
        self.invalidated.append((board_url, database))
        return ""

    def _ensure_past_logs(self, board):
        self.ensured.append(board.url)
        return ""


def _state(fetched=1, existing=0):
    start = Thread(board_url=BOARD, dat_name="2000", title="x")
    return {"fetched": fetched, "existing": existing,
            "start": start, "board_urls": {BOARD}}


def test_old_auto_setting_is_forced_off(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(
        {"past_thread_auto_fetch": True}), encoding="utf-8")
    assert Settings.load(path).past_thread_auto_fetch is False


def test_no_auto_entry_points_remain():
    for name in ("threadops.py", "app.py", "settings_dialog.py",
                 "pastfetchops.py"):
        source = (ROOT / name).read_text(encoding="utf-8")
        assert "maybe_auto_past_fetch" not in source, name
        assert "_past_fetch_sync_settings" not in source, name
    settings = (ROOT / "settings_dialog.py").read_text(
        encoding="utf-8")
    assert "past_fetch_auto_check" not in settings
    assert "スレを開いたら前スレをたどって" not in settings


def test_manual_false_never_starts(tmp_path):
    window = _Window(tmp_path)
    thread = Thread(
        board_url=BOARD, dat_name="2000", title="hololive 10",
        res_list=[Res(number=1, name="名無し", mail="",
                      date_id="", body="前スレ", title="")])
    assert window.start_past_fetch(thread, manual=False) is False
    assert getattr(window, "_past_fetch_state", None) is None


def test_finish_refreshes_displayed_list(tmp_path):
    window = _Window(tmp_path)
    window.settings.show_past_logs_in_list = True
    note = window._past_fetch_refresh_list(_state())
    assert note == "スレ一覧へ反映しました"
    assert window.invalidated == [(BOARD, False)]
    assert window.ensured == [BOARD]


def test_finish_explains_when_past_display_off(tmp_path):
    window = _Window(tmp_path)
    window.settings.show_past_logs_in_list = False
    note = window._past_fetch_refresh_list(_state())
    assert "過去ログ表示がオフ" in note
    assert "スレ一覧に過去ログも表示する" in note
    # 表示オフでもキャッシュは捨て、次に開いたとき出るようにする
    assert window.invalidated == [(BOARD, False)]
    assert window.ensured == []


def test_dat_head_counts_without_full_parse(tmp_path):
    window = _Window(tmp_path)
    window.settings.past_thread_search_res = 2
    lines = []
    for i in range(1, 1001):
        title = "hololive 9" if i == 1 else ""
        lines.append(
            f"名無し<><>2026/01/01<> 本文{i} <>{title}\n")
    raw = "".join(lines).encode("cp932")
    head, count = window._past_fetch_dat_head(raw)
    assert count == 1000
    assert [r.number for r in head] == [1, 2]
    assert head[0].title == "hololive 9"


def test_existing_count_uses_idx_not_full_parse(tmp_path):
    window = _Window(tmp_path)
    (tmp_path / "1000.dat").write_bytes(b"x\n")
    (tmp_path / "1000.idx").write_bytes(
        "題\r\n\r\n999\r\n".encode("cp932"))
    thread = Thread(board_url=BOARD, dat_name="1000")
    assert window._past_fetch_existing_count(thread) == 999


def test_known_board_url_same_board_skips_resolver(tmp_path):
    window = _Window(tmp_path)
    calls = []
    window._res_url_board_url = lambda target: calls.append(
        target.board_url) or target.board_url
    thread = Thread(board_url="http://bbs.jpnkn.com/hololiveneet/",
                    dat_name="1000")
    assert window._past_fetch_known_board_url(
        thread, BOARD) == BOARD
    assert calls == []
    # 別板は一度だけ解決して覚える
    other = Thread(board_url="https://example.com/other/",
                   dat_name="1000")
    window._past_fetch_known_board_url(other, BOARD)
    window._past_fetch_known_board_url(other, BOARD)
    assert len(calls) == 1


def test_incremental_refresh_during_fetch_no_invalidate(tmp_path):
    window = _Window(tmp_path)
    window.settings.show_past_logs_in_list = True
    state = _state(fetched=3)
    state["last_refresh_at"] = 0.0
    window._past_fetch_maybe_refresh_list(state)
    # 取得中はキャッシュを捨てず、表示中一覧だけ詰め直す
    assert window.invalidated == []
    assert window.ensured == [BOARD]
    # 数秒以内の連続取得では間引く
    window._past_fetch_maybe_refresh_list(state)
    assert window.ensured == [BOARD]


def test_incremental_refresh_skips_when_scanning_or_off(tmp_path):
    window = _Window(tmp_path)
    window.settings.show_past_logs_in_list = True
    window._past_scan_pending = lambda board: True
    state = _state(fetched=1)
    state["last_refresh_at"] = 0.0
    window._past_fetch_maybe_refresh_list(state)
    assert window.ensured == []
    # 走査中スキップでは間引き時刻を進めない（次で反映）
    assert state["last_refresh_at"] == 0.0
    window._past_scan_pending = lambda board: False
    window.settings.show_past_logs_in_list = False
    window._past_fetch_maybe_refresh_list(state)
    assert window.ensured == []
    assert state["last_refresh_at"] == 0.0


def test_finish_existing_only_also_invalidates(tmp_path):
    window = _Window(tmp_path)
    window.settings.show_past_logs_in_list = True
    note = window._past_fetch_refresh_list(
        _state(fetched=0, existing=5))
    assert note == "スレ一覧へ反映しました"
    assert window.invalidated == [(BOARD, False)]


def test_finish_note_says_loading_while_scan_pending(tmp_path):
    window = _Window(tmp_path)
    window.settings.show_past_logs_in_list = True
    window._past_scan_pending = lambda board: True
    note = window._past_fetch_refresh_list(_state())
    assert "読み込み中" in note
    assert "反映しました" not in note


def test_save_during_past_scan_is_not_lost(tmp_path, monkeypatch):
    """走査中に保存したdatが古い走査結果で消えない。"""
    from types import SimpleNamespace

    from openjane.loglayout import BoardLog
    from openjane.pastlog import PastLogOpsMixin

    folder = tmp_path / "board"
    folder.mkdir()
    log = BoardLog(folder, board_name="板", board_url=BOARD)
    raw_old = "名無し<><>2026/01/01<> 本文 <>古い\n".encode("cp932")
    log.save_dat("1700000000", raw_old, "古い", 1, None)

    captured = []

    def fake_run_async(parent, fn, callback, on_error=None,
                       on_progress=None):
        captured.append((fn, callback))
        return SimpleNamespace(set=lambda: None)

    monkeypatch.setattr(
        "openjane.asyncutil.run_async_cancellable", fake_run_async)

    class _PastWindow(PastLogOpsMixin):
        ng_filter = SimpleNamespace(rules=[])

        def __init__(self):
            self.log_dir = tmp_path
            self.settings = SimpleNamespace(
                log_dir_path="", show_past_logs_in_list=True)
            self.messages = []

        def board_log(self, url):
            return BoardLog(folder, board_name="板",
                            board_url=url)

        def statusBar(self):
            return SimpleNamespace(
                showMessage=self.messages.append)

    window = _PastWindow()
    board = Board(name="板", url=BOARD, category="外部板")
    window.current_board = board
    ready = []
    assert window._request_past_threads(
        board, on_ready=ready.append) is None
    fn, callback = captured[-1]
    result = fn(lambda value: None, lambda: False)
    # 走査結果が出る前に新しいdatを保存する（過去ログ取得）
    raw_new = "名無し<><>2026/01/02<> 本文 <>新しい\n".encode(
        "cp932")
    window._save_dat_and_record(
        Thread(board_url=BOARD, dat_name="1800000000"),
        raw_new, "新しい", 1, None)
    callback(result)
    # 古い結果は一度届くが、読み直しが走って新しい分も届く
    assert [t.dat_name for t in ready[0]] == ["1700000000"]
    assert len(captured) == 2
    fn, callback = captured[-1]
    callback(fn(lambda value: None, lambda: False))
    assert [t.dat_name for t in ready[-1]] == [
        "1800000000", "1700000000"]
