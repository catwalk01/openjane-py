"""タブバー上のホイール切替・中クリックで閉じる設定のテスト。"""

import json
import math
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.config import Settings
from openjane.tabwheel import (
    cycled_tab_index, sanitize_tab_middle_click_close,
    sanitize_tab_middle_click_restore_closed,
    sanitize_tab_wheel_reverse, sanitize_tab_wheel_switch,
    tab_middle_click_restore_closed, tab_wheel_settings,
    wheel_tab_steps)

ROOT = Path(__file__).resolve().parents[1]


def test_defaults_and_sanitize():
    assert tab_wheel_settings(Settings()) == (True, False, True)
    assert tab_wheel_settings(None) == (True, False, True)
    # 既定オンは明示 False のときだけオフ（手編集の文字列等で
    # 勝手に切れない）。方向反転は True のときだけ
    for broken in (None, "off", 0, [], {}):
        assert sanitize_tab_wheel_switch(broken) is True
        assert sanitize_tab_middle_click_close(broken) is True
        assert sanitize_tab_middle_click_restore_closed(
            broken) is True
        assert sanitize_tab_wheel_reverse(broken) is False
    assert sanitize_tab_wheel_switch(False) is False
    assert sanitize_tab_middle_click_close(False) is False
    assert sanitize_tab_middle_click_restore_closed(
        False) is False
    assert tab_middle_click_restore_closed(Settings()) is True
    assert tab_middle_click_restore_closed(None) is True
    assert tab_middle_click_restore_closed(
        SimpleNamespace(
            tab_middle_click_restore_closed=False)) is False
    assert sanitize_tab_wheel_reverse(True) is True


def test_wheel_steps_direction_and_reverse():
    # 下回し（負）で次、上回し（正）で前。1ノッチ=1タブ
    assert wheel_tab_steps(-120) == (1, 0.0)
    assert wheel_tab_steps(120) == (-1, 0.0)
    assert wheel_tab_steps(-240) == (2, 0.0)
    assert wheel_tab_steps(0) == (0, 0.0)
    # 方向反転
    assert wheel_tab_steps(-120, reverse=True) == (-1, 0.0)
    assert wheel_tab_steps(120, reverse=True) == (1, 0.0)


def test_wheel_steps_remainder_and_pixel():
    # 半ノッチは繰り越して2回で1タブ
    steps, rem = wheel_tab_steps(-60)
    assert steps == 0 and rem == 0.5
    steps, rem = wheel_tab_steps(-60, remainder=rem)
    assert (steps, rem) == (1, 0.0)
    # 方向反転したら繰り越しは捨てる（死に区間を作らない）
    steps, rem = wheel_tab_steps(60, remainder=0.5)
    assert steps == 0 and rem == -0.5
    # タッチパッドの pixelDelta（40px=1タブ）
    assert wheel_tab_steps(pixel_delta_y=-40) == (1, 0.0)
    steps, rem = wheel_tab_steps(pixel_delta_y=-20)
    assert steps == 0 and rem == 0.5
    # pixel と angle が両方あるときは pixel を優先（scrollspeed と同じ）
    assert wheel_tab_steps(120, pixel_delta_y=-40) == (1, 0.0)
    # 勢いの強いフリックでも上限まで
    steps, rem = wheel_tab_steps(-120 * 100)
    assert steps == 10 and rem == 0.0
    # 壊れた値は無反応
    for broken in (math.nan, math.inf, "x", True, None):
        assert wheel_tab_steps(broken) == (0, 0.0)


def test_cycled_tab_index_wraps():
    assert cycled_tab_index(0, 3, 1) == 1
    assert cycled_tab_index(2, 3, 1) == 0
    assert cycled_tab_index(0, 3, -1) == 2
    assert cycled_tab_index(1, 3, 5) == 0
    assert cycled_tab_index(0, 0, 1) == -1
    assert cycled_tab_index(0, 3, 0) == -1
    assert cycled_tab_index(-1, 3, 1) == 1


