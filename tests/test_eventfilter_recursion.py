"""eventFilter再帰・ポップアップ1レス化・空crash.logの回帰テスト。

2026-12-22 実機報告:
- QTextBrowser::eventFilter の RecursionError が大量に出る
- ヒントポップアップが1レスだけしか表示されない
- crash.log に空の === timestamp === が大量

真因1: QAbstractScrollArea::wheelEvent はホイールを
スクロールバーへ sendEvent し直す。ThreadView.eventFilter が
バー上のホイールを wheelEvent へ回し、倍率1.0等で既定処理
（super）へ落ちると、sendEvent で eventFilter へ戻って
互いを呼び続ける。

真因2（推定含む）: QLabel の sizeHint は最大幅より狭い
折り返し幅基準の高さになるため、その高さで件数を減らすと
最大幅なら収まるのに1レスまで減る。
"""

import ast
import sys
import textwrap
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.crashlog import (  # noqa: E402
    append_crash_log, append_current_exception,
    safe_format_exception)
from openjane.popupsize import choose_popup_width  # noqa: E402
from openjane.scrollspeed import (  # noqa: E402
    is_default_vertical_wheel)

ROOT = Path(__file__).resolve().parent.parent


def _extract_method(rel_path, class_name, method_name, namespace):
    src = (ROOT / rel_path).read_text(encoding="utf-8")
    tree = ast.parse(src)
    cls = next(node for node in ast.walk(tree)
               if isinstance(node, ast.ClassDef)
               and node.name == class_name)
    method = next(node for node in cls.body
                  if isinstance(node, ast.FunctionDef)
                  and node.name == method_name)
    exec(textwrap.dedent(ast.get_source_segment(src, method)),
         namespace)  # noqa: S102 - 自リポジトリの実メソッド
    return namespace[method_name]


def test_scrollbar_wheel_does_not_recurse():
    from PySide6.QtCore import QEvent, Qt

    namespace = {"QEvent": QEvent, "Qt": Qt,
                 "is_default_vertical_wheel":
                     is_default_vertical_wheel}
    event_filter = _extract_method(
        "src/openjane/dialogs.py", "ThreadView", "eventFilter",
        namespace)

    class _Bar:
        pass

    vbar, hbar = _Bar(), _Bar()
    calls = {"wheel": 0, "bar_handled": 0}

    class _View:
        _forwarding_scrollbar_wheel = False
        # 倍率付きではバー上のホイールを wheelEvent へ回す
        wheel_scroll_multiplier = 2.0

        def _ensure_scrollable(self):
            calls["healed"] = calls.get("healed", 0) + 1

        def verticalScrollBar(self):  # noqa: N802
            return vbar

        def horizontalScrollBar(self):  # noqa: N802
            return hbar

        def wheelEvent(self, event):  # noqa: N802
            # 倍率1.0で既定処理へ落ちた場合の Qt の動き:
            # QAbstractScrollArea::wheelEvent がホイールを
            # スクロールバーへ sendEvent し直す
            calls["wheel"] += 1
            assert calls["wheel"] < 10, "再帰している"
            if not event_filter(self, vbar, event):
                calls["bar_handled"] += 1

    view = _View()
    point = SimpleNamespace(x=lambda: 0, y=lambda: -120)
    zero = SimpleNamespace(x=lambda: 0, y=lambda: 0)
    event = SimpleNamespace(
        type=lambda: QEvent.Type.Wheel,
        modifiers=lambda: Qt.KeyboardModifier.NoModifier,
        angleDelta=lambda: point, pixelDelta=lambda: zero)
    assert event_filter(view, vbar, event) is True
    # wheelEvent は1回だけ、バー自身の既定処理も1回だけ
    assert calls == {"wheel": 1, "bar_handled": 1}
    assert view._forwarding_scrollbar_wheel is False

    # 倍率1.0の素の縦ホイールは wheelEvent へ回さず、
    # バー自身の既定処理へ渡す（往復の入口を塞ぐ）。
    # 範囲の自己修復だけ当てる
    view.wheel_scroll_multiplier = 1.0
    assert event_filter(view, vbar, event) is False
    assert calls == {"wheel": 1, "bar_handled": 1, "healed": 1}
    assert view._forwarding_scrollbar_wheel is False
    view.wheel_scroll_multiplier = 2.0

    # wheelEvent が例外でも目印は残らない（次回が死なない）
    def boom(_event):
        raise RuntimeError("boom")

    view.wheelEvent = boom
    try:
        event_filter(view, vbar, event)
    except RuntimeError:
        pass
    else:
        raise AssertionError("例外が伝播していない")
    assert view._forwarding_scrollbar_wheel is False


