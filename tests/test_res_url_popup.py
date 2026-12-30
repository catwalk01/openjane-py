"""レス番付きスレURLのポップアップ／ジャンプのテスト。"""

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane import resurlops
from openjane.model import Res, Thread
from openjane.net import FetchResult
from openjane.pastlog import PastLogOpsMixin
from openjane.resurlops import ResUrlOpsMixin, parse_res_url
from openjane.urlinput import parse_res_spec, resolve_res_range

KENMO = "http://kenmo.org/test/read.cgi/operate/1698273476/841"


def make_thread(count=900, board_url="http://kenmo.org/operate/",
                dat_name="1698273476"):
    thread = Thread(board_url=board_url, dat_name=dat_name,
                    title="対象スレ")
    thread.res_list = [
        Res(number=i, name="名無し", mail="",
            date_id="2026/01/01 ID:abc", body=f"本文{i}",
            title="対象スレ" if i == 1 else "")
        for i in range(1, count + 1)]
    thread.res_count = count
    return thread


def dat_bytes(count=900):
    lines = []
    for i in range(1, count + 1):
        title = "対象スレ" if i == 1 else ""
        lines.append(
            f"名無し<><>2026/01/01 ID:abc<> 本文{i} <>{title}")
    return ("\n".join(lines) + "\n").encode("cp932")


class FakeSkin:
    def popup_wrap(self, fragment, **_kw):
        return f"<wrap>{fragment}</wrap>"

    def render_popup_res(self, res, body_html, **_kw):
        return f"<res{res.number}>{body_html}</res>"


class FakeWidget:
    def isVisible(self):
        return True


class FakeWindow(ResUrlOpsMixin, PastLogOpsMixin):
    def __init__(self, tmp_path, prefetch=True):
        self.settings = SimpleNamespace(
            res_url_popup_prefetch=prefetch, proxy_url="")
        self.tabs = {}
        self.board_registry = {}
        self.open_boards = []
        self.external_boards = SimpleNamespace(boards=[])
        self.skin = FakeSkin()
        self.popups = []
        self.single = []
        self.messages = []
        self.loaded = []
        self.jumped = []
        self.saved = []
        self._tmp = Path(tmp_path)
        self.log_dir = Path(tmp_path)
        self._stack = []
        self.url_edit = SimpleNamespace(
            text_value="", setText=lambda t: setattr(
                self.url_edit, "text_value", t))

    # --- スタブ群 ---
    def _skin_for_thread(self, thread):
        return self.skin

    def _show_popup(self, text, max_width, skin=None, level=0,
                    thread=None, key=None):
        self.popups.append(text)
        entry = {"widget": FakeWidget(), "thread": thread,
                 "key": key, "kind": "text", "url": ""}
        if level < len(self._stack):
            self._stack[level] = entry
        else:
            self._stack.append(entry)
        return SimpleNamespace(_popup_desired_height=10,
                               height=lambda: 10)

    def _popup_stack_list(self):
        return self._stack

    def _popup_avail(self):
        return None

    def _show_res_popup_at(self, thread, number, level, key):
        self.single.append((thread, number))
        return True

    @staticmethod
    def _compact_res_kwargs(kwargs, font_size):
        return dict(kwargs)

    @staticmethod
    def _compact_popup_note(text, font_size):
        return text

    def _show_compact_res_popup(self, thread, level, key, skin,
                                make_text):
        self.popups.append(make_text(15))
        return True

    def _res_mark_numbers(self, thread):
        return set(), set(), set()

    def _is_ng_res(self, thread, res):
        return res.number == 842

    def _popup_body_html(self, body):
        return body

    def _id_color_rules(self):
        return []

    def _res_color_kwargs(self, thread=None):
        return {}

    def log_path(self, thread):
        return self._tmp / f"{thread.dat_name}.dat"

    def board_log(self, board_url):
        window = self

        class _Log:
            folder = window._tmp

            def save_dat(self, key, raw, title, count, lm):
                window.saved.append((board_url, key, count))
        return _Log()

    def show_pane_right_side(self, side):
        pass

    def statusBar(self):
        return SimpleNamespace(
            showMessage=lambda m: self.messages.append(m))

    def open_tab(self, thread, activate=True):
        view = SimpleNamespace(_visible_res_numbers=None)
        self.tabs[(thread.board_url, thread.dat_name)] = (
            thread, view)
        return view

    def load_thread(self, thread, **_kw):
        self.loaded.append(thread)
        self.open_tab(thread)

    def _group_of(self, view):
        return None

    def reveal_collapsed_res(self, thread, number, view=None):
        pass

    def jump_to_res(self, number, view=None):
        self.jumped.append(number)


