"""重ねポップアップで画像だけ画面に残る経路の回帰テスト。

ポップアップ内で BEアイコン（画像段）→ ID（文字段）と
ホバー先を移すと、同じ段のウィジェットが種別ごとに別々に
再利用されるため、旧画像段が段管理（stack）から外れたまま
表示され続け、親を閉じても消えなかった（2026-12-31
実機報告）。実メソッドを AST で取り出して実行する。
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class _Signal:
    def connect(self, _slot):
        pass


class _FakeWidget:
    def __init__(self, _parent=None):
        self.visible = False
        self.linkHovered = _Signal()
        self.linkActivated = _Signal()
        self._popup_selecting = False
        self._popup_drag_selected = False

    def hide(self):
        self.visible = False

    def show(self):
        self.visible = True

    def isVisible(self):  # noqa: N802
        return self.visible


def _host():
    source = (ROOT / "src/openjane/popupops.py").read_text(
        encoding="utf-8")
    tree = ast.parse(source)
    names = {
        "_popup_stack_list", "_wire_popup_widget",
        "_hide_popup_widget", "_popup_widget",
        "_set_popup_entry", "_close_popups_from", "close_popups",
    }
    methods = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef) \
                and node.name == "PopupOpsMixin":
            methods = [item for item in node.body
                       if isinstance(item, ast.FunctionDef)
                       and item.name in names]
    assert {item.name for item in methods} == names
    namespace = {
        "HoverPopupLabel": _FakeWidget,
        "HoverPopupBrowser": _FakeWidget,
    }
    module = ast.Module(body=methods, type_ignores=[])
    exec(compile(module, "popupops.py", "exec"), namespace)  # noqa: S102

    class Host:
        pass

    for name in names:
        setattr(Host, name, namespace[name])
    host = Host()
    host.popup = _FakeWidget()
    host.image_popup = _FakeWidget()
    host._popup_stack = []
    host._popup_pool = {}
    host._popup_close_timer = None
    host._schedule_popup_close = lambda: None
    return host


def test_same_level_kind_switch_hides_old_image():
    host = _host()
    host._set_popup_entry(0, host.popup, None, "res", "text")
    image = host._popup_widget(1, "image")
    image.show()
    host._set_popup_entry(1, image, None, "be-icon", "image", "u")
    # BEアイコンから ID へ移る: 同じ段の文字段に差し替わる
    text = host._popup_widget(1, "text")
    assert not image.visible
    text.show()
    host._set_popup_entry(1, text, None, "id:x", "text")
    assert not image.visible
    assert text.visible


def test_set_entry_replacement_hides_old_widget():
    host = _host()
    host._set_popup_entry(0, host.popup, None, "res", "text")
    image = _FakeWidget()
    image.show()
    host._set_popup_entry(1, image, None, "be-icon", "image", "u")
    text = _FakeWidget()
    text.show()
    # _popup_widget を経由しない差し替えでも旧段は消える
    host._set_popup_entry(1, text, None, "id:x", "text")
    assert not image.visible
    assert text.visible


def test_close_from_hides_pool_orphans_but_keeps_parent():
    host = _host()
    parent = host._popup_widget(0, "text")
    parent.show()
    host._set_popup_entry(0, parent, None, "res", "text")
    child_text = host._popup_widget(1, "text")
    child_text.show()
    host._set_popup_entry(1, child_text, None, "id:x", "text")
    # stack に載っていない旧種別・深い段の残り
    orphan_image = host._popup_pool[(1, "image")] = _FakeWidget()
    orphan_image.show()
    deep_image = host._popup_pool[(2, "image")] = _FakeWidget()
    deep_image.show()
    host._close_popups_from(1)
    assert parent.visible
    assert not child_text.visible
    assert not orphan_image.visible
    assert not deep_image.visible


def test_close_popups_hides_every_pool_widget():
    host = _host()
    host.popup.show()
    host.image_popup.show()
    widgets = []
    for level in (1, 2):
        for kind in ("text", "image"):
            widget = host._popup_pool[(level, kind)] = _FakeWidget()
            widget.show()
            widgets.append(widget)
    host.close_popups()
    assert not host.popup.visible
    assert not host.image_popup.visible
    assert all(not widget.visible for widget in widgets)
