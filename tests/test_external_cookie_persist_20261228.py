"""外部板の認証Cookieだけ永続化（2026-12-28）。

BE/UPLIFT等の5ch Cookieは認証情報保存設定（既定セッション
のみ）に従い、外部板分だけ別ファイルへ残ること。
"""
import http.cookiejar
import time
from pathlib import Path

from openjane.config import Settings
from openjane.credentials import is_credential_file
from openjane.post import Poster, is_external_cookie_domain

ROOT = Path(__file__).resolve().parents[1]


def _cookie(name, value, domain, expires=None):
    return http.cookiejar.Cookie(
        0, name, value, None, False, domain,
        domain.startswith("."), domain.startswith("."),
        "/", True, False,
        expires if expires is not None else time.time() + 86400,
        False, None, None, {})


def _seed(poster):
    poster.jar.set_cookie(_cookie("auth", "EDGESECRET", ".eddibb.cc"))
    poster.jar.set_cookie(_cookie("auth2", "EDGE2", "bbs.v1ch.cc"))
    poster.jar.set_cookie(_cookie("DMDM", "BESECRET", ".5ch.io"))
    poster.jar.set_cookie(_cookie("sid", "SIDSECRET", ".5ch.io"))
    poster.jar.set_cookie(_cookie("pink", "PINK", ".bbspink.com"))


def test_external_domain_predicate():
    assert is_external_cookie_domain(".eddibb.cc")
    assert is_external_cookie_domain("bbs.eddibb.cc")
    assert is_external_cookie_domain(".v1ch.cc")
    assert not is_external_cookie_domain(".5ch.io")
    assert not is_external_cookie_domain("uplift.5ch.io")
    assert not is_external_cookie_domain(".bbspink.com")
    assert not is_external_cookie_domain(".bbspink.org")
    assert not is_external_cookie_domain(".2ch.net")
    assert not is_external_cookie_domain("")


def test_session_default_keeps_only_external(tmp_path):
    external = tmp_path / "external_cookies.txt"
    poster = Poster(external_cookie_file=str(external))
    _seed(poster)
    poster.save_cookies()
    text = external.read_text(encoding="utf-8")
    assert "EDGESECRET" in text and "EDGE2" in text
    assert "BESECRET" not in text
    assert "SIDSECRET" not in text
    assert "PINK" not in text
    # 再起動相当: 外部板分だけ戻り、5ch分は戻らない
    poster2 = Poster(external_cookie_file=str(external))
    names = {(c.name, c.domain) for c in poster2.jar}
    assert ("auth", ".eddibb.cc") in names
    assert not any(domain.endswith("5ch.io")
                   for _name, domain in names)


def test_external_file_with_5ch_cookie_not_loaded(tmp_path):
    external = tmp_path / "external_cookies.txt"
    jar = http.cookiejar.MozillaCookieJar(str(external))
    jar.set_cookie(_cookie("sid", "OLDSID", ".5ch.io"))
    jar.set_cookie(_cookie("auth", "EDGE", ".eddibb.cc"))
    jar.save(ignore_discard=True)
    poster = Poster(external_cookie_file=str(external))
    values = {c.name: c.value for c in poster.jar}
    assert values == {"auth": "EDGE"}


def test_turning_external_off_deletes_and_stops(tmp_path):
    external = tmp_path / "external_cookies.txt"
    poster = Poster(external_cookie_file=str(external))
    _seed(poster)
    poster.save_cookies()
    assert external.exists()
    poster.set_cookie_persistence(
        None, external_cookie_file=str(external),
        persist_external_cookies=False, delete_external_file=True)
    assert not external.exists()
    poster.save_cookies()
    assert not external.exists()
    # オンへ戻すと現在の外部板分が即保存される
    poster.set_cookie_persistence(
        None, external_cookie_file=str(external),
        persist_external_cookies=True)
    assert "EDGESECRET" in external.read_text(encoding="utf-8")


def test_full_persist_still_filters_external_file(tmp_path):
    full = tmp_path / "cookies.txt"
    external = tmp_path / "external_cookies.txt"
    poster = Poster(cookie_file=str(full),
                    external_cookie_file=str(external))
    _seed(poster)
    poster.save_cookies()
    assert "BESECRET" in full.read_text(encoding="utf-8")
    assert "BESECRET" not in external.read_text(encoding="utf-8")
    # セッションのみへ切替: cookies.txtは消え、外部板分は残る
    poster.set_cookie_persistence(
        None, delete_file=True,
        external_cookie_file=str(external),
        persist_external_cookies=True)
    assert not full.exists()
    assert "EDGESECRET" in external.read_text(encoding="utf-8")


def test_expired_external_cookie_not_saved(tmp_path):
    external = tmp_path / "external_cookies.txt"
    poster = Poster(external_cookie_file=str(external))
    poster.jar.set_cookie(_cookie(
        "old", "OLD", ".eddibb.cc", expires=time.time() - 10))
    poster.save_cookies()
    assert "OLD" not in external.read_text(encoding="utf-8")


def test_setting_default_on_and_sanitized(tmp_path):
    assert Settings().external_cookie_persist is True
    path = tmp_path / "config.json"
    path.write_text('{"external_cookie_persist": false}',
                    encoding="utf-8")
    assert Settings.load(path).external_cookie_persist is False
    path.write_text('{"external_cookie_persist": "yes"}',
                    encoding="utf-8")
    assert Settings.load(path).external_cookie_persist is True


def test_backup_treats_external_cookies_as_credential():
    assert is_credential_file("external_cookies.txt")
    assert is_credential_file("External_Cookies.TXT")


def test_wiring_and_settings_label():
    app = (ROOT / "src/openjane/app.py").read_text(encoding="utf-8")
    assert "external_cookies.txt" in app
    assert "persist_external_cookies" in app
    dialog = (ROOT / "src/openjane/settings_dialog.py").read_text(
        encoding="utf-8")
    assert "外部板の認証Cookieを保存する" in dialog
    paths = (ROOT / "src/openjane/paths.py").read_text(
        encoding="utf-8")
    assert '"external_cookies.txt"' in paths


def test_save_failure_does_not_break_posting(tmp_path):
    poster = Poster(
        cookie_file=str(tmp_path / "nope" / "cookies.txt"),
        external_cookie_file=str(
            tmp_path / "nope" / "external_cookies.txt"))
    _seed(poster)
    poster.save_cookies()  # 例外にならない
