"""2026-12-21夜の3系統（ログ削除／選択画像見開き／
本文全部選択）の相互作用監査の回帰テスト。

見つかった実バグ:
1. スレ一覧上で描いたジェスチャは面文脈に
   list_thread/list_blank が入るのに on_gesture の
   受け口が無く TypeError で無反応になっていた
   （ログ削除に限らず一覧上の全ジェスチャ）。
2. キー実行のログ削除はジェスチャの面判定
   （板一覧＝対象なし／お気に入り＝選択中）を
   引き継がず、板一覧・お気に入り・入力欄・
   ビューアにフォーカスがあると現在のスレを消した。
   選択画像見開き・本文全部選択も入力欄／ビューア
   フォーカス時に古い選択・裏の本文へ効いた。

QtWidgets はこのVMで import できないため、対象関数を
ASTで取り出して偽ウィジェットで実行する。
"""

import ast
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "openjane"


def _src(name: str) -> str:
    text = (SRC / name).read_text(encoding="utf-8")
    _extra = {'popupops.py': 'thumbnailops.py', 'contextmenus.py': 'logdeleteops.py', 'settings_dialog.py': 'settings_pages.py'}.get(name)
    return text + ((SRC / _extra).read_text(encoding="utf-8") if _extra else "")


def _methods(filename: str, class_name: str, names: set,
             namespace: dict) -> dict:
    tree = ast.parse(_src(filename))
    cls = next(n for n in tree.body
               if isinstance(n, ast.ClassDef) and n.name == class_name)
    nodes = [n for n in cls.body
             if isinstance(n, ast.FunctionDef) and n.name in names]
    assert {n.name for n in nodes} == names
    exec(compile(ast.Module(body=nodes, type_ignores=[]),
                 filename, "exec"), namespace)
    return {name: namespace[name] for name in names}


def _bind(obj, methods: dict) -> None:
    for name, fn in methods.items():
        setattr(obj, name, types.MethodType(fn, obj))


# --- 1. 一覧上ジェスチャの文脈受け渡し ---------------------------

class _Status:
    def __init__(self):
        self.messages = []

    def showMessage(self, text):  # noqa: N802 - Qt名
        self.messages.append(text)


def test_list_gesture_context_reaches_action():
    methods = _methods("inputops.py", "InputOpsMixin",
                       {"on_gesture"}, {})
    seen = []
    obj = types.SimpleNamespace(
        gestures={"→↓": "delete_log"},
        _gesture_context={"source": "outer"})
    obj.run_action = lambda name: seen.append(
        (name, dict(obj._gesture_context)))
    obj.statusBar = lambda: _Status()
    _bind(obj, methods)
    sentinel = object()
    # _gesture_surface_context が一覧面で返す形そのまま
    obj.on_gesture("→↓", source="list", list_thread=sentinel,
                   list_blank=False)
    assert seen == [("delete_log", {
        "view": None, "thread": None, "source": "list",
        "list_thread": sentinel, "list_blank": False})]
    # 実行後は元の文脈へ戻る
    assert obj._gesture_context == {"source": "outer"}
    # 空白部・未割り当てでも例外にならない
    obj.on_gesture("→↓", source="list", list_thread=None,
                   list_blank=True)
    assert seen[-1][1]["list_blank"] is True
    status = _Status()
    obj.statusBar = lambda: status
    obj.on_gesture("←", source="list", list_thread=None,
                   list_blank=True)
    assert status.messages == ["ジェスチャ ← は未割り当て"]


def test_gesture_surface_keys_all_accepted_by_on_gesture():
    tree = ast.parse(_src("inputops.py"))
    cls = next(n for n in tree.body
               if isinstance(n, ast.ClassDef)
               and n.name == "InputOpsMixin")
    fns = {n.name: n for n in cls.body
           if isinstance(n, ast.FunctionDef)}
    # 面文脈の全キー
    surface_keys = set()
    for node in ast.walk(fns["_gesture_surface_context"]):
        if isinstance(node, ast.Return) and isinstance(
                node.value, ast.Dict):
            surface_keys.update(
                k.value for k in node.value.keys
                if isinstance(k, ast.Constant))
    assert {"list_thread", "list_blank"} <= surface_keys
    args = fns["on_gesture"].args
    accepted = {a.arg for a in args.args + args.kwonlyargs}
    # **extra があれば面固有キーは全部受けられる
    assert args.kwarg is not None or surface_keys <= accepted


# --- 2. フォーカス先による対象取り違え ---------------------------

class _Widget:
    def __init__(self, parent=None):
        self.parent = parent
        self.visible = True
        self._index = 0

    def isAncestorOf(self, other):  # noqa: N802 - Qt名
        node = getattr(other, "parent", None)
        while node is not None:
            if node is self:
                return True
            node = node.parent
        return False

    def isVisible(self):  # noqa: N802 - Qt名
        return self.visible

    def currentIndex(self):  # noqa: N802 - Qt名
        return self._index


class _LineEdit(_Widget):
    pass


class _PlainTextEdit(_Widget):
    pass


class _TextEdit(_Widget):
    pass


