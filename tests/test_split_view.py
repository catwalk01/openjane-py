"""スレ分割（左右/上下/重ねて）の回帰テスト。

窓メニューの「重ねて／左右に並べて／上下に並べて」は以前
別ウィンドウが無いと理由表示だけで何も起きなかった。
タブ表示中は分割ビュー／分割解除として効くことを固定する。
"""
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src" / "openjane"


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def test_arrange_windows_falls_back_to_split_in_tab_mode():
    body = _src("windowops.py")
    arrange = body[body.index("def arrange_windows"):]
    # 別ウィンドウが無ければタブの分割/重ね表示へ寄せる
    assert 'if mode == "cascade":' in arrange
    assert "self.unsplit_view()" in arrange
    assert "self.split_view(Qt.Orientation.Horizontal)" in arrange
    assert "self.split_view(Qt.Orientation.Vertical)" in arrange
    # メニュー/キー/ジェスチャは同じアクション経由
    menus = _src("menus.py")
    for name in ('"cascade"', '"tile_h"', '"tile_v"',
                 '"split_h"', '"split_v"', '"unsplit"'):
        assert name in menus


def test_split_shows_review_and_recovers_collapsed_side():
    body = _src("windowops.py")
    split = body[body.index("def split_view"):
                 body.index("def unsplit_view")]
    # 2ペインで一覧側表示中でもスレビューを出してから分割する
    assert 'self.show_pane_right_side("review")' in split
    # 片側が潰れたまま向きだけ変わる状態を均す
    assert "self._balance_splitter()" in split
    assert "min(sizes) < 80" in body
    # セッション復元（move_current=False）ではペインを動かさない
    assert "if move_current:" in split


def test_unsplit_and_context_menu_paths():
    body = _src("windowops.py")
    unsplit = body[body.index("def unsplit_view"):
                   body.index("def move_tab_other")]
    # 未分割で無言の無反応にしない
    assert "分割されていません" in unsplit
    assert 'self.show_pane_right_side("review")' in unsplit
    # スレタブ右クリックからも左右/上下/解除できる
    menus = _src("contextmenus.py")
    assert 'addMenu("分割表示")' in menus
    assert '"左右に分割"' in menus
    assert '"上下に分割"' in menus
    assert '"分割を解除（重ねて表示）"' in menus
    assert "move_view=True" in menus
