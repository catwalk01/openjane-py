"""ツールから認証ビューワーが立ち上がらない件（2027-01-03）。

crash.log: AttributeError: 'AuthViewerDialog' object has no
attribute 'import_btn'
Webビューが使えない環境では _build_view → _fallback →
_set_nav_enabled が、まだ作られていない import_btn を触って
窓の構築ごと落ちていた。フォールバックでも窓が開き、理由が
コピー可能な形で出ることを固定する。
"""

import sys
import types
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"
EDGE = "https://bbs.eddibb.cc/liveedge/"


def _read(name):
    return (SRC / name).read_text(encoding="utf-8")


def _import_dialog_module(monkeypatch):
    """Qtなしで authviewdialog を読めるよう最小スタブを入れる。"""
    qtcore = types.ModuleType("PySide6.QtCore")
    qtcore.QTimer = object
    qtcore.QUrl = object
    qtcore.Qt = SimpleNamespace(
        TextInteractionFlag=SimpleNamespace(
            TextSelectableByMouse=1,
            TextSelectableByKeyboard=2))
    qtwidgets = types.ModuleType("PySide6.QtWidgets")

    class FakeLabel:
        def __init__(self, text="", parent=None):
            self.text = text
            self.parent = parent

        def setWordWrap(self, _value):
            pass

        def setTextInteractionFlags(self, _flags):
            pass

        def setText(self, text):
            self.text = text

    class FakeLayout:
        def __init__(self, parent=None):
            self.widgets = []

        def addWidget(self, widget, *_args):
            self.widgets.append(widget)

        def addStretch(self, *_args):
            pass

        def setContentsMargins(self, *_args):
            pass

    qtwidgets.QApplication = object
    qtwidgets.QDialog = object
    qtwidgets.QHBoxLayout = FakeLayout
    qtwidgets.QLabel = FakeLabel
    qtwidgets.QLineEdit = object
    qtwidgets.QPushButton = object
    qtwidgets.QVBoxLayout = FakeLayout
    qtwidgets.QWidget = object
    pyside = types.ModuleType("PySide6")
    pyside.QtCore = qtcore
    pyside.QtWidgets = qtwidgets
    monkeypatch.setitem(sys.modules, "PySide6", pyside)
    monkeypatch.setitem(sys.modules, "PySide6.QtCore", qtcore)
    monkeypatch.setitem(
        sys.modules, "PySide6.QtWidgets", qtwidgets)
    monkeypatch.delitem(
        sys.modules, "openjane.authviewdialog", raising=False)
    import openjane.authviewdialog as module
    return module


def test_fallback_without_buttons_does_not_crash(monkeypatch):
    module = _import_dialog_module(monkeypatch)
    dialog = module.AuthViewerDialog.__new__(
        module.AuthViewerDialog)
    # crash.log 再現条件: import_btn 等がまだ無い
    assert not hasattr(dialog, "import_btn")
    dialog._view = object()

    class FakeHost:
        def layout(self):
            return None

    dialog.view_host = FakeHost()
    dialog.status_label = SimpleNamespace(
        setText=lambda text: setattr(
            dialog, "_status_text", text))
    messages = []
    dialog._status = messages.append
    dialog._fallback("WebViewプラグインが同梱されていません")
    assert dialog._view is None
    assert "同梱されていません" in dialog._status_text
    assert messages and "外部ブラウザ" in messages[-1]
    # 部品が無い状態でも有効・無効の切り替えで落ちない
    dialog._set_nav_enabled(False)
    dialog._set_nav_enabled(True)


def test_build_view_after_buttons_created():
    dialog = _read("authviewdialog.py")
    init_part = dialog.split("def _fallback")[0]
    # import_btn 作成後に Webビューを構築する
    assert init_part.index("self.import_btn = QPushButton") < \
        init_part.rindex("self._build_view()")
    # 構築途中の失敗もフォールバックへ倒す
    assert "createWindowContainer" in dialog
    build_part = dialog.split("def _build_view")[1].split(
        "def _set_nav_enabled")[0]
    assert build_part.count("self._fallback") >= 3


def _fake_window(monkeypatch, dialog_cls):
    from openjane.authviewops import AuthViewerOpsMixin
    from openjane.model import Board

    fake_module = types.ModuleType("openjane.authviewdialog")
    fake_module.AuthViewerDialog = dialog_cls
    monkeypatch.setitem(
        sys.modules, "openjane.authviewdialog", fake_module)
    messages = []
    dialogs = []

    class FakeStatusBar:
        def showMessage(self, message):
            messages.append(message)

    class FakeWindow(AuthViewerOpsMixin):
        def __init__(self):
            self.current_board = Board(name="エッヂ", url=EDGE)
            self.poster = object()
            self.open_external = lambda url: None
            self.log_dir = None
            self._auth_viewer_dialog = None

        def statusBar(self):
            return FakeStatusBar()

        def isVisible(self):
            return True

        def _auth_viewer_failure_dialog(self, message):
            dialogs.append(message)

    return FakeWindow(), messages, dialogs


def test_manual_failure_shows_copyable_dialog(monkeypatch):
    class ExplodingDialog:
        def __init__(self, *args, **kwargs):
            raise AttributeError(
                "'AuthViewerDialog' object has no attribute "
                "'import_btn'")

    window, messages, dialogs = _fake_window(
        monkeypatch, ExplodingDialog)
    # ツール等の手動起動では理由ダイアログが出る
    assert window.show_auth_viewer_action(
        notify_failure=True) is False
    assert dialogs and "import_btn" in dialogs[-1]
    assert messages and "開けませんでした" in messages[-1]
    # 自動起動（書き込みエラー経由）ではダイアログを重ねない
    dialogs.clear()
    assert window.maybe_show_auth_viewer_for_error(
        window.current_board, "認証が必要です") is False
    assert dialogs == []
    assert "開けませんでした" in window._auth_viewer_last_error


def test_minimized_existing_dialog_is_restored(monkeypatch):
    made = []

    class FakeDialog:
        def __init__(self, parent, **kwargs):
            self.board_url = kwargs["board_url"]
            self.shown = False
            self.minimized = True
            self.restored = False
            made.append(self)

        def isVisible(self):
            return self.shown

        def isMinimized(self):
            return self.minimized

        def show(self):
            self.shown = True

        def showNormal(self):
            self.minimized = False
            self.restored = True
            self.shown = True

        def raise_(self):
            pass

        def activateWindow(self):
            pass

        def close(self):
            self.shown = False

    window, _messages, _dialogs = _fake_window(
        monkeypatch, FakeDialog)
    assert window.show_auth_viewer_action(
        notify_failure=True) is True
    assert made[-1].shown and made[-1].restored
    # 閉じて最小化したまま開き直しても前面へ戻る
    made[-1].close()
    made[-1].minimized = True
    made[-1].restored = False
    assert window.show_auth_viewer_action(
        notify_failure=True) is True
    assert made[-1].shown and made[-1].restored
    assert len(made) == 1


def test_manual_entries_notify_failure():
    menus = _read("menus.py")
    assert "notify_failure=True" in menus
    context = _read("contextmenus.py")
    assert "board=board, notify_failure=True" in context
    ops = _read("authviewops.py")
    # 失敗理由は選択可能＋コピーボタン付き
    assert "結果をコピー" in ops
    assert "TextSelectableByMouse" in ops
    # プラグイン探索は凍結配置の揺れを吸収する
    dialog = _read("authviewdialog.py")
    assert '"_internal"' in dialog
