"""リンクのバックグラウンド新規タブ／選択URL一括オープンのテスト。"""

import sys
import types
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


def _load_boardops():
    # QtWidgets／QtGui はこのVMで import できない（libEGLなし）
    # ため最小スタブに差し替える。リンクを開く経路自体は実物。
    if "openjane.boardops" in sys.modules:
        return sys.modules["openjane.boardops"]
    saved = {k: sys.modules.get(k) for k in
             ("PySide6.QtWidgets", "PySide6.QtGui",
              "openjane.boardops", "openjane.threadlist")}

    def stub_module(name):
        module = types.ModuleType(name)

        def __getattr__(attr):
            return type(attr, (), {})

        module.__getattr__ = __getattr__
        return module

    sys.modules["PySide6.QtWidgets"] = stub_module(
        "PySide6.QtWidgets")
    sys.modules["PySide6.QtGui"] = stub_module("PySide6.QtGui")
    try:
        from openjane import boardops
        return boardops
    finally:
        for key, value in saved.items():
            if key == "openjane.boardops":
                continue  # 読み込んだ実物を残す
            if value is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = value


boardops = _load_boardops()
BoardOpsMixin = boardops.BoardOpsMixin

from openjane.model import Res, Thread  # noqa: E402
from openjane.render import selected_urls  # noqa: E402
from openjane.resurlops import ResUrlOpsMixin, parse_res_url  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
THREAD_URL = "https://example.5ch.io/test/read.cgi/vip/1700000000/"
RES_URL = THREAD_URL + "841"


def make_thread(count=0):
    thread = Thread(board_url="https://example.5ch.io/vip/",
                    dat_name="1700000000", title="対象スレ")
    thread.res_list = [
        Res(number=i, name="名無し", mail="",
            date_id="2026/01/01 ID:abc", body=f"本文{i}",
            title="対象スレ" if i == 1 else "")
        for i in range(1, count + 1)]
    thread.res_count = count
    return thread


class FakeView:
    def __init__(self, thread, visible=False):
        self._thread_ref = thread
        self._visible = visible
        self._visible_res_numbers = None

    def isVisible(self):
        return self._visible


class FakeWindow(BoardOpsMixin, ResUrlOpsMixin):
    def __init__(self, background=True):
        self.settings = SimpleNamespace(
            open_thread_link_in_background_tab=background,
            proxy_url="")
        self.tabs = {}
        self.messages = []
        self.loaded = []          # (thread, activate)
        self.pane = []
        self.jumped = []
        self.external = []
        self.videos = []
        self.url_edit = SimpleNamespace(
            text_value="現在のスレURL",
            setText=lambda t: setattr(
                self.url_edit, "text_value", t))
        self._refreshing_threads = set()

    def statusBar(self):
        return SimpleNamespace(
            showMessage=lambda m: self.messages.append(m))

    def show_pane_right_side(self, side):
        self.pane.append(side)

    def _existing_tab_thread(self, thread):
        for existing, _view in self.tabs.values():
            if (existing.board_url, existing.dat_name) == (
                    thread.board_url, thread.dat_name):
                return existing
        return None

    def open_thread_new_tab(self, thread, activate=True,
                            lazy=False):
        dup = Thread(board_url=thread.board_url,
                     dat_name=thread.dat_name,
                     title=thread.title,
                     res_list=list(thread.res_list),
                     res_count=thread.res_count)
        view = FakeView(dup, visible=activate)
        self.tabs[(dup.board_url, dup.dat_name, id(view))] = (
            dup, view)
        return view

    def load_thread(self, thread, activate=True, **_kw):
        self.loaded.append((thread, activate))
        if not any(t is thread for t, _v in self.tabs.values()):
            view = FakeView(thread, visible=activate)
            self.tabs[(thread.board_url, thread.dat_name)] = (
                thread, view)

    def _group_of(self, view):
        return None

    def reveal_collapsed_res(self, thread, number, view=None):
        pass

    def jump_to_res(self, number, view=None):
        self.jumped.append(number)


