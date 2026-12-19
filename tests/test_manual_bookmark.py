"""手動「ここまで読んだ」しおりのテスト。"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BOARD = "https://e.5ch.io/test/"
DAT = "1700000000"


def _src(name: str) -> str:
    return (ROOT / "src" / "openjane" / name).read_text(
        encoding="utf-8")


def test_effective_bookmark_manual_wins():
    from openjane.readstate import effective_bookmark
    # 手動が既読位置の自動しおりより優先
    assert effective_bookmark(30, 80, 100) == 30
    # 最後のレスの後でも出す
    assert effective_bookmark(100, 80, 100) == 100
    # レスが減ったら最後のレスの後へ寄せる（保存値は変えない）
    assert effective_bookmark(150, 80, 100) == 100
    # 手動なしは従来の自動しおり（新着があるときだけ）
    assert effective_bookmark(None, 80, 100) == 80
    assert effective_bookmark(None, 100, 100) is None
    assert effective_bookmark(None, 0, 100) is None
    # レス無し・壊れた手動値は出さない／自動へ落とす
    assert effective_bookmark(30, 80, 0) is None
    assert effective_bookmark(0, 80, 100) == 80
    assert effective_bookmark(True, 80, 100) == 80
    assert effective_bookmark("30", 80, 100) == 80


def test_bookmark_persist_and_preserve(tmp_path):
    from openjane.readstate import ReadState
    state = ReadState()
    assert state.bookmark(BOARD, DAT) is None
    assert state.set_bookmark(BOARD, DAT, 30)
    assert not state.set_bookmark(BOARD, DAT, 30)  # 同じ値は無変更
    assert state.bookmark(BOARD, DAT) == 30
    # 既読を進めても・閲覧位置を記録しても消えない
    state.mark_read(BOARD, DAT, 100)
    assert state.bookmark(BOARD, DAT) == 30
    assert state.read_count(BOARD, DAT) == 100
    state.set_position(BOARD, DAT, 55)
    assert state.bookmark(BOARD, DAT) == 30
    # 移動と再起動保持
    assert state.set_bookmark(BOARD, DAT, 42)
    path = tmp_path / "readstate.json"
    state.save(path)
    loaded = ReadState.load(path)
    assert loaded.bookmark(BOARD, DAT) == 42
    assert loaded.read_count(BOARD, DAT) == 100
    # 解除しても既読・閲覧位置は残る
    assert loaded.set_bookmark(BOARD, DAT, None)
    assert loaded.bookmark(BOARD, DAT) is None
    assert loaded.read_count(BOARD, DAT) == 100
    assert loaded.position(BOARD, DAT)["number"] == 55
    assert not loaded.set_bookmark(BOARD, DAT, None)


def test_bookmark_only_entry_and_clear(tmp_path):
    from openjane.readstate import ReadState
    state = ReadState()
    # 既読なしでもしおりだけ持てる
    assert state.set_bookmark(BOARD, DAT, 5)
    assert state.read_count(BOARD, DAT) == 0
    # 解除したら幽霊エントリを残さない
    assert state.set_bookmark(BOARD, DAT, None)
    assert state.entries == {}
    # 未読として閉じる・ログ削除（clear_read）で一緒に消える
    state.mark_read(BOARD, DAT, 50)
    state.set_bookmark(BOARD, DAT, 20)
    state.clear_read(BOARD, DAT)
    assert state.bookmark(BOARD, DAT) is None
    assert state.entries == {}
    # 板URL・datが無ければ付けない
    assert not state.set_bookmark("", DAT, 5)
    assert not state.set_bookmark(BOARD, "", 5)
    assert not state.set_bookmark(BOARD, DAT, 0)
    assert not state.set_bookmark(BOARD, DAT, True)


def test_bookmark_load_sanitizes(tmp_path):
    from openjane.readstate import ReadState
    path = tmp_path / "readstate.json"
    path.write_text(json.dumps({
        f"{BOARD}|1": {"read": 10, "bookmark": 7},
        f"{BOARD}|2": {"read": 10, "bookmark": "7"},
        f"{BOARD}|3": {"read": 10, "bookmark": -1},
        f"{BOARD}|4": {"read": 10, "bookmark": True},
    }), encoding="utf-8")
    loaded = ReadState.load(path)
    assert loaded.bookmark(BOARD, "1") == 7
    assert loaded.bookmark(BOARD, "2") is None
    assert loaded.bookmark(BOARD, "3") is None
    assert loaded.bookmark(BOARD, "4") is None


def test_bookmark_render_and_menu_wiring():
    threadops = _src("threadops.py")
    # 描画は手動優先の effective_bookmark 経由
    assert "effective_bookmark(" in threadops
    assert "manual_bookmark" in threadops
    contextmenus = _src("contextmenus.py")
    # レス番／アンカー右クリック（ポップアップ共通経路）に
    # 設定・移動・解除があり、捕捉値は triggered(bool) で
    # 上書きされない形（_checked=False 先頭）
    assert "の後にしおり（ここまで読んだ）" in contextmenus
    assert "しおりを解除" in contextmenus
    assert "lambda _checked=False, n=number, t=thread:" in contextmenus
    assert "self.set_manual_bookmark(t, n)" in contextmenus
    assert "self.set_manual_bookmark(t, None)" in contextmenus
    # 保存失敗でメモリを戻し、全タブ再描画で反映する
    assert "しおりを保存できませんでした" in contextmenus
    assert "_rerender_all_tabs()" in contextmenus
    # ログ検索結果では理由付きで無効
    assert "ログ検索結果では付けられません" in contextmenus
