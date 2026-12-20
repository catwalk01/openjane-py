"""タイトル列幅ドラッグ（自動幅／固定幅）の回帰テスト。"""
from pathlib import Path

from openjane.config import Settings
from openjane.listcolumns import (DEFAULT_COLUMN_WIDTHS,
                                  THREAD_COLUMNS, auto_title_width,
                                  column_widths_to_save,
                                  sanitize_column_widths)

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def test_title_width_sanitized_and_roundtrips(tmp_path):
    # ドラッグで固定したタイトル幅は保存対象（従来は落とされていた）
    assert sanitize_column_widths({"タイトル": 300}) == {"タイトル": 300}
    assert sanitize_column_widths({"タイトル": 10}) == {"タイトル": 60}
    assert sanitize_column_widths({"タイトル": 99999}) == {
        "タイトル": 2000}
    assert sanitize_column_widths({"タイトル": "x"}) == {}
    settings = Settings()
    settings.thread_column_widths = {"タイトル": 640, "増レス": 90}
    path = tmp_path / "config.json"
    settings.save(path)
    assert Settings.load(path).thread_column_widths == {
        "タイトル": 640, "増レス": 90}


def test_auto_title_width_fills_remaining():
    others = [48, 56, 56, 56, 116, 72, 130]
    assert auto_title_width(1200, others) == 1200 - sum(others)
    # 狭いウィンドウでは最小幅を保つ（横スクロールで届く）
    assert auto_title_width(300, others) == 60
    assert auto_title_width(0, []) == 60
    # 列を隠したらその分タイトルが広がる
    assert auto_title_width(1200, others[:-1]) > \
        auto_title_width(1200, others)


def test_save_only_fixed_title_and_non_default_others():
    widths = {name: DEFAULT_COLUMN_WIDTHS[col]
              for col, name in enumerate(THREAD_COLUMNS)}
    widths["タイトル"] = 700
    widths["板"] = 200
    # 自動幅ではタイトルを保存しない（次回起動も自動幅）
    assert column_widths_to_save(widths, title_auto=True) == {"板": 200}
    # 固定したら既定値と同じでも保存する（自動へ戻らない）
    widths["タイトル"] = DEFAULT_COLUMN_WIDTHS[1]
    assert column_widths_to_save(widths, title_auto=False) == {
        "タイトル": DEFAULT_COLUMN_WIDTHS[1], "板": 200}
    # 壊れた値は落とす
    widths["タイトル"] = float("nan")
    widths["レス"] = "x"
    assert column_widths_to_save(widths, title_auto=False) == {"板": 200}


def test_wiring_draggable_title_and_reset_paths():
    app = _src("app.py")
    # Stretch 固定だと境界をドラッグできないので使わない
    assert "ResizeMode.Stretch" not in app
    assert "self._setup_thread_columns(header)" in app
    assert "ColumnOpsMixin" in app
    # 列の表示／非表示で自動幅を当て直す
    visibility = app[app.index("def apply_column_visibility"):]
    assert "self._fit_title_column()" in visibility[:400]

    columnops = _src("columnops.py")
    assert "QHeaderView.ResizeMode.Interactive" in columnops
    assert "header.sectionResized.connect(self._on_section_resized)" \
        in columnops
    # ドラッグしたタイトル幅を固定として優先する
    assert "self._title_column_auto = False" in columnops
    # 自動幅へ戻す手段（見出し右クリック＋境界ダブルクリック）
    assert "sectionHandleDoubleClicked" in columnops
    assert "タイトル列を自動幅に戻す" in columnops
    assert "列幅を既定に戻す" in columnops
    # プログラム側の幅変更で固定化しない
    assert "_applying_column_widths" in columnops

    # ウィンドウ／ペインのリサイズで自動幅が追随する
    inputops = _src("inputops.py")
    assert "QEvent.Type.Resize" in inputops
    assert "_fit_title_column" in inputops


def test_dragged_width_clamped_to_saved_limits():
    from openjane.listcolumns import clamp_dragged_width
    # 表示と保存の上下限がずれると再起動で幅が跳ねる
    assert clamp_dragged_width("タイトル", 30) == 60
    assert clamp_dragged_width("タイトル", 3000) == 2000
    assert clamp_dragged_width("タイトル", 640) == 640
    assert clamp_dragged_width("板", 10) == 24
    assert clamp_dragged_width("板", 1500) == 800
    assert clamp_dragged_width("板", 200) == 200


def test_adjacent_column_width_leaks_closed():
    columnops = _src("columnops.py")
    # ドラッグ直後の終了でデバウンス待ちの幅が消えない
    assert "def _capture_column_widths" in columnops
    app = _src("app.py")
    close = app[app.index("def closeEvent"):]
    assert "_capture_column_widths" in close[:2000]
    # 保存失敗を成功メッセージで上書きせず、再試行できる
    assert "_column_widths_dirty" in columnops
    assert "if self._save_column_widths():" in columnops
    # since列のフォント由来の自動拡大をユーザー幅として保存しない
    viewops = _src("viewops.py")
    widen = viewops[viewops.index("def _widen_since_column"):]
    assert "_applying_column_widths = True" in widen[:1200]
    # 縦スクロールバー出現（viewport幅変化）でも自動幅が追随
    inputops = _src("inputops.py")
    assert "_table.viewport()" in inputops