def test_is_default_vertical_wheel():
    from PySide6.QtCore import Qt

    def event(modifiers=Qt.KeyboardModifier.NoModifier,
              angle=(0, -120), pixel=(0, 0)):
        return SimpleNamespace(
            modifiers=lambda: modifiers,
            angleDelta=lambda: SimpleNamespace(
                x=lambda: angle[0], y=lambda: angle[1]),
            pixelDelta=lambda: SimpleNamespace(
                x=lambda: pixel[0], y=lambda: pixel[1]))

    assert is_default_vertical_wheel(event(), 1.0) is True
    assert is_default_vertical_wheel(
        event(angle=(0, 0), pixel=(0, -40)), 1.0) is True
    # 倍率付き・修飾キー付き・横が主・成分なしは回す側
    assert is_default_vertical_wheel(event(), 2.0) is False
    assert is_default_vertical_wheel(event(), 0.5) is False
    for modifier in (Qt.KeyboardModifier.ControlModifier,
                     Qt.KeyboardModifier.ShiftModifier,
                     Qt.KeyboardModifier.MetaModifier,
                     Qt.KeyboardModifier.AltModifier):
        assert is_default_vertical_wheel(
            event(modifiers=modifier), 1.0) is False
    assert is_default_vertical_wheel(
        event(angle=(-120, 0)), 1.0) is False
    assert is_default_vertical_wheel(
        event(angle=(0, 0)), 1.0) is False
    # 壊れた倍率は1.0へ寄るので既定処理で足りる
    assert is_default_vertical_wheel(event(), "速い") is True


def test_wheel_event_default_processing_is_guarded():
    # 本文上起点のホイールは wheelEvent から直接既定処理へ
    # 入り、既定処理がバーへ sendEvent し直す。その往復で
    # eventFilter が wheelEvent へ回し直さないよう、
    # super().wheelEvent の前後で目印を立てて戻すこと
    dialogs = (ROOT / "src/openjane/dialogs.py").read_text(
        encoding="utf-8")
    wheel = dialogs[dialogs.index("    def wheelEvent"):]
    wheel = wheel[:wheel.index("    def contextMenuEvent")]
    guard_on = wheel.index(
        "self._forwarding_scrollbar_wheel = True")
    super_call = wheel.index("super().wheelEvent(event)")
    guard_off = wheel.index(
        "self._forwarding_scrollbar_wheel = _forwarding")
    assert guard_on < super_call < guard_off
    # バー起点の目印を消さないよう元の値を戻す
    assert "_forwarding = getattr(" in wheel


def test_choose_popup_width_uses_cap_when_hint_too_tall():
    # sizeHint 幅200では高さ900（上限520超）だが、
    # 最大幅560なら480に収まる → 最大幅で表示する
    assert choose_popup_width(560, 200, 900, 480, 520) == 560
    # 短い内容は sizeHint 幅のまま広げない（最小幅320の例外）
    assert choose_popup_width(560, 200, 100, 90, 520) == 200
    # 最大幅でも低くならないなら広げる意味がない
    assert choose_popup_width(560, 200, 900, 900, 520) == 320
    # 上限が無くても縦長（最大幅時より大きく高い）は避ける
    assert choose_popup_width(560, 200, 900, 480, None) == 560
    # 壊れた値でも落ちない
    assert choose_popup_width(560, None, None, None, 520) == 560
    assert choose_popup_width(None, 200, 100, 90, 520) == 200


def test_fit_popup_widget_measures_at_cap_width():
    namespace = {"__package__": "openjane"}
    fit = _extract_method(
        "src/openjane/popupops.py", "PopupOpsMixin",
        "_fit_popup_widget", namespace)

    class _Widget:
        def __init__(self):
            self.resized = None

        def pixmap(self):
            return None

        def sizeHint(self):  # noqa: N802
            return SimpleNamespace(
                width=lambda: 200, height=lambda: 900)

        def hasHeightForWidth(self):  # noqa: N802
            return True

        def heightForWidth(self, width):  # noqa: N802
            return 480 if width >= 560 else 900

        def resize(self, width, height):
            self.resized = (width, height)

        def adjustSize(self):  # noqa: N802
            raise AssertionError("adjustSize 測定に戻っている")

        def height(self):
            return self.resized[1]

    widget = _Widget()
    desired = fit(widget, 560, 520)
    # 7レス分が最大幅では上限内に収まるので件数を減らさない
    assert desired == 480
    assert widget.resized == (560, 480)


