"""勢い着色（閾値以上を赤く太字）の回帰テスト。"""
import json
import math
from pathlib import Path

from openjane.config import Settings
from openjane.listcolumns import (
    COL_MOMENTUM, DEFAULT_MOMENTUM_COLOR,
    DEFAULT_MOMENTUM_THRESHOLD, momentum_highlighted,
    sanitize_momentum_color, sanitize_momentum_threshold)

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def test_defaults_are_10000_and_red():
    settings = Settings()
    assert settings.momentum_highlight_enabled is True
    assert settings.momentum_highlight_threshold == 10000
    assert DEFAULT_MOMENTUM_THRESHOLD == 10000
    assert settings.momentum_highlight_color == \
        DEFAULT_MOMENTUM_COLOR == "#d32f2f"
    assert COL_MOMENTUM == 6


def test_highlighted_at_and_above_threshold_only():
    assert momentum_highlighted(10000, True, 10000)
    assert momentum_highlighted(10000.04, True, 10000)
    assert not momentum_highlighted(9999.99, True, 10000)
    # 表示丸めで 10000.0 に見えても生の値が未満なら着色しない
    assert not momentum_highlighted(9999.96, True, 10000)
    assert momentum_highlighted(500, True, 500)
    assert not momentum_highlighted(499.9, True, 500)
    # 閾値0でも勢い0（空欄・未取得）は着色しない
    assert momentum_highlighted(0.1, True, 0)
    assert not momentum_highlighted(0, True, 0)


def test_disabled_and_unknown_values_not_highlighted():
    assert not momentum_highlighted(99999, False, 10000)
    assert not momentum_highlighted(99999, "yes", 10000)
    for value in (None, "", "12345", True, math.nan, math.inf):
        assert not momentum_highlighted(value, True, 10000)


def test_sanitize_threshold_and_color():
    assert sanitize_momentum_threshold(500) == 500
    assert sanitize_momentum_threshold(500.9) == 500
    assert sanitize_momentum_threshold(-5) == 0
    assert sanitize_momentum_threshold(10 ** 12) == 10000000
    for value in (None, "10000", True, math.nan, math.inf):
        assert sanitize_momentum_threshold(value) == 10000
    assert sanitize_momentum_color("#FF0000") == "#ff0000"
    assert sanitize_momentum_color(" #00ff00 ") == "#00ff00"
    for value in (None, "", "red", "#fff", "#gggggg", 123):
        assert sanitize_momentum_color(value) == "#d32f2f"


def test_settings_load_sanitize_and_roundtrip(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "momentum_highlight_enabled": False,
        "momentum_highlight_threshold": 3000,
        "momentum_highlight_color": "#0000FF",
    }), encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.momentum_highlight_enabled is False
    assert loaded.momentum_highlight_threshold == 3000
    assert loaded.momentum_highlight_color == "#0000ff"
    loaded.save(path)
    again = Settings.load(path)
    assert again.momentum_highlight_enabled is False
    assert again.momentum_highlight_threshold == 3000
    assert again.momentum_highlight_color == "#0000ff"
    # 壊れた手編集値は既定（オン・10000・赤）へ寄せる
    path.write_text(json.dumps({
        "momentum_highlight_enabled": "off",
        "momentum_highlight_threshold": "lots",
        "momentum_highlight_color": "red",
    }), encoding="utf-8")
    broken = Settings.load(path)
    assert broken.momentum_highlight_enabled is True
    assert broken.momentum_highlight_threshold == 10000
    assert broken.momentum_highlight_color == "#d32f2f"


def test_row_color_wiring_and_priority():
    threadlist = _src("threadlist.py")
    # 生の勢い（比較値）で判定し、勢い列だけ着色＋太字
    assert "momentum_highlighted(" in threadlist
    assert "Qt.ItemDataRole.UserRole + 1" in threadlist
    assert "col == COL_MOMENTUM" in threadlist
    assert "_momentum_fg" in threadlist
    # 絞り込み一致はタイトル列だけ（勢い列と競合しない）
    assert "col == 1 and self._matcher is not None" in threadlist
    # 選択色は QSS 側がセル文字色より優先（選択中でも読める）
    colors = _src("colors.py")
    assert "::item:selected" in colors
    # スレ一覧の領域文字色・フォントを指定しても ::item の QSS が
    # 勢いセルの前景ブラシ・太字を潰さない（通常文字色はパレット）
    from openjane.colors import area_style, thread_table_qss
    style = area_style({"list": {"font_color": "#111111",
                                 "font_family": "MS PGothic",
                                 "font_size": 16,
                                 "row_odd_background": "#ffffff"}},
                       "list")
    qss = thread_table_qss(style, "light")
    assert "QTableWidget::item{" not in qss
    assert "QTableView::item{" not in qss
    assert "color:#111111" not in qss
    # 設定保存・テーマ切替は apply_area_styles 経由で当て直す
    assert "_refresh_thread_row_colors" in _src("viewops.py")


def test_settings_dialog_wiring():
    dialog = _src("settings_dialog.py")
    assert "勢いの大きいスレを着色する" in dialog
    assert "momentum_highlight_check" in dialog
    assert "momentum_highlight_threshold" in dialog
    assert "momentum_highlight_color_button" in dialog
    assert "着色の色を選択" in dialog
    # チェックのオン/オフで閾値・色選択を有効/無効にする
    assert "momentum_highlight_check.toggled.connect" in dialog
    assert "settings.momentum_highlight_enabled" in dialog
    assert "settings.momentum_highlight_threshold" in dialog
    assert "settings.momentum_highlight_color" in dialog
