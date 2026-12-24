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


def test_multi_row_fixed_width_packing():
    from openjane.tabsize import (effective_multi_row_width,
                                  multi_row_text_width,
                                  pack_multi_row_rows)
    # バーより広い指定はバー内側で頭打ち、自動は0のまま
    assert effective_multi_row_width(240, 500) == 240
    assert effective_multi_row_width(240, 180) == 180
    assert effective_multi_row_width(0, 180) == 0
    assert effective_multi_row_width(240, 0) == 240
    assert effective_multi_row_width("wide", 180) == 0
    # ちょうど収まる分は同じ行（行末の間隔を数え過ぎない）。
    # 160*3+2*2=484。以前は末尾の間隔分で3個目が落ちていた
    assert pack_multi_row_rows([160] * 5, 484) == [
        [0, 1, 2], [3, 4]]
    assert pack_multi_row_rows([160] * 3, 483) == [
        [0, 1], [2]]
    # 幅未確定は8個/行で仮置き、単独で超える幅も1行に置く
    assert pack_multi_row_rows([160] * 10, 0) == [
        list(range(8)), [8, 9]]
    assert pack_multi_row_rows([500, 100], 300) == [[0], [1]]
    assert pack_multi_row_rows([], 300) == []
    # 文字幅は padding・枠線（＋状態マーク）分を引く
    assert multi_row_text_width(160) == 160 - 34
    assert multi_row_text_width(160, has_mark=True) == 160 - 52
    assert multi_row_text_width(20) == 0


def test_multi_row_fixed_width_elides_and_presets():
    tabbar = _src("tabbar.py")
    # 固定幅では末尾省略（中央で両端が切れない）、
    # ツールチップ空でも全文が分かる
    assert "ElideRight" in tabbar
    assert "pack_multi_row_rows(widths, available)" in tabbar
    assert "or self._button_text(index)" in tabbar
    viewops = _src("viewops.py")
    # プリセットと数値欄が双方向同期し、入力確定で
    # 下限未満の表示が実効値へそろう
    assert "TAB_WIDTH_PRESETS" in viewops
    assert "width_preset.currentIndexChanged.connect" in viewops
    assert "width_spin.valueChanged.connect(sync_preset)" in viewops
    assert "width_spin.editingFinished.connect" in viewops
    assert "固定幅プリセット" in viewops
    # 多段ONで固定幅未設定なら設定場所を案内する
    assert "タブ固定幅・サイズの設定…" in viewops
    settings = _src("settings_dialog.py")
    assert "板タブの固定幅" in settings
    assert "スレタブの固定幅" in settings
    assert "spin.editingFinished.connect" in settings
    # メニュー名も固定幅が分かる形へ（旧 MenuConfig 指定は
    # normalize_label の別名で引き継ぐ）
    from openjane.menuconfig import normalize_label
    assert normalize_label("タブサイズの設定…") == \
        "タブ固定幅・サイズの設定"
    assert normalize_label("タブ固定幅・サイズの設定…") == \
        "タブ固定幅・サイズの設定"
    assert "タブ固定幅・サイズの設定…" in _src("contextmenus.py")
