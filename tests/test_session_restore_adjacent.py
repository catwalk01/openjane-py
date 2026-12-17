"""起動時復元・閲覧位置の隣接経路の回帰テスト（2026-12-17点検分）。

GUIはこのVMで起動できない（libEGLなし）ため、純粋ロジックは
フェイクで、配線はソース検査で確認する。
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"
sys.path.insert(0, str(ROOT / "src"))

from openjane.config import Settings, save_with_backup  # noqa: E402
from openjane.model import Board, Thread  # noqa: E402
from openjane.readstate import ReadState  # noqa: E402
from openjane.scroll_anchor import ScrollAnchor  # noqa: E402
from openjane.session import RecentList, Session  # noqa: E402
from openjane.sessionops import SessionOpsMixin  # noqa: E402

BOARD = "https://hayabusa9.5ch.io/news4vip/"


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


class FakeView:
    def __init__(self, visible=True, anchor=None):
        self._visible = visible
        self._anchor = anchor
        self._restore_position_pending = None
        self._pending_scroll_anchor = None
        self._scroll_snapshot = None
        self._font_rerender_pending = False

    def isVisible(self):  # noqa: N802 - Qt名に合わせる
        return self._visible

    def capture_scroll_anchor(self):
        return self._anchor


class FakeGroup:
    def __init__(self, current=None):
        self._current = current

    def currentWidget(self):  # noqa: N802
        return self._current


def _fake(tabs=None, current=None):
    fake = SessionOpsMixin.__new__(SessionOpsMixin)
    fake.settings = Settings()
    fake.read_state = ReadState()
    fake.tabs = tabs or {}
    fake.active_group = FakeGroup(current)
    fake._position_dirty = False
    fake._schedule_session_save = lambda delay=1000: None
    return fake


def test_board_category_roundtrip_and_legacy(tmp_path):
    session = Session(boards=[
        {"url": BOARD, "name": "VIP", "category": "ニュース"},
        {"url": "https://example.invalid/b/", "name": "外部"}],
        active_board=0)
    session.save(tmp_path / "session.dat")
    loaded = Session.load(tmp_path / "session.dat")
    # カテゴリはログフォルダ決定に使うので落とさない
    assert loaded.boards[0]["category"] == "ニュース"
    assert "category" not in loaded.boards[1]
    # 壊れたカテゴリ型は捨てる（板自体は残す）
    path = tmp_path / "session.dat"
    path.write_text(json.dumps({"boards": [
        {"url": BOARD, "name": "VIP", "category": 42}]}),
        encoding="utf-8")
    assert Session.load(path).boards == [
        {"url": BOARD, "name": "VIP"}]


def test_broken_session_file_reports_skipped(tmp_path):
    path = tmp_path / "session.dat"
    path.write_text("{broken", encoding="utf-8")
    loaded = Session.load(path)
    assert loaded.tabs == [] and loaded.skipped == 1
    path.write_text("[1,2]", encoding="utf-8")
    assert Session.load(path).skipped == 1


def test_recent_list_broken_entries_do_not_crash(tmp_path):
    path = tmp_path / "RecentlyClosed.dat"
    path.write_text(json.dumps([
        {"board_url": BOARD, "dat_name": "1", "title": "A",
         "when": 10},
        "junk", {"board_url": "", "dat_name": "2"},
        {"board_url": BOARD, "dat_name": "3", "title": 42,
         "when": "x"}]), encoding="utf-8")
    loaded = RecentList.load(path)
    assert [e.dat_name for e in loaded.entries] == ["1", "3"]
    assert loaded.entries[1].title == ""
    assert loaded.entries[1].when == 0
    path.write_text('{"not": "list"}', encoding="utf-8")
    assert RecentList.load(path).entries == []


def test_atomic_saves_leave_no_tmp(tmp_path):
    path = tmp_path / "session.dat"
    save_with_backup(path, "{}")
    save_with_backup(path, '{"a": 1}')
    assert path.read_text(encoding="utf-8") == '{"a": 1}'
    assert Path(f"{path}.bak").read_text(encoding="utf-8") == "{}"
    assert not Path(f"{path}.tmp").exists()

    state = ReadState()
    state.set_position(BOARD, "1", 42)
    state.save(tmp_path / "readstate.json")
    assert not (tmp_path / "readstate.json.tmp").exists()
    loaded = ReadState.load(tmp_path / "readstate.json")
    assert loaded.position(BOARD, "1")["number"] == 42


def test_no_info_anchor_does_not_clear_saved_position():
    fake = _fake()
    thread = Thread(board_url=BOARD, dat_name="1", title="A")
    fake.read_state.set_position(BOARD, "1", 42)
    # DAT落ち理由表示・取得中の「位置情報なし」で消さない
    fake._note_view_position(thread, ScrollAnchor(None, 0.0, 0, 0))
    assert fake.read_state.position(BOARD, "1")["number"] == 42
    # ピクセルだけの位置（番号アンカー無しスキン）は記録する
    fake._note_view_position(
        thread, ScrollAnchor(None, 0.0, 9000, 0))
    assert fake.read_state.position(BOARD, "1")["pixel"] == 9000


def test_capture_targets_prefer_current_over_hidden_duplicate():
    thread_a = Thread(board_url=BOARD, dat_name="1", title="A")
    thread_dup = Thread(board_url=BOARD, dat_name="1", title="A")
    thread_b = Thread(board_url=BOARD, dat_name="2", title="B")
    hidden = FakeView(visible=False,
                      anchor=ScrollAnchor(10, 0.0))
    current = FakeView(visible=True,
                       anchor=ScrollAnchor(100, 0.0))
    other = FakeView(visible=False)
    other._scroll_snapshot = ScrollAnchor(5, 0.0)
    # 非表示の重複タブが辞書の後ろにあっても勝たない
    tabs = {(BOARD, "1"): (thread_a, current),
            (BOARD, "1", 99): (thread_dup, hidden),
            (BOARD, "2"): (thread_b, other)}
    fake = _fake(tabs=tabs, current=current)
    targets = fake._position_capture_targets()
    assert [v for _t, v in targets].count(current) == 1
    assert hidden not in [v for _t, v in targets]
    fake._capture_all_view_positions()
    assert fake.read_state.position(BOARD, "1")["number"] == 100
    assert fake.read_state.position(BOARD, "2")["number"] == 5


def test_take_restore_holds_when_no_res_yet():
    fake = _fake()
    thread = Thread(board_url=BOARD, dat_name="1", title="A",
                    res_count=0)
    view = FakeView()
    view._restore_position_pending = ScrollAnchor(42, 0.0)
    anchor, note = fake._take_view_position_restore(view, thread)
    assert anchor is None and note == ""
    # 消費されず、レスが戻った描画で当てられる
    assert view._restore_position_pending.number == 42
    thread.res_count = 100
    anchor, _note = fake._take_view_position_restore(view, thread)
    assert anchor.number == 42
    assert view._restore_position_pending is None


def test_duplicate_source_and_inherit_by_key():
    existing = Thread(board_url=BOARD, dat_name="1", title="A",
                      res_count=100)
    existing_view = FakeView(visible=True,
                             anchor=ScrollAnchor(77, 3.0))
    tabs = {(BOARD, "1"): (existing, existing_view)}
    fake = _fake(tabs=tabs, current=existing_view)
    # 一覧・復元からの別オブジェクトでも元タブを見つける
    fresh = Thread(board_url=BOARD, dat_name="1", title="")
    assert fake._duplicate_source_thread(fresh) is existing
    new_view = FakeView()
    fake._inherit_view_position(fresh, new_view)
    assert new_view._restore_position_pending.number == 77


def test_sync_duplicate_tabs_after_fetch():
    main = Thread(board_url=BOARD, dat_name="1", title="A",
                  res_list=["r"], res_count=100)
    dup = Thread(board_url=BOARD, dat_name="1", title="")
    dup_view = FakeView()
    tabs = {(BOARD, "1"): (main, FakeView()),
            (BOARD, "1", 99): (dup, dup_view)}
    fake = _fake(tabs=tabs)
    rendered = []
    fake.render_thread_tab = rendered.append
    fake._sync_duplicate_thread_tabs(main)
    assert dup.res_count == 100 and dup.title == "A"
    assert rendered == [dup]
    # 描画失敗でも例外を伝播させず表示時再描画へ回す
    def boom(_thread):
        raise RuntimeError("x")
    fake.render_thread_tab = boom
    fake._sync_duplicate_thread_tabs(main)
    assert dup_view._font_rerender_pending is True


def test_build_session_keeps_board_category():
    fake = _fake()
    fake.open_boards = [Board(name="VIP", url=BOARD,
                              category="ニュース")]
    fake.board_tabs = None
    fake.current_board = fake.open_boards[0]
    fake.thread_tabs = None
    fake.thread_tabs_b = None
    session = fake._build_session()
    assert session.boards == [
        {"url": BOARD, "name": "VIP", "category": "ニュース"}]


def test_adjacent_wiring():
    ops = _src("sessionops.py")
    dialogs = _src("dialogs.py")
    threadops = _src("threadops.py")
    contextmenus = _src("contextmenus.py")
    # 板復元は登録済みBoardをカテゴリ無しで上書きしない
    assert "self.board_registry.get(item[\"url\"])" in ops
    assert "category=item.get(\"category\", \"\")" in ops
    # 取得完了・理由表示・過去ログで重複タブへ同期する
    assert threadops.count("_sync_duplicate_thread_tabs(thread)") >= 4
    # 重複タブ作成時に既存タブの内容を引き継ぐ
    assert "_duplicate_source_thread(thread)" in contextmenus
    # 保留中アンカーは表示直後の再描画captureでも上書きしない
    capture = dialogs[dialogs.index("def capture_scroll_anchor"):]
    assert "if pending is not None:" in capture[:600]
    # 手動スクロール・Endで保留中の位置復元を取り消す
    cancel = dialogs[dialogs.index(
        "def cancel_pending_scroll_anchor"):]
    assert "_restore_position_pending = None" in cancel[:1200]
    assert "_res_anchor_positions()" in cancel[:1200]
