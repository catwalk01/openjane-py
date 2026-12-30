"""返信ツリーのリロード解除／別タブ表示の回帰テスト。"""

import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
SRC = ROOT / "src" / "openjane"


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def _fake_ops(new_tab=True):
    saved = {k: sys.modules.get(k) for k in
             ("PySide6", "PySide6.QtWidgets", "openjane.dialogs",
              "openjane.asyncutil", "openjane.threadops")}
    qtwidgets = types.ModuleType("PySide6.QtWidgets")
    for name in ("QDialog", "QMessageBox", "QTabWidget"):
        setattr(qtwidgets, name, object)
    dialogs = types.ModuleType("openjane.dialogs")
    dialogs.NGDialog = object
    dialogs.ThreadView = object
    sys.modules["PySide6"] = types.ModuleType("PySide6")
    sys.modules["PySide6.QtWidgets"] = qtwidgets
    sys.modules["openjane.dialogs"] = dialogs
    asyncutil = types.ModuleType("openjane.asyncutil")
    asyncutil._fail_reason = lambda error: str(error)
    asyncutil.run_async = lambda *args, **kwargs: None
    sys.modules["openjane.asyncutil"] = asyncutil
    sys.modules.pop("openjane.threadops", None)
    try:
        from openjane.threadops import ThreadOpsMixin
    finally:
        for key, value in saved.items():
            if value is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = value
    ops = object.__new__(ThreadOpsMixin)
    ops.settings = types.SimpleNamespace(
        ref_tree_in_new_tab=new_tab)
    ops._ref_tree = None
    ops._gesture_context = None
    ops.messages = []
    ops.statusBar = lambda: types.SimpleNamespace(
        showMessage=ops.messages.append)
    ops.rendered = []
    ops.render_thread_tab = ops.rendered.append
    ops.rerendered_same = []
    ops._rerender_same_thread_tabs = \
        ops.rerendered_same.append
    ops.titles = []
    ops._sync_thread_tab_title = (
        lambda thread, view: ops.titles.append((thread, view)))
    return ops


class _View:
    def __init__(self):
        self._ref_tree_state = None


class _Thread:
    def __init__(self, dat_name="1.dat"):
        self.board_url = "https://example.test/board/"
        self.dat_name = dat_name
        self.title = "スレタイ"
        self.res_list = [object()]


def _setup(ops):
    thread, view = _Thread(), _View()
    ops.tabs = {(thread.board_url, thread.dat_name): (thread, view)}
    ops.active_group = types.SimpleNamespace(
        currentWidget=lambda: view)
    return thread, view


def test_ref_tree_opens_new_tab_and_keeps_original():
    ops = _fake_ops(new_tab=True)
    thread, view = _setup(ops)
    dup_thread, dup_view = _Thread(), _View()

    def open_new_tab(source):
        assert source is thread
        ops.tabs[(dup_thread.board_url, dup_thread.dat_name,
                  id(dup_view))] = (dup_thread, dup_view)
        ops.active_group = types.SimpleNamespace(
            currentWidget=lambda: dup_view)
        return dup_view

    ops.open_thread_new_tab = open_new_tab
    ops.toggle_ref_tree(5, thread=thread, view=view)
    assert ops._ref_tree is None
    assert view._ref_tree_state is None
    assert dup_view._ref_tree_state == (
        thread.board_url, thread.dat_name, 5)
    assert ops.rendered == [dup_thread]
    assert "新しいタブで開きました" in ops.messages[-1]
    # 元タブでは効いていない／ツリータブでは効いている
    assert ops._ref_tree_for_view(thread, view) is None
    assert ops._ref_tree_for_view(dup_thread, dup_view)[2] == 5

    # ツリータブでの起点変更はタブを増やさない
    ops.open_thread_new_tab = lambda source: (_ for _ in ()).throw(
        AssertionError("起点変更でタブが増えた"))
    ops.toggle_ref_tree(7, thread=dup_thread, view=dup_view)
    assert dup_view._ref_tree_state[2] == 7
    # 同じ起点をもう一度でそのタブだけ解除
    ops.toggle_ref_tree(7, thread=dup_thread, view=dup_view)
    assert dup_view._ref_tree_state is None
    assert "解除しました" in ops.messages[-1]


def test_leftover_view_state_releases_after_setting_off():
    ops = _fake_ops(new_tab=False)
    thread, view = _setup(ops)
    view._ref_tree_state = (thread.board_url, thread.dat_name, 3)
    ops.toggle_ref_tree(3, thread=thread, view=view)
    assert view._ref_tree_state is None
    assert ops._ref_tree is None


def test_global_toggle_and_reload_clear():
    ops = _fake_ops(new_tab=False)
    thread, view = _setup(ops)
    other, other_view = _Thread("2.dat"), _View()
    other_view._ref_tree_state = (
        other.board_url, other.dat_name, 9)
    ops.tabs[(other.board_url, other.dat_name)] = (
        other, other_view)
    ops.toggle_ref_tree(4, thread=thread, view=view)
    assert ops._ref_tree == (
        thread.board_url, thread.dat_name, 4)
    # 別タブ分も同じスレならリロードで一緒に解除、別スレは残る
    view._ref_tree_state = (thread.board_url, thread.dat_name, 6)
    assert ops.clear_ref_tree_on_reload(thread) is True
    assert ops._ref_tree is None
    assert view._ref_tree_state is None
    assert other_view._ref_tree_state[2] == 9
    assert ops.clear_ref_tree_on_reload(thread) is False


def test_config_default_off_and_sanitize(tmp_path):
    from openjane.config import Settings
    assert Settings().ref_tree_in_new_tab is False
    path = tmp_path / "config.json"
    for raw, expected in (("true", True), ("false", False),
                          ('"yes"', False), ("1", False)):
        path.write_text(
            '{"ref_tree_in_new_tab": %s}' % raw,
            encoding="utf-8")
        assert Settings.load(
            path).ref_tree_in_new_tab is expected, raw


def test_wiring_reload_settings_menu_and_tabs():
    threadops = _src("threadops.py")
    # 明示リロード経路（load_thread clear_popular／手動
    # 更新だけチェック）で返信ツリーも解除する
    assert threadops.count(
        "self.clear_ref_tree_on_reload(thread)") == 2
    assert "def clear_ref_tree_on_reload" in threadops
    assert "_ref_tree_for_view(thread, view)" in threadops
    dialog = _src("settings_dialog.py")
    assert "返信ツリーを新しいタブで開く" in dialog
    assert "settings.ref_tree_in_new_tab = " in dialog
    menus = _src("menus.py")
    assert 'view_menu.addAction(a["ref_tree_off"])' in menus
    context = _src("contextmenus.py")
    assert "self.toggle_ref_tree(n, thread=t, view=v)" in context
    # 重複クローズ・一括クローズで別タブ返信ツリーを
    # 元タブと同一視しない
    assert context.count("_view_ref_tree_state") >= 3
    session = _src("sessionops.py")
    assert "[返信ツリー: >>{ref_state[2]}]" in session
