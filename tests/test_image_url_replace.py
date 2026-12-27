"""ImageViewURLReplace.dat の補正・取得・配線テスト。"""

from pathlib import Path

from openjane.image_url_replace import (
    ImageURLReplacer, decode_page_text, fetch_target_image)
import hashlib


def image_cache_path(cache_dir, url):
    # image_viewer は Qt 依存でこのVMでは import できないため
    # 同じ命名（sha256.vch）をここで再現する
    digest = hashlib.sha256(url.encode()).hexdigest()
    return Path(cache_dir) / f"{digest}.vch"

from openjane.net import FetchResult
from openjane.render import (
    body_to_html, has_image_or_video, image_urls,
    selected_image_urls)

ROOT = Path(__file__).resolve().parents[1]


def parse(text):
    return ImageURLReplacer.parse(text)


def test_basic_replacement_and_referer():
    r = parse(
        "http://example\\.com/img/(.+)\\.html"
        "\thttp://example.com/img/$1"
        "\thttp://example.com/\n")
    t = r.resolve("http://example.com/img/a.jpg.html")
    assert t.matched and not t.blocked
    assert t.url == "http://example.com/img/a.jpg"
    assert t.referer == "http://example.com/"
    assert t.is_image and t.opens_in_viewer()


def test_partial_replacement_and_ampersand():
    r = parse(
        "\\.html$\t.jpg\n"
        "http://example\\.com/(.+)\\.jpg\t$&\t$&.html\n")
    t = r.resolve("http://example.com/a.html")
    assert t.url == "http://example.com/a.jpg"
    # 2行目も続けて当たり、リファラは $&.html
    assert t.referer == "http://example.com/a.jpg.html"


def test_omitted_replacement_blocks():
    r = parse("http://blocked\\.example\\.com/.+\n")
    t = r.resolve("http://blocked.example.com/a.jpg")
    assert t.blocked and "1行目" in t.reason
    assert t.thumbnail_kind() == "blocked"
    assert t.all_open_kind() == "none"
    assert not t.opens_in_viewer()


def test_multi_server_referer_suppressed():
    r = parse(
        "https?://(?:\\w+\\.)?example\\.com/(.+)\\.jpg"
        "\t$&\thttp://example.com/\n")
    t = r.resolve("https://www.example.com/a.jpg")
    assert t.url == "https://www.example.com/a.jpg"
    assert t.referer == ""


def test_default_referer_is_corrected_url():
    r = parse(
        "http://example\\.com/page/(\\d+)"
        "\thttp://example.com/img/$1.jpg\n")
    t = r.resolve("http://example.com/page/3")
    assert t.referer == "http://example.com/img/3.jpg"


def test_viewer_viewnoimage_flash_extracache_kinds():
    r = parse(
        "http://v\\.example\\.com/(\\d+)"
        "\thttp://v.example.com/img/$1\t\t$VIEWER\n"
        "http://n\\.example\\.com/(\\d+)"
        "\thttp://n.example.com/img/$1\t\t$VIEWNOIMAGE\n"
        "http://f\\.example\\.com/(\\d+)"
        "\thttp://f.example.com/$1.swf\t\t$FLASH\n"
        "http://c\\.example\\.com/(.+)"
        "\t$&\thttp://c.example.com/page/$1\t$EXTRACACHE\n")
    v = r.resolve("http://v.example.com/1")
    assert v.viewer and v.all_open_kind() == "image"
    assert v.thumbnail_kind() == "image"
    n = r.resolve("http://n.example.com/1")
    assert n.view_no_image and n.opens_in_viewer()
    assert n.all_open_kind() == "none"  # 実拡張子なし
    f = r.resolve("http://f.example.com/1")
    assert f.flash and f.all_open_kind() == "viewer_file"
    assert f.thumbnail_kind() == "flash"
    c = r.resolve("http://c.example.com/a.jpg")
    assert c.extracache and c.all_open_kind() == "image"
    assert c.external_url == "http://c.example.com/page/a.jpg"


