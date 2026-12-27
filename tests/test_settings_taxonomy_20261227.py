"""設定画面の再編（2026-12-27）の回帰テスト。

分類はユーザーの作業（閲覧／書く／見つける・隠す／操作／
データと接続）で分け、PAGE_ORDER がツリー表示順の正。
ページ生成順と切り離してあるので、登録漏れ・分類表への
足し忘れ・旧分類への案内残りをここで検出する。
"""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"


def _dialog_src():
    return (SRC / "settings_dialog.py").read_text(encoding="utf-8")


def _page_order():
    tree = ast.parse(_dialog_src())
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "PAGE_ORDER"
                for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError("PAGE_ORDER が無い")


def _registered_pages():
    tree = ast.parse(_dialog_src())
    pages = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "add_page"
                and len(node.args) >= 2
                and all(isinstance(a, ast.Constant)
                        for a in node.args[:2])):
            pages.append((node.args[0].value, node.args[1].value))
    return pages


def test_page_order_matches_registered_pages():
    ordered = [(cat, name) for cat, names in _page_order()
               for name in names]
    registered = _registered_pages()
    # 重複登録なし・分類表への足し忘れなし・幽霊ページなし
    assert len(registered) == len(set(registered))
    assert set(registered) == set(ordered)


def test_categories_are_task_based():
    cats = [cat for cat, _names in _page_order()]
    assert cats == ["閲覧", "書く", "見つける・隠す",
                    "操作", "データと接続"]


def test_no_old_category_paths_remain():
    targets = list(SRC.glob("*.py")) + list(
        (ROOT / "docs").glob("*.md")) + [
            ROOT / "WINDOWS-CHECK.md", ROOT / "README.md"]
    for path in targets:
        text = path.read_text(encoding="utf-8", errors="ignore")
        for old in ("設定→基本→", "設定→機能→",
                    "設定→外観→", "設定→ビューア"):
            assert old not in text, f"{path.name}: {old}"


def test_search_matches_item_text_not_only_page_name():
    src = _dialog_src()
    # ページ内文言を検索語として集め、複数語ANDで当てる
    assert "_page_keywords" in src
    assert "findChildren(QWidget)" in src
    assert "all(term in haystack for term in terms)" in src
    # 表示中ページが消えたら最初の一致へ移る
    assert "self.tree.setCurrentItem(first_match[1])" in src


def test_dependent_controls_disabled_with_reason():
    src = _dialog_src()
    assert "_sync_gif_thumb_limit" in src
    assert "GIFサムネイルの再生がオフのため効きません" in src
    assert "_sync_board_hover" in src
    assert "固定表示中は左端ホバーで開閉しません" in src
