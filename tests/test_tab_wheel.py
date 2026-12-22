"""タブバー上のホイール切替・中クリックで閉じる設定のテスト。"""

import json
import math
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.config import Settings
from openjane.tabwheel import (cycled_tab_index,
                               sanitize_tab_middle_click_close,
                               sanitize_tab_wheel_reverse,
                               sanitize_tab_wheel_switch,
                               tab_wheel_settings, wheel_tab_steps)

ROOT = Path(__file__).resolve().parents[1]


def test_defaults_and_sanitize():
    assert tab_wheel_settings(Settings()) == (True, False, True)
    assert tab_wheel_settings(None) == (True, False, True)
    # 既定オンは明示 False のときだけオフ（手編集の文字列等で
    # 勝手に切れない）。方向反転は True のときだけ
    for broken in (None, "off", 0, [], {}):
        assert sanitize_tab_wheel_switch(broken) is True
        assert sanitize_tab_middle_click_close(broken) is True
        assert sanitize_tab_wheel_reverse(broken) is False
    assert sanitize_tab_wheel_switch(False) is False
    assert sanitize_tab_middle_click_close(False) is False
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
             tab_middle_click_close=False).save(path)
    loaded = Settings.load(path)
    assert tab_wheel_settings(loaded) == (False, True, False)
    # 旧設定（項目なし）は既定オン・下回しで次
    path.write_text("{}", encoding="utf-8")
    assert tab_wheel_settings(Settings.load(path)) == \
        (True, False, True)
    # 手編集で壊れていても既定へ寄せる
    path.write_text(json.dumps({
        "tab_wheel_switch": "off",
        "tab_wheel_reverse": "yes",
        "tab_middle_click_close": 0}), encoding="utf-8")
    assert tab_wheel_settings(Settings.load(path)) == \
        (True, False, True)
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
    assert "def wheelEvent" in tabbar
    viewops = (ROOT / "src/openjane/viewops.py").read_text(
        encoding="utf-8")
    # 多段バー3面（板・スレ・分割側）すべてへ配線
    assert viewops.count(".on_tab_wheel =") == 3
    assert viewops.count(".on_middle_click_close =") == 3
    settings = (ROOT / "src/openjane/settings_dialog.py").read_text(
        encoding="utf-8")
    for needle in ("tab_wheel_switch_check",
                   "tab_wheel_direction_combo",
                   "tab_middle_click_close_check",
                   "settings.tab_wheel_switch",
                   "settings.tab_wheel_reverse",
                   "settings.tab_middle_click_close"):
        assert needle in settings, needle
    # 画像／動画ビューアも同じ設定を読む
    for name in ("image_viewer.py", "video_player.py"):
        src = (ROOT / f"src/openjane/{name}").read_text(
            encoding="utf-8")
        assert "tab_wheel_provider" in src, name
        assert "wheel_tab_steps" in src, name
        assert "MiddleButton" in src, name
    for name in ("popupops.py", "videoops.py"):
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
        def count(self):
            return 2

        def widget(self, _index):
            return object()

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
