"""リファクタリング（モジュール分割・タブ性能）の回帰テスト。"""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def test_mainwindow_composed_of_mixins():
    tree = ast.parse(_src("app.py"))
    cls = next(n for n in tree.body
               if isinstance(n, ast.ClassDef) and n.name == "MainWindow")
    bases = [b.id for b in cls.bases if isinstance(b, ast.Name)]
    for mixin in ("MenuMixin", "BoardOpsMixin", "WindowOpsMixin",
                  "ViewOpsMixin", "ContextMenuMixin"):
        assert mixin in bases
    # 切り出したメソッドが app.py に戻っていないこと
    methods = {n.name for n in cls.body if isinstance(n, ast.FunctionDef)}
    assert "_build_menus" not in methods
    assert "load_board" not in methods
    assert "split_view" not in methods
    assert "def _build_menus" in _src("menus.py")
    assert "def load_board" in _src("boardops.py")
    assert "def split_view" in _src("windowops.py")


def test_dialogs_reexport_split_dialogs():
    dialogs = _src("dialogs.py")
    assert "from .settings_dialog import SettingsDialog" in dialogs
    assert "from .write_dialog import WriteDialog" in dialogs
    assert "from .gesture_dialog import" in dialogs
    assert "class SettingsDialog" in _src("settings_dialog.py")
    assert "class WriteDialog" in _src("write_dialog.py")
    assert "class GestureDialog" in _src("gesture_dialog.py")


def test_multi_row_polling_only_while_visible():
    tabbar = _src("tabbar.py")
    init = tabbar[tabbar.index("def __init__"):tabbar.index("def _on_current")]
    # 生成直後から常時ポーリングしない
    assert "_timer.start" not in init
    show = tabbar[tabbar.index("def showEvent"):tabbar.index("def hideEvent")]
    assert "_timer.start(500)" in show
    hide = tabbar[tabbar.index("def hideEvent"):tabbar.index("def resizeEvent")]
    assert "_timer.stop()" in hide
    # タブ切替は全テキスト署名を作らずチェック付け替えで済ませる
    assert "def _on_current_changed" in tabbar
    assert "tabs.currentChanged.connect" in tabbar
    # 実在しないシグナルには接続しない
    assert "tabInserted.connect" not in tabbar
    assert "tabRemoved.connect" not in tabbar
