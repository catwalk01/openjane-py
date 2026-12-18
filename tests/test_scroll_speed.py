"""ホイールスクロール倍率のテスト。"""

import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.config import Settings
from openjane.scrollspeed import (sanitize_wheel_scroll_multiplier,
                                  wheel_scroll_delta)

ROOT = Path(__file__).resolve().parents[1]


def test_sanitize_multiplier():
    assert sanitize_wheel_scroll_multiplier(1.0) == 1.0
    assert sanitize_wheel_scroll_multiplier(3) == 3.0
    assert sanitize_wheel_scroll_multiplier(0) == 0.5
    assert sanitize_wheel_scroll_multiplier(100) == 10.0
    for broken in (None, "3", True, math.nan, math.inf, -math.inf,
                   [], {}):
        assert sanitize_wheel_scroll_multiplier(broken) == 1.0
    # JSON手編集の巨大整数で OverflowError にならない
    # （起動時loadで落ちない）
    assert sanitize_wheel_scroll_multiplier(10 ** 400) == 10.0
    assert sanitize_wheel_scroll_multiplier(-(10 ** 400)) == 0.5


def test_angle_delta_scales_by_multiplier():
    # 奥へ1ノッチ（120）= 3行×20px を倍率分だけ上へ（負）
    step, rem = wheel_scroll_delta(
        angle_delta_y=120, multiplier=1.0, lines_per_notch=3,
        line_height=20, viewport_height=600)
    assert (step, rem) == (-60, 0.0)
    step, _ = wheel_scroll_delta(
        angle_delta_y=120, multiplier=3.0, lines_per_notch=3,
        line_height=20, viewport_height=600)
    assert step == -180
    # 手前へ回すと下へ（正）。半ノッチは半分
    step, _ = wheel_scroll_delta(
        angle_delta_y=-60, multiplier=2.0, lines_per_notch=3,
        line_height=20, viewport_height=600)
    assert step == 60


def test_per_item_units_for_lists():
    # スレ一覧・板一覧はバーの単位が行数
    step, _ = wheel_scroll_delta(
        angle_delta_y=-120, multiplier=2.0, lines_per_notch=3,
        line_height=20, per_item=True, viewport_height=600)
    assert step == 6
    # タッチパッドのピクセルは行高で割って行数へ
    step, _ = wheel_scroll_delta(
        pixel_delta_y=-100, multiplier=2.0, line_height=20,
        per_item=True, viewport_height=600)
    assert step == 10


def test_touchpad_remainder_and_cap():
    # 細かい pixelDelta は端数を繰り越して失わない
    step, rem = wheel_scroll_delta(
        pixel_delta_y=-1, multiplier=0.5, line_height=20,
        viewport_height=600)
    assert step == 0 and rem == 0.5
    step, rem = wheel_scroll_delta(
        pixel_delta_y=-1, multiplier=0.5, line_height=20,
        viewport_height=600, remainder=rem)
    assert step == 1 and rem == 0.0
    # 方向反転で繰り越しは捨てる（死に区間を作らない）
    step, rem = wheel_scroll_delta(
        pixel_delta_y=1, multiplier=0.5, line_height=20,
        viewport_height=600, remainder=0.5)
    assert step == 0 and rem == -0.5
    # 1イベントで画面1枚分を超えない（暴走防止）
    step, rem = wheel_scroll_delta(
        pixel_delta_y=-500, multiplier=10.0, line_height=20,
        viewport_height=600)
    assert step == 600 and rem == 0.0
    step, _ = wheel_scroll_delta(
        angle_delta_y=-120, multiplier=10.0, lines_per_notch=3,
        line_height=20, per_item=True, viewport_height=200)
    assert step == 10  # 200px ÷ 20px = 10行まで


def test_settings_roundtrip_and_broken_value(tmp_path):
    path = tmp_path / "config.json"
    Settings(wheel_scroll_multiplier=3.5).save(path)
    assert Settings.load(path).wheel_scroll_multiplier == 3.5
    # 既定は従来通り1.0倍
    assert Settings().wheel_scroll_multiplier == 1.0
    for broken in ("速い", None, True, 0, 999):
        path.write_text(json.dumps(
            {"wheel_scroll_multiplier": broken}), encoding="utf-8")
        value = Settings.load(path).wheel_scroll_multiplier
        assert 0.5 <= value <= 10.0
    path.write_text('{"wheel_scroll_multiplier": NaN}',
                    encoding="utf-8")
    assert Settings.load(path).wheel_scroll_multiplier == 1.0