def test_config_default_and_sanitize(tmp_path):
    from openjane.config import Settings
    assert Settings().open_thread_link_in_background_tab is False
    path = tmp_path / "config.json"
    path.write_text(
        '{"open_thread_link_in_background_tab": true}',
        encoding="utf-8")
    assert Settings.load(
        path).open_thread_link_in_background_tab is True
    path.write_text(
        '{"open_thread_link_in_background_tab": "yes"}',
        encoding="utf-8")
    assert Settings.load(
        path).open_thread_link_in_background_tab is False


def test_background_link_new_tab_keeps_current():
    window = FakeWindow(background=True)
    assert window.open_thread_link(THREAD_URL)
    assert len(window.loaded) == 1
    assert window.loaded[0][1] is False
    # 現在のペイン・アドレスバーを変えない
    assert window.pane == []
    assert window.url_edit.text_value == "現在のスレURL"
    assert "バックグラウンド" in window.messages[-1]


def test_background_link_existing_thread_makes_duplicate():
    window = FakeWindow(background=True)
    existing = make_thread(10)
    view = FakeView(existing, visible=True)
    window.tabs[(existing.board_url, existing.dat_name)] = (
        existing, view)
    assert window.open_thread_link(THREAD_URL)
    # 既存タブへ移動せず重複タブを新しく作って取得する
    assert len(window.tabs) == 2
    dup, activate = window.loaded[-1]
    assert dup is not existing and activate is False
    assert window.pane == []


def test_foreground_link_unchanged():
    window = FakeWindow(background=False)
    assert window.open_thread_link(THREAD_URL)
    assert window.loaded[0][1] is True
    assert window.pane == ["review"]
    assert window.url_edit.text_value == THREAD_URL
    # 明示操作（$VIEW等）は設定オンでも前面で開く
    window2 = FakeWindow(background=True)
    assert window2.open_thread_link(THREAD_URL, background=False)
    assert window2.loaded[0][1] is True
    assert window2.pane == ["review"]


def test_background_itest_thread_link():
    window = FakeWindow(background=True)
    window._itest_server_cache = SimpleNamespace(
        get=lambda domain, board: "example.5ch.io")
    assert window.open_thread_link(
        "https://itest.5ch.io/test/read.cgi/vip/1700000000/")
    assert window.loaded and window.loaded[-1][1] is False
    assert window.pane == []
    assert window.url_edit.text_value == "現在のスレURL"


def test_background_res_url_jump_deferred_until_tab_shown():
    window = FakeWindow(background=True)
    existing = make_thread(900)
    window.tabs[(existing.board_url, existing.dat_name)] = (
        existing, FakeView(existing, visible=True))
    target = parse_res_url(RES_URL)
    assert window.open_res_url_target(
        target, RES_URL, background=True)
    dup, activate = window.loaded[-1]
    assert dup is not existing and activate is False
    assert window.pane == []
    assert window.url_edit.text_value == "現在のスレURL"
    # 既存タブ側の取得完了で保留を解かない
    window._consume_pending_res_jump(existing)
    assert not window.jumped
    # 非表示の重複タブ側でもまだ当てない
    window._consume_pending_res_jump(dup)
    assert not window.jumped
    # タブを表示したらジャンプする
    dup_view = next(v for t, v in window.tabs.values()
                    if t is dup)
    dup_view._visible = True
    window._apply_pending_res_jump_on_tab_change(dup)
    assert window.jumped == [841]
    assert not window._pending_res_jumps


def test_selected_urls_extraction():
    text = (
        "a https://example.com/x。 b ttp://example.com/y "
        "c //example.com/z d https://example.com/x "
        "e sssp://img.5ch.io/ico/1.gif "
        "f mailto:a@example.com g ttps://example.com/w、次")
    assert selected_urls(text) == [
        "https://example.com/x",
        "http://example.com/y",
        "https://example.com/z",
        "https://example.com/w",
    ]
    assert selected_urls("") == []
    assert selected_urls("URLなし") == []


