"""2026-12-31 隣接監査（板のソート／ポップアップ／横バー）の回帰テスト。

GUIはVMで起動できないため、実メソッドをASTで取り出して
スタブで駆動する既存方式で確認する。
"""
import ast
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"
sys.path.insert(0, str(ROOT / "src"))


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def _extract(filename, classname, names, namespace):
    tree = ast.parse(_src(filename))
    methods = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == classname:
            methods = [item for item in node.body
                       if isinstance(item, ast.FunctionDef)
                       and item.name in names]
    assert {item.name for item in methods} == names
    namespace.setdefault("__name__", "openjane._audit_extract")
    namespace.setdefault("__package__", "openjane")
    module = ast.Module(body=methods, type_ignores=[])
    exec(compile(module, filename, "exec"), namespace)  # noqa: S102
    return namespace


class _Widget:
    def __init__(self, visible=True):
        self._visible = visible
        self.pixmap = None
        self._popup_pixmap_base = None

    def isVisible(self):  # noqa: N802
        return self._visible

    def show(self):
        self._visible = True

    def hide(self):
        self._visible = False

    def raise_(self):
        pass

    def setPixmap(self, pixmap):  # noqa: N802
        self.pixmap = pixmap

    def adjustSize(self):  # noqa: N802
        pass

    def setFocus(self):  # noqa: N802
        pass

    def selectAll(self):  # noqa: N802
        pass

    def lineEdit(self):  # noqa: N802
        return self


class _Status:
    def __init__(self):
        self.messages = []

    def showMessage(self, message):  # noqa: N802
        self.messages.append(message)


def test_ancestor_hover_closes_existing_child():
    # 祖先と同じ対象へのホバーでは新規表示しないが、
    # 既存の子段は閉じる（旧子段が居座らない）
    # 関数内import（.resurlops）はQt依存なのでスタブを差す
    fake = types.ModuleType("openjane.resurlops")
    fake.parse_res_url = lambda url: None
    fake.res_url_key = lambda target: target
    saved = sys.modules.get("openjane.resurlops")
    sys.modules["openjane.resurlops"] = fake
    namespace = _extract(
        "popupops.py", "PopupOpsMixin", {"_hover_link"}, {
            "MAX_POPUP_DEPTH": 5,
            "Thread": object,
            "popup_ancestor_allows":
                lambda chain, key, level: False,
        })

    class Host:
        pass

    Host._hover_link = namespace["_hover_link"]
    host = Host()
    child = _Widget()
    host._popup_stack = [
        {"key": (1, "#res1", 10), "widget": _Widget()},
        {"key": (1, "id:x", 10), "widget": _Widget()},
        {"key": (1, "#res2", 10), "widget": child},
    ]
    host._popup_stack_list = lambda: host._popup_stack
    closed = []

    def close_from(level):
        closed.append(level)
        for entry in host._popup_stack[level:]:
            entry["widget"].hide()
        del host._popup_stack[level:]

    host._close_popups_from = close_from
    thread = type("T", (), {"res_list": [0] * 10})()
    try:
        host._hover_link(thread, "#res1", 2)
    finally:
        if saved is None:
            sys.modules.pop("openjane.resurlops", None)
        else:
            sys.modules["openjane.resurlops"] = saved
    assert closed == [2]
    assert not child.isVisible()
    assert len(host._popup_stack) == 2


def test_chotto_result_does_not_steal_other_popup():
    namespace = _extract(
        "commandops.py", "CommandOpsMixin",
        {"_show_chotto_result"}, {
            "html": __import__("html"),
            "re": __import__("re"),
            "Thread": object,
        })

    class Host:
        pass

    Host._show_chotto_result = namespace["_show_chotto_result"]
    host = Host()
    host._status = _Status()
    host.statusBar = lambda: host._status
    shown = []
    host._show_popup = lambda *a, **k: shown.append((a, k))
    host._skin_for_thread = lambda thread: None
    result = type("R", (), {
        "status": 200, "body": b"<html><body>hello</body></html>"})()
    # 取得中に別ポップアップを開いた（世代が進み表示中）
    host._popup_generation = 5
    host._popup_stack = [{"widget": _Widget()}]
    host._show_chotto_result(
        "https://example.com/", result, None, generation=4)
    assert shown == []
    assert host._status.messages
    # 何も出ていなければ明示操作として従来どおり表示する
    host._popup_stack = []
    host._show_chotto_result(
        "https://example.com/", result, None, generation=4)
    assert len(shown) == 1


