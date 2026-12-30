"""横バー個別非表示が設定保存・縦バー切替で戻る件の回帰テスト。

原因は、設定保存のたびに呼ばれる apply_vertical_bars が
併用／縦オフでは横バーを全部 show() していたこと。個別表示を
config の希望として持ち、縦バーの一括非表示とは分けて当てる。

GUIはlibEGLなしで起動できないため、Qtをスタブして
ミックスインの実メソッドを駆動する。
"""
import copy
import json
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from openjane.config import Settings  # noqa: E402
from openjane.windowlayout import (  # noqa: E402
    HORIZONTAL_BARS, horizontal_bars_effective_state,
    reset_layout_settings, sanitize_horizontal_bars_visible)


def _load_mixin():
    saved = {k: sys.modules.get(k) for k in (
        "PySide6", "PySide6.QtCore", "PySide6.QtWidgets",
        "openjane.verticalbars")}
    core = types.ModuleType("PySide6.QtCore")

    class _Qt:
        class DockWidgetArea:
            LeftDockWidgetArea = 1
            RightDockWidgetArea = 2

        class Orientation:
            Horizontal = 1

    class _QTimer:
        @staticmethod
        def singleShot(*args):
            pass

    core.Qt = _Qt
    core.QTimer = _QTimer
    widgets = types.ModuleType("PySide6.QtWidgets")
    for name in ("QApplication", "QComboBox", "QDockWidget",
                 "QFrame", "QHBoxLayout", "QLineEdit",
                 "QPushButton", "QScrollArea", "QToolButton",
                 "QVBoxLayout", "QWidget"):
        setattr(widgets, name, object)
    sys.modules["PySide6"] = types.ModuleType("PySide6")
    sys.modules["PySide6.QtCore"] = core
    sys.modules["PySide6.QtWidgets"] = widgets
    sys.modules.pop("openjane.verticalbars", None)
    try:
        module = __import__(
            "openjane.verticalbars",
            fromlist=["VerticalBarsMixin"])
        return module.VerticalBarsMixin
    finally:
        for key, value in saved.items():
            if value is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = value


class _Signal:
    def __init__(self):
        self.callbacks = []

    def connect(self, callback):
        self.callbacks.append(callback)

    def emit(self, value):
        for callback in list(self.callbacks):
            callback(value)


class _Bar:
    def __init__(self, visible=True):
        self._visible = visible
        self.visibilityChanged = _Signal()

    def isVisible(self):
        return self._visible

    def isHidden(self):
        return not self._visible

    def setVisible(self, visible):
        visible = bool(visible)
        if visible != self._visible:
            self._visible = visible
            self.visibilityChanged.emit(visible)

    def show(self):
        self.setVisible(True)

    def hide(self):
        self.setVisible(False)


class _Settings:
    def __init__(self, **kwargs):
        self.vertical_bars_enabled = False
        self.vertical_hide_horizontal = True
        self.horizontal_bars_visible = None
        self.saved = []
        for key, value in kwargs.items():
            setattr(self, key, value)

    def save(self, path):
        self.saved.append((
            str(path), copy.deepcopy(
                self.horizontal_bars_visible),
            self.vertical_hide_horizontal))


class _Status:
    def __init__(self):
        self.messages = []

    def showMessage(self, message):
        self.messages.append(message)


def _host(tmp_path, **settings_kwargs):
    mixin = _load_mixin()
    host = object.__new__(mixin)
    host.settings = _Settings(**settings_kwargs)
    host.config_dir = tmp_path
    host.menubar_toolbar = _Bar()
    host.main_toolbar = _Bar()
    host.address_toolbar = _Bar()
    host.list_search_bar = _Bar()
    host.vertical_bars_dock = _Bar(False)
    host._vertical_bars_applied = True
    host._applying_vertical_bars = False
    host._applying_horizontal_bars = False
    host._app_closing = False
    host._status = _Status()
    host.statusBar = lambda: host._status
    return host


def _visible(host):
    return {
        name: bar.isVisible()
        for name, bar in host._horizontal_bar_items()}


def test_sanitize_effective_and_config_roundtrip(tmp_path):
    assert sanitize_horizontal_bars_visible(None) is None
    assert sanitize_horizontal_bars_visible("壊れた値") is None
    assert sanitize_horizontal_bars_visible({
        "toolbar": False, "address": "yes", "unknown": False,
    }) == {
        "menubar": True, "toolbar": False,
        "address": True, "list_search": True}
    desired = {
        "menubar": True, "toolbar": False,
        "address": False, "list_search": True}
    # 縦バー一括非表示は実表示だけを消し、希望は変えない
    assert horizontal_bars_effective_state(
        desired, True, True) == {
            name: False for name in HORIZONTAL_BARS}
    assert horizontal_bars_effective_state(
        desired, True, False) == desired
    assert horizontal_bars_effective_state(
        desired, False, True) == desired

    path = tmp_path / "config.json"
    settings = Settings(horizontal_bars_visible=desired)
    settings.save(path)
    assert Settings.load(path).horizontal_bars_visible == desired
    # 旧configは未指定のまま（起動時にwindow_stateから取り込む）
    data = json.loads(path.read_text(encoding="utf-8"))
    data.pop("horizontal_bars_visible")
    path.write_text(json.dumps(data), encoding="utf-8")
    assert Settings.load(path).horizontal_bars_visible is None
    # 配置初期化では全表示へ戻す
    reset_layout_settings(settings)
    assert settings.horizontal_bars_visible == {
        name: True for name in HORIZONTAL_BARS}


