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
    # 全角／半角は吸収する（IME の全角入力で0件にならない）
    assert simple_match("ＶＩＰ", "ニュース速報VIP")
    assert simple_match("ｶﾀｶﾅ", "カタカナ板")
    assert simple_match("カタカナ", "ｶﾀｶﾅ板")
    assert simple_match("１２３", "123板")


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
    # 対象は項目の Favorite 実体で決める（絞り込みでずれない）。
    # 現在項目へのフォールバックはしない（Esc で選択を外した
    # 直後の Delete で外した項目が対象に復活しない）
    assert "self.favorites.existing(favs)" in leftpane
    assert "items = [current]" not in leftpane
    # 追加経路は全て保存失敗ロールバック付きの共通経路を通る
    for name in ("contextmenus.py", "inputops.py", "threadops.py"):
        assert "_add_favorite_safely" in _src(name), name
        assert "favorites.save" not in _src(name), name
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


def test_favorites_duplicate_rows_delete_by_count(tmp_path):
    # favorites.json に同一項目が重複している場合、両行を
    # 選択して消したら両方消える（1件残って復活に見えない）
    dup = Favorite("board", "板A", "https://example.com/a/")
    other = Favorite("board", "板B", "https://example.com/b/")
    favs = Favorites(items=[dup, Favorite("board", "板A",
                                           "https://example.com/a/"),
                            other])
    assert len(favs.existing([dup, dup])) == 2
    # 実在する件数を超えた分・実在しない分は対象にしない
    assert len(favs.existing([dup, dup, dup])) == 2
    removed = favs.remove_many([dup, dup])
    assert len(removed) == 2
    assert favs.items == [other]
    path = tmp_path / "favorites.json"
    favs.save(path)
    assert [f.name for f in Favorites.load(path).items] == ["板B"]


def test_left_pane_audit_guards_wired():
    leftpane = _src("leftpane.py")
    inputops = _src("inputops.py")
    viewops = _src("viewops.py")
    # 折りたたみ配下・絞り込みで隠れた項目を Enter/Delete/
    # 右クリックの対象にしない
    assert "_item_effectively_hidden" in leftpane
    assert "_item_effectively_hidden" in inputops
    # 板一覧側も Esc で検索クリア／選択解除（お気に入りと対称）
    board_keys = inputops[inputops.index("if obj is self.board_tree:"):]
    assert "Qt.Key.Key_Escape" in board_keys
    assert '_clear_left_search("board")' in board_keys
    # 修飾キー付き Enter/↓/Delete は固定キーで奪わない
    # （Ctrl+Enter=URLジャンプ、Ctrl+↓=次のレス）
    assert "plain = not event.modifiers()" in inputops
    # 検索窓から ↓・Enter で移った行は選択も付ける
    # （現在項目だけだと見た目と Delete 対象がずれる）
    assert "target.setSelected(True)" in inputops
    # お気に入り一覧の作り直しで選択・現在項目を保持する
    assert "selected = [it.data(0, 0x0100)" in viewops
    # Ctrl+F は左タブバーにフォーカスがあっても左検索へ行く
    assert "left_tabs.tabBar()" in viewops
