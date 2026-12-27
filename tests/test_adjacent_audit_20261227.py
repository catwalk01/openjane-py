"""2026-12-27 の3件pushに対する隣接監査の回帰テスト。

対象: ログ削除DB増分更新、oyster/kako取得・itest解決・
確認画面制限、ID/レス番号ポップアップ（NGキャッシュ）。
実サーバー・実投稿・GUIには触らない。
"""

import gzip
import os
from pathlib import Path
from types import SimpleNamespace

from openjane.archive import fetch_archive_dat
from openjane.dat import kako_html_to_dat, parse_dat
from openjane.itest import server_host_from_subback
from openjane.model import Board, Res, Thread
from openjane.pastdb import PastLogDatabase, folder_fingerprint
from openjane.pastlog import PastLogOpsMixin
from openjane.post import Poster, confirm_target_url, parse_response
from openjane.session import RecentEntry, RecentList
from openjane.urlinput import parse_url_input

BOARD_URL = "https://hayabusa9.5ch.io/news4vip/"


class _FakeResponse:
    status = 200
    headers = {}

    def __init__(self, body):
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class _FakeOpener:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def open(self, req, timeout=None):
        self.requests.append(req)
        return self.responses.pop(0)


def _confirm_body(fields, session_id=""):
    opener = _FakeOpener([_FakeResponse(
        "書きこみました。".encode("cp932"))])
    poster = Poster(opener=opener, session_id=session_id)
    poster.confirm(BOARD_URL, fields, name="", mail="sage",
                   message="本文", dat_name="1700000000")
    return opener.requests[0].data.decode("ascii")


# --- 確認画面 ---

def test_confirm_hidden_field_name_cannot_inject_protected():
    body = _confirm_body(
        {"x&bbs=poverty&MESSAGE=hacked": "y", "code": "xyz"})
    parts = body.split("&")
    assert sum(p.startswith("bbs=") for p in parts) == 1
    assert "bbs=news4vip" in parts
    assert sum(p.startswith("MESSAGE=") for p in parts) == 1
    assert "MESSAGE=hacked" not in parts


def test_confirm_non_ascii_field_name_does_not_crash():
    body = _confirm_body({"日本語": "y", "code": "xyz"})
    assert "code=xyz" in body.split("&")


def test_confirm_target_requires_same_path_and_drops_query():
    post_url = "https://example.com/prefix/test/bbs.cgi"
    assert confirm_target_url(
        post_url, "/prefix/test/bbs.cgi?bbs=poverty&key=999") == post_url
    assert confirm_target_url(
        post_url, "/prefix/test/bbs.cgi;bbs=poverty") == post_url
    # 同一ホストでも別prefix（別掲示板）は採用しない
    assert confirm_target_url(post_url, "/other/test/bbs.cgi") == ""
    assert confirm_target_url(post_url, "/test/bbs.cgi") == ""


def test_confirm_hidden_sid_does_not_override_current():
    body = _confirm_body({"code": "xyz", "sid": "attacker-sid"},
                         session_id="real-sid")
    assert "sid=attacker-sid" not in body
    assert "sid=real-sid" in body.split("&")
    # セッションsidが無いときはサーバー発行sidを引き継ぐ
    body = _confirm_body({"code": "xyz", "sid": "server-sid"})
    assert "sid=server-sid" in body.split("&")


def test_confirm_code_form_beats_phrase_in_search_form():
    html_text = (
        "<html><head><title>書き込み確認</title></head><body>"
        '<form action="/search">'
        '<input type="hidden" name="q" '
        'value="全責任を負うことを承諾して書き込む"></form>'
        '<form action="/test/bbs.cgi">'
        '<input type="hidden" name="code" value="xyz">'
        '<input type="submit" '
        'value="全責任を負うことを承諾して書き込む"></form>')
    result = parse_response(
        html_text, 200,
        post_url="https://hayabusa9.5ch.io/test/bbs.cgi")
    assert result.confirm_fields == {"code": "xyz"}
    assert result.confirm_url == \
        "https://hayabusa9.5ch.io/test/bbs.cgi"


# --- kako HTML dat化 ---

def _kako_page(inner, title="タイトル"):
    return (f"<html><head><title>{title}</title></head><body>"
            f"{inner}</body></html>").encode("utf-8")


