"""オートリロードの終端自動停止（2026-12-29）。

1000レス到達・DAT落ちまで読み込んだら切れる。まだ増える
スレ・外部板1000レス・既知数だけ1000で本文未読込・
非表示タブの終端では切らない。
"""

import sys
import types
from pathlib import Path

from openjane.autoreload import terminal_reason
from openjane.model import Res, Thread


def _view_ops_mixin():
    # libEGL無しVMでも読めるようQt/dialogsをスタブする
    saved = {k: sys.modules.get(k) for k in
             ("PySide6", "PySide6.QtWidgets", "openjane.dialogs",
              "openjane.viewops")}
    qtwidgets = types.ModuleType("PySide6.QtWidgets")
    for name in ("QApplication", "QDialog", "QMessageBox",
                 "QTreeWidgetItem"):
        setattr(qtwidgets, name, object)
    dialogs = types.ModuleType("openjane.dialogs")
    dialogs.ExternalBoardDialog = object
    dialogs.set_window_on_top = lambda window, on: None
    sys.modules["PySide6"] = types.ModuleType("PySide6")
    sys.modules["PySide6.QtWidgets"] = qtwidgets
    sys.modules["openjane.dialogs"] = dialogs
    sys.modules.pop("openjane.viewops", None)
    try:
        from openjane.viewops import ViewOpsMixin
    finally:
        for key, value in saved.items():
            if value is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = value
    return ViewOpsMixin

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "openjane"


def _thread(board="https://hayabusa9.5ch.io/news4vip/",
            loaded=0, **kw):
    thread = Thread(board_url=board, dat_name="1700000000",
                    title="t", **kw)
    thread.res_list = [
        Res(number=i + 1, name="n", mail="", date_id="",
            body="b") for i in range(loaded)]
    thread.res_count = max(thread.res_count, loaded)
    return thread


def test_terminal_reason_1000_loaded_5ch():
    assert terminal_reason(_thread(loaded=1000)) == "1000レス到達"
    assert terminal_reason(_thread(loaded=1001)) == "1000レス到達"
    assert terminal_reason(_thread(loaded=999)) == ""


def test_terminal_reason_known_count_only_is_not_terminal():
    # subject等で既知数1000でも本文が途中なら取りに行く
    thread = _thread(loaded=900)
    thread.res_count = 1000
    assert terminal_reason(thread) == ""


def test_terminal_reason_external_board_1000_not_terminal():
    thread = _thread(board="https://bbs.example.com/board/",
                     loaded=1000)
    assert terminal_reason(thread) == ""


def test_terminal_reason_dat_dropped_any_board():
    assert terminal_reason(
        _thread(board="https://bbs.example.com/board/",
                loaded=10, dat_dropped=True)) == "DAT落ち"
    assert terminal_reason(
        _thread(loaded=0,
                notice="DAT落ちスレッド — 過去ログ倉庫にも"
                       "見つかりませんでした")) == "DAT落ち"
    # 取得失敗・ログ破損は終端ではない（再試行する）
    assert terminal_reason(
        _thread(loaded=10, log_broken=True,
                notice="スレッドを取得できませんでした")) == ""
    assert terminal_reason(None) == ""


class _Status:
    def __init__(self):
        self.messages = []

    def showMessage(self, message):
        self.messages.append(message)


class _Timer:
    def __init__(self):
        self.active = True
        self.started = []

    def stop(self):
        self.active = False

    def start(self, msec):
        self.active = True
        self.started.append(msec)

    def isActive(self):
        return self.active


class _Action:
    def __init__(self):
        self.checked = True

    def setChecked(self, value):
        self.checked = value


class _Settings:
    def __init__(self, auto=True):
        self.auto_reload = auto
        self.auto_reload_interval = 30
        self.saved = 0

    def save(self, _path):
        self.saved += 1


def _Fake(thread, auto=True, current=True):
    fake = object.__new__(_view_ops_mixin())
    fake.settings = _Settings(auto)
    fake.config_dir = Path("/tmp")
    fake.current_thread = thread
    fake.auto_reload_timer = _Timer()
    fake.auto_reload_action = _Action()
    fake._status = _Status()
    fake.refreshed = 0
    fake._is_current_thread = lambda _thread: current
    fake.statusBar = lambda: fake._status

    def _refresh():
        fake.refreshed += 1
    fake.refresh_tab_colors = _refresh
    return fake


def test_stop_if_terminal_turns_off_with_reason():
    fake = _Fake(_thread(loaded=1000))
    assert fake._stop_auto_reload_if_terminal(
        fake.current_thread) is True
    assert fake.settings.auto_reload is False
    assert fake.settings.saved == 1
    assert fake.auto_reload_timer.active is False
    assert fake.auto_reload_action.checked is False
    assert "オートリロードOFF" in fake._status.messages[-1]
    assert "1000レス到達" in fake._status.messages[-1]
    # 二度目は切らない（理由を繰り返し出さない）
    assert fake._stop_auto_reload_if_terminal(
        fake.current_thread) is False


def test_stop_if_terminal_dat_dropped():
    fake = _Fake(_thread(loaded=500, dat_dropped=True))
    assert fake._stop_auto_reload_if_terminal() is True
    assert "DAT落ち" in fake._status.messages[-1]


def test_no_stop_for_live_or_hidden_thread():
    live = _Fake(_thread(loaded=999))
    assert live._stop_auto_reload_if_terminal() is False
    assert live.settings.auto_reload is True
    assert live.auto_reload_timer.active is True
    # 非表示タブが終端でも表示中のオートリロードは切らない
    hidden = _Fake(_thread(loaded=1000), current=False)
    assert hidden._stop_auto_reload_if_terminal(
        hidden.current_thread) is False
    assert hidden.settings.auto_reload is True


def test_toggle_on_terminal_thread_refused_with_reason():
    fake = _Fake(_thread(loaded=1000), auto=False)
    fake.auto_reload_action.checked = True
    fake.toggle_auto_reload()
    assert fake.settings.auto_reload is False
    assert fake.auto_reload_action.checked is False
    assert "有効にできません" in fake._status.messages[-1]
    assert "1000レス到達" in fake._status.messages[-1]


def test_toggle_on_live_thread_still_works():
    fake = _Fake(_thread(loaded=10), auto=False)
    fake.toggle_auto_reload()
    assert fake.settings.auto_reload is True
    assert fake.auto_reload_timer.started == [30000]


def test_wiring_fetch_completion_and_timer_paths():
    threadops = (SRC / "threadops.py").read_text(
        encoding="utf-8")
    # タイマー発火前（自動経路のみ）・304・on_dat・on_kako
    assert "if not notify_busy and " \
        "self._stop_auto_reload_if_terminal(" in threadops
    assert threadops.count(
        "_stop_auto_reload_if_terminal(thread)") >= 5
    # 終端で切れたら新着件数で理由表示を上書きしない
    assert "if new_count > 0 and not stopped:" in threadops
