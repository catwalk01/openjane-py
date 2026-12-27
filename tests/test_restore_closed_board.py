"""閉じた板タブの履歴と空き領域中クリック復元のテスト。"""

import ast
import json
import sys
import textwrap
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.model import Board
from openjane.session import (RecentBoardEntry, RecentBoardList,
                              board_identity)

ROOT = Path(__file__).resolve().parents[1]


def test_recent_board_list_roundtrip_and_dedupe(tmp_path):
    recent = RecentBoardList()
    recent.add("https://example.test/news/", "ニュース", "実況")
    recent.add("http://example.test/other", "その他", "")
    # http/https・末尾スラッシュ違いは同じ板として先頭へ寄せる
    recent.add("http://example.test/news", "ニュース改", "実況")
    assert [e.url for e in recent.entries] == [
        "http://example.test/news",
        "http://example.test/other"]
    # 過去ログ仮想板は実板と区別する
    assert board_identity("https://example.test/news/#past-log") != \
        board_identity("https://example.test/news/")
    path = tmp_path / "RecentlyClosedBoards.dat"
    recent.save(path)
    loaded = RecentBoardList.load(path)
    assert [(e.url, e.name, e.category) for e in loaded.entries] == [
        ("http://example.test/news", "ニュース改", "実況"),
        ("http://example.test/other", "その他", "")]
    # 壊れた履歴1件で落ちない
    path.write_text(json.dumps([
        {"url": 1}, {"name": "x"},
        {"url": "https://example.test/a/", "name": 2,
         "category": None, "when": float("nan")}]), encoding="utf-8")
    loaded = RecentBoardList.load(path)
    assert len(loaded.entries) == 1
    assert loaded.entries[0].name == ""
    assert loaded.entries[0].when == 0


def _boardops_methods(*names):
    src = (ROOT / "src/openjane/boardops.py").read_text(
        encoding="utf-8")
    tree = ast.parse(src)
    namespace = {"Board": Board, "__name__": "openjane.boardops",
                 "__package__": "openjane"}
    for name in names:
        method = next(
            node for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef)
            and node.name == name)
        exec(textwrap.dedent(ast.get_source_segment(src, method)),
             namespace)  # noqa: S102 - 自リポジトリの実メソッド
    return namespace


class _Status:
    def __init__(self):
        self.messages = []

    def showMessage(self, message):  # noqa: N802
        self.messages.append(message)


def _host(tmp_path):
    ns = _boardops_methods("close_board_tab",
                           "restore_closed_board_tab")

    class _Host:
        pass

    host = _Host()
    host.config_dir = tmp_path
    host.open_boards = [
        Board(name="板A", url="https://example.test/a/",
              category="カテゴリ"),
        Board(name="板B", url="https://example.test/b/",
              category="カテゴリ"),
    ]
    host.locked_boards = set()
    host.recent_closed_boards = RecentBoardList()
    host._status = _Status()
    host.statusBar = lambda: host._status
    host.board_tabs = SimpleNamespace(
        removeTab=lambda _index: None)
    host.refresh_tab_colors = lambda: None
    host._schedule_session_save = lambda: None
    host.sides = []
    host.show_pane_right_side = host.sides.append
    host.ensure_thread_list_visible = lambda: host.sides.append("list")

    def load_board(board):
        if board.url not in [b.url for b in host.open_boards]:
            host.open_boards.append(board)

    host.load_board = load_board
    for name in ("close_board_tab", "restore_closed_board_tab"):
        setattr(host, name, ns[name].__get__(host))
    return host


def test_close_records_and_restore_consumes_history(tmp_path):
    host = _host(tmp_path)
    assert host.close_board_tab(0) is True
    assert [b.name for b in host.open_boards] == ["板B"]
    assert [e.name for e in host.recent_closed_boards.entries] == \
        ["板A"]
    saved = RecentBoardList.load(
        tmp_path / "RecentlyClosedBoards.dat")
    assert [e.name for e in saved.entries] == ["板A"]

    host.restore_closed_board_tab()
    assert [b.name for b in host.open_boards] == ["板B", "板A"]
    assert host.open_boards[-1].category == "カテゴリ"
    assert host.recent_closed_boards.entries == []
    assert host.sides == ["list"]
    assert "戻しました" in host._status.messages[-1]

    # 履歴が尽きたら理由表示
    host.restore_closed_board_tab()
    assert "履歴がありません" in host._status.messages[-1]


def test_restore_existing_board_moves_without_duplicate(tmp_path):
    host = _host(tmp_path)
    host.recent_closed_boards.entries = [RecentBoardEntry(
        "http://example.test/a", "板A", "カテゴリ")]
    host.restore_closed_board_tab()
    assert [b.name for b in host.open_boards] == ["板A", "板B"]
    assert host.recent_closed_boards.entries == []
    assert "そのタブへ移動" in host._status.messages[-1]


