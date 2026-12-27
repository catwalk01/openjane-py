"""設定ツリーでキーコンフィグ／Janeインポートが見つかることの回帰テスト。"""

from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "openjane"


def test_keyconf_and_import_pages_registered_in_tree():
    src = (SRC / "settings_dialog.py").read_text(encoding="utf-8")
    assert 'add_page("操作", "キーコンフィグ", self.keyconf_editor)' in src
    assert 'add_page("データと接続", "Janeからインポート", form_page([' in src
    # カテゴリは展開した状態でツリーへ入る
    assert "cat_item.setExpanded(True)" in src
    assert "cat_item.addChild(item)" in src


def test_settings_tree_search_filters_pages():
    src = (SRC / "settings_dialog.py").read_text(encoding="utf-8")
    assert 'setPlaceholderText("設定項目を検索（項目名でも可）")' in src
    assert "self.tree_search.textChanged.connect(self._filter_tree)" in src
    assert "def _filter_tree(self, text: str) -> None:" in src
    assert "child.setHidden(not match)" in src