def test_config_roundtrip_and_broken(tmp_path):
    path = tmp_path / "config.json"
    Settings(tab_wheel_switch=False, tab_wheel_reverse=True,
             tab_middle_click_close=False,
             tab_middle_click_restore_closed=False).save(path)
    loaded = Settings.load(path)
    assert tab_wheel_settings(loaded) == (False, True, False)
    assert tab_middle_click_restore_closed(loaded) is False
    # 旧設定（項目なし）は既定オン・下回しで次
    path.write_text("{}", encoding="utf-8")
    assert tab_wheel_settings(Settings.load(path)) == \
        (True, False, True)
    # 手編集で壊れていても既定へ寄せる
    path.write_text(json.dumps({
        "tab_wheel_switch": "off",
        "tab_wheel_reverse": "yes",
        "tab_middle_click_close": 0,
        "tab_middle_click_restore_closed": "off"}),
        encoding="utf-8")
    assert tab_wheel_settings(Settings.load(path)) == \
        (True, False, True)
    assert tab_middle_click_restore_closed(
        Settings.load(path)) is True
    # 設定オブジェクトに項目が無い古い形でも既定
    assert tab_wheel_settings(SimpleNamespace()) == (True, False, True)


def test_wiring_all_surfaces():
    inputops = (ROOT / "src/openjane/inputops.py").read_text(
        encoding="utf-8")
    # 通常タブバー（板・スレ・分割・左ペイン）と共通入口
    for needle in ("_tab_wheel_surfaces", "_handle_tab_wheel",
                   "_handle_tab_middle_close",
                   "_tab_wheel_mouse_event", "tab_wheel_provider",
                   '"board"', '"thread"', '"left"',
                   "thread_tabs_b"):
        assert needle in inputops, needle
    # ロック中は既存の close 経路が理由を出して閉じない
    assert "self.close_board_tab(index)" in inputops
    assert "self.close_tab(index, tabs)" in inputops
    tabbar = (ROOT / "src/openjane/tabbar.py").read_text(
        encoding="utf-8")
    assert "on_tab_wheel" in tabbar
    assert "on_middle_click_close" in tabbar
    assert "on_middle_click_restore" in tabbar
    assert "def mousePressEvent" in tabbar
    assert "def mouseDoubleClickEvent" in tabbar
    assert "def mouseReleaseEvent" in tabbar
    assert "def wheelEvent" in tabbar
    viewops = (ROOT / "src/openjane/viewops.py").read_text(
        encoding="utf-8")
    # 多段バー3面（板・スレ・分割側）すべてへ配線
    assert viewops.count(".on_tab_wheel =") == 3
    assert viewops.count(".on_middle_click_close =") == 3
    # 多段3面（板・スレ・分割側）すべてへ復元配線
    assert viewops.count(".on_middle_click_restore =") == 3
    assert 'self.board_tabs, "board")' in viewops
    assert "_handle_tab_middle_restore" in inputops
    settings = ((ROOT / "src/openjane/settings_dialog.py").read_text(encoding="utf-8") + (ROOT / "src/openjane/settings_pages.py").read_text(encoding="utf-8"))
    for needle in ("tab_wheel_switch_check",
                   "tab_wheel_direction_combo",
                   "tab_middle_click_close_check",
                   "tab_middle_click_restore_check",
                   "settings.tab_wheel_switch",
                   "settings.tab_wheel_reverse",
                   "settings.tab_middle_click_close",
                   "settings.tab_middle_click_restore_closed"):
        assert needle in settings, needle
    # 画像／動画ビューアも同じ設定を読む
    for name in ("image_viewer.py", "video_player.py"):
        src = (ROOT / f"src/openjane/{name}").read_text(
            encoding="utf-8")
        assert "tab_wheel_provider" in src, name
        assert "wheel_tab_steps" in src, name
        assert "MiddleButton" in src, name
    for name in ("thumbnailops.py", "videoops.py"):
        src = (ROOT / f"src/openjane/{name}").read_text(
            encoding="utf-8")
        assert "tab_wheel_provider=self.tab_wheel_provider" in src, name


