"""小さい日時表示がギザギザにならないフォント描画指定の回帰テスト。

Qt 既定（Windows + DirectWrite のフルヒンティング）では
13px前後の英数字（投稿日時・ID）がピクセル格子へ強く寄せ
られて縦棒の太さが揃わずギザギザに見える。縦ヒンティング
＋アンチエイリアス優先を全表示面へ当てることと、既定
フォントの先頭が日本語フォント（日時も本文と同じ種類）に
なっていることを固定する。
"""

import enum
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

ROOT = Path(__file__).resolve().parent.parent


class _FakeQFont:
    class HintingPreference(enum.Enum):
        PreferDefaultHinting = 0
        PreferNoHinting = 1
        PreferVerticalHinting = 2
        PreferFullHinting = 3

    class StyleStrategy(enum.Flag):
        PreferDefault = 0
        PreferOutline = 0x2
        PreferAntialias = 0x80
        NoAntialias = 0x100

    def __init__(self, other=None):
        self.hinting = (other.hinting if other is not None
                        else self.HintingPreference
                        .PreferDefaultHinting)
        self.strategy = (other.strategy if other is not None
                         else self.StyleStrategy.PreferDefault)

    def setHintingPreference(self, value):
        self.hinting = value

    def styleStrategy(self):
        return self.strategy

    def setStyleStrategy(self, value):
        self.strategy = value


def _smooth(font):
    fake_gui = types.ModuleType("PySide6.QtGui")
    fake_gui.QFont = _FakeQFont
    fake_pkg = types.ModuleType("PySide6")
    fake_pkg.QtGui = fake_gui
    saved = {name: sys.modules.get(name)
             for name in ("PySide6", "PySide6.QtGui")}
    sys.modules["PySide6"] = fake_pkg
    sys.modules["PySide6.QtGui"] = fake_gui
    try:
        from openjane.colors import smooth_text_font
        return smooth_text_font(font)
    finally:
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


def test_smooth_text_font_vertical_hinting_and_antialias():
    result = _smooth(_FakeQFont())
    assert result.hinting is (
        _FakeQFont.HintingPreference.PreferVerticalHinting)
    assert _FakeQFont.StyleStrategy.PreferAntialias in result.strategy
    assert _FakeQFont.StyleStrategy.NoAntialias not in result.strategy


def test_smooth_text_font_clears_no_antialias_keeps_others():
    font = _FakeQFont()
    font.strategy = (_FakeQFont.StyleStrategy.NoAntialias
                     | _FakeQFont.StyleStrategy.PreferOutline)
    result = _smooth(font)
    assert _FakeQFont.StyleStrategy.NoAntialias not in result.strategy
    assert _FakeQFont.StyleStrategy.PreferOutline in result.strategy
    assert _FakeQFont.StyleStrategy.PreferAntialias in result.strategy
    # 元のフォントは書き換えない
    assert font.hinting is (
        _FakeQFont.HintingPreference.PreferDefaultHinting)


def test_smooth_applied_on_all_text_surfaces():
    colors = (ROOT / "src/openjane/colors.py").read_text(
        encoding="utf-8")
    # 領域スタイル・ウィジェットフォントの中央経路
    assert colors.count("smooth_text_font") >= 3
    dialogs = (ROOT / "src/openjane/dialogs.py").read_text(
        encoding="utf-8")
    # スレビュー文書の既定フォント（日時表示の描画指定の源）
    assert "smooth_text_font(font)" in dialogs
    assert "setDefaultFont(font)" in dialogs
    popupops = (ROOT / "src/openjane/popupops.py").read_text(
        encoding="utf-8")
    assert "smooth_text_font(font)" in popupops
    viewops = (ROOT / "src/openjane/viewops.py").read_text(
        encoding="utf-8")
    # アプリフォントと文字サイズ適用経路
    assert viewops.count("smooth_text_font") >= 2


def test_default_family_starts_with_japanese_font():
    # 日時・ID等の英数字だけ Segoe UI になると本文と質感が
    # 揃わない。既定スキンとアプリフォントとも日本語先頭
    css = (ROOT / "skins/default/style.css").read_text(
        encoding="utf-8")
    assert 'font-family: "Yu Gothic UI", "Segoe UI"' in css
    viewops = (ROOT / "src/openjane/viewops.py").read_text(
        encoding="utf-8")
    assert '["Yu Gothic UI", "Segoe UI"' in viewops