def test_crash_log_deep_chain_is_not_empty(tmp_path):
    # Qt 仮想関数オーバーライドの RecursionError のような
    # 深い例外チェーンでも、空の見出しだけにならない
    exc = RecursionError("maximum recursion depth exceeded")
    for _ in range(500):
        wrapper = RecursionError(
            "Error calling Python override of "
            "QTextBrowser::eventFilter(): " + str(exc)[:80])
        wrapper.__cause__ = exc
        wrapper.__context__ = exc
        exc = wrapper
    text = safe_format_exception(type(exc), exc, exc.__traceback__)
    assert "RecursionError" in text
    assert len(text) < 1000  # チェーンを辿っていない

    assert append_crash_log(
        tmp_path, type(exc), exc, exc.__traceback__) is True
    log = (tmp_path / "crash.log").read_text(encoding="utf-8")
    assert log.count("===") == 2  # 見出し1回分だけ
    assert "RecursionError" in log


def test_append_current_exception_and_reentrancy(tmp_path):
    try:
        raise ValueError("テスト例外")
    except ValueError:
        assert append_current_exception(tmp_path) is True
    log = (tmp_path / "crash.log").read_text(encoding="utf-8")
    assert "ValueError: テスト例外" in log
    # except の外では何も書かない
    assert append_current_exception(tmp_path) is False
    assert (tmp_path / "crash.log").read_text(
        encoding="utf-8") == log


def test_no_unsafe_traceback_writers_remain():
    # チェーンを辿る整形が crash.log 経路に残っていないこと
    for path in (ROOT / "src/openjane").glob("*.py"):
        if path.name == "crashlog.py":
            continue
        src = path.read_text(encoding="utf-8")
        assert "format_exc" not in src, path.name
        assert "print_exception" not in src, path.name


def test_step_log_never_raises_and_is_unified(tmp_path):
    # _step_log の直接 open が残っていると、Log が書けない
    # だけで load_thread／描画が止まる。安全経路へ統一済み
    from openjane.crashlog import append_step_log

    missing = tmp_path / "Log"
    assert append_step_log(missing, "load_thread x y") is True
    log = (missing / "crash.log").read_text(encoding="utf-8")
    assert "load_thread x y" in log
    # log_dir がファイル・None でも例外を漏らさない
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    assert append_step_log(blocker, "boom") is False
    assert append_step_log(None, "boom") is False
    app = (ROOT / "src/openjane/app.py").read_text(
        encoding="utf-8")
    step = app[app.index("def _step_log"):]
    step = step[:step.index("# --- 右クリック")]
    assert "append_step_log" in step
    assert "open(" not in step
    # crash.log への直接 open は faulthandler 用の1か所だけ
    assert app.count('open(log_dir / "crash.log"') == 1


def test_refit_popup_keeps_generic_height_limit():
    # 収め直しで ID 用の 240〜1200 クランプを汎用ポップアップ
    # （被アンカー・BE 等）へ当てない。大きな画面で決めた
    # 上限 1500 が 1200 へ縮んだり、小さな上限 180 が
    # 240 へ広がったりしない
    refit = _extract_method(
        "src/openjane/popupops.py", "PopupOpsMixin",
        "_refit_popup_widget", {})

    class _Avail:
        def __init__(self, width, height):
            self._width, self._height = width, height

        def width(self):
            return self._width

        def height(self):
            return self._height

        def x(self):
            return 0

        def y(self):
            return 0

    class _Widget:
        def __init__(self, max_height):
            self._max_height = max_height
            self._popup_desired_height = None

        def isVisible(self):  # noqa: N802
            return True

        def maximumWidth(self):  # noqa: N802
            return 720

        def maximumHeight(self):  # noqa: N802
            return self._max_height

        def width(self):
            return 720

        def height(self):
            return 100

        def x(self):
            return 0

        def y(self):
            return 0

        def move(self, _x, _y):
            pass

    class _Host:
        def __init__(self, avail):
            self._avail = avail
            self.seen_limit = None

        def _popup_avail(self):
            return self._avail

        def _fit_popup_widget(self, _widget, _cap, height_limit,
                              text=None, prefer_cap_width=False):
            self.seen_limit = height_limit
            self.seen_prefer_cap = prefer_cap_width
            return 100

    host = _Host(_Avail(1920, 1600))
    refit(host, _Widget(1500))
    assert host.seen_limit == 1500
    host = _Host(_Avail(1920, 1080))
    refit(host, _Widget(180))
    assert host.seen_limit == 180
    # 画面が小さくなっていたら画面高が上限
    host = _Host(_Avail(1920, 400))
    refit(host, _Widget(1500))
    assert host.seen_limit == 400
