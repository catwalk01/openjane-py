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

    namespace = {"QEvent": QEvent, "Qt": Qt}
    event_filter = _extract_method(
        "src/openjane/dialogs.py", "ThreadView", "eventFilter",
        namespace)

    class _Bar:
        pass

    vbar, hbar = _Bar(), _Bar()
    calls = {"wheel": 0, "bar_handled": 0}

    class _View:
        _forwarding_scrollbar_wheel = False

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
    event = SimpleNamespace(
        type=lambda: QEvent.Type.Wheel,
        modifiers=lambda: Qt.KeyboardModifier.NoModifier)
    assert event_filter(view, vbar, event) is True
    # wheelEvent は1回だけ、バー自身の既定処理も1回だけ
    assert calls == {"wheel": 1, "bar_handled": 1}
    assert view._forwarding_scrollbar_wheel is False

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


def test_choose_popup_width_uses_cap_when_hint_too_tall():
    # sizeHint 幅200では高さ900（上限520超）だが、
    # 最大幅560なら480に収まる → 最大幅で表示する
    assert choose_popup_width(560, 200, 900, 480, 520) == 560
    # 短い内容は sizeHint 幅のまま広げない
    assert choose_popup_width(560, 200, 100, 90, 520) == 200
    # 最大幅でも低くならないなら広げる意味がない
    assert choose_popup_width(560, 200, 900, 900, 520) == 200
    # 上限が無ければ従来通り
    assert choose_popup_width(560, 200, 900, 480, None) == 200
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
