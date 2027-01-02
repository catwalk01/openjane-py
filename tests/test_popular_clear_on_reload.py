"""スレの明示リロードで人気レス抽出だけ解除されること。"""

import sys
import types
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]


def _fake_view_ops():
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
    return object.__new__(ViewOpsMixin)


class _Action:
    def __init__(self):
        self.checked = True
        self.text = ""

    def setChecked(self, value):
        self.checked = value

    def setText(self, value):
        self.text = value


def test_clear_popular_keeps_stage_and_other_extracts():
    ops = _fake_view_ops()
    ops.popular_only = True
    ops.media_only = True
    ops.link_only = True
    ops.settings = SimpleNamespace(
        popular_stage=3, anchor_color_thresholds=[1, 3, 10])
    ops.popular_action = _Action()
    ops.popular_stage_actions = [_Action(), _Action(), _Action()]
    rerendered = []
    ops._rerender_all_tabs = lambda: rerendered.append(True)

    assert ops.clear_popular_on_reload() is True
    assert ops.popular_only is False
    assert ops.popular_action.checked is False
    # 段階設定は保持され、段階メニューのチェックもそのまま
    assert ops.settings.popular_stage == 3
    assert [a.checked for a in ops.popular_stage_actions] == \
        [False, False, True]
    # 他の抽出には触らない
    assert ops.media_only is True
    assert ops.link_only is True
    assert rerendered == [True]
    # 既にOFFなら何もしない（再描画もしない）
    assert ops.clear_popular_on_reload() is False
    assert rerendered == [True]


def test_reload_paths_clear_but_auto_and_open_do_not():
    threadops = (ROOT / "src/openjane/threadops.py").read_text(
        encoding="utf-8")
    # 明示リロード経路だけ clear_popular を渡す
    assert "clear_popular: bool = False" in threadops
    assert "if clear_popular:" in threadops
    assert threadops.count("clear_popular=True") == 1  # reload_thread
    # 手動の更新だけチェックは解除、オートリロードは解除しない
    assert "if notify_busy:\n            self.clear_popular_on_reload()" \
        in threadops

    context = (ROOT / "src/openjane/contextmenus.py").read_text(
        encoding="utf-8")
    # タブ右クリック新着/再読み込み、Ctrl+R、スレ欄新着、全タブ
    assert context.count("clear_popular=True") == 5

    writeops = (ROOT / "src/openjane/writeops.py").read_text(
        encoding="utf-8")
    # 投稿後の再取得でも解除（自分のレスが抽出で隠れない。
    # _reload_after_post に集約）
    assert writeops.count("clear_popular=True") == 1

    # スレを開く通常経路（板一覧・お気に入り・復元等）は解除しない
    for name in ("boardops.py", "sessionops.py", "favpatrolops.py"):
        src = (ROOT / f"src/openjane/{name}").read_text(
            encoding="utf-8")
        assert "clear_popular" not in src, name