def test_non_mouse_events_do_not_crash_tab_wheel():
    """起動時クラッシュ回帰: Resize/Paint 等は button() を持たない。

    eventFilter にはあらゆる型が届くので、マウスボタン系以外で
    button() を呼ぶと起動直後の Resize で落ちる（実機 traceback）。
    このVMは libEGL が無く QtWidgets を import できないため、
    実メソッドのソースを切り出して実 QEvent で叩く。
    """
    import ast
    import textwrap

    from PySide6.QtCore import QEvent, Qt

    src = (ROOT / "src/openjane/inputops.py").read_text(
        encoding="utf-8")
    tree = ast.parse(src)
    method = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
        and node.name == "_tab_wheel_mouse_event")
    namespace = {"Qt": Qt}
    exec(textwrap.dedent(ast.get_source_segment(src, method)),
         namespace)  # noqa: S102 - 自リポジトリの実メソッド
    handler = namespace["_tab_wheel_mouse_event"]

    class _Bar:
        def tabAt(self, _pos):  # noqa: N802
            return 0

    class _Tabs:
        def __init__(self):
            self._widgets = [object(), object()]

        def count(self):
            return 2

        def widget(self, index):
            return self._widgets[index]

    bar, tabs = _Bar(), _Tabs()

    class _Host:
        settings = Settings()
        _tab_middle_candidate = None
        _tab_drag_candidate = None

        def _tab_wheel_surfaces(self):
            return [(bar, tabs, "thread")]

    host = _Host()
    for event_type in (QEvent.Type.Resize, QEvent.Type.Paint,
                       QEvent.Type.Show, QEvent.Type.MouseMove,
                       QEvent.Type.KeyPress, QEvent.Type.Enter,
                       QEvent.Type.Leave, QEvent.Type.FocusIn):
        event = QEvent(event_type)
        assert not hasattr(event, "button")
        assert handler(host, bar, event) is False

    # 中クリック押下は従来通り消費して候補を控える
    class _Pos:
        def toPoint(self):  # noqa: N802
            return None

    class _Press:
        def type(self):
            return QEvent.Type.MouseButtonPress

        def button(self):
            return Qt.MouseButton.MiddleButton

        def position(self):
            return _Pos()

    assert handler(host, bar, _Press()) is True
    assert host._tab_middle_candidate[0] is tabs

    # 同型漏れ: 多段タブ・画像／動画ビューアも型判定が
    # button() より先にあること
    for name in ("tabbar.py", "image_viewer.py", "video_player.py"):
        other = (ROOT / f"src/openjane/{name}").read_text(
            encoding="utf-8")
        gate = other.index("QEvent.Type.MouseButtonDblClick) and")
        button = other.index("event.button() =="
                             " Qt.MouseButton.MiddleButton", gate)
        assert gate < button, name


def _inputops_methods(*names):
    """inputops の実メソッドを切り出して実行可能にする。

    VMは libEGL が無く QtWidgets を import できないため、
    既存の起動時クラッシュ回帰と同じ方式。
    """
    import ast
    import textwrap

    from PySide6.QtCore import Qt

    src = (ROOT / "src/openjane/inputops.py").read_text(
        encoding="utf-8")
    tree = ast.parse(src)
    # 実メソッド内の相対 import（from .tabwheel import ...）用
    namespace = {"Qt": Qt, "__name__": "openjane.inputops",
                 "__package__": "openjane"}
    for name in names:
        method = next(
            node for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef)
            and node.name == name)
        exec(textwrap.dedent(ast.get_source_segment(src, method)),
             namespace)  # noqa: S102 - 自リポジトリの実メソッド
    return namespace