def test_wiring():
    dialogs = (ROOT / "src/openjane/dialogs.py").read_text(
        encoding="utf-8")
    # Ctrl+ホイール（文字サイズ）が倍率より先に判定される
    wheel = dialogs[dialogs.index("def wheelEvent"):]
    assert wheel.index("ControlModifier") \
        < wheel.index("apply_wheel_scroll")
    assert "set_wheel_scroll_multiplier" in dialogs
    # 新規・重複タブ生成時と設定保存時に全タブへ当てる
    for name in ("threadops.py", "contextmenus.py"):
        src = (ROOT / f"src/openjane/{name}").read_text(
            encoding="utf-8")
        assert "view.set_wheel_scroll_multiplier(" in src
    viewops = (ROOT / "src/openjane/viewops.py").read_text(
        encoding="utf-8")
    assert "def apply_wheel_scroll_multiplier" in viewops
    app = (ROOT / "src/openjane/app.py").read_text(encoding="utf-8")
    assert "self.apply_wheel_scroll_multiplier()" in app
    assert "self.fav_tree.viewport().installEventFilter(self)" in app
    # 一覧側は eventFilter で倍率を掛ける（ジェスチャと別経路）
    inputops = (ROOT / "src/openjane/inputops.py").read_text(
        encoding="utf-8")
    assert "QEvent.Type.Wheel" in inputops
    assert "apply_wheel_scroll" in inputops
    # 設定画面（外観→表示）と保存経路
    settings = (ROOT / "src/openjane/settings_dialog.py").read_text(
        encoding="utf-8")
    assert "ホイールスクロール倍率（スレ欄・一覧）" in settings
    assert "settings.wheel_scroll_multiplier" in settings
    # ポップアップ・画像／動画ビューアには適用しない
    for name in ("popupops.py", "popup_widget.py",
                 "image_viewer.py", "video_player.py"):
        src = (ROOT / f"src/openjane/{name}").read_text(
            encoding="utf-8")
        assert "wheel_scroll_multiplier" not in src
        assert "apply_wheel_scroll" not in src
    # 全体設定では変えない（他ウィジェットへ波及するため）
    for path in (ROOT / "src/openjane").glob("*.py"):
        assert "setWheelScrollLines(" not in path.read_text(
            encoding="utf-8")


def test_adjacent_wiring():
    dialogs = (ROOT / "src/openjane/dialogs.py").read_text(
        encoding="utf-8")
    wheel = dialogs[dialogs.index("def wheelEvent"):]
    wheel = wheel[:wheel.index("def contextMenuEvent")]
    # 実際に縦が動いたときだけ末尾固定・復元を取り消す
    # （端数だけ・末尾でさらに下・横ホイールで外れない）
    assert "bar.value() != before[0]" in wheel
    assert "keep_pinned=True" in wheel
    # Ctrl+横ホイール（縦成分ゼロ）で文字が縮まない
    assert "event.pixelDelta().y()" in wheel
    # スクロールバー上でも倍率経路へ回す
    assert "verticalScrollBar().installEventFilter(self)" in dialogs
    # タブ切替で古い端数を混ぜない
    hide = dialogs[dialogs.index("def hideEvent"):]
    assert "_wheel_scroll_remainder = 0.0" in \
        hide[:hide.index("def showEvent")]
    # 一覧側も倍率変更で端数を捨てる／バー上・お気に入り枠
    viewops = (ROOT / "src/openjane/viewops.py").read_text(
        encoding="utf-8")
    apply_body = viewops.split(
        "def apply_wheel_scroll_multiplier")[1].split("def ")[0]
    assert "_wheel_scroll_remainder = 0.0" in apply_body
    app = (ROOT / "src/openjane/app.py").read_text(encoding="utf-8")
    assert "self.fav_tree.installEventFilter(self)" in app
    assert "verticalScrollBar().installEventFilter(self)" in app
    inputops = (ROOT / "src/openjane/inputops.py").read_text(
        encoding="utf-8")
    assert "candidate.verticalScrollBar()" in inputops
    # 設定スピンの表示丸めで手編集値が無言で変わらない
    settings = (ROOT / "src/openjane/settings_dialog.py").read_text(
        encoding="utf-8")
    assert "_initial_wheel_scroll_multiplier" in settings
    # 斜め入力の横成分も倍率付きで動かす
    scrollspeed = (ROOT / "src/openjane/scrollspeed.py").read_text(
        encoding="utf-8")
    assert "horizontalScrollBar()" in scrollspeed
