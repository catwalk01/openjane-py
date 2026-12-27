"""前スレをたどる過去ログのバックグラウンド取得。"""

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.config import Settings
from openjane.model import Res, Thread
from openjane.pastfetch import (
    extract_previous_thread, past_fetch_limit_reached,
    sanitize_past_fetch_interval, sanitize_past_fetch_max,
    sanitize_past_fetch_search_res)
from openjane.pastfetchops import PastFetchOpsMixin
import openjane.pastfetchops as pastfetchops

ROOT = Path(__file__).resolve().parents[1] / "src" / "openjane"
BOARD = "https://bbs.jpnkn.com/hololiveneet/"


def _res(number, body, title=""):
    return Res(number=number, name="名無し", mail="",
               date_id="", body=body, title=title)


def test_extract_previous_from_res1_example():
    thread = Thread(board_url=BOARD, dat_name="1798371874",
                    title="hololive 9854")
    res = [_res(1, "前スレ hololive 9853 "
                   "https://bbs.jpnkn.com/test/read.cgi/"
                   "hololiveneet/1798371873/")]
    prev = extract_previous_thread(thread, res)
    assert prev is not None
    assert prev.board_url == BOARD
    assert prev.dat_name == "1798371873"


def test_extract_search_res_threshold():
    thread = Thread(board_url=BOARD, dat_name="2000",
                    title="hololive 10")
    res = [_res(i, "テンプレ") for i in range(1, 6)]
    res[4] = _res(5, "前スレ https://bbs.jpnkn.com/test/"
                     "read.cgi/hololiveneet/1000/")
    assert extract_previous_thread(thread, res, 5).dat_name == "1000"
    assert extract_previous_thread(thread, res, 4) is None
    assert extract_previous_thread(thread, res, 1) is None


def test_extract_ignores_next_newer_and_unrelated():
    thread = Thread(board_url=BOARD, dat_name="2000",
                    title="hololive 10")
    res = [_res(1, "次スレ https://bbs.jpnkn.com/test/read.cgi/"
                   "hololiveneet/1000/ 関連 "
                   "https://example.com/test/read.cgi/other/1000/ "
                   "新しい https://bbs.jpnkn.com/test/read.cgi/"
                   "hololiveneet/3000/")]
    assert extract_previous_thread(thread, res) is None


def test_extract_href_and_hless():
    thread = Thread(board_url=BOARD, dat_name="2000", title="x 2")
    res = [_res(1, '<a href="ttps://bbs.jpnkn.com/test/read.cgi/'
                   'hololiveneet/1000/">前スレ</a>')]
    assert extract_previous_thread(thread, res).dat_name == "1000"


def test_sanitize_and_config_defaults():
    assert sanitize_past_fetch_interval(0) == 1
    assert sanitize_past_fetch_interval("x") == 10
    assert sanitize_past_fetch_max(0) == 1
    assert sanitize_past_fetch_max(10 ** 9) == 100000
    assert Settings().past_thread_fetch_max == 10000
    # 上限は新規取得＋既存分。既存だけでも延々とたどらない
    assert past_fetch_limit_reached(1, 1, 2)
    assert past_fetch_limit_reached(0, 2, 2)
    assert not past_fetch_limit_reached(1, 0, 2)
    assert sanitize_past_fetch_search_res(0) == 1
    assert sanitize_past_fetch_search_res(999) == 100
    settings = Settings()
    assert settings.past_thread_auto_fetch is False
    assert settings.past_thread_fetch_interval == 10
    assert settings.past_thread_search_res == 5


class _Bar:
    def __init__(self):
        self.messages = []

    def showMessage(self, message):
        self.messages.append(message)


class _Timer:
    instances = []

    def __init__(self, _parent=None):
        self.callback = None
        self.delay = None
        _Timer.instances.append(self)

    def setSingleShot(self, _value):
        pass

    class _Timeout:
        def __init__(self, timer):
            self.timer = timer

        def connect(self, callback):
            self.timer.callback = callback

    @property
    def timeout(self):
        return self._Timeout(self)

    def start(self, delay):
        self.delay = delay

    def stop(self):
        self.callback = None

    def fire(self):
        callback, self.callback = self.callback, None
        if callback:
            callback()


