"""2026-12-25 BE/UPLIFT隣接監査の回帰テスト。

実アカウント・GUIなしで確認できる範囲: ログイン失敗時の
Cookie消去、確認画面の空sid、Cookie永続化の切替、直接投稿で
BEが無言で落ちない配線、投稿直列化の配線。
"""
import http.client
import http.cookiejar
import urllib.error
import urllib.parse
from pathlib import Path

from openjane.be import BEAccount, be_login
from openjane.post import Poster
from openjane.uplift import uplift_login

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "openjane"


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


class _Headers:
    def __init__(self, cookies):
        self._cookies = cookies

    def get_all(self, name):
        return list(self._cookies) if name == "Set-Cookie" else []


class _Resp:
    status = 200

    def __init__(self, cookies, body=b"ok"):
        self.headers = _Headers(cookies)
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _Opener:
    def __init__(self, cookies=None, error=None):
        self.cookies = cookies or []
        self.error = error
        self.requests = []

    def open(self, req, timeout=0):
        self.requests.append(req)
        if self.error is not None:
            raise self.error
        return _Resp(self.cookies)


def _jar_with(name, value="OLD"):
    jar = http.cookiejar.CookieJar()
    jar.set_cookie(http.cookiejar.Cookie(
        0, name, value, None, False, ".5ch.io", True, True,
        "/", True, True, None, True, None, None, {}))
    return jar


def test_be_login_clears_stale_cookies_even_on_empty_password():
    jar = _jar_with("DMDM")
    opener = _Opener(["DMDM=X; Path=/", "MDMD=Y; Path=/"])
    assert be_login(opener, BEAccount("a@b.c", ""), jar=jar) is False
    assert opener.requests == []
    assert not list(jar)


def test_be_login_strips_mail_and_http_exception_clears():
    jar = _jar_with("MDMD")
    opener = _Opener(error=http.client.IncompleteRead(b""))
    assert be_login(opener, BEAccount(" a@b.c ", "pw"),
                    jar=jar) is False
    assert not list(jar)
    form = urllib.parse.parse_qs(opener.requests[0].data.decode())
    assert form["mail"] == ["a@b.c"]


def test_uplift_login_clears_stale_sid_and_http_exception():
    jar = _jar_with("sid")
    opener = _Opener(error=http.client.BadStatusLine("x"))
    assert uplift_login(opener, "a@b.c", "pw", jar=jar) == ""
    assert not list(jar)
    jar = _jar_with("sid")
    assert uplift_login(_Opener(), "a@b.c", "", jar=jar) == ""
    assert not list(jar)


def test_confirm_empty_sid_replaced_by_current_sid():
    poster = Poster(session_id="MYSID")
    bodies = []

    class _Capture:
        def open(self, req, timeout=0):
            bodies.append(req.data.decode())
            return _Resp([], "書きこみました".encode("cp932"))

    poster.opener = _Capture()
    poster.confirm("https://greta.5ch.io/poverty/",
                   {"sid": "", "code": "x"},
                   name="", mail="", message="hi", dat_name="123")
    assert bodies[0].count("sid=") == 1
    assert "sid=MYSID" in bodies[0]
    # 外部板では空sidも現在のsidも付けない（隠し分はそのまま）
    poster.confirm("https://example.org/board/",
                   {"sid": "", "code": "x"},
                   name="", mail="", message="hi", dat_name="123")
    assert "MYSID" not in bodies[1]


def test_cookie_persistence_switch_and_manual_sid_clear(tmp_path):
    cookie_file = tmp_path / "cookies.txt"
    poster = Poster(cookie_file=str(cookie_file),
                    session_id="MYSID")
    assert "MYSID" in cookie_file.read_text(encoding="utf-8")
    # 手動sidを消すとファイル側も消える（再起動で復活しない）
    poster.session_id = ""
    assert "MYSID" not in cookie_file.read_text(encoding="utf-8")
    # セッションのみへ明示切替: 以後書かず旧ファイルも消す
    poster.session_id = "SID2"
    assert "SID2" in cookie_file.read_text(encoding="utf-8")
    poster.set_cookie_persistence(None, delete_file=True)
    assert not cookie_file.exists()
    poster.save_cookies()
    assert not cookie_file.exists()
    # オプトインへ切替: 再起動を待たず現在分を保存する
    poster.set_cookie_persistence(str(cookie_file))
    assert "SID2" in cookie_file.read_text(encoding="utf-8")


def test_post_302_saves_cookies(tmp_path):
    cookie_file = tmp_path / "cookies.txt"
    poster = Poster(cookie_file=str(cookie_file),
                    session_id="MYSID")
    cookie_file.write_text("", encoding="utf-8")

    class _Redirect:
        def open(self, req, timeout=0):
            raise urllib.error.HTTPError(
                req.full_url, 302, "Found", _Headers([]), None)

    poster.opener = _Redirect()
    result = poster.post_reply(
        "https://greta.5ch.io/poverty/", "123",
        name="", mail="", message="hi")
    assert result.status.name == "SUCCESS"
    assert "MYSID" in cookie_file.read_text(encoding="utf-8")


def test_direct_post_be_drop_and_post_lock_wiring():
    dialog = _src("write_dialog.py")
    # 下書きBE付きでアカウント無し／初期チェックアウトでは
    # 理由を保持し、do_postで一度止める（無言BEなし投稿防止）
    assert "_be_drop_reason" in dialog
    assert "下書きはBE付きですがBEアカウントがありません" in dialog
    assert "経過時間でBEを自動チェックアウトしました" in dialog
    assert dialog.index("_be_drop_reason") < dialog.index(
        "UPLIFT（旧●）はメールとパスワード")
    # ログイン〜投稿はPoster単位で直列化する
    assert "post_lock" in dialog
    assert "post_lock" in _src("post.py")
    # 保存設定切替でCookie永続化も追随する
    app = _src("app.py")
    assert "set_cookie_persistence" in app
    assert "_prev_credential_storage" in app


def test_profile_copy_masks_extra_secrets(tmp_path):
    from openjane.profiles import ProfileStore
    source = tmp_path / "config"
    source.mkdir()
    (source / "config.json").write_text(
        '{"theme": "dark", "be_password": "SECRET",'
        ' "extra": {"api_token": "SECRET", "keep": 1}}',
        encoding="utf-8")
    store = ProfileStore(tmp_path)
    registry = store.load()
    profile = store.create(registry, "sub",
                           copy_from_config=source)
    copied = (store.config_dir_for(profile)
              / "config.json").read_text(encoding="utf-8")
    assert "SECRET" not in copied
    assert '"keep": 1' in copied
