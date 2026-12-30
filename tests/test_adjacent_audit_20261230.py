"""2026-12-30朝の3件（未読取得・サムネイル溜め込み・検索中央寄せ）
の隣接監査で見つかった実害バグの回帰テスト。

- 検索中央寄せ後にサムネイルが当たると一致が中央からずれる
- 末尾にいるが未固定だと画面下側画像で最新が押し出される
- 理由表示経路で旧サムネイル世代が残りモザイクをすり抜ける
- 世代破棄でタイマーが止まらず新バッチを早期フラッシュする
- 分割解除だけで未読取得が走る／予約が消える
- 予約後の明示ジャンプ・検索を最新追従が上書きする
- 予約後に手動取得が速く304で終わると二重取得になる
- 既に現在タブの押し直し・分離先で未読取得が始まらない

GUIはlibEGLなしで起動できないため、Qtをスタブして
ミックスインの挙動を直接駆動する（実Qt offscreenでも
検索中央寄せ→サムネイル適用で一致が中央に残ることと、
末尾未固定で末尾に張り付くことを確認済み）。
"""
import sys
import types

import pytest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
SRC = ROOT / "src" / "openjane"

from openjane.model import Thread  # noqa: E402
from openjane.perfcache import thumbnail_needs_scroll_restore  # noqa: E402


@pytest.fixture(autouse=True)
def _restore_qtcore_stub():
    saved = sys.modules.get("PySide6.QtCore")
    yield
    if saved is None:
        sys.modules.pop("PySide6.QtCore", None)
    else:
        sys.modules["PySide6.QtCore"] = saved


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def _load_mixin(module_name, class_name):
    saved = {k: sys.modules.get(k) for k in (
        "PySide6", "PySide6.QtCore", "PySide6.QtGui",
        "PySide6.QtWidgets", "openjane.dialogs",
        "openjane.image_viewer", module_name)}
    core = types.ModuleType("PySide6.QtCore")

    class _Signal:
        def __init__(self, *a):
            pass

        def connect(self, *a):
            pass

    class _QTimer:
        callbacks = []

        @staticmethod
        def singleShot(ms, *args):
            _QTimer.callbacks.append((ms, args[-1]))

    for name in ("QObject", "QThread", "Qt", "QUrl"):
        setattr(core, name, object)
    core.Signal = _Signal
    core.Slot = lambda *a, **k: (lambda f: f)
    core.QTimer = _QTimer
    gui = types.ModuleType("PySide6.QtGui")
    gui.QPixmap = object
    widgets = types.ModuleType("PySide6.QtWidgets")
    for name in ("QDialog", "QMessageBox", "QTabWidget"):
        setattr(widgets, name, object)
    dialogs = types.ModuleType("openjane.dialogs")
    for name in ("NGDialog", "ThreadView", "ImageViewerDialog",
                 "ImageViewerWidget"):
        setattr(dialogs, name, object)
    image_viewer = types.ModuleType("openjane.image_viewer")
    for name in ("clamp_geometry", "delete_image_cache_files",
                 "image_cache_path"):
        setattr(image_viewer, name, lambda *a, **k: None)
    sys.modules["PySide6"] = types.ModuleType("PySide6")
    sys.modules["PySide6.QtCore"] = core
    sys.modules["PySide6.QtGui"] = gui
    sys.modules["PySide6.QtWidgets"] = widgets
    sys.modules["openjane.dialogs"] = dialogs
    sys.modules["openjane.image_viewer"] = image_viewer
    sys.modules.pop(module_name, None)
    try:
        module = __import__(module_name, fromlist=[class_name])
        return getattr(module, class_name), _QTimer
    finally:
        for key, value in saved.items():
            if value is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = value


class _View:
    def __init__(self, visible=True):
        self._visible = visible
        self._deliberate_move_generation = 0
        self._pending_scroll_anchor = None
        self._pinned_latest = False

    def isVisible(self):
        return self._visible


class _Group:
    def __init__(self, view):
        self._view = view

    def currentWidget(self):
        return self._view

    def currentIndex(self):
        return 0

    def count(self):
        return 1

    def indexOf(self, view):
        return 0


def _host():
    mixin, qtimer = _load_mixin(
        "openjane.threadops", "ThreadOpsMixin")
    qtimer.callbacks.clear()
    # _maybe_fetch... は呼び出し時に QTimer を import するので、
    # 予約コールバックを捕捉できるようスタブを差し戻す
    core = types.ModuleType("PySide6.QtCore")
    core.QTimer = qtimer
    sys.modules["PySide6.QtCore"] = core
    thread = Thread(
        board_url="https://hayabusa9.5ch.io/news4vip/",
        dat_name="1700000000", title="t")
    thread.res_count = 15
    view = _View()
    host = object.__new__(mixin)
    host.settings = types.SimpleNamespace(
        fetch_unread_on_tab_select=True)
    host.read_state = types.SimpleNamespace(
        read_count=lambda board, dat: 10)
    host._refreshing_threads = set()
    host._log_deleted_keys = set()
    host._thread_fetch_serials = {}
    host.tabs = {(thread.board_url, thread.dat_name): (thread, view)}
    host.active_group = _Group(view)
    host.detached_windows = []
    host.find_extract_mode = "none"
    host.popular_only = False
    host._thread_for_view = lambda v: thread if v is view else None
    host.fetched = []
    host.check_new_only = lambda t, notify_busy=True, \
        follow_latest=None: host.fetched.append(
            (t, notify_busy, follow_latest))
    return host, thread, view, qtimer