class _Window(PastFetchOpsMixin):
    def __init__(self, tmp_path):
        self.settings = Settings()
        self.settings.past_thread_fetch_interval = 1
        self.tabs = {}
        self._log_deleted_keys = set()
        self._log_clean_epoch = 0
        self._bar = _Bar()
        self.root = tmp_path
        self.saved = []

    def statusBar(self):
        return self._bar

    def log_path(self, thread):
        return self.root / f"{thread.dat_name}.dat"

    def _save_dat_and_record(self, thread, raw, title,
                             res_count, last_modified):
        self.saved.append((thread.dat_name, title, res_count))
        self.log_path(thread).write_bytes(raw)

    def _fetch_kako(self, thread):
        return None

    def _past_fetch_progress(self, message):
        self._bar.showMessage(message)

    def _past_fetch_hide_progress(self):
        pass

    def _past_fetch_sync_actions(self):
        pass


def _dat(title, body):
    return f"名無し<><>2026/01/01<> {body} <>{title}\n".encode(
        "cp932")


def test_background_chain_fetches_without_tab(tmp_path, monkeypatch):
    _Timer.instances = []
    monkeypatch.setattr(pastfetchops, "QTimer", _Timer)
    bodies = {
        "1000": _dat("hololive 9",
                     "前スレ https://bbs.jpnkn.com/test/read.cgi/"
                     "hololiveneet/500/"),
        "500": _dat("hololive 8", "はじまり"),
    }
    fetched = []

    def fake_fetch(url, proxy=""):
        fetched.append(url)
        key = url.rsplit("/", 1)[-1].removesuffix(".dat")
        return SimpleNamespace(status=200, body=bodies[key],
                               last_modified=None, error="")

    monkeypatch.setattr(pastfetchops, "fetch", fake_fetch)
    monkeypatch.setattr(
        pastfetchops, "run_async",
        lambda _p, job, done, on_error=None: done(job()))
    window = _Window(tmp_path)
    thread = Thread(
        board_url=BOARD, dat_name="2000", title="hololive 10",
        res_list=[_res(1, "前スレ https://bbs.jpnkn.com/test/"
                          "read.cgi/hololiveneet/1000/")])
    assert window.start_past_fetch(thread, manual=True)
    # 間隔タイマーを進めるたびに1件だけ取る
    for _ in range(4):
        if window._past_fetch_state is None:
            break
        _Timer.instances[-1].fire()
    assert window._past_fetch_state is None
    assert [name for name, _t, _c in window.saved] == ["1000", "500"]
    assert len(fetched) == 2
    assert any("取得2件" in m for m in window._bar.messages)


def test_existing_local_log_is_not_refetched(tmp_path, monkeypatch):
    _Timer.instances = []
    monkeypatch.setattr(pastfetchops, "QTimer", _Timer)
    monkeypatch.setattr(
        pastfetchops, "fetch",
        lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("取得してはいけない")))
    window = _Window(tmp_path)
    (tmp_path / "1000.dat").write_bytes(_dat("hololive 9", "終端"))
    thread = Thread(
        board_url=BOARD, dat_name="2000", title="hololive 10",
        res_list=[_res(1, "前スレ https://bbs.jpnkn.com/test/"
                          "read.cgi/hololiveneet/1000/")])
    window.start_past_fetch(thread, manual=True)
    assert window._past_fetch_state is None
    assert window.saved == []
    assert any("既存1件" in m for m in window._bar.messages)


def test_stop_discards_inflight_result(tmp_path, monkeypatch):
    _Timer.instances = []
    monkeypatch.setattr(pastfetchops, "QTimer", _Timer)
    callbacks = []
    monkeypatch.setattr(
        pastfetchops, "fetch",
        lambda url, proxy="": SimpleNamespace(
            status=200, body=_dat("x", "y"),
            last_modified=None, error=""))
    monkeypatch.setattr(
        pastfetchops, "run_async",
        lambda _p, job, done, on_error=None:
            callbacks.append((job, done)))
    window = _Window(tmp_path)
    thread = Thread(
        board_url=BOARD, dat_name="2000", title="hololive 10",
        res_list=[_res(1, "前スレ https://bbs.jpnkn.com/test/"
                          "read.cgi/hololiveneet/1000/")])
    window.start_past_fetch(thread, manual=True)
    _Timer.instances[-1].fire()
    window.stop_past_fetch("停止しました")
    job, done = callbacks[0]
    done(job())
    assert window.saved == []


