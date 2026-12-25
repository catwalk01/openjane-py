"""板一覧の左端ホバー自動開閉・ピン留めのテスト。"""
import json
from pathlib import Path

from openjane.boardhover import (
    CLOSE_DELAY_SECONDS, EDGE_TRIGGER_WIDTH, OPEN_DELAY_SECONDS,
    cursor_in_keep_zone, cursor_in_trigger, decide_hover,
    sanitize_board_pinned, sanitize_edge_hover, trigger_zone)
from openjane.config import Settings
from openjane.keyconf import DEFAULT_ACTIONS
from openjane.windowlayout import reset_layout_settings

ROOT = Path(__file__).resolve().parents[1]


def _decide(**overrides):
    args = dict(
        now=100.0, enabled=True, pinned=False, auto_opened=False,
        board_visible=False, eligible=True, in_trigger=False,
        in_keep=False, blocked_open=False, blocked_close=False,
        trigger_since=None, leave_since=None)
    args.update(overrides)
    return decide_hover(**args)


def test_sanitize_defaults():
    # 左端ホバーは既定オン、明示的に False のときだけオフ
    assert sanitize_edge_hover(True) is True
    assert sanitize_edge_hover(None) is True
    assert sanitize_edge_hover("yes") is True
    assert sanitize_edge_hover(False) is False
    # ピン留めは明示的に True のときだけ
    assert sanitize_board_pinned(True) is True
    for broken in (False, None, "yes", 1, []):
        assert sanitize_board_pinned(broken) is False


def test_trigger_zone_at_vertical_bar_left_edge():
    # 縦バーが無い／右にあるときは窓の左端
    assert trigger_zone(None) == (0, EDGE_TRIGGER_WIDTH)
    assert trigger_zone(0) == (0, EDGE_TRIGGER_WIDTH)
    assert trigger_zone("壊れた値") == (0, EDGE_TRIGGER_WIDTH)
    assert trigger_zone(True) == (0, EDGE_TRIGGER_WIDTH)
    # 縦バーが左端にあるときはその左端（右隣では開かない）。
    # 縦バーの左端が窓の左端とずれている場合も、窓の左端や
    # 縦バーの右隣（左端+幅）では開かない
    zone = trigger_zone(4)
    assert zone == (4, 4 + EDGE_TRIGGER_WIDTH)
    assert cursor_in_trigger(4, 100, 800, zone)
    assert cursor_in_trigger(9, 799, 800, zone)
    assert not cursor_in_trigger(0, 100, 800, zone)
    assert not cursor_in_trigger(3, 100, 800, zone)
    assert not cursor_in_trigger(10, 100, 800, zone)
    assert not cursor_in_trigger(4 + 128, 100, 800, zone)
    assert not cursor_in_trigger(5, -1, 800, zone)
    assert not cursor_in_trigger(5, 800, 800, zone)


def test_keep_zone_with_margin():
    rect = (128, 40, 260, 700)
    assert cursor_in_keep_zone(128, 40, rect)
    assert cursor_in_keep_zone(387, 739, rect)
    # 猶予分だけはみ出しても閉じない
    assert cursor_in_keep_zone(393, 400, rect)
    assert not cursor_in_keep_zone(394, 400, rect)
    assert not cursor_in_keep_zone(200, 746, rect)
    assert not cursor_in_keep_zone(200, 400, None)
    assert not cursor_in_keep_zone(200, 400, (0, 0, 0, 700))


def test_open_after_delay_only():
    # 帯に入った直後は開かず、遅延を過ぎたら開く
    first = _decide(in_trigger=True)
    assert first.action == "none"
    assert first.trigger_since == 100.0
    still = _decide(now=100.0 + OPEN_DELAY_SECONDS - 0.01,
                    in_trigger=True,
                    trigger_since=first.trigger_since)
    assert still.action == "none"
    opened = _decide(now=100.0 + OPEN_DELAY_SECONDS,
                     in_trigger=True,
                     trigger_since=first.trigger_since)
    assert opened.action == "show"
    assert opened.auto_opened is True
    # 帯から離れたら数え直し（通過では開かない）
    left = _decide(now=100.1, in_trigger=False,
                   trigger_since=first.trigger_since)
    assert left.action == "none"
    assert left.trigger_since is None


def test_open_blocked_states():
    for blocked in ("blocked_open",):
        decision = _decide(in_trigger=True,
                           trigger_since=90.0,
                           **{blocked: True})
        assert decision.action == "none"
        assert decision.trigger_since is None
    # オフ・対象外（分離／左以外）・ピン留めでは開かない
    assert _decide(enabled=False, in_trigger=True,
                   trigger_since=90.0).action == "none"
    assert _decide(eligible=False, in_trigger=True,
                   trigger_since=90.0).action == "none"
    pinned = _decide(pinned=True, in_trigger=True,
                     trigger_since=90.0)
    assert pinned.action == "none"
    assert pinned.auto_opened is False


def test_close_after_leaving_only_when_auto_opened():
    base = dict(board_visible=True, auto_opened=True)
    # 板一覧の上・開く帯の上では閉じない
    assert _decide(in_keep=True, **base).action == "none"
    assert _decide(in_trigger=True, **base).action == "none"
    # 離れた直後は閉じず、遅延を過ぎたら閉じる
    first = _decide(**base)
    assert first.action == "none"
    assert first.leave_since == 100.0
    assert first.auto_opened is True
    closed = _decide(now=100.0 + CLOSE_DELAY_SECONDS,
                     leave_since=first.leave_since, **base)
    assert closed.action == "hide"
    assert closed.auto_opened is False
    # 戻ってきたら数え直し
    back = _decide(now=100.2, in_keep=True,
                   leave_since=first.leave_since, **base)
    assert back.leave_since is None
    # 配置・手動で開いた板一覧は離れても閉じない
    manual = _decide(board_visible=True, auto_opened=False,
                     leave_since=90.0)
    assert manual.action == "none"
    # ピン留め中は閉じず、一時表示の印も落ちる
    pinned = _decide(pinned=True, leave_since=90.0, **base)
    assert pinned.action == "none"
    assert pinned.auto_opened is False