def test_kako_void_elements_do_not_swallow_body():
    page = _kako_page(
        '<div id="1" class="clear post">'
        '<span class="postusername"><img src="be.png">'
        "<b>名無し</b></span>"
        '<time class="date">2026/01/01</time>'
        '<button class="uid">ID:xyz</button>'
        '<div class="post-content">本文<img src="a">'
        '<hr>続き<img src="b"></div></div>')
    res = parse_dat(kako_html_to_dat(page))
    assert len(res) == 1
    assert res[0].name == "名無し"
    assert res[0].date_id == "2026/01/01 ID:xyz"
    assert "本文" in res[0].body and "続き" in res[0].body


def test_kako_missing_first_res_keeps_title_and_watchoi():
    page = _kako_page(
        '<div id="2" class="clear post">'
        '<span class="postusername"><b>名無し</b> '
        "(ﾜｯﾁｮｲ abcd-efgh)</span>"
        '<time class="date">2026/01/01</time>'
        '<div class="post-content">本文</div></div>')
    res = parse_dat(kako_html_to_dat(page))
    assert [r.number for r in res] == [1, 2]
    assert res[0].title == "タイトル"
    assert res[1].name == "名無し</b>(ﾜｯﾁｮｲ abcd-efgh)<b>"


# --- archive ---

def _fetch_map(mapping):
    def fetch(url, proxy=""):
        return SimpleNamespace(
            status=200 if url in mapping else 404,
            body=mapping.get(url, b""))
    return fetch