def test_refresh_popup_mosaic_repaints_visible_image():
    namespace = _extract(
        "popupops.py", "PopupOpsMixin",
        {"_refresh_popup_mosaic"}, {})

    class Host:
        pass

    Host._refresh_popup_mosaic = namespace["_refresh_popup_mosaic"]
    host = Host()
    widget = _Widget()
    widget._popup_pixmap_base = "base"
    host._popup_stack = [{
        "kind": "image", "widget": widget,
        "url": "https://example.com/a.jpg", "click_url": ""}]
    host._popup_stack_list = lambda: host._popup_stack
    host._mosaic_pixmap_for = (
        lambda url, base, click: f"mosaic:{base}")
    host._refit_popup_widget = lambda w: None
    host._refresh_popup_mosaic()
    assert widget.pixmap == "mosaic:base"
    # 解除／掛け直しの両入口から呼ばれる
    assert "_refresh_popup_mosaic" in _src("contextmenus.py")
    assert "_refresh_popup_mosaic" in _src("thumbnailops.py")


def test_failed_image_popup_is_not_reused():
    ops = _src("popupops.py")
    # 失敗印がある段は同一URL早期リターンの対象外で再取得する
    assert 'not stack[level].get("failed")' in ops
    assert ops.count('stack[level]["failed"] = True') == 2


def test_list_search_menu_shows_hidden_list_dock():
    namespace = _extract(
        "contextmenus.py", "ContextMenuMixin",
        {"toggle_list_search_bar_action"}, {})

    class Host:
        pass

    Host.toggle_list_search_bar_action = namespace[
        "toggle_list_search_bar_action"]
    host = Host()
    host.list_search_bar = _Widget(visible=False)
    host.list_dock = _Widget(visible=False)
    host.vertical_bars_dock = None
    host.settings = type("S", (), {})()
    host.show_pane_right_side = lambda side: None
    saved = []
    host._set_horizontal_bar_visible = (
        lambda name, visible: saved.append((name, visible)))
    host.list_search = _Widget()
    host.thread_table = _Widget()
    host.toggle_list_search_bar_action()
    # 一覧ドックを出してから検索バーを表示希望にする
    assert host.list_dock.isVisible()
    assert saved == [("list_search", True)]


def test_board_sort_does_not_resort_other_list():
    # お気に入り／ログ一覧表示中に板を開いても、表示中の
    # 別リスト自体は並べ替えずインジケータだけ寄せる。
    # 対象板表示中の更新では従来どおり並べ直す（304でも戻る）。
    # 勢い順は指標が同じでも時間経過に追随して並べ直す
    class _Qt:
        class SortOrder:
            AscendingOrder = 0
            DescendingOrder = 1

    class _Blocker:
        def __init__(self, _obj):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    namespace = _extract(
        "boardops.py", "BoardOpsMixin",
        {"_reset_thread_list_sort_on_update"},
        {"Qt": _Qt, "QSignalBlocker": _Blocker})

    class _Header:
        def __init__(self):
            self.section = 1
            self.order = 0

        def sortIndicatorSection(self):  # noqa: N802
            return self.section

        def sortIndicatorOrder(self):  # noqa: N802
            return self.order

        def setSortIndicator(self, section, order):  # noqa: N802
            self.section = section
            self.order = order

    class _Table:
        def __init__(self):
            self.header = _Header()
            self.sorted = []

        def horizontalHeader(self):  # noqa: N802
            return self.header

        def sortItems(self, column, order):  # noqa: N802
            self.sorted.append((column, order))

    class Host:
        pass

    Host._reset_thread_list_sort_on_update = namespace[
        "_reset_thread_list_sort_on_update"]
    host = Host()
    host.settings = type(
        "S", (), {"list_sort_on_reload": "momentum"})()
    host.thread_table = _Table()
    host._remember_thread_selection = lambda: None
    after = []
    host._after_thread_sort = lambda: after.append(True)
    # 別リスト（お気に入り等）表示中: 並べ替えない
    host._thread_list_source = ""
    host._reset_thread_list_sort_on_update(
        "https://example.com/board/")
    assert host.thread_table.sorted == []
    assert host.thread_table.header.section == 6
    assert after == []
    # 対象板表示中: 指標が既に勢い降順でも並べ直す
    host._thread_list_source = "https://example.com/board/"
    host._reset_thread_list_sort_on_update(
        "https://example.com/board/")
    assert host.thread_table.sorted == [(6, 1)]
    assert after == [True]
    # 番号順は指標が同じなら従来どおり何もしない
    host.settings.list_sort_on_reload = "number"
    host.thread_table.header.section = 0
    host.thread_table.header.order = 0
    host._reset_thread_list_sort_on_update(
        "https://example.com/board/")
    assert host.thread_table.sorted == [(6, 1)]


def test_momentum_sort_uses_fresh_value_for_cached_rows():
    # 表示済み行の古い勢いキャッシュと未表示行の最新値を
    # 混ぜて並べない
    threadlist = _src("threadlist.py")
    assert "record._cache is None or column == 6" in threadlist