def test_close_blocked_and_disabled_still_closes_auto():
    base = dict(board_visible=True, auto_opened=True)
    # フォーカス・メニュー・ドラッグ中は閉じず、猶予も数え直す
    blocked = _decide(blocked_close=True, leave_since=90.0, **base)
    assert blocked.action == "none"
    assert blocked.auto_opened is True
    assert blocked.leave_since is None
    # 設定をオフにしても一時表示は離れたら閉じる（取り残さない）
    closed = _decide(enabled=False, leave_since=90.0, **base)
    assert closed.action == "hide"
    # 分離・移動した板一覧は勝手に閉じない
    moved = _decide(eligible=False, leave_since=90.0, **base)
    assert moved.action == "none"
    assert moved.auto_opened is False


def test_config_roundtrip_and_broken(tmp_path):
    path = tmp_path / "config.json"
    settings = Settings()
    assert settings.board_list_edge_hover is True
    assert settings.board_list_pinned is False
    settings.board_list_edge_hover = False
    settings.board_list_pinned = True
    settings.save(path)
    loaded = Settings.load(path)
    assert loaded.board_list_edge_hover is False
    assert loaded.board_list_pinned is True
    # 旧config（項目なし）は既定
    data = json.loads(path.read_text(encoding="utf-8"))
    data.pop("board_list_edge_hover")
    data.pop("board_list_pinned")
    path.write_text(json.dumps(data), encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.board_list_edge_hover is True
    assert loaded.board_list_pinned is False
    # 壊れた値
    data["board_list_edge_hover"] = "yes"
    data["board_list_pinned"] = 1
    path.write_text(json.dumps(data), encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.board_list_edge_hover is True
    assert loaded.board_list_pinned is False


def test_reset_layout_restores_hover_defaults():
    settings = Settings()
    settings.board_list_edge_hover = False
    settings.board_list_pinned = True
    settings.theme = "dark"
    reset_layout_settings(settings)
    assert settings.board_list_edge_hover is True
    assert settings.board_list_pinned is False
    assert settings.theme == "dark"


def test_actions_unassigned_by_default():
    for name in ("toggle_board_edge_hover", "toggle_board_pin"):
        key, caption = DEFAULT_ACTIONS[name]
        assert key == ""  # 既存の割り当てを変えない
        assert caption


def test_wiring():
    ops = (ROOT / "src/openjane/boardhoverops.py").read_text(
        encoding="utf-8")
    # ポーリングで子ウィジェット上・窓外への移動も拾う
    assert "QTimer" in ops
    assert "timer.timeout.connect(self._poll_board_hover)" in ops
    assert "QCursor.pos()" in ops
    assert "visibilityChanged.connect" in ops
    # 縦バーが左なら開く帯はその左端（右端基準にしない）
    assert "vertical_rect[0] + vertical_rect[2]" not in ops
    assert "trigger_zone(" in ops
    assert "vertical_rect[0]" in ops
    assert "縦バーの左端" in ops
    # 開いた後に縦バーを横切っても閉じない（通過経路）
    assert "_left_vertical_rect" in ops
    assert "LeftDockWidgetArea" in ops
    # フォーカス・ポップアップ・モーダル・ドラッグ・非アクティブ
    # では開閉しない。別窓が左端を覆っているときも開かない
    assert "activePopupWidget" in ops
    assert "activeModalWidget" in ops
    assert "mouseButtons" in ops
    assert "isActiveWindow" in ops
    assert "topLevelWidgets" in ops
    assert "_board_hover_focus_inside" in ops
    # タブ化した板一覧は閉じるときタブを消さず元のタブへ戻す
    assert "tabifiedDockWidgets" in ops
    assert "_board_hover_previous_tab_dock" in ops
    # 手動で閉じたらピン留めも解除する
    assert "固定表示（ピン留め）を" in ops
    menus = (ROOT / "src/openjane/menus.py").read_text(
        encoding="utf-8")
    assert '"toggle_board_edge_hover"' in menus
    assert '"toggle_board_pin"' in menus
    assert "board_edge_hover_action" in menus
    assert "board_pin_action" in menus
    app = (ROOT / "src/openjane/app.py").read_text(encoding="utf-8")
    assert "BoardHoverMixin" in app
    assert "init_board_hover()" in app
    assert "apply_board_hover_settings(" in app
    assert "_board_hover_timer" in app  # 終了時に止める
    settings = (ROOT / "src/openjane/settings_dialog.py").read_text(
        encoding="utf-8")
    assert "board_edge_hover_check" in settings
    assert "board_pin_check" in settings
    assert "左端にマウスを寄せると開き" in settings
    windowops = (ROOT / "src/openjane/windowops.py").read_text(
        encoding="utf-8")
    # 一時表示・ピンの切替を配置プリセットへ同期しない
    assert "_board_hover_applying" in windowops
    assert "apply_board_pin_after_layout" in windowops
    assert "reset_board_hover" in windowops
    sample = (ROOT / "sample/keyconf.ini").read_text(
        encoding="utf-8")
    assert "toggle_board_edge_hover = " in sample
    assert "toggle_board_pin = " in sample