def test_restore_needed_at_bottom_even_if_not_pinned():
    # 画面下側の画像でも、末尾にいるなら当て直す
    assert thumbnail_needs_scroll_restore(
        500.0, 400, at_bottom=True)
    assert not thumbnail_needs_scroll_restore(500.0, 400)


def test_unread_fetch_skipped_after_manual_fetch_304():
    host, thread, _view, qtimer = _host()
    assert host._maybe_fetch_unread_on_tab_select(thread)
    # 予約後に手動取得が始まり、速く304で終わった想定
    host._thread_fetch_serials[
        (thread.board_url, thread.dat_name)] = 1
    ms, callback = qtimer.callbacks[-1]
    assert ms == 250
    callback()
    assert host.fetched == []


def test_unread_fetch_after_explicit_move_does_not_follow():
    host, thread, view, qtimer = _host()
    assert host._maybe_fetch_unread_on_tab_select(thread)
    # 予約後に検索ジャンプ・手動スクロール等があった
    view._deliberate_move_generation += 1
    qtimer.callbacks[-1][1]()
    assert host.fetched == [(thread, False, False)]


def test_unread_fetch_normal_follows_setting():
    host, thread, _view, qtimer = _host()
    assert host._maybe_fetch_unread_on_tab_select(thread)
    qtimer.callbacks[-1][1]()
    # follow_latest=None は既存設定に従う
    assert host.fetched == [(thread, False, None)]


def test_unread_fetch_skipped_when_review_hidden():
    host, thread, view, qtimer = _host()
    assert host._maybe_fetch_unread_on_tab_select(thread)
    view._visible = False  # 一覧側へ移った
    qtimer.callbacks[-1][1]()
    assert host.fetched == []


def test_unread_fetch_runs_in_detached_window():
    host, thread, view, qtimer = _host()
    assert host._maybe_fetch_unread_on_tab_select(thread)
    # 分離してメイン側の現在タブが別スレになった想定
    other = Thread(board_url=thread.board_url,
                   dat_name="1700000001", title="other")
    host._thread_for_view = lambda v: other
    host.detached_windows = [types.SimpleNamespace(
        view=view, isVisible=lambda: True)]
    qtimer.callbacks[-1][1]()
    assert host.fetched == [(thread, False, None)]


def test_current_tab_reclick_schedules_unread_fetch():
    host, thread, _view, qtimer = _host()
    host.on_thread_tab_clicked(
        host.active_group, 0, already_current=True)
    assert len(qtimer.callbacks) == 1
    qtimer.callbacks[-1][1]()
    assert host.fetched == [(thread, False, None)]


def test_pending_thumbnail_timer_stopped_on_discard():
    mixin, _qtimer = _load_mixin(
        "openjane.thumbnailops", "ImageThumbnailOpsMixin")
    stopped = []
    timer = types.SimpleNamespace(
        stop=lambda: stopped.append(True))
    entry = [object(), {}, timer, 0.0]
    mixin._stop_pending_thumbnail_timer(entry)
    assert stopped == [True]
    # 旧形式・Noneでも落ちない
    mixin._stop_pending_thumbnail_timer(None)
    mixin._stop_pending_thumbnail_timer([object(), {}])


def test_adjacent_wiring():
    threadops = _src("threadops.py")
    # 理由表示経路でもサムネイル世代を進めて溜め込みを捨てる
    notice = threadops[threadops.index("if not thread.res_list "
                                       "and thread.notice:"):]
    notice = notice[:notice.index("view.setHtml(inject_style_block")]
    assert "_next_thumbnail_generation(view)" in notice
    assert "view._thumbnail_context = None" in notice
    # 分割解除の全体を抑制で包む（途中のcurrentChanged含む）
    windowops = _src("windowops.py")
    unsplit = windowops[windowops.index("def unsplit_view"):]
    unsplit = unsplit[:unsplit.index("def move_tab_other")]
    assert unsplit.index("_suppress_unread_tab_fetch = True") \
        < unsplit.index("def _unsplit_move_tabs")
    assert "group_b.tabBarClicked.connect" in windowops
    # 通常・多段タブの押し直し入口
    assert "thread_tabs.tabBarClicked.connect" in _src("app.py")
    viewops = _src("viewops.py")
    assert viewops.count("on_current_tab_clicked") >= 3
    # 検索中央寄せの記録とサムネイル適用後の寄せ直し
    dialogs = _src("dialogs.py")
    assert "def note_find_centered" in dialogs
    assert "def recenter_find_centered" in dialogs
    thumbnailops = _src("thumbnailops.py")
    flush = thumbnailops[thumbnailops.index(
        "def _flush_thumbnails"):]
    flush = flush[:flush.index("def _blank_thumbnail_pixmap")]
    assert "find_centered_active" in flush
    assert "recenter_find_centered" in flush
    assert "at_bottom=" in flush
    # 保留アンカーのセトルを打ち切らない
    assert "settle_delays=(0, 50, 150, 400)" in flush