def test_break_and_nobreak_defaults():
    r = parse(
        "<$BREAK>\n"
        "http://example\\.com/a\\.jpg"
        "\thttp://example.com/b.jpg\n"
        "http://example\\.com/b\\.jpg"
        "\thttp://example.com/c.jpg\n")
    assert r.resolve("http://example.com/a.jpg").url == \
        "http://example.com/b.jpg"
    r2 = parse(
        "<$BREAK>\n"
        "http://example\\.com/a\\.jpg"
        "\thttp://example.com/b.jpg\t\t$NOBREAK\n"
        "http://example\\.com/b\\.jpg"
        "\thttp://example.com/c.jpg\n")
    assert r2.resolve("http://example.com/a.jpg").url == \
        "http://example.com/c.jpg"
    r3 = parse(
        "http://example\\.com/a\\.jpg"
        "\thttp://example.com/b.jpg\t\t$BREAK$VIEWER\n"
        "http://example\\.com/b\\.jpg"
        "\thttp://example.com/c.jpg\n")
    t = r3.resolve("http://example.com/a.jpg")
    assert t.url == "http://example.com/b.jpg" and t.viewer


def test_noextctrl_classify_skip_and_exactmode():
    text = (
        "http://example\\.com/page/(\\d+)"
        "\thttp://example.com/img/$1.jpg\t\t$NOEXTCTRL\n")
    r = parse(text)
    # 判定時はスキップされ画像と認識されないが、開くときは効く
    assert r.resolve(
        "http://example.com/page/1", "classify"
    ).all_open_kind() == "none"
    assert r.resolve("http://example.com/page/1").url == \
        "http://example.com/img/1.jpg"
    exact = parse("<$EXACTMODE>\n" + text)
    assert exact.resolve(
        "http://example.com/page/1", "classify"
    ).all_open_kind() == "image"


def test_default_noextctrl_and_extctrl_override():
    r = parse(
        "<$NOEXTCTRL>\n"
        "http://example\\.com/page/(\\d+)"
        "\thttp://example.com/img/$1.jpg\n"
        "http://example\\.com/view/(\\d+)"
        "\thttp://example.com/img/$1.jpg\t\t$EXTCTRL\n")
    assert r.resolve(
        "http://example.com/page/1", "classify"
    ).all_open_kind() == "none"
    assert r.resolve(
        "http://example.com/view/1", "classify"
    ).all_open_kind() == "image"


def test_comments_broken_lines_and_unknown_params():
    r = parse(
        "// コメント\n"
        "; コメント\n"
        ">--- セクション\n"
        "http://example\\.com/(\\d+)"
        "\thttp://example.com/$1.jpg\t\t$VIEWER$UNKNOWN\n"
        "([壊れた正規表現\thttp://example.com/x.jpg\n"
        "http://example\\.com/ok\\.jpg\t$&\n")
    assert len(r.rules) == 2
    assert any("4行目" in e for e in r.errors)
    assert any("5行目" in e for e in r.errors)
    assert r.resolve("http://example.com/9").viewer


def test_non_url_replacement_blocked():
    r = parse("http://example\\.com/.+\tおまんちん\n")
    t = r.resolve("http://example.com/a.jpg")
    assert t.blocked and "URLではない" in t.reason


