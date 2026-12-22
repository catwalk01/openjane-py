"""本文と日時欄で描画指定を分ける回帰テスト。

縦ヒンティング＋AA優先を全体へ当てたら日時（小さい英数字）
は滑らかになった一方、スキンの本文がギザギザになった
（実機報告）。本文等の既定フォントは Qt 既定描画へ戻し、
日時欄だけ境界マーカー範囲へ縦ヒンティングを当てること、
既定フォントの先頭が日本語フォントなことを固定する。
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


def test_body_font_back_to_default_hinting():
    # 本文へ縦ヒンティングを継がせない（スキン本文の
    # ギザギザ再発防止）。前回までの全体適用も剥がす
    font = _FakeQFont()
    font.hinting = _FakeQFont.HintingPreference.PreferVerticalHinting
    font.strategy = _FakeQFont.StyleStrategy.PreferAntialias
    result = _smooth(font)
    assert result.hinting is (
        _FakeQFont.HintingPreference.PreferDefaultHinting)
    assert _FakeQFont.StyleStrategy.PreferAntialias not in result.strategy
    assert _FakeQFont.StyleStrategy.NoAntialias not in result.strategy


def test_smooth_text_font_clears_no_antialias_keeps_others():
    font = _FakeQFont()
    font.strategy = (_FakeQFont.StyleStrategy.NoAntialias
                     | _FakeQFont.StyleStrategy.PreferOutline)
    result = _smooth(font)
    assert _FakeQFont.StyleStrategy.NoAntialias not in result.strategy
    assert _FakeQFont.StyleStrategy.PreferOutline in result.strategy
    assert _FakeQFont.StyleStrategy.PreferAntialias not in result.strategy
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
    # 文書既定フォントは本文優先（既定描画）、日時欄だけ
    # setHtml 後に文字単位で縦ヒンティングを当てる
    assert "smooth_text_font(font)" in dialogs
    assert "setDefaultFont(font)" in dialogs
    assert "apply_date_hinting(self.document())" in dialogs
    datehint = (ROOT / "src/openjane/datehint.py").read_text(
        encoding="utf-8")
    assert "PreferVerticalHinting" in datehint
    assert "setFontHintingPreference" in datehint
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


def test_date_hint_ranges_pairing():
    from openjane.datehint import date_hint_ranges
    assert date_hint_ranges([
        ("start", 10), ("end", 30),
        ("start", 50), ("end", 50),   # 空範囲は捨てる
        ("end", 70),                  # 対応しない終了
        ("start", 90),                # 閉じていない開始
    ]) == [(10, 30)]
    # 開始が重なったら後の開始を正とし、本文へ広げない
    assert date_hint_ranges([
        ("start", 0), ("start", 10), ("end", 20)]) == [(10, 20)]
    assert date_hint_ranges([]) == []
    assert date_hint_ranges(None) == []


def test_date_markers_wrap_only_date():
    from openjane.datehint import DATE_END_MARKER, DATE_START_MARKER
    from openjane.model import Res, Thread
    from openjane.skin import Skin
    skin = Skin(ROOT / "skins" / "default")
    thread = Thread(
        board_url="https://example.com/board/", dat_name="1.dat",
        title="t",
        res_list=[Res(number=1, name="名無し", mail="",
                      date_id="2026/12/22 ID:abcd1234",
                      body="本文テキスト")])
    html = skin.render_thread(thread, {1: "本文テキスト"})
    assert html.count(DATE_START_MARKER) == 1
    assert html.count(DATE_END_MARKER) == 1
    # マーカーは日時欄を包み、本文は包まない
    start = html.index(DATE_START_MARKER)
    end = html.index(DATE_END_MARKER)
    assert start < html.index("2026/12/22") < end
    assert not (start < html.index("本文テキスト") < end)
