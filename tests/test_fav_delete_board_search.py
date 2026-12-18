"""お気に入り削除と板一覧／お気に入り検索窓のテスト。

削除できない真因は経路そのものが無かったこと（fav_tree に
右クリックメニューも Delete キーも無く、Favorites.remove は
未使用だった）。検索は単純な部分一致のみ。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.favorites import Favorite, Favorites
from openjane.leftsearch import (board_matches, favorite_matches,
                                 simple_match)
from openjane.model import Board

ROOT = Path(__file__).resolve().parents[1]


def _src(name):
    return (ROOT / "src" / "openjane" / name).read_text(encoding="utf-8")


def test_simple_match_is_plain_substring():
    assert simple_match("", "何でも")
    assert simple_match("  ", "何でも")
    assert simple_match("vip", "ニュース速報VIP")
    assert simple_match("VIP", "news4vip")
    assert simple_match("速報", "ニュース速報VIP")
    assert not simple_match("vip", "なんでも実況J")
    # 正規表現として解釈しない（. はそのままの文字）
    assert not simple_match("n.ws", "news")
    assert simple_match("n.ws", "n.ws板")


def test_board_and_favorite_match_fields():
    board = Board(name="ニュース速報VIP",
                  url="https://hayabusa9.5ch.io/news4vip/",
                  category="実況・ネタ系")
    assert board_matches("速報", board)
    assert board_matches("NEWS4VIP", board)  # URLでも当たる
    assert board_matches("実況", board)  # カテゴリでも当たる
    assert not board_matches("野球", board)
    fav = Favorite("thread", "テストスレ",
                   "https://hayabusa9.5ch.io/news4vip/", "1700000000")
    assert favorite_matches("テスト", fav)
    assert favorite_matches("1700000000", fav)
    assert not favorite_matches("野球", fav)


def test_favorites_remove_and_atomic_save(tmp_path):
    favs = Favorites()
    favs.add_board("板A", "https://example.com/a/")
    favs.add_thread("スレB", "https://example.com/a/", "1700000000")
    path = tmp_path / "favorites.json"
    favs.save(path)
    assert not (tmp_path / "favorites.json.tmp").exists()
    loaded = Favorites.load(path)
    assert loaded.remove(loaded.items[0]) is True
    # 既に無いものは False（別の項目を消さない）
    assert loaded.remove(Favorite("board", "無い板",
                                  "https://example.com/x/")) is False
    loaded.save(path)
    # 再起動（再読込）でも削除した分は復活しない
    again = Favorites.load(path)
    assert [f.name for f in again.items] == ["スレB"]


def test_favorite_delete_paths_wired():
    contextmenus = _src("contextmenus.py")
    # 右クリックメニューが fav_tree に付いている
    assert "self.fav_tree.setContextMenuPolicy" in contextmenus
    assert "self.fav_tree.customContextMenuRequested.connect" \
        in contextmenus
    assert "self._fav_tree_menu" in contextmenus
    inputops = _src("inputops.py")
    # Delete キーも同じ削除経路
    fav_keys = inputops[inputops.index('obj is getattr(self, "fav_tree"'):]
    assert "Qt.Key.Key_Delete" in fav_keys
    assert "self.delete_selected_favorites()" in fav_keys
    leftpane = _src("leftpane.py")
    # 確認は既定「いいえ」、保存失敗時は戻して理由表示、
    # 対象なしでも理由表示（無言の無反応にしない）
    assert "QMessageBox.StandardButton.No" in leftpane
    assert "削除するお気に入りを選択してください" in leftpane
    assert "保存失敗" in leftpane
    assert "self.favorites.items = original" in leftpane
    # 対象は項目の Favorite 実体で決める（絞り込みでずれない）
    assert "data not in favs" in leftpane
    assert "f in self.favorites.items" in leftpane
    # 右クリック・Shift/Ctrl 選択では開かない（削除対象を選べる）
    assert "Qt.MouseButton.RightButton" in leftpane
    assert "ShiftModifier" in leftpane
    app = _src("app.py")
    assert "self.fav_tree.itemClicked.connect(" \
        "self._on_left_tree_clicked)" in app
    assert "ExtendedSelection" in app


def test_board_and_fav_search_wired():
    app = _src("app.py")
    # 表示名は実態通り（板一覧／お気に入りそれぞれ）
    assert '"板一覧を検索（部分一致）"' in app
    assert '"お気に入りを検索（部分一致）"' in app
    assert "self.apply_board_search" in app
    assert "self.apply_fav_search" in app
    leftpane = _src("leftpane.py")
    # クリア手段（×ボタン＋Esc）と件数表示
    assert "setClearButtonEnabled(True)" in leftpane
    assert 'f"{visible}/{total}件"' in leftpane
    # カテゴリ名が当たれば配下全部、検索中は展開、クリアで復元
    assert "cat_match or board_matches" in leftpane
    assert "_board_search_saved" in leftpane
    # 隠れた現在項目・選択を残さない（Delete の誤爆防止）
    assert "_fix_hidden_current" in leftpane
    # 作り直し（板一覧更新・外部板・お気に入り追加/削除）でも
    # 絞り込みを当て直す
    assert "apply_board_search" in _src("boardops.py")
    viewops = _src("viewops.py")
    assert "apply_fav_search" in viewops
    assert "apply_board_search" in viewops
    # 検索窓の Esc／↓・Enter と Ctrl+F でのフォーカス
    inputops = _src("inputops.py")
    assert "_clear_left_search" in inputops
    assert "検索に一致する項目がありません" in inputops
    assert "board_search_edit" in viewops