def test_apply_keeps_individual_hidden_bars(tmp_path):
    desired = {
        "menubar": True, "toolbar": False,
        "address": False, "list_search": True}
    host = _host(
        tmp_path, horizontal_bars_visible=dict(desired))
    # 設定保存相当の再適用（縦オフ／併用）で戻らない
    host._apply_horizontal_bars_visibility()
    assert _visible(host) == desired
    host.settings.vertical_bars_enabled = True
    host.settings.vertical_hide_horizontal = False
    host._apply_horizontal_bars_visibility()
    assert _visible(host) == desired
    # 一括非表示では全部消えるが、希望は保持される
    host.settings.vertical_hide_horizontal = True
    host._apply_horizontal_bars_visibility()
    assert not any(_visible(host).values())
    assert host.settings.horizontal_bars_visible == desired
    # 併用へ戻すと個別状態だけが復元される
    host.settings.vertical_hide_horizontal = False
    host._apply_horizontal_bars_visibility()
    assert _visible(host) == desired


def test_alt_m_from_suppressed_keeps_other_hidden(tmp_path):
    desired = {
        "menubar": False, "toolbar": False,
        "address": False, "list_search": False}
    host = _host(
        tmp_path, vertical_bars_enabled=True,
        vertical_hide_horizontal=True,
        horizontal_bars_visible=dict(desired))
    host._apply_horizontal_bars_visibility()
    host.toggle_horizontal_bar("menubar")
    assert _visible(host) == {
        "menubar": True, "toolbar": False,
        "address": False, "list_search": False}
    assert host.settings.vertical_hide_horizontal is False
    assert host.settings.saved[-1][1]["toolbar"] is False


def test_individual_toggle_and_context_menu_capture(tmp_path):
    host = _host(tmp_path)
    host._connect_horizontal_bar_visibility()
    # Alt+M等の共通トグルは即保存される
    host.toggle_horizontal_bar("toolbar")
    assert not host.main_toolbar.isVisible()
    assert host.settings.horizontal_bars_visible["toolbar"] \
        is False
    assert host.settings.saved
    host.toggle_horizontal_bar("toolbar")
    assert host.main_toolbar.isVisible()
    # 右クリック表示トグル／分離バーの×相当も取り込む
    host.address_toolbar.hide()
    assert host.settings.horizontal_bars_visible["address"] \
        is False
    # こちらで当てている間の変化は希望へ書き戻さない
    host._applying_horizontal_bars = True
    host.main_toolbar.hide()
    host._applying_horizontal_bars = False
    assert host.settings.horizontal_bars_visible["toolbar"] \
        is True
    # 起動復元中の変化も古いwindow_stateで上書きしない
    host._vertical_bars_applied = False
    host.menubar_toolbar.hide()
    assert host.settings.horizontal_bars_visible["menubar"] \
        is True


def test_legacy_capture_only_when_not_suppressed(tmp_path):
    host = _host(tmp_path)
    host.main_toolbar.hide()
    host.address_toolbar.hide()
    host._capture_legacy_horizontal_bars()
    assert host.settings.horizontal_bars_visible == {
        "menubar": True, "toolbar": False,
        "address": False, "list_search": True}

    suppressed = _host(
        tmp_path, vertical_bars_enabled=True,
        vertical_hide_horizontal=True)
    for _name, bar in suppressed._horizontal_bar_items():
        bar.hide()
    suppressed._capture_legacy_horizontal_bars()
    # 一括非表示の見た目を個別希望として取り込まない
    assert suppressed.settings.horizontal_bars_visible is None


def test_no_show_all_paths_left():
    vertical = (ROOT / "src/openjane/verticalbars.py").read_text(
        encoding="utf-8")
    # 設定保存・縦オフ・×閉じで全部showする旧経路を残さない
    assert "for bar in self._horizontal_bars():\n" \
        "                        bar.show()" not in vertical
    assert "for horizontal in self._horizontal_bars():" \
        not in vertical
    assert "_apply_horizontal_bars_visibility()" in vertical
    assert "_connect_horizontal_bar_visibility()" in vertical
    # スレ一覧検索バーの明示切替も個別希望へ保存する
    for name in ("contextmenus.py", "viewops.py"):
        source = (ROOT / "src/openjane" / name).read_text(
            encoding="utf-8")
        assert '_set_horizontal_bar_visible' in source
        assert '"list_search"' in source
