"""BEリンク（BE:番号-2BP(2000)）とURLリンク色の回帰テスト。"""

from pathlib import Path

from openjane.beprofile import (be_profile_html, be_profile_url,
                                parse_be_profile, valid_be_number)
from openjane.skin import (THEME_CSS_PALETTES, be_link_color,
                           colorize_date, extract_be)

ROOT = Path(__file__).resolve().parents[1]
RULES = [(2, "#ff7d7d"), (5, "#1565c0"), (10, "#e65100"),
         (20, "#c62828")]
DATE = "2025/11/18(火) 15:42:05.86 ID:G1yGPDtg0 BE:662593167-2BP(2000)"


def test_extract_be_forms():
    assert extract_be(DATE) == ("662593167", "BE:662593167-2BP(2000)")
    assert extract_be("ID:x BE:123-BRZ(11000)") == \
        ("123", "BE:123-BRZ(11000)")
    assert extract_be("BE:123456789") == ("123456789", "BE:123456789")
    assert extract_be("2025/11/18 ID:abc") is None
    assert extract_be("") is None


def test_be_link_colored_like_second_id():
    html = colorize_date(DATE, {"G1yGPDtg0": 1}, RULES,
                         date_color="#626b78")
    assert ('<a href="be:662593167" '
            'style="color:#ff7d7d;text-decoration:none">'
            "BE:662593167-2BP(2000)</a>") in html
    # ID2回目の色を変えたらBEリンクも追随する
    html = colorize_date(DATE, {"G1yGPDtg0": 1},
                         [(2, "#00aa00"), (3, "#1565c0")])
    assert 'href="be:662593167" style="color:#00aa00;' in html
    assert be_link_color([]) == "#ff7d7d"
    assert be_link_color([(5, "#123456")]) == "#123456"


def test_be_link_without_id():
    html = colorize_date("2025/11/18 BE:123-2BP(2000)", {}, RULES)
    assert '<a href="be:123"' in html
    assert "BE:123-2BP(2000)</a>" in html


def test_url_link_color_default_skin_is_light_red():
    # 既定スキンのURLリンクはID2回目と同じ薄赤（両テーマ）
    assert THEME_CSS_PALETTES["light"]["LINK"] == "#ff7d7d"
    assert THEME_CSS_PALETTES["dark"]["LINK"] == "#ff7d7d"
    css = (ROOT / "skins/default/style.css").read_text(
        encoding="utf-8")
    assert ".res-body a.url { color: __OJ_LINK__; }" in css


def test_parse_be_profile_text():
    body = ("<html><head><style>.x{}</style>"
            "<script>evil()</script></head><body>"
            "<h1>5ちゃんねる BE2.1</h1>"
            "<div>名前 太郎</div><div>592865643</div>"
            "<div>BEポイント</div><div>2000</div>"
            "<p>自己紹介です &amp; テスト</p>"
            "</body></html>").encode("utf-8")
    text = parse_be_profile(body)
    assert "名前 太郎" in text
    assert "BEポイント" in text and "2000" in text
    assert "自己紹介です & テスト" in text
    assert "evil" not in text
    assert "5ちゃんねる BE2.1" not in text
    assert parse_be_profile(b"") == ""


def test_be_profile_html_escapes_and_links():
    html = be_profile_html("123", "<b>名前</b>\n紹介")
    assert "&lt;b&gt;名前&lt;/b&gt;<br>紹介" in html
    assert be_profile_url("123") == "https://be.5ch.io/user/123"
    assert 'href="https://be.5ch.io/user/123"' in html
    assert valid_be_number("123") == "123"
    assert valid_be_number("12a") == ""
    assert valid_be_number("") == ""


def test_be_popup_wiring():
    popupops = (ROOT / "src/openjane/popupops.py").read_text(
        encoding="utf-8")
    assert 'url_text.startswith("be:")' in popupops
    assert "show_be_popup" in popupops
    assert "be_profile_url(number)" in popupops
    dialogs = (ROOT / "src/openjane/dialogs.py").read_text(
        encoding="utf-8")
    assert 'text.startswith("be:")' in dialogs
    app = (ROOT / "src/openjane/app.py").read_text(encoding="utf-8")
    assert "BeProfileOpsMixin" in app
    beprofile = (ROOT / "src/openjane/beprofile.py").read_text(
        encoding="utf-8")
    # 取得はホバー継続時だけ（通過ホバーで取りに行かない）
    assert "_HOVER_DELAY_MS" in beprofile
    assert "_be_popup_still_wanted" in beprofile
