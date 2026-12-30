"""再起動後に閲覧位置へ戻らない経路の回帰テスト（2026-12-30）。"""
import json
from pathlib import Path
from types import SimpleNamespace

from openjane.readstate import ReadState
from openjane.scroll_anchor import ScrollAnchor
from openjane.sessionops import SessionOpsMixin

ROOT = Path(__file__).resolve().parents[1]


def test_readstate_key_normalizes_board_url_variants(tmp_path):
    state = ReadState()
    state.mark_read("https://www.Example.com/board/", "123.dat", 50)
    state.set_position("http://example.com/board", "123", 30)
    assert state.read_count("http://example.com/board/", "123") == 50
    assert state.position(
        "https://example.com/board", "123.dat")["number"] == 30
    assert len(state.entries) == 1


def test_readstate_load_merges_variant_keys(tmp_path):
    path = tmp_path / "readstate.json"
    path.write_text(json.dumps({
        "https://example.com/board/|123.dat": {
            "read": 80, "opened": 100,
            "pos": {"number": 40, "offset": 0, "pixel": 0,
                    "h_pixel": 0, "bottom": False}},
        "http://www.example.com/board|123": {
            "read": 60, "opened": 200,
            "pos": {"number": 55, "offset": 0, "pixel": 0,
                    "h_pixel": 0, "bottom": False},
            "marked": [7]},
    }), encoding="utf-8")
    loaded = ReadState.load(path)
    assert len(loaded.entries) == 1
    assert loaded.read_count("https://example.com/board", "123") == 80
    # 位置は新しく開いた方
    assert loaded.position(
        "https://example.com/board", "123")["number"] == 55
    assert loaded.marked("https://example.com/board", "123") == [7]


class _View:
    def __init__(self, visible=True, user_at=0.0, filtered=False):
        self._visible = visible
        self._position_user_at = user_at
        self._render_filtered = filtered

    def isVisible(self):
        return self._visible


def _host(tabs, current=None):
    host = SessionOpsMixin.__new__(SessionOpsMixin)
    host.tabs = tabs
    host.active_group = SimpleNamespace(
        currentWidget=lambda: current)
    host._view_extract_state = lambda view: None
    return host


def test_duplicate_representative_is_last_scrolled_side():
    thread = SimpleNamespace(
        board_url="https://e/b/", dat_name="1")
    active = _View(user_at=10.0)
    detached = _View(user_at=20.0)  # 分離窓側を最後に読んだ
    host = _host({1: (thread, active), 2: (thread, detached)},
                 current=active)
    targets = host._position_capture_targets()
    assert targets == [(thread, detached)]


def test_filtered_view_not_position_target():
    thread = SimpleNamespace(
        board_url="https://e/b/", dat_name="1")
    filtered = _View(filtered=True)
    host = _host({1: (thread, filtered)}, current=filtered)
    assert host._position_capture_targets() == []
    assert host._view_position_filtered(filtered) is True


def test_note_from_filtered_view_does_not_record():
    host = _host({})
    host.read_state = ReadState()
    host._position_suppressed = set()
    host._position_dirty = False
    host._schedule_session_save = lambda delay=1000: None
    thread = SimpleNamespace(
        board_url="https://e/b/", dat_name="1", res_count=100)
    host._note_view_position_from_view(
        thread, _View(filtered=True), ScrollAnchor(99, bottom=True))
    assert host.read_state.position("https://e/b/", "1") is None
    host._note_view_position_from_view(
        thread, _View(), ScrollAnchor(30))
    assert host.read_state.position(
        "https://e/b/", "1")["number"] == 30


def test_hidden_follow_latest_and_settle_guards_present():
    threadops = (ROOT / "src/openjane/threadops.py").read_text(
        encoding="utf-8")
    assert "if scroll_to_latest and not view.isVisible():" in threadops
    assert "view._render_filtered = filtered" in threadops
    dialogs = (ROOT / "src/openjane/dialogs.py").read_text(
        encoding="utf-8")
    # セトル最終タイマーまで保留を消さない
    assert "and not anchor.bottom and final:" in dialogs
    # 検索中央寄せを bottom 記録に化けさせない
    assert "centered is None" in dialogs
