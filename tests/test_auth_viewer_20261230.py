"""ちょっと見ビューワー（外部板認証、2026-12-30）。"""

from pathlib import Path

from openjane.authview import (
    auth_url_for_board, extract_auth_token, import_cookies,
    is_importable_cookie, parse_document_cookie, seed_cookies,
    validate_external_url,
)
from openjane.keyconf import DEFAULT_ACTIONS
from openjane.post import Poster

ROOT = Path(__file__).resolve().parents[1]
EDGE = "https://bbs.eddibb.cc/liveedge/"


def test_auth_url_edge_and_generic():
    assert auth_url_for_board(EDGE) == \
        "https://bbs.eddibb.cc/auth-code"
    assert auth_url_for_board("http://bbs.eddibb.cc/liveedge/") == \
        "http://bbs.eddibb.cc/auth-code"
    # エッヂ以外は板URL自体を開く（URL欄で移動できる）
    assert auth_url_for_board("https://example.com/board/") == \
        "https://example.com/board/"
    # 5ch/bbspink・非httpは対象外
    assert auth_url_for_board("https://greta.5ch.io/poverty/") == ""
    assert auth_url_for_board("https://bbspink.com/board/") == ""
    assert auth_url_for_board("file:///etc/passwd") == ""
    assert validate_external_url("bbs.eddibb.cc/liveedge/") == \
        "https://bbs.eddibb.cc/liveedge/"


def test_importable_cookie_domain_rules():
    assert is_importable_cookie(EDGE, "bbs.eddibb.cc")
    assert is_importable_cookie(EDGE, ".eddibb.cc")
    # 子ドメイン・第三者・5ch系は取り込まない
    assert not is_importable_cookie(EDGE, "sub.bbs.eddibb.cc")
    assert not is_importable_cookie(EDGE, "www.google.com")
    assert not is_importable_cookie(EDGE, ".5ch.io")
    assert not is_importable_cookie(
        "https://greta.5ch.io/poverty/", ".5ch.io")


def test_parse_document_cookie_and_token():
    assert parse_document_cookie("a=1; b=x=y; ; c=") == [
        ("a", "1"), ("b", "x=y"), ("c", "")]
    assert parse_document_cookie("") == []
    token = "#" + "a1" * 16
    assert extract_auth_token(f"認証成功 {token} です") == token
    assert extract_auth_token("トークンなし") == ""
    # 31文字では拾わない
    assert extract_auth_token("#" + "a" * 31) == ""


def test_import_cookies_saves_external_only(tmp_path):
    external = tmp_path / "external_cookies.txt"
    poster = Poster(external_cookie_file=str(external),
                    persist_external_cookies=True)
    count = import_cookies(poster, EDGE, [
        ("auth", "secret-value", "bbs.eddibb.cc"),
        ("cf", "x", "challenges.cloudflare.com"),
        ("DMDM", "be-value", ".5ch.io"),
        ("sid", "uplift-value", ".5ch.io"),
    ])
    assert count == 1
    names = {c.name for c in poster.jar}
    assert names == {"auth"}
    saved = external.read_text(encoding="utf-8")
    assert "auth" in saved
    assert "be-value" not in saved
    assert "uplift-value" not in saved
    # 再起動相当: 外部板ファイルから戻る
    poster2 = Poster(external_cookie_file=str(external),
                     persist_external_cookies=True)
    assert {c.name for c in poster2.jar} == {"auth"}
    # seed は対象板分だけ
    assert seed_cookies(poster2, EDGE) == [
        ("auth", "secret-value", "bbs.eddibb.cc")]
    assert seed_cookies(
        poster2, "https://example.com/board/") == []


def test_import_empty_value_deletes_existing(tmp_path):
    external = tmp_path / "external_cookies.txt"
    poster = Poster(external_cookie_file=str(external),
                    persist_external_cookies=True)
    import_cookies(poster, EDGE, [("auth", "v", "bbs.eddibb.cc")])
    assert {c.name for c in poster.jar} == {"auth"}
    count = import_cookies(poster, EDGE,
                           [("auth", "", "bbs.eddibb.cc")])
    assert count == 0
    assert {c.name for c in poster.jar} == set()


def test_action_menu_and_packaging_wiring():
    assert DEFAULT_ACTIONS["show_auth_viewer"] == (
        "", "外部板認証（ちょっと見ビューワー）")
    menus = (ROOT / "src/openjane/menus.py").read_text(
        encoding="utf-8")
    assert '"show_auth_viewer"' in menus
    assert 'tool_menu.addAction(a["show_auth_viewer"])' in menus
    context = (ROOT / "src/openjane/contextmenus.py").read_text(
        encoding="utf-8")
    assert "外部板認証（ちょっと見ビューワー）" in context
    assert "show_auth_viewer_action(board=board)" in context
    app = (ROOT / "src/openjane/app.py").read_text(encoding="utf-8")
    assert "AuthViewerOpsMixin" in app
    assert "initialize_webview()" in app
    spec = (ROOT / "packaging/openjane.spec").read_text(
        encoding="utf-8")
    # QtWebView は同梱し、QtWebEngine は従来通り除外する
    assert '"PySide6.QtWebView"' in spec
    assert '"QtWebView"' not in spec
    assert '"QtWebEngineWidgets"' in spec
    dialog = (ROOT / "src/openjane/authviewdialog.py").read_text(
        encoding="utf-8")
    # Cookie値を表示・ログへ出さない
    assert "document.cookie" in dialog
    assert "print(" not in dialog
