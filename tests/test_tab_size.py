"""タブ幅・高さ設定（板／スレ別・多段共通）の回帰テスト。"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src" / "openjane"


def _src(name):
    return (ROOT / name).read_text(encoding="utf-8")


def test_sanitize_tab_size():
    from openjane.tabsize import (sanitize_tab_height,
                                  sanitize_tab_width)
    # 0・負・壊れた値は自動
    assert sanitize_tab_width(0) == 0
    assert sanitize_tab_width(-10) == 0
    assert sanitize_tab_width("wide") == 0
    assert sanitize_tab_width(True) == 0
    assert sanitize_tab_width(float("inf")) == 0
    assert sanitize_tab_height(None) == 0
    # 指定時は押せる下限〜上限へ寄せる
    assert sanitize_tab_width(1) == 40
    assert sanitize_tab_width(160) == 160
    assert sanitize_tab_width(9999) == 400
    assert sanitize_tab_height(1) == 18
    assert sanitize_tab_height(28) == 28
    assert sanitize_tab_height(9999) == 80


def test_tab_qss_rules_are_outer_size():
    from openjane.tabsize import tab_qss_rules
    # 自動はルールなし（従来通り）
    assert tab_qss_rules(0, 0) == []
    # 外形160x28 → テーマpadding（左右14・上下7）を引いた
    # 内容サイズ。多段ボタン（固定160x28）と外形が揃う
    assert tab_qss_rules(160, 28) == [
        "min-width:132px;max-width:132px",
        "min-height:14px;max-height:14px"]
    # 片方だけ指定も可
    assert tab_qss_rules(0, 30) == [
        "min-height:16px;max-height:16px"]


def test_tab_padding_matches_theme():
    # tabsize の padding 前提がテーマとずれたら気づけるように
    theme = _src("theme.py")
    assert theme.count(
        "QTabBar::tab { background: transparent; "
        "padding: 7px 14px;") == 2


def test_settings_dialog_has_tab_size_spins():
    text = _src("settings_dialog.py")
    for name in ("board_tab_width", "board_tab_height",
                 "thread_tab_width", "thread_tab_height"):
        assert f"self.{name} = tab_size_spin(" in text
        assert f"settings.{name} = sanitize_tab_" in text
    # 両方自動に戻しても旧共通設定が復活しない
    assert "settings.tab_width = 0" in text
    assert "settings.tab_height = 0" in text
    # 0 は「自動」と表示する
    assert 'setSpecialValueText("自動")' in text


def test_tab_size_wiring():
    viewops = _src("viewops.py")
    # 幅・高さは1画面で設定（高さキャンセルで幅が消えない）
    body = viewops[viewops.index("def set_tab_size"):]
    body = body[:body.index("def _tab_bar_qss")]
    assert "QInputDialog" not in body
    assert "width_spin" in body and "height_spin" in body
    # 通常タブは外形換算QSS、多段は固定サイズで同じ外形
    assert "tab_qss_rules(" in viewops
    assert "set_button_size(self.settings.board_tab_width," in viewops
    assert "set_button_size(self.settings.thread_tab_width," in viewops
    # 設定保存後に多段ボタン・板タブ容器へ即反映する
    app = _src("app.py")
    settings_body = app[app.index("def open_settings"):]
    settings_body = settings_body[:settings_body.index(
        "def reload_skin")]
    assert "self.apply_tab_size()" in settings_body
    # 読み込み時も下限へ寄せる
    config = _src("config.py")
    assert "sanitize_tab_width" in config
    assert "sanitize_tab_height" in config


def test_tab_qss_rules_min_size_is_exact_outer():
    from openjane.tabsize import tab_qss_rules
    # 最小指定でも内容サイズの下限で外形が膨らまない
    # （高さ18〜21が外形22になり多段ボタンと揃わなかった）
    assert tab_qss_rules(40, 18) == [
        "min-width:12px;max-width:12px",
        "min-height:4px;max-height:4px"]
    assert tab_qss_rules(0, 21) == [
        "min-height:7px;max-height:7px"]
    # 異常値（NaN・文字列・巨大・負）は自動／上限へ寄せる
    assert tab_qss_rules(float("nan"), "28") == []
    assert tab_qss_rules(10 ** 30, -5) == [
        "min-width:372px;max-width:372px"]


def test_tab_size_save_failure_still_applies():
    viewops = _src("viewops.py")
    body = viewops[viewops.index("def set_tab_size"):]
    body = body[:body.index("def _tab_bar_qss")]
    # 保存より先に表示へ反映し、保存失敗は理由を添える
    # （保存が先だと失敗時に例外で適用ごと止まっていた）
    assert body.index("self.apply_tab_size()") < \
        body.index("self.settings.save(")
    assert "except OSError" in body
    assert "保存できませんでした" in body
    # 設定画面側も保存失敗で反映を止めず、最後に理由を出す
    app = _src("app.py")
    settings_body = app[app.index("def open_settings"):]
    settings_body = settings_body[:settings_body.index(
        "def reload_skin")]
    assert "settings_error" in settings_body
    assert "except OSError" in settings_body
    assert settings_body.index("settings_error") < \
        settings_body.index("self.apply_tab_size()")


def test_legacy_tab_size_always_cleared_on_apply():
    # 手編集で旧共通設定と新設定が両方ある場合も旧を消す
    # （残すと全て0=自動へ戻したときに古い値が復活する）
    viewops = _src("viewops.py")
    body = viewops[viewops.index("def apply_tab_size"):]
    body = body[:body.index("def _sync_multi_row_actions")]
    migration = body.index("self.settings.thread_tab_height = " 
                           "self.settings.tab_height")
    clear = body.index("self.settings.tab_width = 0", migration)
    # クリアは移行ifの外（インデント8）にある
    line = body[body.rindex("\n", 0, clear) + 1:
                body.index("\n", clear)]
    assert line == "        self.settings.tab_width = 0"