def test_extract_resolution_and_fetch(tmp_path):
    r = parse(
        "http://example\\.com/page/(\\d+)"
        "\t$EXTRACT1"
        "\thttp://example.com/page/$1"
        "\t$EXTRACT"
        "\t<img src=\"(http://example\\.com/img/$1\\.jpg)\">\n")
    t = r.resolve("http://example.com/page/7")
    assert t.needs_extract
    assert t.extract.page_url == "http://example.com/page/7"
    assert t.all_open_kind() == "image"

    calls = []

    def fake_fetch(url, proxy="", referer=""):
        calls.append((url, referer))
        if "/page/" in url:
            return FetchResult(
                status=200,
                body=b'<img src="http://example.com/img/7.jpg">')
        return FetchResult(status=200, body=b"JPEG")

    result, from_cache, final = fetch_target_image(
        t, tmp_path, "", fake_fetch, image_cache_path,
        replacer=r)
    assert result.status == 200 and result.body == b"JPEG"
    assert not from_cache
    assert final.url == "http://example.com/img/7.jpg"
    # 画像取得のリファラは抽出元ページ
    assert calls[-1] == (
        "http://example.com/img/7.jpg",
        "http://example.com/page/7")
    # 元URLでも補正後URLでもキャッシュが引ける
    assert image_cache_path(
        tmp_path, "http://example.com/page/7").exists()
    assert image_cache_path(
        tmp_path, "http://example.com/img/7.jpg").exists()


def test_extract_no_match_reason(tmp_path):
    r = parse(
        "http://example\\.com/page/(\\d+)"
        "\t$EXTRACT1\thttp://example.com/page/$1\t$EXTRACT"
        "\t<img src=\"([^\"]+)\">\n")
    t = r.resolve("http://example.com/page/7")

    def fake_fetch(url, proxy="", referer=""):
        return FetchResult(status=200, body=b"<p>no image</p>")

    result, _cache, final = fetch_target_image(
        t, tmp_path, "", fake_fetch, image_cache_path,
        replacer=r)
    assert result.status == 0
    assert "抽出できません" in result.error
    assert final.blocked


def test_extracache_never_accesses_server(tmp_path):
    r = parse(
        "http://c\\.example\\.com/(.+)"
        "\t$&\t$&\t$EXTRACACHE\n")
    t = r.resolve("http://c.example.com/a.jpg")

    def fake_fetch(url, proxy="", referer=""):
        raise AssertionError("サーバーへアクセスした")

    result, _cache, _final = fetch_target_image(
        t, tmp_path, "", fake_fetch, image_cache_path,
        replacer=r)
    assert result.status == 0
    assert "キャッシュがありません" in result.error
    # キャッシュがあればそれを返す
    path = image_cache_path(tmp_path, "http://c.example.com/a.jpg")
    path.write_bytes(b"CACHED")
    result, from_cache, _final = fetch_target_image(
        t, tmp_path, "", fake_fetch, image_cache_path,
        replacer=r)
    assert result.body == b"CACHED" and from_cache


def test_fetch_sends_referer(tmp_path):
    r = parse(
        "http://example\\.com/(.+)\\.jpg"
        "\t$&\thttp://example.com/\t$NOEXTCTRL\n")
    t = r.resolve("http://example.com/a.jpg")
    seen = {}

    def fake_fetch(url, proxy="", referer=""):
        seen["referer"] = referer
        return FetchResult(status=200, body=b"JPEG")

    fetch_target_image(t, tmp_path, "", fake_fetch,
                       image_cache_path, replacer=r)
    assert seen["referer"] == "http://example.com/"


def test_load_cp932_and_missing(tmp_path):
    path = tmp_path / "ImageViewURLReplace.dat"
    path.write_bytes(
        "// コメント\r\n"
        "http://example\\.com/(\\d+)"
        "\thttp://example.com/$1.jpg\t\t$VIEWER\r\n"
        .encode("cp932"))
    r = ImageURLReplacer.load(path)
    assert r.resolve("http://example.com/3").viewer
    missing = ImageURLReplacer.load(tmp_path / "none.dat")
    assert not missing.rules and not missing.errors


