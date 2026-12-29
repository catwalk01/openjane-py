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
    popupops = ((ROOT / "src/openjane/popupops.py").read_text(encoding="utf-8") + (ROOT / "src/openjane/thumbnailops.py").read_text(encoding="utf-8"))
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


def test_extract_be_rejects_broken_and_id_embedded():
    # 途中まで一致させると別人のプロフィールへリンクする
    assert extract_be("ID:x BE:123abc") is None
    assert extract_be("ID:x BE:123-2BP(2000)abc") is None
    assert extract_be("ID:x BE:123-") is None
    assert extract_be("XBE:123") is None
    assert extract_be("ID:BE:123456") is None
    # 21桁以上は valid_be_number で押せないリンクになるので出さない
    assert extract_be("ID:x BE:" + "1" * 21 + "-2BP(2000)") is None
    # ポイント無し・カンマ入りポイントは全体をリンクにする
    assert extract_be("ID:x BE:123-2BP") == ("123", "BE:123-2BP")
    assert extract_be("ID:x BE:123-BRZ(11,000)") == \
        ("123", "BE:123-BRZ(11,000)")
    # ID値の中のBEを飛ばして実BEを拾う
    assert extract_be("ID:abc/BE:123 BE:999") == ("999", "BE:999")


def test_colorize_date_be_inside_id_does_not_corrupt_html():
    # 文字列置換だと href="id:..." の中を置換して壊れていた
    html = colorize_date("ID:xBE:123 BE:123", {}, RULES)
    assert 'href="id:xBE:123"' in html
    assert html.count('href="be:123"') == 1
    assert 'href="id:<a' not in html
    html = colorize_date("ID:BE:123456", {}, RULES)
    assert 'href="be:' not in html
    assert 'href="id:BE:123456"' in html
    html = colorize_date("ID:abc/BE:123 BE:999", {}, RULES)
    assert 'href="be:999"' in html and 'href="be:123"' not in html
    # IDなし・BEのみでもリンク化する
    html = colorize_date("BE:123-2BP", {}, RULES)
    assert 'href="be:123"' in html and "BE:123-2BP</a>" in html


def test_be_link_color_threshold_variants():
    # 閾値1ならその色、2回目に当たる段階が無ければ最初の段階
    assert be_link_color([(1, "#aa0000"), (5, "#1565c0")]) == "#aa0000"
    assert be_link_color([(3, "#00aa00"), (5, "#1565c0")]) == "#00aa00"
    assert be_link_color([(5, "#1565c0"), (2, "#00aa00")]) == "#00aa00"


def test_parse_be_profile_head_and_external_link():
    body = ("<html><head><title>太郎のBE</title></head><body>"
            "<a href=\"https://be.5ch.io/login\">ログイン</a>"
            "<div>名前 太郎</div>"
            "<p>サイトは <a href=\"https://example.com/me\">こちら</a></p>"
            "<p>https://example.com/plain</p>"
            "</body></html>").encode("utf-8")
    text = parse_be_profile(body)
    assert "太郎のBE" not in text  # head/title は中身ではない
    assert "ログイン" not in text
    assert "こちら (https://example.com/me)" in text
    # 表示文字自体がURLなら二重に付けない
    assert text.count("https://example.com/plain") == 1


def test_be_profile_html_link_color():
    html = be_profile_html("123", "紹介", link_color="#ff7d7d")
    assert ('<a href="https://be.5ch.io/user/123" '
            'style="color:#ff7d7d;text-decoration:none">') in html
    # 壊れた色は style に流さない
    html = be_profile_html("123", "紹介", link_color='red"><b>x')
    assert "<b>x" not in html and "style=" not in html


def _fake_be_ops():
    from types import SimpleNamespace

    from openjane.beprofile import BeProfileOpsMixin

    class FakeSkin:
        css = ".res-body a { color: __OJ_LINK__; }"
        theme = "light"

        def popup_wrap(self, fragment):
            return fragment

    class Fake(BeProfileOpsMixin):
        def __init__(self):
            self.settings = SimpleNamespace(link_color="",
                                            proxy_url="")
            self.skin = FakeSkin()
            self.shown = []
            self.avail_height = 1000

        def _skin_for_thread(self, thread):
            return self.skin

        def _popup_avail(self):
            height = self.avail_height
            return SimpleNamespace(height=lambda: height)

        def _show_popup(self, text, max_width, skin=None, level=0,
                        thread=None, key=None, keep_position=False):
            self.shown.append((text, level, key, keep_position))
            return SimpleNamespace(
                _popup_desired_height=max(10, len(text)))

        def _close_popups_from(self, level):
            self.shown.append(("close", level, None, False))

        def _popup_stack_list(self):
            return getattr(self, "_stack", [])

    return Fake()


def test_be_popup_known_failure_shows_reason_immediately():
    import time

    fake = _fake_be_ops()
    fake._be_profile_fails = {
        "123": ("取得できませんでした（404）", time.monotonic())}
    assert fake.show_be_popup(object(), "123", 0, "k") is True
    assert len(fake.shown) == 1
    assert "取得できませんでした" in fake.shown[0][0]
    assert "取得中" not in fake.shown[0][0]
    # プロフィールURLは既定スキンの薄赤で出す
    assert "color:#ff7d7d" in fake.shown[0][0]


def test_be_fetch_completion_dedupes_and_keeps_position():
    fake = _fake_be_ops()
    thread = object()
    widget = type("W", (), {"isVisible": lambda self: True})()
    fake._stack = [{"key": "k", "widget": widget}]
    fake._be_profile_inflight = {
        "123": [(thread, 0, "k"), (thread, 0, "k")]}
    fake._on_be_fetch("123", ("名前 太郎", ""))
    assert len(fake.shown) == 1
    assert fake.shown[0][3] is True  # keep_position
    # 閉じた後（キー不一致）に遅れて出さない
    fake.shown.clear()
    fake._stack = [{"key": "other", "widget": widget}]
    fake._be_profile_inflight = {"123": [(thread, 0, "k")]}
    fake._on_be_fetch("123", ("名前 太郎", ""))
    assert fake.shown == []


def test_be_popup_long_profile_fits_screen_and_keeps_url():
    fake = _fake_be_ops()
    fake.avail_height = 200
    fake._show_be_text(object(), "123", "あ" * 1500, 0, "k")
    assert len(fake.shown) > 1  # 収まるまで削って描き直す
    last = fake.shown[-1][0]
    assert "https://be.5ch.io/user/123" in last
    assert len(last) < 400


def test_be_context_menu_and_preview_wiring():
    contextmenus = ((ROOT / "src/openjane/contextmenus.py").read_text(encoding="utf-8") + (ROOT / "src/openjane/logdeleteops.py").read_text(encoding="utf-8"))
    # 本表示右クリックでもBEプロフィールURLコピー／開く
    assert "BEプロフィールURLをコピー" in contextmenus
    assert "BEプロフィールをブラウザで開く" in contextmenus
    popupops = ((ROOT / "src/openjane/popupops.py").read_text(encoding="utf-8") + (ROOT / "src/openjane/thumbnailops.py").read_text(encoding="utf-8"))
    assert "keep_position" in popupops
    settings = ((ROOT / "src/openjane/settings_dialog.py").read_text(encoding="utf-8") + (ROOT / "src/openjane/settings_pages.py").read_text(encoding="utf-8"))
    # >>Nプレビューは未指定でも実表示のアンカー色で示す
    assert "既定スキンはピンク系" in settings
    assert "既定スキンは薄赤" in settings
