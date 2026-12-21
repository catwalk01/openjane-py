"""既定スキンのテーマ別パレットと見た目の回帰テスト。

QTextBrowser は CSS 変数・@media を解釈しないため、既定
スキンの色トークンが描画時に実色へ解決されること、Jane 系
スキン（トークン無し）が書き換えられないことを固定する。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from openjane.colors import thread_font_style_block  # noqa: E402
from openjane.model import Res, Thread  # noqa: E402
from openjane.skin import (  # noqa: E402
    THEME_CSS_PALETTES, Skin, resolve_theme_css)

DEFAULT = ROOT / "skins" / "default"


def _thread():
    res = [Res(number=i, name="名無しさん",
               mail="sage" if i == 2 else "",
               date_id=f"2026/12/21(月) 19:0{i}:00 ID:abc{i}",
               body=f"本文{i}", title="")
           for i in (1, 2, 3, 4)]
    return Thread(board_url="https://example.5ch.io/board/",
                  dat_name="1700000000", title="テストスレ",
                  res_count=100, res_list=res)


def _render(theme):
    skin = Skin(DEFAULT, theme=theme)
    html = skin.render_thread(
        _thread(), {i: f"本文{i}" for i in range(1, 5)},
        new_from=3, bookmark_at=2, total_count=100,
        my_post_numbers={1}, reply_numbers={3},
        marked_numbers={4})
    return skin, html


def test_default_skin_tokens_resolved_both_themes():
    for theme in ("light", "dark"):
        skin, html = _render(theme)
        palette = THEME_CSS_PALETTES[theme]
        assert "__OJ_" not in html
        assert "var(--" not in html
        assert "@media" not in html
        assert palette["SURFACE"] in html
        assert palette["TEXT"] in html
        assert skin.base_colors() == (palette["BG"],
                                      palette["TEXT"])
    _skin, light = _render("light")
    _skin, dark = _render("dark")
    assert THEME_CSS_PALETTES["light"]["SURFACE"] in light
    assert THEME_CSS_PALETTES["dark"]["SURFACE"] in dark
    assert THEME_CSS_PALETTES["light"]["SURFACE"] not in dark


def test_default_skin_hierarchy_and_badges():
    _skin, html = _render("light")
    assert 'class="thread-title"' in html
    assert "100 レス" in html
    assert 'class="res my"' in html
    assert 'class="res new reply"' in html
    assert 'class="res new marked"' in html
    assert "badge-new" in html and ">NEW<" in html
    assert "badge-my" in html and ">自分<" in html
    assert "badge-reply" in html and ">返信<" in html
    assert "badge-marked" in html and ">重要<" in html
    assert 'class="bookmark"' in html
    assert 'class="new-mark-line"' in html
    # マーカーの残骸が属性や本文に残らない
    assert "MYPOST" not in html
    assert "REPLYBEGIN" not in html
    assert "MARKBEGIN" not in html


def test_default_skin_popup_uses_same_palette():
    skin, _html = _render("dark")
    res = _thread().res_list[0]
    popup = skin.render_popup(res, "本文", my_post=True)
    assert "__OJ_" not in popup
    assert "<style>" in popup
    assert THEME_CSS_PALETTES["dark"]["SURFACE"] in popup
    assert "badge-my" in popup
    assert THEME_CSS_PALETTES["dark"]["BORDER"] \
        in skin.popup_stylesheet()
    # コピー用プレーンテキストに CSS が混ざらない
    from openjane.popup_chain import popup_plain_text
    plain = popup_plain_text(popup)
    assert "background-color" not in plain
    assert "本文" in plain


def test_jane_skin_without_tokens_untouched(tmp_path):
    (tmp_path / "Res.html").write_text(
        "<div><NUMBER/> <MESSAGE/></div>", encoding="utf-8")
    (tmp_path / "style.css").write_text(
        "body{background-color:#123456;color:#abcdef}",
        encoding="utf-8")
    skin = Skin(tmp_path, theme="dark")
    html = skin.render_thread(_thread(), {1: "a", 2: "b",
                                          3: "c", 4: "d"})
    assert "#123456" in html
    assert THEME_CSS_PALETTES["dark"]["SURFACE"] not in html
    # attrib 無し・トークン無しでは従来通り色を持たない
    assert skin.base_colors() == ("", "")
    popup = skin.render_popup(_thread().res_list[0], "本文")
    assert "<style>" not in popup


def test_attrib_colors_win_over_tokens(tmp_path):
    (tmp_path / "Res.html").write_text(
        "<div><NUMBER/> <MESSAGE/></div>", encoding="utf-8")
    (tmp_path / "style.css").write_text(
        "body{background-color:__OJ_BG__;color:__OJ_TEXT__}",
        encoding="utf-8")
    (tmp_path / "attrib.ini").write_text(
        "[COLOR]\nTextAttrib0=000000FF,0\n"
        "TextViewColor=00332211\n", encoding="utf-8")
    skin = Skin(tmp_path, theme="light")
    background, base = skin.base_colors()
    assert background == "#112233"
    assert base == "#ff0000"
    css = resolve_theme_css(skin.css, "light", background, base)
    assert "#112233" in css and "#ff0000" in css
    assert "__OJ_" not in css


def test_theme_switch_and_font_block_ratios():
    skin = Skin(DEFAULT, theme="light")
    assert skin.set_theme("dark") is True
    assert skin.set_theme("dark") is False
    assert skin.set_theme("unknown") is True
    assert skin.theme == "light"
    block = thread_font_style_block("", 20)
    assert ".thread-title{font-size:25px}" in block
    assert ".thread-meta{font-size:16px}" in block
    assert ".badge{font-size:13px}" in block


def test_theme_wiring():
    app = (ROOT / "src/openjane/app.py").read_text(
        encoding="utf-8")
    viewops = (ROOT / "src/openjane/viewops.py").read_text(
        encoding="utf-8")
    threadops = (ROOT / "src/openjane/threadops.py").read_text(
        encoding="utf-8")
    assert "Skin(skin_dir, theme=self.settings.theme)" in app
    assert "apply_theme(self.settings.theme, rerender=False)" in app
    assert "skin.set_theme(self.settings.theme)" in viewops
    assert "self._rerender_all_tabs()" in viewops
    assert "theme=self.settings.theme" in threadops
