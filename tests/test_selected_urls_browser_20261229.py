"""選択したURLをブラウザで開く／リンク右クリック対象のテスト。"""

import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


def _load_boardops():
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
                continue
            if value is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = value


boardops = _load_boardops()
ROOT = Path(__file__).resolve().parents[1]
THREAD_URL = "https://example.5ch.io/test/read.cgi/vip/1700000000/"


class FakeStatus:
    def __init__(self, messages):
        self.messages = messages

    def showMessage(self, text):
        self.messages.append(text)


class FakeWindow(boardops.BoardOpsMixin):
    def __init__(self):
        self.external = []
        self.messages = []
        self.mosaic = set()

    def statusBar(self):
        return FakeStatus(self.messages)

    def open_external(self, url):
        self.external.append(url)

    def _selected_url_mosaic_blocked(self, url, external=False):
        # ブラウザ行き（external=True）でだけ止める分も表せる
        if url in self.mosaic:
            return True
        return external and url in getattr(
            self, "mosaic_external_only", set())


def test_browser_open_routes_all_external():
    window = FakeWindow()
    window.open_selected_urls_in_browser("\n".join([
        THREAD_URL,
        "https://example.com/a.jpg",
        "ttp://example.com/page",
        "//example.com/other",
        THREAD_URL,  # 重複は1回だけ
        "sssp://img.5ch.io/ico/1.gif",
    ]))
    assert window.external == [
        THREAD_URL,
        "https://example.com/a.jpg",
        "http://example.com/page",
        "https://example.com/other",
    ]
    assert "4件をブラウザで開きました" in window.messages[-1]


def test_browser_open_no_url_cap_and_mosaic():
    window = FakeWindow()
    window.open_selected_urls_in_browser("URLなし")
    assert window.external == []
    assert "URLがありません" in window.messages[-1]
    window.SELECTED_URLS_MAX = 2
    window.open_selected_urls_in_browser(
        "https://example.com/1 https://example.com/2 "
        "https://example.com/3")
    assert window.external == [
        "https://example.com/1", "https://example.com/2"]
    assert "1件は開いていません" in window.messages[-1]
    window.external.clear()
    window.SELECTED_URLS_MAX = 100
    window.mosaic = {"https://example.com/movie.mp4"}
    window.open_selected_urls_in_browser(
        "https://example.com/movie.mp4 https://example.com/page")
    assert window.external == ["https://example.com/page"]
    assert "モザイク対象の1件は開いていません" in window.messages[-1]


def test_mosaic_image_blocked_only_for_browser():
    # 実判定: 画像はビューア行き（すべて開く）ではモザイクが
    # 保たれるので通すが、ブラウザ行きでは止める。埋め込み
    # オフでもブラウザ行きは素通りさせない
    window = FakeWindow()
    window.settings = types.SimpleNamespace(embed_images=False)
    window._image_mosaic_needed = lambda *urls: True
    image = "https://example.com/a.jpg"
    video = "https://example.com/a.mp4"
    page = "https://example.com/page"
    # FakeWindow の上書きではなく実判定を直接呼ぶ
    blocked = boardops.BoardOpsMixin._selected_url_mosaic_blocked
    assert blocked(window, image, external=True) is True
    assert blocked(window, video, external=True) is True
    assert blocked(window, page, external=True) is False
    # すべて開く側は従来通り（埋め込みオフで素通り）
    assert blocked(window, image) is False
    window.settings.embed_images = True
    assert blocked(window, image) is False
    assert blocked(window, video) is True


def test_browser_open_mosaic_image_and_failure_count():
    window = FakeWindow()
    window.mosaic_external_only = {"https://example.com/a.jpg"}
    window.open_selected_urls_in_browser(
        "https://example.com/a.jpg https://example.com/page")
    assert window.external == ["https://example.com/page"]
    assert "モザイク対象の1件は開いていません" \
        in window.messages[-1]
    # 起動失敗（open_external が False）は開けた件数に入れない
    window.external.clear()
    window.open_external = lambda url: False
    window.open_selected_urls_in_browser(
        "https://example.com/page")
    assert "0件をブラウザで開きました" in window.messages[-1]
    assert "1件は開けませんでした" in window.messages[-1]


def test_browser_open_confirm_cancel(monkeypatch):
    window = FakeWindow()

    class FakeBox:
        class StandardButton:
            Yes = 1
            No = 2

        def __init__(self, parent):
            pass

        def setWindowTitle(self, text):
            assert text == "選択したURLをブラウザで開く"

        def setText(self, text):
            pass

        def setStandardButtons(self, buttons):
            pass

        def setDefaultButton(self, button):
            pass

        def exec(self):
            return self.StandardButton.No

    monkeypatch.setattr(boardops, "QMessageBox", FakeBox)
    window.open_selected_urls_in_browser(" ".join(
        f"https://example.com/{i}" for i in range(51)))
    assert window.external == []
    assert "やめました" in window.messages[-1]


def test_wiring_and_link_target():
    src = ROOT / "src" / "openjane"
    context = (src / "contextmenus.py").read_text(encoding="utf-8")
    popup = (src / "popupops.py").read_text(encoding="utf-8")
    thumb = (src / "thumbnailops.py").read_text(encoding="utf-8")
    # 選択項目は本文・ポップアップ共通経路にある
    assert "選択したURLをブラウザで開く" in thumb
    assert "open_selected_urls_in_browser(t)" in thumb
    assert "open_selected_urls_in_browser_action" in context
    # リンク上ではリンク自体、スレ用は別項目として残る
    view_menu = context[context.index("def thread_view_menu"):]
    assert '"リンクをブラウザで開く"' in view_menu
    assert "self.open_external(u)" in view_menu
    assert '"スレッドをブラウザで開く(&Z)"' in view_menu
    assert '"ブラウザで開く(&Z)"' not in view_menu
    assert view_menu.index("リンクをブラウザで開く") < \
        view_menu.index("スレッドをブラウザで開く(&Z)")
    # 到達不能だった elif（非画像リンクのNG登録）は解消済み
    assert 'elif anchor.lower().startswith' not in view_menu
    assert '"リンクをブラウザで開く"' in popup
    # mailto:（名前欄）はブラウザ行きにしない（コピーだけ）
    assert '("http://", "https://", "mailto:")):\n' \
        '                    menu.addAction(\n' \
        '                        "リンクをブラウザで開く"' \
        not in popup
    assert "mailto:（名前欄）はブラウザではなく" in view_menu
    for name in ("keyconf.py", "menus.py", "menuui.py"):
        assert '"open_selected_urls_browser"' in (
            src / name).read_text(encoding="utf-8"), name
    assert "選択したURLをブラウザで開く" in (
        src / "menuconfig.py").read_text(encoding="utf-8")
    sample = (ROOT / "sample" / "keyconf.ini").read_text(
        encoding="utf-8")
    assert "open_selected_urls_browser = \n" in sample
    assert ("open_selected_urls_browser = "
            "選択したURLをブラウザで開く") in sample
