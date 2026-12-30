"""投稿日時・ID欄のフォント設定（MaruGoR-AA 等）のテスト。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from openjane.colors import (  # noqa: E402
    AREAS, FONT_ONLY_AREAS, date_font_family_css, date_id_font,
    sanitize_area_styles)
from openjane.config import Settings  # noqa: E402
from openjane.model import Res, Thread  # noqa: E402
from openjane.skin import Skin, id_popup_html, wrap_date_font  # noqa: E402

SRC = ROOT / "src" / "openjane"
RULES = [(2, "#ff7d7d"), (5, "#1565c0"), (10, "#e65100"),
         (20, "#c62828")]
DATE = "2026/12/22(火) 15:04:43.11 ID:abcd1234 BE:123-2BP(2000)"


def _res(number=1, date_id=DATE):
    return Res(number=number, name="名無し", mail="sage",
               date_id=date_id, body="本文")


def test_area_registered_font_only_and_sanitized():
    assert "date_id" in [key for key, _l, _p in AREAS]
    assert FONT_ONLY_AREAS == {"date_id"}
    out = sanitize_area_styles({"date_id": {
        "font_family": "MaruGoR-AA", "font_size": 13,
        "font_color": "#ff0000", "background": "#000000"}})
    # 色は日時色・ID着色を保つため持たせない
    assert out["date_id"]["font_family"] == "MaruGoR-AA"
    assert out["date_id"]["font_size"] == 13
    assert out["date_id"]["font_color"] == ""
    assert out["date_id"]["background"] == ""
    # 色だけの指定は未指定に戻る
    assert sanitize_area_styles(
        {"date_id": {"font_color": "#ff0000"}}) == {}


def test_date_id_font_unspecified_and_partial():
    assert date_id_font({}) == ("", 0)
    assert date_id_font({"date_id": {"font_family": "MaruGoR-AA"}}) \
        == ("MaruGoR-AA", 0)
    assert date_id_font({"date_id": {"font_size": 12}}) == ("", 12)
    assert date_id_font({"date_id": {
        "font_family": 'x";}evil', "font_size": "big"}}) == ("xevil", 0)


def test_date_font_family_css_fallbacks():
    css = date_font_family_css("MaruGoR-AA")
    # 指定が先頭、無い環境では日本語フォントへ落とす
    assert css.startswith('"MaruGoR-AA","Yu Gothic UI"')
    assert css.endswith("sans-serif")
    assert date_font_family_css("") == ""
    # 代替先と同じ名前を重ねない
    assert date_font_family_css("Yu Gothic UI").count(
        "Yu Gothic UI") == 1


def test_wrap_date_font_unspecified_is_unchanged():
    # フォント未指定でも日時欄の境界マーカーだけは付く
    # （日時だけ縦ヒンティングを当てるため。本文には付かない）
    assert wrap_date_font("<b>x</b>") == (
        '<a name="ojdatestart"></a><b>x</b>'
        '<a name="ojdateend"></a>')
    wrapped = wrap_date_font("x", "MaruGoR-AA", 13)
    assert 'font-family:"MaruGoR-AA"' in wrapped
    assert "font-size:13px" in wrapped
    # サイズだけ・種類だけでも効く
    assert "font-size:12px" in wrap_date_font("x", "", 12)
    assert "font-family" in wrap_date_font("x", "MaruGoR-AA", 0)
    assert "font-size" not in wrap_date_font("x", "MaruGoR-AA", 0)


def test_thread_and_popup_use_date_font():
    skin = Skin(ROOT / "skins" / "default")
    thread = Thread(board_url="https://example.com/board/",
                    dat_name="1.dat", title="t",
                    res_list=[_res(1), _res(2),
                              _res(3, DATE.replace(
                                  "abcd1234", "efgh5678"))])
    html = skin.render_thread(
        thread, {1: "本文", 2: "本文", 3: "本文"},
        id_color_rules=RULES,
        date_font_family="MaruGoR-AA", date_font_size=13)
    assert html.count('font-family:"MaruGoR-AA"') == 3
    assert "font-size:13px" in html
    # ID着色・下線なし・日時色は維持
    assert "#454545" in html  # 1回目
    assert "#ff7d7d" in html  # 2回目・BEリンク
    assert "text-decoration:none" in html
    popup = skin.render_popup(
        _res(1), "本文", id_color_rules=RULES,
        id_counts={"abcd1234": 1},
        date_font_family="MaruGoR-AA", date_font_size=12)
    assert 'font-family:"MaruGoR-AA"' in popup
    assert "font-size:12px" in popup
    # 未指定なら従来通り（日時欄にフォント指定を出さない）
    plain = skin.render_popup(
        _res(1), "本文", id_color_rules=RULES,
        id_counts={"abcd1234": 1})
    assert "MaruGoR-AA" not in plain


def test_id_popup_uses_date_font_with_and_without_skin():
    res_list = [_res(1), _res(2)]
    skin = Skin(ROOT / "skins" / "default")
    with_skin = id_popup_html(
        res_list, "abcd1234", RULES, skin=skin, compact=True,
        date_font_family="MaruGoR-AA", date_font_size=12)
    assert with_skin.count('font-family:"MaruGoR-AA"') == 2
    without_skin = id_popup_html(
        res_list, "abcd1234", RULES,
        date_font_family="MaruGoR-AA", date_font_size=12)
    assert without_skin.count('font-family:"MaruGoR-AA"') == 2


def test_settings_roundtrip(tmp_path):
    settings = Settings()
    settings.area_styles = {"date_id": {
        "font_family": "MaruGoR-AA", "font_size": 13}}
    path = tmp_path / "config.json"
    settings.save(path)
    loaded = Settings.load(path)
    assert date_id_font(loaded.area_styles) == ("MaruGoR-AA", 13)


def test_wiring():
    settings_dialog = ((SRC / "settings_dialog.py").read_text(encoding="utf-8") + (SRC / "settings_pages.py").read_text(encoding="utf-8"))
    # フォントだけの領域は文字色・背景色ボタンを無効化し、
    # 一括適用でも色を持ち込まない。未インストール時は理由表示
    assert "FONT_ONLY_AREAS" in settings_dialog
    assert "代替表示中" in settings_dialog
    assert "font_family_installed" in settings_dialog
    threadops = (SRC / "threadops.py").read_text(encoding="utf-8")
    # 本表示とポップアップ共通の引数で渡す
    assert '"date_font_family": date_family' in threadops
    assert "date_font_family=_date_family" in threadops
    popupops = ((SRC / "popupops.py").read_text(encoding="utf-8") + (SRC / "thumbnailops.py").read_text(encoding="utf-8"))
    # レス系ポップアップは自動縮小で日時サイズに上限を付けるため
    # kwargs を変数で受け、共通経路で上限を付けてから渡す
    assert popupops.count("kwargs = self._res_color_kwargs(thread)") >= 3
    assert "_compact_res_kwargs(kwargs, font_size)" in popupops
    assert 'result["date_font_size"] = font_size' in popupops


def test_broken_font_sizes_do_not_crash_or_shrink():
    # 手編集 config は sanitize で落ちるが、解決関数へ未サニタイズ
    # の値が渡っても inf で落ちたり bool が6pxになったりしない
    from openjane.colors import thread_font_style_block, thread_view_font
    for broken in (float("inf"), float("-inf"), float("nan"),
                   True, "big", None):
        assert date_id_font(
            {"date_id": {"font_size": broken}}) == ("", 0)
        assert "font-size" not in wrap_date_font("x", "", broken)
    assert thread_view_font(
        {"thread_view": {"font_size": float("inf")}}, 15) == ("", 15)
    assert "font-size:15px" in thread_font_style_block(
        "", float("inf"))


def test_font_family_installed_unknown_when_no_families():
    # フォント一覧自体が取れないときは「未インストール」と
    # 断定せず判定不可（代替表示ラベルを出さない）
    import types

    from openjane.colors import font_family_installed

    def with_families(families):
        fake_gui = types.ModuleType("PySide6.QtGui")
        fake_gui.QFontDatabase = types.SimpleNamespace(
            families=lambda: families)
        fake_pkg = types.ModuleType("PySide6")
        fake_pkg.QtGui = fake_gui
        saved = {name: sys.modules.get(name)
                 for name in ("PySide6", "PySide6.QtGui")}
        sys.modules["PySide6"] = fake_pkg
        sys.modules["PySide6.QtGui"] = fake_gui
        try:
            return font_family_installed("MaruGoR-AA")
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module

    assert with_families([]) is None
    assert with_families(["marugor-aa"]) is True
    assert with_families(["Yu Gothic UI"]) is False
    assert font_family_installed("") is None
    assert font_family_installed(None) is None


def test_font_dialog_result_order_is_ok_then_font():
    # PySide6 の QFontDialog.getFont は (ok, font) の順で返す
    # （getText/getInt の (value, ok) と逆）。逆に受けると
    # font が bool になり pixelSize() で AttributeError になって
    # フォント選択がプレビューにも保存にも反映されなかった
    # （実機 crash.log で確定）
    from openjane.colors import font_choice_from_dialog_result

    class FakeFont:
        def __init__(self, family="MaruGoR-AA", pixel=13,
                     point=0.0):
            self._family = family
            self._pixel = pixel
            self._point = point

        def family(self):
            return self._family

        def pixelSize(self):
            return self._pixel

        def pointSizeF(self):
            return self._point

    assert font_choice_from_dialog_result(
        (True, FakeFont())) == {
            "font_family": "MaruGoR-AA", "font_size": 13}
    # キャンセルは変更なし
    assert font_choice_from_dialog_result(
        (False, FakeFont())) is None
    # ポイントサイズだけのフォントは px へ換算、範囲へ寄せる
    assert font_choice_from_dialog_result(
        (True, FakeFont(pixel=-1, point=12.0)))["font_size"] == 16
    assert font_choice_from_dialog_result(
        (True, FakeFont(pixel=999)))["font_size"] == 72
    # 設定画面が逆順で受けていないこと（全領域のフォント
    # ボタン共通経路。一括適用も同じ choose_font を通る）
    dialog = ((SRC / "settings_dialog.py").read_text(encoding="utf-8") + (SRC / "settings_pages.py").read_text(encoding="utf-8"))
    assert "font, ok = QFontDialog.getFont" not in dialog
    assert "font_choice_from_dialog_result" in dialog