def test_wiring():
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    menus = (ROOT / "menus.py").read_text(encoding="utf-8")
    settings = (ROOT / "settings_dialog.py").read_text(
        encoding="utf-8")
    threadops = (ROOT / "threadops.py").read_text(encoding="utf-8")
    assert "PastFetchOpsMixin" in app
    assert '_past_fetch_sync_settings' not in app
    assert 'past_fetch_auto_check' not in settings
    assert 'a["past_fetch"]' in menus
    assert 'a["past_fetch_stop"]' in menus
    assert '"過去ログ取得"' in settings
    assert "past_fetch_search_res_spin" in settings
    assert "maybe_auto_past_fetch" not in threadops


def _chain_dat(number, prev):
    body = (f"前スレ https://bbs.jpnkn.com/test/read.cgi/"
            f"hololiveneet/{prev}/") if prev else "はじまり"
    return _dat(f"hololive {number}", body)


def test_limit_counts_existing_and_stops_manual(tmp_path, monkeypatch):
    _Timer.instances = []
    monkeypatch.setattr(pastfetchops, "QTimer", _Timer)
    monkeypatch.setattr(
        pastfetchops, "fetch",
        lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("上限到達後は取得してはいけない")))
    window = _Window(tmp_path)
    # 旧自動設定が残っていても手動開始の上限としてだけ効く
    window.settings.past_thread_auto_fetch = True
    window.settings.past_thread_fetch_max = 2
    window.current_thread = None
    window._is_current_thread = lambda thread: True
    for key, prev in (("1000", "500"), ("500", "250"),
                      ("250", None)):
        (tmp_path / f"{key}.dat").write_bytes(
            _chain_dat(key, prev))
    thread = Thread(
        board_url=BOARD, dat_name="2000", title="hololive 10",
        res_list=[_res(1, "前スレ https://bbs.jpnkn.com/test/"
                          "read.cgi/hololiveneet/1000/")])
    window.current_thread = thread
    assert not window.start_past_fetch(thread, manual=False)
    assert getattr(window, "_past_fetch_state", None) is None
    window.start_past_fetch(thread, manual=True)
    assert window._past_fetch_state is None
    assert any("取得上限（1回2件）" in m
               for m in window._bar.messages)
    assert any("既存2件" in m for m in window._bar.messages)


def test_limit_stops_before_extra_fetch(tmp_path, monkeypatch):
    _Timer.instances = []
    monkeypatch.setattr(pastfetchops, "QTimer", _Timer)
    bodies = {"1000": _chain_dat("1000", "500"),
              "500": _chain_dat("500", None)}
    fetched = []

    def fake_fetch(url, proxy=""):
        fetched.append(url)
        key = url.rsplit("/", 1)[-1].removesuffix(".dat")
        return SimpleNamespace(status=200, body=bodies[key],
                               last_modified=None, error="")

    monkeypatch.setattr(pastfetchops, "fetch", fake_fetch)
    monkeypatch.setattr(
        pastfetchops, "run_async",
        lambda _p, job, done, on_error=None: done(job()))
    window = _Window(tmp_path)
    window.settings.past_thread_fetch_max = 1
    thread = Thread(
        board_url=BOARD, dat_name="2000", title="hololive 10",
        res_list=[_res(1, "前スレ https://bbs.jpnkn.com/test/"
                          "read.cgi/hololiveneet/1000/")])
    window.start_past_fetch(thread, manual=True)
    for _ in range(4):
        if window._past_fetch_state is None:
            break
        _Timer.instances[-1].fire()
    assert window._past_fetch_state is None
    assert [name for name, _t, _c in window.saved] == ["1000"]
    assert len(fetched) == 1
    assert any("取得上限（1回1件）" in m
               for m in window._bar.messages)


def test_limit_label_is_findable_in_settings():
    settings = (ROOT / "settings_dialog.py").read_text(
        encoding="utf-8")
    assert "取得するスレッド数の上限（1回）" in settings
    assert "スレを開いただけでは取得しません" in settings
    assert "既にあるログを" in settings
    assert "自動取得にも手動取得にも効きます" not in settings