def test_empty_thread_tab_bar_middle_click_restores_repeatedly():
    """空き領域中クリックで履歴を1件ずつ、連打でも戻せる。"""
    from PySide6.QtCore import QEvent, Qt

    ns = _inputops_methods("_tab_wheel_mouse_event",
                           "_handle_tab_middle_restore",
                           "_handle_tab_middle_close")
    handler = ns["_tab_wheel_mouse_event"]

    class _Rect:
        def contains(self, _pos):
            return True

    class _Bar:
        index = -1

        def tabAt(self, _pos):  # noqa: N802
            return self.index

        def rect(self):
            return _Rect()

    class _Tabs:
        def __init__(self):
            self._widgets = [object(), object()]

        def count(self):
            return 2

        def widget(self, index):
            return self._widgets[index]

    bar, tabs = _Bar(), _Tabs()
    board_bar, board_tabs = _Bar(), _Tabs()

    class _Status:
        messages = []

        def showMessage(self, message):  # noqa: N802
            self.messages.append(message)

    class _Host:
        settings = Settings()
        open_boards = []
        _tab_middle_candidate = None
        _tab_drag_candidate = None
        active_group = None

        def __init__(self):
            self.restored = 0
            self.closed = []
            self._status = _Status()

        def _tab_wheel_surfaces(self):
            return [(bar, tabs, "thread"),
                    (board_bar, board_tabs, "board")]

        def statusBar(self):  # noqa: N802
            return self._status

        def restore_closed_tab(self):
            self.restored += 1

        def restore_closed_board_tab(self):
            self.restored_boards = getattr(
                self, "restored_boards", 0) + 1

        def close_tab(self, index, group):
            self.closed.append((index, group))

        def close_board_tab(self, index):
            self.closed.append((index, "board"))

        def show_pane_right_side(self, _side):
            pass

    # 実メソッドをホストへ束縛する
    for name in ("_handle_tab_middle_restore",
                 "_handle_tab_middle_close"):
        setattr(_Host, name, ns[name])

    class _Pos:
        def toPoint(self):  # noqa: N802
            return None

    def event(event_type):
        class _Event:
            def type(self):
                return event_type

            def button(self):
                return Qt.MouseButton.MiddleButton

            def position(self):
                return _Pos()
        return _Event()

    press = lambda: event(QEvent.Type.MouseButtonPress)  # noqa: E731
    release = lambda: event(  # noqa: E731
        QEvent.Type.MouseButtonRelease)
    dblclick = lambda: event(  # noqa: E731
        QEvent.Type.MouseButtonDblClick)

    host = _Host()
    # 空き領域: 押して離すたび1件。速い連打の2回目押下
    # （DblClick）でも続けて戻せる
    bar.index = -1
    assert handler(host, bar, press()) is True
    assert handler(host, bar, release()) is True
    assert host.restored == 1
    assert handler(host, bar, dblclick()) is True
    assert handler(host, bar, release()) is True
    assert host.restored == 2
    assert host.active_group is tabs

    # 空き領域で押してタブ上で離したら開かない／閉じない
    assert handler(host, bar, press()) is True
    bar.index = 0
    assert handler(host, bar, release()) is True
    assert host.restored == 2 and host.closed == []

    # タブ上で押して空き領域で離しても閉じない／開かない
    bar.index = 0
    assert handler(host, bar, press()) is True
    bar.index = -1
    assert handler(host, bar, release()) is True
    assert host.restored == 2 and host.closed == []

    # タブ上は従来通り閉じる
    bar.index = 1
    assert handler(host, bar, press()) is True
    assert handler(host, bar, release()) is True
    assert len(host.closed) == 1
    assert host.closed[0][0] == 1

    # 板タブ空き領域では閉じた板を戻す（スレ履歴は消費しない）
    board_bar.index = -1
    assert handler(host, board_bar, press()) is True
    assert handler(host, board_bar, release()) is True
    assert host.restored == 2
    assert host.restored_boards == 1
    # 連打でも続けて戻せる
    assert handler(host, board_bar, dblclick()) is True
    assert handler(host, board_bar, release()) is True
    assert host.restored_boards == 2

    # 設定オフでは開かず理由を出す。中クリックで閉じるを
    # オフにしても復元だけは独立に効く
    host.settings = Settings(
        tab_middle_click_restore_closed=False)
    bar.index = -1
    assert handler(host, bar, press()) is True
    assert handler(host, bar, release()) is True
    assert host.restored == 2
    assert "オフです" in host._status.messages[-1]
    host.settings = Settings(tab_middle_click_close=False)
    assert handler(host, bar, press()) is True
    assert handler(host, bar, release()) is True
    assert host.restored == 3

    # 左ペインは中クリックで閉じる対象ではない
    # （ペイン自体が消える隣接漏れの回帰）
    assert host._handle_tab_middle_close(tabs, "left", 0) is False
    assert len(host.closed) == 1


def test_stale_middle_candidate_cleared_by_move():
    # バー外で解放されると解放がバーへ届かず候補が残る。
    # 中ボタンを押していない移動が届いた時点で捨て、後で
    # 別の場所で押してバー上で離しても開かない／閉じない
    from PySide6.QtCore import QEvent, Qt

    ns = _inputops_methods("_tab_wheel_mouse_event")
    handler = ns["_tab_wheel_mouse_event"]

    class _Bar:
        def tabAt(self, _pos):  # noqa: N802
            return -1

        def rect(self):
            return SimpleNamespace(contains=lambda _pos: True)

    class _Tabs:
        def count(self):
            return 1

        def widget(self, _index):
            return object()

    bar, tabs = _Bar(), _Tabs()

    class _Host:
        settings = Settings()
        open_boards = []
        _tab_middle_candidate = (tabs, "thread", None, "restore")
        _tab_drag_candidate = None

        def _tab_wheel_surfaces(self):
            return [(bar, tabs, "thread")]

        def _handle_tab_middle_restore(self, _tabs, _kind):
            raise AssertionError("古い候補で復元している")

    host = _Host()
    move = SimpleNamespace(
        type=lambda: QEvent.Type.MouseMove,
        buttons=lambda: Qt.MouseButton.NoButton)
    assert handler(host, bar, move) is False
    assert host._tab_middle_candidate is None
    release = SimpleNamespace(
        type=lambda: QEvent.Type.MouseButtonRelease,
        button=lambda: Qt.MouseButton.MiddleButton,
        position=lambda: SimpleNamespace(toPoint=lambda: None))
    # 候補なしの解放は閉じも開きもしない
    assert handler(host, bar, release) is False


