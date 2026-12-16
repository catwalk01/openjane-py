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
    # __all__ が再エクスポート分だけでなく dialogs 自身の
    # クラスも含むこと（star importで欠けない）
    tree = ast.parse(dialogs)
    exported = next(
        {elt.value for elt in node.value.elts}
        for node in tree.body
        if isinstance(node, ast.Assign)
        and getattr(node.targets[0], "id", "") == "__all__")
    defined = {node.name for node in tree.body
               if isinstance(node, ast.ClassDef)}
    assert defined <= exported
    assert {"SettingsDialog", "WriteDialog", "GestureDialog",
            "GestureCanvas"} <= exported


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


def test_multi_row_current_button_click_rechecks():
    tabbar = _src("tabbar.py")
    # 表示中タブのボタンを押すとチェックが外れるのに
    # currentChangedは出ず、署名も変わらないのでポーリングでも
    # 直らない。クリック直後にチェックを付け直すこと
    body = tabbar[tabbar.index("def _on_button_clicked"):]
    body = body[:body.index("def _apply_button_size")]
    assert "self.tabs.setCurrentIndex(index)" in body
    assert "self._on_current_changed()" in body
    assert "self._on_button_clicked(i)" in tabbar


def test_multi_row_polling_self_heals_without_show_event():
    tabbar = _src("tabbar.py")
    # showEventを取りこぼしても表示中のままポーリングが
    # 死なないよう、切替・resize・refresh・同値サイズ指定で戻す
    assert "def _ensure_polling" in tabbar
    assert "not self._timer.isActive()" in tabbar
    # refresh / _on_current_changed / resizeEvent / set_button_size
    assert tabbar.count("self._ensure_polling()") >= 4
    # 同値のset_button_sizeでも未反映分（_dirty）は反映する
    body = tabbar[tabbar.index("def set_button_size"):]
    body = body[:body.index("def showEvent")]
    assert "if self._dirty:" in body
    assert "self.refresh()" in body


def test_multi_row_buttons_reused_on_count_change():
    tabbar = _src("tabbar.py")
    # タブ増減でも全ボタン再構築しない（増えた分だけ作り、
    # 余った分だけ捨てる）。「他のタブを全て閉じる」で
    # ボタン生成が二乗になるのを防ぐ
    assert "_clear_layout" not in tabbar
    assert "del self.buttons[count:]" in tabbar
    assert "range(len(self.buttons), count)" in tabbar


def test_app_split_into_more_mixins_and_stays_small():
    # app.py が肥大化すると push（argv経由）が
    # Argument list too long で失敗する。80KB以下を保つ
    assert (SRC / "app.py").stat().st_size < 80_000
    tree = ast.parse(_src("app.py"))
    cls = next(n for n in tree.body
               if isinstance(n, ast.ClassDef) and n.name == "MainWindow")
    bases = [b.id for b in cls.bases if isinstance(b, ast.Name)]
    for mixin in ("InputOpsMixin", "PopupOpsMixin", "WriteOpsMixin",
                  "ThreadOpsMixin"):
        assert mixin in bases
    methods = {n.name for n in cls.body if isinstance(n, ast.FunctionDef)}
    for moved in ("eventFilter", "_show_popup", "open_write_dialog",
                  "render_thread_tab", "on_dat", "open_tab"):
        assert moved not in methods
    assert "def eventFilter" in _src("inputops.py")
    assert "def _show_popup" in _src("popupops.py")
    assert "def open_write_dialog" in _src("writeops.py")
    assert "def render_thread_tab" in _src("threadops.py")
    # MainWindow/各ミックスインでメソッドが重複していない
    seen = {}
    for path in SRC.glob("*.py"):
        for node in ast.parse(path.read_text(encoding="utf-8")).body:
            if isinstance(node, ast.ClassDef) and (
                    node.name == "MainWindow"
                    or node.name.endswith("Mixin")):
                for m in node.body:
                    if isinstance(m, ast.FunctionDef):
                        assert m.name not in seen, (m.name, path.name)
                        seen[m.name] = path.name