def test_locked_and_virtual_and_no_record_close(tmp_path):
    host = _host(tmp_path)
    host.locked_boards = {"https://example.test/a/"}
    assert host.close_board_tab(0) is False
    assert host.recent_closed_boards.entries == []
    host.locked_boards = set()
    # 外部板登録の一括削除等、消す経路は履歴へ入れない
    assert host.close_board_tab(0, record_history=False) is True
    assert host.recent_closed_boards.entries == []
    # $LIST 仮想板は抽出条件が無いと開き直せないので入れない
    host.open_boards.append(Board(
        name="仮想", url="https://example.test/list/",
        category="外部コマンド"))
    assert host.close_board_tab(len(host.open_boards) - 1) is True
    assert host.recent_closed_boards.entries == []


def test_restore_failure_returns_entry_to_history(tmp_path):
    host = _host(tmp_path)
    host.open_boards = []
    host.recent_closed_boards.entries = [RecentBoardEntry(
        "https://example.test/a/", "板A", "カテゴリ")]
    host.load_board = lambda _board: None  # 開けなかった
    host.restore_closed_board_tab()
    assert [e.name for e in host.recent_closed_boards.entries] == \
        ["板A"]
    assert "履歴に戻しました" in host._status.messages[-1]


def test_container_empty_area_middle_click_restores_board():
    # タブ右側の空き領域はタブバーでなく容器 QTabWidget が
    # 受ける。容器で押して離しても閉じた板が戻ること
    # （スレ一覧領域でホイールクリックしても戻らなかった回帰）
    import textwrap as _tw

    from PySide6.QtCore import QEvent, Qt

    src = (ROOT / "src/openjane/inputops.py").read_text(
        encoding="utf-8")
    tree = ast.parse(src)
    namespace = {"Qt": Qt, "__name__": "openjane.inputops",
                 "__package__": "openjane"}
    for name in ("_tab_wheel_mouse_event",
                 "_handle_tab_middle_restore"):
        method = next(
            node for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef)
            and node.name == name)
        exec(_tw.dedent(ast.get_source_segment(src, method)),
             namespace)  # noqa: S102 - 自リポジトリの実メソッド
    handler = namespace["_tab_wheel_mouse_event"]

    class _Bar:
        def y(self):
            return 0

        def height(self):
            return 32

        def tabAt(self, _pos):  # noqa: N802
            return -1

        def rect(self):
            return SimpleNamespace(contains=lambda _pos: True)

    class _Tabs:
        def count(self):
            return 1

        def height(self):
            return 36

        def rect(self):
            return SimpleNamespace(contains=lambda _pos: True)

    bar, tabs = _Bar(), _Tabs()

    class _Host:
        settings = SimpleNamespace(
            tab_middle_click_restore_closed=True)
        _tab_middle_candidate = None
        _tab_drag_candidate = None

        def __init__(self):
            self.restored_boards = 0
            self._status = _Status()

        def _tab_wheel_surfaces(self):
            return [(bar, tabs, "board")]

        def statusBar(self):  # noqa: N802
            return self._status

        def restore_closed_board_tab(self):
            self.restored_boards += 1

    _Host._handle_tab_middle_restore = namespace[
        "_handle_tab_middle_restore"]
    host = _Host()

    def event(event_type, y=15):
        pos = SimpleNamespace(x=lambda: 500, y=lambda: y)
        return SimpleNamespace(
            type=lambda: event_type,
            button=lambda: Qt.MouseButton.MiddleButton,
            position=lambda: SimpleNamespace(toPoint=lambda: pos))

    press = QEvent.Type.MouseButtonPress
    release = QEvent.Type.MouseButtonRelease
    # 容器の空き領域（タブの右）で押して離すと戻る
    assert handler(host, tabs, event(press)) is True
    assert handler(host, tabs, event(release)) is True
    assert host.restored_boards == 1
    # 帯の下（ページ領域）では開かないし候補も残らない
    assert handler(host, tabs, event(press)) is True
    assert handler(host, tabs, event(release, y=35)) is True
    assert host.restored_boards == 1
    assert host._tab_middle_candidate is None
    assert handler(host, tabs, event(press, y=35)) is False
    assert handler(host, tabs, event(release)) is False
    assert host.restored_boards == 1


def test_restore_closed_board_menu_and_action_wiring():
    from openjane.keyconf import DEFAULT_ACTIONS

    # 既定未割り当てでキー／ジェスチャにも割り当てられる
    assert DEFAULT_ACTIONS["restore_closed_board_tab"] == (
        "", "閉じた板を開く")
    menus = (ROOT / "src/openjane/menus.py").read_text(
        encoding="utf-8")
    assert '"restore_closed_board_tab": lambda:' in menus
    assert 'list_menu.addAction(a["restore_closed_board_tab"])' \
        in menus
    context = (ROOT / "src/openjane/contextmenus.py").read_text(
        encoding="utf-8")
    # 板タブ右クリックと空き領域（容器）右クリックの両方
    assert context.count('"閉じた板を開く(&T)"') == 2
    assert "self.board_tabs.installEventFilter(self)" in context
    assert "_board_tab_container_menu" in context
    # 板タブ0件でも帯が残る（最小高さ＝最大高さ）
    viewops = (ROOT / "src/openjane/viewops.py").read_text(
        encoding="utf-8")
    assert viewops.count(
        "self.board_tabs.setMinimumHeight("
        "self._board_tabs_height())") == 2