def test_open_selected_urls_routing_and_background():
    window = FakeWindow(background=True)
    image_calls = []
    window.open_link_url = (
        lambda url, reveal_mosaic=True, background_thread=None:
        image_calls.append((url, reveal_mosaic,
                            background_thread))
        or url.endswith(".jpg"))
    window.ensure_commands = lambda: SimpleNamespace(
        run_url_exec=lambda url: url.endswith("/exec"))
    window.open_video_player = lambda url: window.videos.append(url)
    window.open_external = lambda url: window.external.append(url)
    selected = "\n".join([
        "https://example.com/a.jpg",
        THREAD_URL,
        "https://example.com/movie.mp4",
        "https://example.com/page",
        "https://example.com/exec",
        THREAD_URL,  # 重複は1回だけ
    ])
    window.open_selected_urls(selected)
    # 画像はモザイク解除でなくビューア経路（reveal_mosaic=False）
    assert image_calls[0] == (
        "https://example.com/a.jpg", False, True)
    # スレURLはバックグラウンドの新しいタブ
    assert len(window.loaded) == 1
    assert window.loaded[0][1] is False
    assert window.pane == []
    assert window.videos == ["https://example.com/movie.mp4"]
    assert window.external == ["https://example.com/page"]
    assert "5件を開きました" in window.messages[-1]
    assert "バックグラウンド" in window.messages[-1]


def test_open_selected_urls_no_url_and_cap():
    window = FakeWindow(background=True)
    window.open_selected_urls("URLなし")
    assert "URLがありません" in window.messages[-1]
    window.SELECTED_URLS_MAX = 2
    window.open_link_url = lambda *a, **k: False
    window.ensure_commands = lambda: SimpleNamespace(
        run_url_exec=lambda url: False)
    window.open_external = lambda url: window.external.append(url)
    window.open_selected_urls(
        "https://example.com/1 https://example.com/2 "
        "https://example.com/3")
    assert window.external == [
        "https://example.com/1", "https://example.com/2"]
    assert "1件は開いていません" in window.messages[-1]


def test_open_selected_urls_confirm_cancel(monkeypatch):
    window = FakeWindow(background=False)
    window.open_link_url = lambda *a, **k: False
    window.ensure_commands = lambda: SimpleNamespace(
        run_url_exec=lambda url: False)
    window.open_external = lambda url: window.external.append(url)

    class FakeBox:
        class StandardButton:
            Yes = 1
            No = 2

        def __init__(self, parent):
            pass

        def setWindowTitle(self, text):
            pass

        def setText(self, text):
            pass

        def setStandardButtons(self, buttons):
            pass

        def setDefaultButton(self, button):
            pass

        def exec(self):
            return self.StandardButton.No

    monkeypatch.setattr(boardops, "QMessageBox", FakeBox)
    selected = " ".join(
        f"https://example.com/{i}" for i in range(51))
    window.open_selected_urls(selected)
    assert window.external == []
    assert "やめました" in window.messages[-1]


def test_wiring():
    src = ROOT / "src" / "openjane"
    settings = (src / "settings_dialog.py").read_text(
        encoding="utf-8")
    assert "open_thread_link_background_check" in settings
    assert "スレURLリンクをバックグラウンドの新しいタブで開く" \
        in settings
    assert "open_selected_urls_action" in (
        src / "contextmenus.py").read_text(encoding="utf-8")
    assert "選択したURLをすべて開く" in (
        src / "thumbnailops.py").read_text(encoding="utf-8")
    assert '"open_selected_urls"' in (
        src / "keyconf.py").read_text(encoding="utf-8")
    assert '"open_selected_urls"' in (
        src / "menus.py").read_text(encoding="utf-8")
    assert "選択したURLをすべて開く" in (
        src / "menuconfig.py").read_text(encoding="utf-8")
    sample = (ROOT / "sample" / "keyconf.ini").read_text(
        encoding="utf-8")
    assert "open_selected_urls = \n" in sample
    assert "open_selected_urls = 選択したURLをすべて開く" in sample
    # $VIEW は明示操作なので前面で開く
    assert "background=False" in (
        src / "commandops.py").read_text(encoding="utf-8")