def test_archive_truncated_gzip_falls_through_to_kako_html():
    thread = Thread(board_url=BOARD_URL, dat_name="1700000000")
    dat = "".join(
        f"名無し<>sage<>2026/01/01 ID:x<> 本文{i} <>"
        f"{'題' if i == 1 else ''}\n" for i in range(1, 101)
    ).encode("cp932")
    truncated = gzip.compress(dat)[:len(gzip.compress(dat)) // 2]
    page = _kako_page(
        '<div id="1" class="clear post">'
        '<span class="postusername"><b>名無し</b></span>'
        '<div class="post-content">完全な本文</div></div>',
        title="題")
    mapping = {thread.kako_urls()[0]: truncated,
               thread.kako_html_url(): page}
    body = fetch_archive_dat(thread, _fetch_map(mapping))
    assert body is not None
    assert "完全な本文" in parse_dat(body)[0].body


def test_archive_incomplete_tail_falls_through():
    thread = Thread(board_url=BOARD_URL, dat_name="1700000000")
    incomplete = (
        "名無し<>sage<>2026/01/01 ID:x<> 本文1 <>題\n"
        "名無し<>sage<>2026/01/01 ID:y<> 書き込み途"
    ).encode("cp932")
    page = _kako_page(
        '<div id="1" class="clear post">'
        '<span class="postusername"><b>名無し</b></span>'
        '<div class="post-content">完全な本文</div></div>',
        title="題")
    mapping = {thread.kako_urls()[0]: incomplete,
               thread.kako_html_url(): page}
    body = fetch_archive_dat(thread, _fetch_map(mapping))
    assert body is not None
    assert "完全な本文" in parse_dat(body)[0].body


# --- itest / kako URL解決 ---

def test_itest_server_position_itest_kako_menu_not_direct():
    for host in ("itest", "kako", "menu"):
        target = parse_url_input(
            f"https://itest.5ch.io/{host}/test/read.cgi/"
            "news4vip/1700000000/")
        assert target.kind == "itest", host
    target = parse_url_input(
        "https://kako.5ch.io/kako/test/read.cgi/"
        "news4vip/1700000000/")
    assert target.kind == "itest" and target.archived is True
    # 実サーバー名入りは従来どおり直接開ける
    target = parse_url_input(
        "https://itest.5ch.io/hayabusa9/test/read.cgi/"
        "news4vip/1700000000/")
    assert target.kind == "thread"
    assert target.board_url == BOARD_URL


def test_subback_host_notation_variants():
    for html_text in (
            '<a href="https://HAYABUSA9.5ch.io/news4vip/">板</a>',
            '<a href="https://hayabusa9.5ch.io/news4vip">板</a>',
            '<a href="//hayabusa9.5ch.io/news4vip/">板</a>'):
        assert server_host_from_subback(
            html_text.encode(), "5ch.io", "news4vip") == \
            "hayabusa9.5ch.io", html_text


# --- 過去ログDB増分更新 ---

def _write(folder: Path, key, title, count, idx=True):
    folder.mkdir(parents=True, exist_ok=True)
    lines = [f"名無し<>sage<>2026/01/01 ID:x<> 本文{i} <>"
             f"{title if i == 1 else ''}"
             for i in range(1, count + 1)]
    (folder / f"{key}.dat").write_bytes(
        ("\n".join(lines) + "\n").encode("cp932"))
    if idx:
        (folder / f"{key}.idx").write_bytes(
            "\r\n".join([title, "", str(count)]).encode("cp932"))


def test_pastdb_idx_arriving_late_refreshes_count(tmp_path):
    folder = tmp_path / "board"
    _write(folder, "1700000000", "古い", 3)
    db = PastLogDatabase(tmp_path)
    records, _source, _ = db.load_or_build(folder, BOARD_URL)
    assert len(records) == 1
    # 他アプリがdatだけ先に書き、同期が拾う（レス数0）
    _write(folder, "1800000000", "新しい", 5, idx=False)
    records, source, _ = db.load_or_build(folder, BOARD_URL)
    assert source == "sync"
    assert records[0].res_count == 0
    # 後からidxが来たら、その行だけ読み直してレス数が付く
    _write(folder, "1800000000", "新しい", 5, idx=True)
    fingerprint = folder_fingerprint(folder)
    os.utime(folder, ns=(fingerprint + 1_000_000,
                         fingerprint + 1_000_000))
    records, source, _ = db.load_or_build(folder, BOARD_URL)
    assert records[0].res_count == 5
    # 次回DBヒットでも5のまま（0に固定されない）
    records, source, _ = db.load_or_build(folder, BOARD_URL)
    assert source == "db" and records[0].res_count == 5


def _past_window(tmp_path, folder, monkeypatch):
    captured = []

    def fake_run_async(parent, fn, callback, on_error=None,
                       on_progress=None):
        captured.append((fn, callback, on_error))
        return SimpleNamespace(set=lambda: None)

    monkeypatch.setattr(
        "openjane.asyncutil.run_async_cancellable", fake_run_async)

    class _Window(PastLogOpsMixin):
        ng_filter = SimpleNamespace(rules=[])

        def __init__(self):
            self.log_dir = tmp_path
            self.messages = []
            self.settings = SimpleNamespace(
                log_dir_path="", show_past_logs_in_list=True)

        def board_log(self, url):
            return SimpleNamespace(folder=folder)

        def statusBar(self):
            return SimpleNamespace(showMessage=self.messages.append)

    return _Window(), captured


def test_past_scan_delete_during_first_scan_no_resurrect(
        tmp_path, monkeypatch):
    folder = tmp_path / "board"
    _write(folder, "1700000000", "古い", 3)
    _write(folder, "1750000000", "新しい", 2)
    window, captured = _past_window(tmp_path, folder, monkeypatch)
    board = Board(name="板", url=BOARD_URL, category="実況")
    window.current_board = board
    ready = []
    assert window._request_past_threads(
        board, on_ready=ready.append) is None
    fn, callback, _err = captured[-1]
    result = fn(lambda value: None, lambda: False)
    # 走査完了前に1件削除＋再リクエスト（コールバック追加）
    (folder / "1750000000.dat").unlink()
    (folder / "1750000000.idx").unlink()
    window._refresh_past_logs_after_delete(
        BOARD_URL, ["1750000000"])
    window._request_past_threads(board, on_ready=ready.append)
    callback(result)
    # 古い結果は捨てられ、再リクエスト分が新規走査になる
    assert ready == []
    assert len(captured) == 2
    fn, callback, _err = captured[-1]
    callback(fn(lambda value: None, lambda: False))
    assert ready and all(
        t.dat_name != "1750000000" for t in ready[-1])
    assert [t.dat_name for t in ready[-1]] == ["1700000000"]


def test_recent_list_remove_many():
    recent = RecentList(entries=[
        RecentEntry(BOARD_URL, "1700000000", "a"),
        RecentEntry(BOARD_URL, "1750000000.dat", "b"),
        RecentEntry(BOARD_URL, "1800000000", "c")])
    assert recent.remove_many(
        [(BOARD_URL, "1700000000"), (BOARD_URL, "1750000000")])
    assert [e.dat_name for e in recent.entries] == ["1800000000"]
    assert not recent.remove_many([(BOARD_URL, "1700000000")])


# --- ポップアップ / NG ---
def _import_with_qt_stub(module_name):
    """Qtが無いVMではダミークラスで import だけ通す。

    対象メソッド自体はQtウィジェットに触らない経路だけ
    駆動する（実機GUI確認は別途）。
    """
    import importlib
    import sys
    import types
    try:
        return importlib.import_module(module_name)
    except ImportError:
        pass

    class _DummyMeta(type):
        def __getattr__(cls, name):
            return _Dummy

    class _Dummy(metaclass=_DummyMeta):
        def __init__(self, *args, **kwargs):
            pass

        def __getattr__(self, name):
            return _Dummy

    class _StubModule(types.ModuleType):
        def __getattr__(self, name):
            return _Dummy

    for name in ("PySide6", "PySide6.QtWidgets",
                 "PySide6.QtCore", "PySide6.QtGui",
                 "PySide6.QtMultimedia",
                 "PySide6.QtMultimediaWidgets"):
        sys.modules.setdefault(name, _StubModule(name))
    return importlib.import_module(module_name)



def test_is_ng_res_does_not_scan_replies(tmp_path):
    from openjane.ng import NGFilter, NGRule
    ThreadOpsMixin = _import_with_qt_stub(
        "openjane.threadops").ThreadOpsMixin

    thread = Thread(board_url=BOARD_URL, dat_name="1700000000")
    thread.res_list = [
        Res(number=i, name="名無し", mail="sage",
            date_id="2026/01/01 ID:x",
            body="NGワード" if i == 2 else f"本文{i}")
        for i in range(1, 51)]

    class _Window(ThreadOpsMixin):
        pass

    window = _Window.__new__(_Window)
    window.ng_filter = NGFilter(
        rules=[NGRule("word", "NGワード")])
    window.read_state = SimpleNamespace(
        marked=lambda url, dat: [],
        my_posts=lambda url, dat: [1])
    import openjane.resmarks as resmarks
    original = resmarks.reply_numbers
    resmarks.reply_numbers = lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("reply_numbers must not be called"))
    try:
        assert window._is_ng_res(thread, thread.res_list[1])
        assert not window._is_ng_res(thread, thread.res_list[0])
    finally:
        resmarks.reply_numbers = original