def test_parse_res_spec_forms():
    assert parse_res_spec("841") == (841, 841)
    assert parse_res_spec("841-850") == (841, 850)
    assert parse_res_spec("841-") == (841, 0)
    assert parse_res_spec("-50") == (1, 50)
    assert parse_res_spec("l50") == (-50, 0)
    assert parse_res_spec("841n") == (841, 841)
    assert parse_res_spec("841-850n") == (841, 850)
    assert parse_res_spec("") == (0, 0)
    assert parse_res_spec("abc") == (0, 0)
    target = parse_res_url(KENMO)
    assert target is not None
    assert target.board_url == "http://kenmo.org/operate/"
    assert target.dat_name == "1698273476"
    assert (target.res_start, target.res_end) == (841, 841)
    # レス指定なし・板URL・外部URLは対象外
    assert parse_res_url(
        "http://kenmo.org/test/read.cgi/operate/1698273476/"
    ) is None
    assert parse_res_url("http://kenmo.org/operate/") is None
    assert parse_res_url("https://example.com/a/841") is None


def test_resolve_res_range():
    assert resolve_res_range(841, 841, 900) == (841, 841, "")
    lo, hi, note = resolve_res_range(841, 999, 900)
    assert (lo, hi) == (841, 900) and note
    lo, hi, note = resolve_res_range(901, 901, 900)
    assert lo == 0 and "ありません" in note
    assert resolve_res_range(-50, 0, 900) == (851, 900, "")
    assert resolve_res_range(841, 0, 900) == (841, 900, "")


def test_hover_cached_single_and_range(tmp_path):
    window = FakeWindow(tmp_path)
    thread = make_thread()
    window.tabs[(thread.board_url, thread.dat_name)] = (
        thread, SimpleNamespace())
    source = make_thread(10, "https://x.5ch.io/vip/", "1700000000")
    target = parse_res_url(KENMO)
    assert window.show_res_url_popup(
        source, target, 0, ("k",), KENMO)
    assert window.single == [(thread, 841)]
    # 範囲: NGレス(842)は伏せて出す
    target = parse_res_url(
        "http://kenmo.org/test/read.cgi/operate/1698273476/841-843")
    assert window.show_res_url_popup(
        source, target, 0, ("k2",), KENMO)
    text = window.popups[-1]
    assert "841-843" in text and "本文841" in text
    assert "本文843" in text and "本文842" not in text


def test_hover_uncached_prefetch_off(tmp_path, monkeypatch):
    window = FakeWindow(tmp_path, prefetch=False)
    called = []
    monkeypatch.setattr(resurlops, "fetch",
                        lambda *a, **k: called.append(1))
    target = parse_res_url(KENMO)
    assert window.show_res_url_popup(
        make_thread(10), target, 0, ("k",), KENMO)
    assert not called
    assert "先読みオフ" in window.popups[-1]


def _run_prefetch(window, monkeypatch, fetch_result, kako="unset"):
    timers = []
    monkeypatch.setattr(
        resurlops.QTimer, "singleShot",
        staticmethod(lambda ms, fn: timers.append(fn)))
    monkeypatch.setattr(
        resurlops, "fetch", lambda *a, **k: fetch_result)
    monkeypatch.setattr(
        resurlops, "run_async",
        lambda parent, job, cb, on_error=None: cb(job()))
    if kako != "unset":
        window._fetch_kako = lambda thread: kako
    target = parse_res_url(KENMO)
    assert window.show_res_url_popup(
        make_thread(10), target, 0, ("k",), KENMO)
    assert "取得中" in window.popups[-1]
    for fn in timers:
        fn()


def test_hover_prefetch_fetch_and_save(tmp_path, monkeypatch):
    window = FakeWindow(tmp_path, prefetch=True)
    _run_prefetch(window, monkeypatch,
                  FetchResult(status=200, body=dat_bytes()))
    assert window.single and window.single[-1][1] == 841
    assert window.saved and window.saved[-1][2] == 900


def test_hover_prefetch_dat_dropped_kako(tmp_path, monkeypatch):
    window = FakeWindow(tmp_path, prefetch=True)
    _run_prefetch(window, monkeypatch,
                  FetchResult(status=404, body=b""),
                  kako=dat_bytes())
    assert window.single and window.single[-1][1] == 841
    window2 = FakeWindow(tmp_path, prefetch=True)
    _run_prefetch(window2, monkeypatch,
                  FetchResult(status=404, body=b""),
                  kako=None)
    assert "DAT落ち" in window2.popups[-1]


