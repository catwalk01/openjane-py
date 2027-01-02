"""書き込み画面を非モーダルにしてスレ更新できるようにする回帰テスト。

従来は dialog.exec() のモーダル表示で、書き込み画面を開いて
いる間スレビューを更新できなかった。show で開き、閉じた後の
後始末は finished で受ける。同じ宛先・同じ下書きは二重に
開かず既存画面を前面に出す（編集の割れ・二重投稿防止）。
GUIはlibEGLなしで起動できないため、Qtをスタブして
ミックスインの実メソッドを駆動する。
"""
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def _load_mixin():
    names = ("PySide6", "PySide6.QtCore", "PySide6.QtWidgets",
             "openjane.dialogs", "openjane.model",
             "openjane.session", "openjane.writeops")
    saved = {k: sys.modules.get(k) for k in names}
    core = types.ModuleType("PySide6.QtCore")

    class _Qt:
        class WindowState:
            WindowMinimized = 1

    core.Qt = _Qt
    core.QTimer = object
    widgets = types.ModuleType("PySide6.QtWidgets")

    class _QDialog:
        class DialogCode:
            Accepted = 1
            Rejected = 0

    widgets.QDialog = _QDialog
    widgets.QDockWidget = object
    widgets.QMessageBox = object
    dialogs = types.ModuleType("openjane.dialogs")
    dialogs.WriteDialog = object
    model = types.ModuleType("openjane.model")
    model.Board = object
    model.Thread = object
    session = types.ModuleType("openjane.session")
    session.append_kakikomi = lambda *a, **k: None
    sys.modules["PySide6"] = types.ModuleType("PySide6")
    sys.modules["PySide6.QtCore"] = core
    sys.modules["PySide6.QtWidgets"] = widgets
    sys.modules["openjane.dialogs"] = dialogs
    sys.modules["openjane.model"] = model
    sys.modules["openjane.session"] = session
    sys.modules.pop("openjane.writeops", None)
    try:
        module = __import__("openjane.writeops",
                            fromlist=["WriteOpsMixin"])
        return module.WriteOpsMixin
    finally:
        for key, value in saved.items():
            if value is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = value


WriteOpsMixin = _load_mixin()


class _Signal:
    def __init__(self):
        self.callbacks = []

    def connect(self, callback):
        self.callbacks.append(callback)

    def emit(self, value):
        for callback in list(self.callbacks):
            callback(value)


class _Edit:
    def __init__(self, text=""):
        self._text = text
        self.focused = False

    def toPlainText(self):
        return self._text

    def setPlainText(self, text):
        self._text = text

    def setFocus(self):
        self.focused = True


class _Board:
    def __init__(self, url="https://example.5ch.io/board/"):
        self.url = url
        self.name = "板"


class _Thread:
    def __init__(self, dat_name="1700000000"):
        self.dat_name = dat_name
        self.board_url = "https://example.5ch.io/board/"
        self.title = "スレ"


class _Dialog:
    def __init__(self, text="本文"):
        self.board = _Board()
        self.thread = _Thread()
        self.message_edit = _Edit(text)
        self.finished = _Signal()
        self.modal = True
        self.visible = False
        self.deleted = False
        self._posting = False

    def setModal(self, modal):
        self.modal = modal

    def show(self):
        self.visible = True

    def isMinimized(self):
        return False

    def raise_(self):
        pass

    def activateWindow(self):
        pass

    def deleteLater(self):
        self.deleted = True

    def reject(self):
        self.visible = False
        self.finished.emit(0)


class _Status:
    def __init__(self):
        self.messages = []

    def showMessage(self, message):
        self.messages.append(message)


class _Window(WriteOpsMixin):
    def __init__(self):
        self._status = _Status()

    def statusBar(self):
        return self._status


def test_show_write_dialog_is_nonmodal_and_finished_cleans_up():
    window = _Window()
    dialog = _Dialog()
    results = []
    shown = window._show_write_dialog(
        dialog, ("write", "dest"), results.append)
    assert shown is dialog
    assert dialog.modal is False
    assert dialog.visible is True
    assert window._open_write_dialog_list() == [dialog]
    dialog.reject()
    assert results == [0]
    assert window._open_write_dialog_list() == []
    assert dialog.deleted is True


def test_find_and_raise_existing_dialog_adds_anchor_once():
    window = _Window()
    dialog = _Dialog("既存本文")
    draft = object()
    window._show_write_dialog(dialog, ("draft", "x"),
                              lambda result: None, draft=draft)
    assert window._find_open_write_dialog(draft=draft) is dialog
    dest = dialog._oj_dest
    assert window._find_open_write_dialog(dest=dest) is dialog
    window._raise_write_dialog(dialog, anchor_number=5)
    window._raise_write_dialog(dialog, anchor_number=5)
    assert dialog.message_edit.toPlainText() == ">>5\n既存本文"
    assert dialog.message_edit.focused is True


def test_close_for_exit_rejects_all_and_saves_via_finished():
    window = _Window()
    results = []
    for _ in range(2):
        window._show_write_dialog(
            _Dialog(), ("write", object()), results.append)
    assert window.close_write_dialogs_for_exit() is True
    assert results == [0, 0]
    assert window._open_write_dialog_list() == []


def test_close_for_exit_stops_while_posting():
    window = _Window()
    dialog = _Dialog()
    dialog._posting = True
    window._show_write_dialog(dialog, ("write", "x"),
                              lambda result: None)
    assert window.close_write_dialogs_for_exit() is False
    assert dialog.visible is True
    assert window._open_write_dialog_list() == [dialog]
    assert "送信中" in window._status.messages[-1]


def test_direct_post_refused_while_draft_dialog_open():
    window = _Window()
    draft = types.SimpleNamespace(kind="reply")
    dialog = _Dialog()
    window._show_write_dialog(dialog, ("draft", "x"),
                              lambda result: None, draft=draft)
    done = []
    window.post_draft_direct(
        draft, lambda ok, msg: done.append((ok, msg)))
    assert done and done[0][0] is False
    assert "書き込み画面で開いています" in done[0][1]


def test_write_entry_points_do_not_use_modal_exec():
    src = (ROOT / "src" / "openjane" / "writeops.py") \
        .read_text(encoding="utf-8")
    for start, end in (("def open_draft", "def reply_to_res"),
                       ("def open_write_dialog",
                        "def on_post_success")):
        body = src[src.index(start):src.index(end)]
        assert "dialog.exec()" not in body
        assert "_show_write_dialog" in body
    assert "dialog.setModal(False)" in src
    app = (ROOT / "src" / "openjane" / "app.py") \
        .read_text(encoding="utf-8")
    close = app[app.index("def closeEvent"):]
    # 終了時の書き込み画面後始末は副作用より前に判定する
    assert close.index("close_write_dialogs_for_exit") < \
        close.index("self._app_closing = True")