def test_empty_group_restore_failure_keeps_active_group():
    # 空の分割側で中クリックして履歴が無い等で開けなかった
    # とき、操作対象を空グループに残さない（反対側にタブが
    # 見えているのに current_thread が None になる）
    ns = _inputops_methods("_handle_tab_middle_restore")

    class _Tabs:
        def __init__(self, count):
            self._count = count

        def count(self):
            return self._count

    empty, other = _Tabs(0), _Tabs(2)

    class _Host:
        settings = Settings()
        active_group = other

        def restore_closed_tab(self):
            pass  # 履歴なしで何も開かない

        def show_pane_right_side(self, _side):
            pass

    _Host._handle_tab_middle_restore = \
        ns["_handle_tab_middle_restore"]
    host = _Host()
    assert host._handle_tab_middle_restore(empty, "thread") is True
    assert host.active_group is other

    # 開けたら押した側が操作対象のまま
    class _OpeningHost(_Host):
        def restore_closed_tab(self):
            empty._count = 1

    host = _OpeningHost()
    host.active_group = other
    assert host._handle_tab_middle_restore(empty, "thread") is True
    assert host.active_group is empty


def test_multi_row_middle_candidates_do_not_leak():
    # 多段バー: 空き領域の復元候補とボタン上の閉じる候補が
    # 互いに残らない（解放が反対側へ行くと古い候補で
    # 次の解放が誤爆する）
    import ast
    import textwrap

    from PySide6.QtCore import QEvent, Qt

    src = (ROOT / "src/openjane/tabbar.py").read_text(
        encoding="utf-8")
    tree = ast.parse(src)
    namespace = {"Qt": Qt, "QEvent": QEvent}
    for name in ("mousePressEvent", "mouseReleaseEvent",
                 "eventFilter"):
        method = next(
            node for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef)
            and node.name == name)
        exec(textwrap.dedent(ast.get_source_segment(src, method)),
             namespace)  # noqa: S102 - 自リポジトリの実メソッド

    class _Event:
        def __init__(self, event_type):
            self._type = event_type

        def type(self):
            return self._type

        def button(self):
            return Qt.MouseButton.MiddleButton

        def buttons(self):
            return Qt.MouseButton.NoButton

        def position(self):
            return SimpleNamespace(
                toPoint=lambda: SimpleNamespace(
                    x=lambda: 0, y=lambda: 0))

        def accept(self):
            pass

    button = SimpleNamespace(
        geometry=lambda: SimpleNamespace(
            contains=lambda _pos: True))
    view = object()
    restored = []

    class _Bar:
        buttons = [button]
        on_middle_click_restore = staticmethod(
            lambda: restored.append(True))
        on_middle_click_close = staticmethod(lambda _i: None)
        on_tab_wheel = None
        on_gesture = None
        on_tab_drag = None
        on_double_click = None
        _middle_candidate = view
        _middle_restore_candidate = False
        tabs = SimpleNamespace(widget=lambda _i: view)

        def rect(self):
            return SimpleNamespace(contains=lambda _pos: True)

    bar = _Bar()
    # 空き領域で押すと閉じる候補は捨てられる
    namespace["mousePressEvent"](
        bar, _Event(QEvent.Type.MouseButtonPress))
    assert bar._middle_restore_candidate is True
    assert bar._middle_candidate is None
    # ボタン上で押すと復元候補は捨てられる
    assert namespace["eventFilter"](
        bar, button, _Event(QEvent.Type.MouseButtonPress)) is True
    assert bar._middle_restore_candidate is False
    assert bar._middle_candidate is view
    # ボタン上で離すと閉じる候補も捨てられ、復元はしない
    bar._middle_restore_candidate = True
    namespace["mouseReleaseEvent"](
        bar, _Event(QEvent.Type.MouseButtonRelease))
    assert bar._middle_candidate is None
    assert restored == []