def test_hover_deleted_log_not_revived(tmp_path, monkeypatch):
    window = FakeWindow(tmp_path, prefetch=True)
    window._log_deleted_keys = {
        ("http://kenmo.org/operate/", "1698273476")}
    called = []
    monkeypatch.setattr(resurlops, "fetch",
                        lambda *a, **k: called.append(1))
    target = parse_res_url(KENMO)
    assert window.show_res_url_popup(
        make_thread(10), target, 0, ("k",), KENMO)
    assert not called
    assert "削除済み" in window.popups[-1]


def test_click_existing_tab_jumps(tmp_path):
    window = FakeWindow(tmp_path)
    thread = make_thread()
    window.open_tab(thread)
    target = parse_res_url(KENMO)
    assert window.open_res_url_target(target, KENMO)
    assert window.jumped == [841]
    assert not window.loaded


def test_click_beyond_then_pending_jump(tmp_path):
    window = FakeWindow(tmp_path)
    thread = make_thread(800)
    window.open_tab(thread)
    target = parse_res_url(KENMO)
    assert window.open_res_url_target(target, KENMO)
    assert window.loaded == [thread] and not window.jumped
    thread.res_list = make_thread(900).res_list
    window._consume_pending_res_jump(thread)
    assert window.jumped == [841]
    # 指定レスが無いまま終わったら理由を出す
    window2 = FakeWindow(tmp_path)
    target = parse_res_url(KENMO)
    assert window2.open_res_url_target(target, KENMO)
    loaded = window2.loaded[-1]
    loaded.res_list = make_thread(800).res_list
    window2._consume_pending_res_jump(loaded)
    assert not window2.jumped
    assert any("ありません" in m for m in window2.messages)


def test_config_default_and_sanitize(tmp_path):
    from openjane.config import Settings
    assert Settings().res_url_popup_prefetch is True
    path = tmp_path / "config.json"
    path.write_text('{"res_url_popup_prefetch": false}',
                    encoding="utf-8")
    assert Settings.load(path).res_url_popup_prefetch is False
    path.write_text('{"res_url_popup_prefetch": "no"}',
                    encoding="utf-8")
    assert Settings.load(path).res_url_popup_prefetch is True


def test_wiring():
    root = Path(__file__).resolve().parents[1] / "src" / "openjane"
    popupops = (root / "popupops.py").read_text(encoding="utf-8")
    assert "show_res_url_popup" in popupops
    assert "parse_res_url" in popupops
    boardops = (root / "boardops.py").read_text(encoding="utf-8")
    assert boardops.count("open_res_url_target") >= 2
    inputops = (root / "inputops.py").read_text(encoding="utf-8")
    assert "open_res_url_target" in inputops
    threadops = (root / "threadops.py").read_text(encoding="utf-8")
    assert "_consume_pending_res_jump" in threadops
    settings = (root / "settings_dialog.py").read_text(
        encoding="utf-8")
    assert "res_url_prefetch_check" in settings
    app = (root / "app.py").read_text(encoding="utf-8")
    assert "ResUrlOpsMixin" in app


def test_adjacent_audit_regressions():
    from openjane.menuui import sanitize_toolbar_icon_size
    from openjane.popup_chain import popup_ancestor_allows
    from openjane.urlinput import parse_res_spec
    # 同板・別スレの子ポップアップは循環ではない
    parent = ("resurl", "example", "board", "111", 1, 1)
    child = ("resurl", "example", "board", "222", 1, 1)
    assert popup_ancestor_allows([parent], child, 1)
    assert not popup_ancestor_allows([parent], parent, 1)
    # 巨大桁レス番号で例外にならない
    assert parse_res_spec("9" * 5000) == (0, 0)
    assert sanitize_toolbar_icon_size(float("nan")) == 24
    assert sanitize_toolbar_icon_size(float("inf")) == 24
    root = Path(__file__).resolve().parents[1]
    resurl = (root / "src/openjane/resurlops.py").read_text(
        encoding="utf-8")
    assert "既存ログより短いdatで上書きしない" in resurl
    menus = (root / "src/openjane/menus.py").read_text(
        encoding="utf-8")
    assert "ToolButtonTextOnly" in menus
