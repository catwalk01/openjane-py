"""起動時復元・閲覧位置ジャンプのテスト。

GUIはこのVMで起動できない（libEGLなし）ため、保存形式・位置の
解決は純粋ロジックで、配線はソース検査で確認する。
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"
sys.path.insert(0, str(ROOT / "src"))

from openjane.config import Settings  # noqa: E402
from openjane.readstate import (  # noqa: E402
    ReadState, clamp_position, sanitize_position)
from openjane.session import Session  # noqa: E402

BOARD = "https://hayabusa9.5ch.io/news4vip/"
BOARD2 = "https://eagle.5ch.io/livejupiter/"


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def test_session_roundtrip_boards_tabs_active(tmp_path):
    session = Session(
        board_url=BOARD2, board_name="実況",
        boards=[{"url": BOARD, "name": "VIP"},
                {"url": BOARD2, "name": "実況"}],
        active_board=1,
        tabs=[{"board_url": BOARD, "dat_name": "1700000000",
               "title": "A", "group": 0},
              {"board_url": BOARD, "dat_name": "1700000000",
               "title": "A重複", "group": 1},
              {"board_url": BOARD2, "dat_name": "1700000001",
               "title": "B", "group": -1}],
        active_tabs=[0, 1], active_group=1, active_tab=1)
    session.save(tmp_path / "session.dat")
    loaded = Session.load(tmp_path / "session.dat")
    assert [b["url"] for b in loaded.boards] == [BOARD, BOARD2]
    assert loaded.active_board == 1
    # 重複タブ・分割・分離の区別が保たれる
    assert [t["group"] for t in loaded.tabs] == [0, 1, -1]
    assert loaded.active_tabs == [0, 1]
    assert loaded.active_group == 1
    assert loaded.active_tab == 1
    assert loaded.skipped == 0


def test_session_legacy_format_and_broken_entries(tmp_path):
    path = tmp_path / "session.dat"
    # 旧形式（board_url + tabs + active_tab のみ）
    path.write_text(json.dumps({
        "board_url": BOARD, "board_name": "VIP",
        "tabs": [{"board_url": BOARD, "dat_name": "1700000000",
                  "title": "旧"}],
        "active_tab": 0}), encoding="utf-8")
    loaded = Session.load(path)
    assert loaded.boards == [{"url": BOARD, "name": "VIP"}]
    assert loaded.active_board == 0
    assert loaded.tabs[0]["group"] == 0
    assert loaded.active_tabs == [0]

    # 壊れた項目は捨てて数え、範囲外の選択中は寄せる
    path.write_text(json.dumps({
        "boards": [{"url": BOARD, "name": "VIP"}, {"url": ""},
                   "junk", {"url": BOARD, "name": "重複"}],
        "active_board": 99,
        "tabs": [{"board_url": BOARD, "dat_name": "1",
                  "title": "A", "group": 5},
                 {"board_url": "", "dat_name": "2"},
                 {"dat_name": "3"}],
        "active_tabs": [99, "x"], "active_group": 7}),
        encoding="utf-8")
    loaded = Session.load(path)
    assert [b["url"] for b in loaded.boards] == [BOARD]
    assert loaded.active_board == 0
    assert len(loaded.tabs) == 1
    assert loaded.tabs[0]["group"] == 0
    assert loaded.active_tabs == [0, -1]
    assert loaded.active_group == 0
    assert loaded.skipped == 4

    # ファイル自体が壊れていても落ちない
    path.write_text("{broken", encoding="utf-8")
    assert Session.load(path).tabs == []
    path.write_text("[1,2]", encoding="utf-8")
    assert Session.load(path).boards == []


def test_view_position_roundtrip_and_mark_read_keeps_it(tmp_path):
    state = ReadState()
    assert state.set_position(BOARD, "1700000000", 123,
                              offset=45.6, pixel=9000, h_pixel=12)
    # 同じ位置なら変わらない（保存デバウンスの材料）
    assert not state.set_position(BOARD, "1700000000", 123,
                                  offset=46, pixel=9000, h_pixel=12)
    state.mark_read(BOARD, "1700000000", 200)
    pos = state.position(BOARD, "1700000000")
    assert pos["number"] == 123 and pos["offset"] == 46
    assert state.read_count(BOARD, "1700000000") == 200
    state.save(tmp_path / "readstate.json")
    loaded = ReadState.load(tmp_path / "readstate.json")
    assert loaded.position(BOARD, "1700000000")["number"] == 123
    # 未読として閉じる／ログ削除では位置も消える
    loaded.clear_read(BOARD, "1700000000")
    assert loaded.position(BOARD, "1700000000") is None
    assert loaded.read_count(BOARD, "1700000000") == 0


def test_position_sanitize_and_clamp():
    assert sanitize_position(None) is None
    assert sanitize_position("junk") is None
    # 先頭と区別が付かないものは持たない
    assert sanitize_position({"number": None, "pixel": 0}) is None
    assert sanitize_position({"number": 0, "pixel": 0}) is None
    # 末尾固定は番号なしでも持てる
    pos = sanitize_position({"number": None, "bottom": True})
    assert pos["bottom"] is True
    # 壊れた値は寄せる
    pos = sanitize_position({"number": "12", "offset": "x",
                             "pixel": -5, "bottom": "yes"})
    assert pos is None  # 番号なし・末尾でない・pixel0
    pos = sanitize_position({"number": 12, "offset": 10 ** 9,
                             "pixel": 10 ** 12})
    assert pos["offset"] == 100000
    assert pos["pixel"] == 100_000_000

    # レス減少時は最後のレスへ寄せて理由を返す
    clamped, note = clamp_position({"number": 500}, 200)
    assert clamped["number"] == 200 and clamped["offset"] == 0
    assert "500" in note and "200" in note
    # レスが無い（DAT落ち等）は保留
    kept, note = clamp_position({"number": 500}, 0)
    assert kept["number"] == 500 and note
    assert clamp_position({"number": 10}, 200) == ({"number": 10}, "")
    assert clamp_position(None, 200) == (None, "")


def test_readstate_load_broken(tmp_path):
    path = tmp_path / "readstate.json"
    path.write_text("{broken", encoding="utf-8")
    assert ReadState.load(path).entries == {}
    path.write_text(json.dumps({
        f"{BOARD}|1": {"read": "x", "pos": {"number": 5}},
        "junk": 42,
        f"{BOARD}|2": {"read": 10, "opened": 1,
                       "pos": {"number": None, "pixel": 0}},
    }), encoding="utf-8")
    loaded = ReadState.load(path)
    assert loaded.read_count(BOARD, "1") == 0
    assert loaded.position(BOARD, "1")["number"] == 5
    assert loaded.position(BOARD, "2") is None


def test_restore_settings_defaults_and_sanitize(tmp_path):
    path = tmp_path / "config.json"
    assert Settings().restore_session is True
    assert Settings().restore_view_position is True
    Settings(restore_session=False,
             restore_view_position=False).save(path)
    loaded = Settings.load(path)
    assert loaded.restore_session is False
    assert loaded.restore_view_position is False
    # 手編集の文字列等では勝手にオフにならない
    path.write_text(json.dumps({"restore_session": "off",
                                "restore_view_position": 0}),
                    encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.restore_session is True
    assert loaded.restore_view_position is True


def test_restore_wiring():
    app = _src("app.py")
    ops = _src("sessionops.py")
    threadops = _src("threadops.py")
    dialogs = _src("dialogs.py")
    settings = _src("settings_dialog.py")
    # 設定項目（基本→一般）と保存
    assert "restore_position_check" in settings
    assert "前回見ていたレス位置へジャンプ" in settings
    assert "settings.restore_view_position" in settings
    # 起動時: 初期化してから復元。オフなら開かない
    assert app.index("_init_session_restore()") < \
        app.index("_restore_session()")
    assert "if not self.settings.restore_session:" in ops
    # 終了時だけでなく定期＋デバウンスで保存（クラッシュ対策）
    assert "_session_autosave_timer.start(5000)" in ops
    assert "_schedule_session_save" in threadops
    assert "_capture_all_view_positions()" in app
    assert "_save_session_state(force=True)" in app
    # 閲覧位置の記録はスクロール確定時（ビュー側通知）
    assert "on_scroll_position" in dialogs
    assert "view.on_scroll_position" in threadops
    # 新規タブだけ仕込み、描画で当てる。最新追従が優先
    assert "_arm_view_position_restore(thread, view)" in threadops
    render = threadops[threadops.index("def render_thread_tab"):]
    assert "_take_view_position_restore" in render
    assert render.index("if scroll_to_latest:") < \
        render.index("_take_view_position_restore")
    assert "_cancel_view_position_restore(view)" in render
    # 明示ジャンプ（検索・アンカー）が復元より優先
    assert "_cancel_view_position_restore(view)" in app
    assert "_cancel_view_position_restore" in _src("findops.py")
    # 取得完了で選択中タブを奪わない
    assert "activate: bool = True" in threadops
    assert "self.open_tab(thread, activate=False)" in render
    # 保留中の当て直し先をcaptureで上書きしない
    # （非表示タブ・表示直後の再描画とも）
    capture = dialogs[dialogs.index("def capture_scroll_anchor"):]
    assert "if pending is not None:" in capture[:800]
    # 分割復元は現在タブを勝手に移さない
    assert "move_current=False" in ops
    assert "move_current: bool = True" in _src("windowops.py")


def test_position_priority_logic():
    """_saved/_take の優先順位を純粋に近い形で確認する。"""
    from openjane.model import Thread
    from openjane.scroll_anchor import ScrollAnchor
    from openjane.sessionops import SessionOpsMixin

    class Fake:
        pass

    fake = Fake()
    fake.settings = Settings()
    fake.read_state = ReadState()
    fake.tabs = {}
    thread = Thread(board_url=BOARD, dat_name="1700000000",
                    title="A", res_count=200)
    # 位置も既読も無ければ飛ばない
    anchor, _ = SessionOpsMixin._saved_view_anchor(fake, thread)
    assert anchor is None
    # 既読だけなら最後に読んだレスへ
    fake.read_state.mark_read(BOARD, "1700000000", 150)
    anchor, _ = SessionOpsMixin._saved_view_anchor(fake, thread)
    assert anchor.number == 150
    # 閲覧位置があればそちらが優先
    fake.read_state.set_position(BOARD, "1700000000", 42, offset=10)
    anchor, _ = SessionOpsMixin._saved_view_anchor(fake, thread)
    assert anchor.number == 42 and anchor.offset == 10
    # 設定オフなら飛ばない
    fake.settings.restore_view_position = False
    anchor, _ = SessionOpsMixin._saved_view_anchor(fake, thread)
    assert anchor is None
    fake.settings.restore_view_position = True

    class View:
        pass

    view = View()
    # 抽出中は当てず保留
    view._restore_position_pending = ScrollAnchor(42, 10.0)
    anchor, note = SessionOpsMixin._take_view_position_restore(
        fake, view, thread, filtered=True)
    assert anchor is None
    assert view._restore_position_pending is not None
    # レス減少時は最後へ寄せて理由
    view._restore_position_pending = ScrollAnchor(500, 10.0)
    anchor, note = SessionOpsMixin._take_view_position_restore(
        fake, view, thread)
    assert anchor.number == 200 and "500" in note
    assert view._restore_position_pending is None
    # 末尾を見ていた後に新着が来たら前回のレスから
    view._restore_position_pending = ScrollAnchor(
        180, 0.0, bottom=True)
    anchor, note = SessionOpsMixin._take_view_position_restore(
        fake, view, thread)
    assert anchor.number == 180 and not anchor.bottom
    assert "新着20件" in note
    # 新着が無ければ末尾のまま
    view._restore_position_pending = ScrollAnchor(
        200, 0.0, bottom=True)
    anchor, note = SessionOpsMixin._take_view_position_restore(
        fake, view, thread)
    assert anchor.bottom and note == ""