def test_render_classifier_integration():
    r = parse(
        "http://example\\.com/page/(\\d+)"
        "\thttp://example.com/img/$1.jpg\t\t$VIEWER\n"
        "http://blocked\\.example\\.com/.+\n"
        "http://f\\.example\\.com/(\\d+)"
        "\thttp://f.example.com/$1.swf\t\t$FLASH\n")
    cls = lambda u: r.resolve(u, "classify")  # noqa: E731
    body = ("http://example.com/page/1 "
            "http://blocked.example.com/a.jpg "
            "http://f.example.com/2 "
            "http://x.example.com/b.jpg")
    html = body_to_html(body, embed_images=True,
                        image_classifier=cls)
    # 補正で画像になるURLと通常画像だけサムネイルが付く
    assert html.count('class="thumb"') == 2
    assert image_urls(body, cls) == [
        "http://example.com/page/1",
        "http://x.example.com/b.jpg"]
    # 全て開く系: $VIEWER と通常画像。ブロック・FLASHは除く
    assert selected_image_urls(body, cls) == [
        "http://example.com/page/1",
        "http://x.example.com/b.jpg"]
    assert has_image_or_video(body, cls)
    assert has_image_or_video("http://f.example.com/2", cls)
    assert not has_image_or_video(
        "http://blocked.example.com/a.jpg", cls)


def test_wiring_source():
    app = (ROOT / "src/openjane/app.py").read_text(
        encoding="utf-8")
    assert "ImageReplaceOpsMixin" in app
    assert "ensure_image_replacer(force=True)" in app
    dialogs = (ROOT / "src/openjane/dialogs.py").read_text(
        encoding="utf-8")
    assert "on_image_replace_link" in dialogs
    popup = ((ROOT / "src/openjane/popupops.py").read_text(encoding="utf-8") + (ROOT / "src/openjane/thumbnailops.py").read_text(encoding="utf-8"))
    assert "resolve_image_target" in popup
    assert "fetch_image_target" in popup
    assert "selected_image_urls(\n            selected, classifier=" \
        in popup
    thread = (ROOT / "src/openjane/threadops.py").read_text(
        encoding="utf-8")
    assert "image_classifier=self.image_classifier" in thread
    assert "ensure_image_replacer().version" in thread
    paths = (ROOT / "src/openjane/paths.py").read_text(
        encoding="utf-8")
    assert paths.count("ImageViewURLReplace.dat") >= 2
    net = (ROOT / "src/openjane/net.py").read_text(
        encoding="utf-8")
    assert 'add_header("Referer", referer)' in net
    viewer = (ROOT / "src/openjane/image_viewer.py").read_text(
        encoding="utf-8")
    assert "fetch_target_image" in viewer
    assert "元URLをコピー" in viewer
    sample = ROOT / "sample" / "ImageViewURLReplace.dat"
    assert sample.exists()
    # サンプルは全行コメントで、誤って効かない
    r = ImageURLReplacer.load(sample)
    assert not r.rules and not r.errors


def test_decode_page_text_charset():
    body = '<meta charset="Shift_JIS">あ'.encode("cp932")
    assert decode_page_text(body).endswith("あ")


def test_delphi_named_group():
    r = parse(
        "http://example\\.com/(?<id>\\d+)"
        "\thttp://example.com/${id}.jpg\t\t$VIEWER\n")
    assert not r.errors
    assert r.resolve("http://example.com/5").url == \
        "http://example.com/5.jpg"


def test_video_thumbnail_suppressed_when_rule_matches():
    # ブロック・$EXTRACACHE に当たった動画/YouTube は
    # サムネイル枠も画像動画抽出も素通りしない
    r = parse(
        "http://blocked\\.example\\.com/.+\\.mp4\n"
        "https://www\\.youtube\\.com/watch\\?v=(\\w+)"
        "\thttps://www.youtube.com/watch?v=$1"
        "\thttps://www.youtube.com/\t$EXTRACACHE\n")
    body = ("http://blocked.example.com/a.mp4 "
            "https://www.youtube.com/watch?v=abc123 "
            "http://ok.example.com/b.mp4")
    html = body_to_html(body, embed_images=True,
                        image_classifier=r.resolve)
    assert "video-thumb" in html  # ok の分だけ
    assert html.count('class="thumb video-thumb"') == 1
    assert has_image_or_video(
        "http://blocked.example.com/a.mp4",
        classifier=r.resolve) is False
    assert has_image_or_video(
        "http://ok.example.com/b.mp4",
        classifier=r.resolve) is True