def test_toggle_res_mark_closes_popup():
    ContextMenuMixin = _import_with_qt_stub(
        "openjane.contextmenus").ContextMenuMixin

    thread = Thread(board_url=BOARD_URL, dat_name="1700000000")
    thread.res_list = [Res(number=1, name="名無し", mail="sage",
                           date_id="2026/01/01 ID:x", body="本文")]
    marked = [1]
    closed = []

    class _Window(ContextMenuMixin):
        pass

    window = _Window.__new__(_Window)
    window.read_state = SimpleNamespace(
        marked=lambda url, dat: list(marked),
        set_marked=lambda url, dat, n, on: marked.remove(n),
        save=lambda path: None)
    window.config_dir = Path("/tmp")
    window.close_popups = lambda: closed.append(True)
    window._rerender_all_tabs = lambda: None
    window.statusBar = lambda: SimpleNamespace(
        showMessage=lambda message: None)
    assert window.toggle_res_mark(thread, 1, "marked")
    assert closed == [True]


def test_pending_past_upsert_retried(tmp_path, monkeypatch):
    folder = tmp_path / "board"
    folder.mkdir()
    window, _captured = _past_window(tmp_path, folder, monkeypatch)
    from openjane.pastdb import PastLogRecord
    record = PastLogRecord(
        dat_key="1700000000", title="題", res_count=10,
        thread_date=1700000000, dat_size=100, dat_mtime_ns=1,
        idx_size=10, idx_mtime_ns=1)
    window._past_db_pending_upserts = {
        (str(folder), "1700000000"):
            (folder, BOARD_URL, record, 1, 1)}
    calls = []
    window._past_database = lambda folder=None: SimpleNamespace(
        upsert=lambda *args: calls.append(args) or True)
    window._retry_pending_past_upserts(folder)
    assert len(calls) == 1
    assert window._past_db_pending_upserts == {}