class _SpinBox(_Widget):
    pass


class _ComboBox(_Widget):
    pass


class _ThreadView(_TextEdit):
    pass


class _FakeApp:
    focus = None

    @staticmethod
    def focusWidget():  # noqa: N802 - Qt名
        return _FakeApp.focus


def _focus_helpers():
    namespace = {"QApplication": _FakeApp,
                 "ThreadView": _ThreadView}
    methods = _methods(
        "contextmenus.py", "ContextMenuMixin",
        {"_action_focus_kind", "_left_focus_source"}, namespace)
    obj = types.SimpleNamespace()
    _bind(obj, methods)
    return obj


def _with_qt_stub(fn):
    widgets = types.ModuleType("PySide6.QtWidgets")
    widgets.QLineEdit = _LineEdit
    widgets.QPlainTextEdit = _PlainTextEdit
    widgets.QTextEdit = _TextEdit
    widgets.QAbstractSpinBox = _SpinBox
    widgets.QComboBox = _ComboBox
    package = types.ModuleType("PySide6")
    package.QtWidgets = widgets
    saved = {name: sys.modules.get(name)
             for name in ("PySide6", "PySide6.QtWidgets")}
    sys.modules["PySide6"] = package
    sys.modules["PySide6.QtWidgets"] = widgets
    try:
        return fn()
    finally:
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
        _FakeApp.focus = None


def test_action_focus_kind_viewer_input_and_thread_view():
    def run():
        obj = _focus_helpers()
        dock = _Widget()
        obj.viewer_dock = dock
        # ビューアドック内の子（画像タブバー等）
        _FakeApp.focus = _Widget(parent=_Widget(parent=dock))
        assert obj._action_focus_kind() == "viewer"
        # ドックが隠れていればビューア扱いにしない
        dock.visible = False
        assert obj._action_focus_kind() is None
        dock.visible = True
        # 入力欄（メモ欄・検索欄・コンボ等）
        for cls in (_LineEdit, _PlainTextEdit, _TextEdit,
                    _SpinBox, _ComboBox):
            _FakeApp.focus = cls()
            assert obj._action_focus_kind() == "input", cls
        # スレビュー自体は QTextEdit 派生でも通常扱い
        _FakeApp.focus = _ThreadView()
        assert obj._action_focus_kind() is None
        # 一覧・タブバー等は通常扱い、フォーカス無しも
        _FakeApp.focus = _Widget()
        assert obj._action_focus_kind() is None
        _FakeApp.focus = None
        assert obj._action_focus_kind() is None
    _with_qt_stub(run)


def test_left_focus_source_mirrors_gesture_surfaces():
    def run():
        obj = _focus_helpers()
        obj.fav_tree = _Widget()
        obj.board_tree = _Widget()
        obj.board_tabs = _Widget()
        obj.left_tabs = _Widget()
        _FakeApp.focus = _Widget(parent=obj.fav_tree)
        assert obj._left_focus_source() == "fav"
        _FakeApp.focus = obj.board_tree
        assert obj._left_focus_source() == "board"
        # 板タブバーにフォーカスがあるときも板面
        _FakeApp.focus = _Widget(parent=obj.board_tabs)
        assert obj._left_focus_source() == "board"
        # 左タブバーは表示中のタブで決まる
        _FakeApp.focus = _Widget(parent=obj.left_tabs)
        obj.left_tabs._index = 1
        assert obj._left_focus_source() == "fav"
        obj.left_tabs._index = 0
        assert obj._left_focus_source() == "board"
        # スレ表示・フォーカス無しは面なし（現在のスレ）
        _FakeApp.focus = _ThreadView()
        assert obj._left_focus_source() is None
        _FakeApp.focus = None
        assert obj._left_focus_source() is None
    _with_qt_stub(run)


def test_focus_guard_wiring_only_for_key_and_menu():
    ctx = _src("contextmenus.py")
    # ログ削除: 文脈なし（キー）のときだけガード＋面判定。
    # ジェスチャ・右クリック（source あり）は従来通り
    delete = ctx.split("def _delete_log_action_inner")[1] \
        .split("def close_tab_unread_action")[0]
    assert "if source is None:" in delete
    assert "_action_focus_kind()" in delete
    assert "source = self._left_focus_source()" in delete
    assert "入力欄にフォーカスがある間はログを" in delete
    assert "ビューアにフォーカスがある間はログを" in delete
    # 見開き: ジェスチャ文脈があれば描いた場所の選択が正
    spread = ctx.split("def open_selected_images_spread_action")[1] \
        .split("def close_image_viewer_action")[0]
    assert "if not self._action_context():" in spread
    assert "_action_focus_kind()" in spread
    assert spread.index("_action_focus_kind()") < \
        spread.index("_selected_thread_text()")
    # 全部選択: ビューアだけ止め、入力欄は従来の全選択へ
    select_all = ctx.split(
        "def select_all_thread_body_action")[1] \
        .split("def open_selected_images_spread_action")[0]
    assert '_action_focus_kind() == "viewer"' in select_all
    assert "ビューアにフォーカスがある間はスレ全体を" in select_all