def test_referer_alternation_and_partial_match_suppressed():
    r = parse(
        "http://sub\\.example\\.com/(.+)"
        "|http://other\\.com/(.+)"
        "\t$&\thttp://sub.example.com/secret\n")
    t = r.resolve("http://other.com/a.jpg")
    assert t.referer == ""
    r2 = parse(
        "http://example\\.com/img/"
        "\thttp://example.com/img2/\t""http://example.com/secret\n")
    t2 = r2.resolve(
        "http://evil.com/?u=http://example.com/img/x.jpg")
    assert t2.referer == ""
    # 先頭一致の通常形では従来どおり送る
    t3 = r2.resolve("http://example.com/img/x.jpg")
    assert t3.referer == "http://example.com/secret"


def test_referer_cleared_on_chain_host_change():
    r = parse(
        "http://a\\.example\\.com/(.+\\.jpg)"
        "\thttp://a.example.com/$1"
        "\thttp://a.example.com/secret\n"
        "http://a\\.example\\.com/(.+)"
        "\thttp://b.other.com/$1\n")
    t = r.resolve("http://a.example.com/x.jpg")
    assert t.url == "http://b.other.com/x.jpg"
    assert "secret" not in t.referer


def test_nested_quantifier_rule_skipped():
    r = parse("(a+)+$\thttp://example.com/\n"
              "http://example\\.com/(.+)\\.html\t"
              "http://example.com/$1.jpg\n")
    assert len(r.rules) == 1
    assert any("入れ子" in e for e in r.errors)
    assert r.resolve(
        "http://example.com/a.html").url.endswith("a.jpg")


def test_extract_scheme_and_relative_url(tmp_path):
    # 抽出元が file:// の行は開かない
    r = parse(
        "http://example\\.com/page/(\\d+)"
        "\t$EXTRACT1\tfile:///etc/hostname\t$EXTRACT"
        "\t<img src=\"([^\"]+)\"\n")
    t = r.resolve("http://example.com/page/3")
    assert t.blocked
    # 相対URLの抽出結果は抽出元基準で解決する
    r2 = parse(
        "http://example\\.com/page/(\\d+)"
        "\t$EXTRACT1\thttp://example.com/page/$1\t$EXTRACT"
        "\t<img src=\"([^\"]+)\"\n")
    t2 = r2.resolve("http://example.com/page/3")
    t2 = r2.apply_extract(
        t2, '<img src="/img/3.jpg">')
    assert t2.url == "http://example.com/img/3.jpg"
    assert t2.via_extract


def test_cache_key_no_collision(tmp_path):
    # page→a.jpg の本文が a.jpg キーへ書かれず、後続の
    # a.jpg→b.jpg が旧画像を掴まない
    r = parse(
        "http://example\\.com/page"
        "\thttp://example.com/a.jpg\t\t$BREAK\n"
        "http://example\\.com/a\\.jpg"
        "\thttp://example.com/b.jpg\n")
    calls = []

    def fake_fetch(url, proxy="", referer=""):
        calls.append(url)
        return FetchResult(status=200,
                           body=url.encode())

    t = r.resolve("http://example.com/page")
    result, _c, _f = fetch_target_image(
        t, tmp_path, "", fake_fetch, image_cache_path,
        replacer=r)
    assert result.body == b"http://example.com/a.jpg"
    t2 = r.resolve("http://example.com/a.jpg")
    result2, from_cache2, _f2 = fetch_target_image(
        t2, tmp_path, "", fake_fetch, image_cache_path,
        replacer=r)
    assert not from_cache2
    assert result2.body == b"http://example.com/b.jpg"


def test_be_icon_https_detection():
    from openjane.render import is_be_icon_https_url
    assert is_be_icon_https_url(
        "https://img.5ch.io/ico/4ou.gif")
    assert not is_be_icon_https_url(
        "https://example.com/ico/4ou.gif")
    assert not is_be_icon_https_url(
        "https://img.5ch.io/other/4ou.gif")
