"""MainWindow 初期化順の回帰テスト（Qt 不要の静的チェック）。

- _build_menus は list_search_bar 生成後に呼ばれること
  （2026-12-14 の AttributeError 再発防止）
- list_search_bar は通常レイアウトではなく QMainWindow の
  ツールバー領域（addToolBar）に入れること
  （movable/floatable はそこでのみ働く）
"""
import ast
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "src" / "openjane" / "app.py"


def _init_source() -> str:
    tree = ast.parse(APP.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "MainWindow":
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name == "__init__":
                    return ast.get_source_segment(
                        APP.read_text(encoding="utf-8"), item) or ""
    raise AssertionError("MainWindow.__init__ not found")


def test_list_search_bar_created_before_build_menus():
    src = _init_source()
    assert src.index("self.list_search_bar =") < src.index(
        "self._build_menus()")


def test_list_search_bar_in_toolbar_area():
    src = _init_source()
    assert "addToolBar" in src
    assert "self.list_search_bar)" in src
    assert "upper_layout.addWidget(self.list_search_bar)" not in src
