"""お気に入り巡回（更新チェック）のテスト。

subject のレス数と既読数の比較だけで新着を判定し、dat は
取得しない。新着数は保存せず総レス数−既読数で都度計算する
ので、開いて既読が進めばマークが消える。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.favorites import Favorite
from openjane.favpatrol import (FavPatrolEntry, FavPatrolStore,
                                error_entries, evaluate_board,
                                group_by_board, label_for,
                                next_new_favorite, summarize,
                                thread_favorites, tooltip_for)
from openjane.model import SubjectEntry

ROOT = Path(__file__).resolve().parents[1]


def _src(name):
    return (ROOT / "src" / "openjane" / name).read_text(
        encoding="utf-8")


def _fav(name="スレA", url="https://h.example/board/",
         dat="1700000000"):
    return Favorite("thread", name, url, dat)


def test_targets_dedup_and_group_by_board():
    favs = [_fav(), _fav(),  # 同じスレの重複登録は1回だけ
            _fav("スレB", dat="1700000001"),
            _fav("スレC", url="https://h.example/other/",
                 dat="1700000002"),
            Favorite("board", "板", "https://h.example/board/"),
            Favorite("thread", "dat無し", "https://h.example/board/")]
    targets = thread_favorites(favs)
    assert [f.name for f in targets] == ["スレA", "スレB", "スレC"]
    groups = group_by_board(targets)
    assert {url: len(v) for url, v in groups.items()} == {
        "https://h.example/board/": 2,
        "https://h.example/other/": 1}


def test_evaluate_new_gone_and_label():
    favs = [_fav(), _fav("スレB", dat="1700000001")]
    entries = evaluate_board(
        favs, [SubjectEntry("1700000000", "スレA", 120)], now=1000)
    a = entries[("https://h.example/board/", "1700000000")]
    b = entries[("https://h.example/board/", "1700000001")]
    assert (a.total, a.status) == (120, "ok")
    assert b.status == "gone"  # subjectに無い＝DAT落ち等
    # 新着数は総レス数−既読数。既読が進めばマークは消える
    assert label_for(favs[0], a, 100) == "●新着20 ★ スレA"
    assert label_for(favs[0], a, 120) == "★ スレA"
    assert label_for(favs[0], a, 130) == "★ スレA"  # あぼーんで減っても
    assert label_for(favs[1], b, 0) == "⚠一覧に無し ★ スレB"
    assert label_for(favs[0], None, 0) == "★ スレA"
    assert label_for(favs[0], a, 100, checking=True) == "⟳ ★ スレA"
    board = Favorite("board", "板", "https://h.example/board/")
    assert label_for(board, a, 0) == "板"
    assert "新着20" in tooltip_for(favs[0], a, 100)
    assert "巡回未確認" in tooltip_for(favs[0], None, 0)


def test_error_keeps_previous_total():
    fav = _fav()
    prev = {("https://h.example/board/", "1700000000"):
            FavPatrolEntry(total=120, status="ok", checked_at=1)}
    entries = error_entries([fav], "接続失敗", prev, now=2000)
    entry = entries[("https://h.example/board/", "1700000000")]
    # 失敗で新着マークが消えたように見せない
    assert (entry.total, entry.status, entry.error) == (
        120, "error", "接続失敗")
    assert label_for(fav, entry, 100) == "●新着20 ★ スレA"
    assert label_for(fav, entry, 120) == "⚠取得失敗 ★ スレA"
    assert "接続失敗" in tooltip_for(fav, entry, 120)


def test_summarize_and_next_new_rotation():
    favs = [_fav(), _fav("スレB", dat="1700000001"),
            _fav("スレC", dat="1700000002")]
    entries = {
        ("https://h.example/board/", "1700000000"):
            FavPatrolEntry(total=10),
        ("https://h.example/board/", "1700000001"):
            FavPatrolEntry(total=5, status="gone"),
        ("https://h.example/board/", "1700000002"):
            FavPatrolEntry(total=30, status="error", error="x"),
    }
    reads = {("https://h.example/board/", "1700000000"): 10,
             ("https://h.example/board/", "1700000001"): 0,
             ("https://h.example/board/", "1700000002"): 25}
    summary = summarize(favs, entries, reads)
    assert summary == {"threads": 3, "new_threads": 1,
                       "new_res": 5, "gone": 1, "errors": 1}
    # 新着ありはスレCだけ。直前に開いたキーの次から循環する
    assert next_new_favorite(favs, entries, reads).name == "スレC"
    after = ("https://h.example/board/", "1700000002")
    assert next_new_favorite(
        favs, entries, reads, after_key=after).name == "スレC"
    reads[("https://h.example/board/", "1700000002")] = 30
    assert next_new_favorite(favs, entries, reads) is None


def test_store_roundtrip_sanitize_and_prune(tmp_path):
    store = FavPatrolStore(entries={
        ("https://h.example/board/", "1700000000"):
            FavPatrolEntry(total=120, status="ok", checked_at=123),
        ("https://h.example/board/", "1700000001"):
            FavPatrolEntry(total=0, status="gone", checked_at=124),
    })
    path = tmp_path / "favpatrol.json"
    store.save(path)
    assert not (tmp_path / "favpatrol.json.tmp").exists()
    loaded = FavPatrolStore.load(path)  # 再起動後もマークが残る
    entry = loaded.entries[("https://h.example/board/", "1700000000")]
    assert (entry.total, entry.status, entry.checked_at) == (
        120, "ok", 123)
    # 削除したお気に入りの状態は落とす（再登録で復活しない）
    assert loaded.prune([_fav()]) is True
    assert list(loaded.entries) == [
        ("https://h.example/board/", "1700000000")]
    assert loaded.prune([_fav()]) is False
    # 壊れたファイル・値でも落ちない
    path.write_text("{壊れた", encoding="utf-8")
    assert FavPatrolStore.load(path).entries == {}
    path.write_text(
        '{"https://h/b/|111": {"total": -5, "status": "謎",'
        ' "checked_at": "x", "error": 3}, "bad": {}}',
        encoding="utf-8")
    entry = FavPatrolStore.load(path).entries[("https://h/b/", "111")]
    assert (entry.total, entry.status, entry.checked_at,
            entry.error) == (0, "ok", 0, "")


def test_patrol_wiring():
    ops = _src("favpatrolops.py")
    # datは取らず subject だけ。並列は控えめに
    assert "subject_url" in ops
    assert "dat_url" not in ops
    assert "_MAX_PARALLEL_BOARDS = 3" in ops
    # キャンセル後に遅れた結果を反映しない世代管理
    assert "_fav_patrol_generation" in ops
    assert "cancel_favorites_check" in ops
    # 空subject（移転ページ）を gone と誤判定しない
    assert "subject.txt を解析できませんでした" in ops
    # 入口: メニュー／右クリック／keyconf・ジェスチャ
    menus = _src("menus.py")
    assert '"favorites_check": self.check_favorites_action' in menus
    assert 'fav_menu.addAction(a["favorites_check"])' in menus
    assert 'fav_menu.addAction(a["open_next_new_favorite"])' in menus
    leftpane = _src("leftpane.py")
    assert "お気に入り巡回（更新チェック）(&C)" in leftpane
    assert "_fav_patrol_prune" in leftpane  # 削除で状態も落とす
    from openjane.keyconf import DEFAULT_ACTIONS
    for name in ("favorites_check", "favorites_check_cancel",
                 "open_next_new_favorite"):
        assert DEFAULT_ACTIONS[name][0] == ""  # 既定未割り当て
    sample = (ROOT / "sample" / "keyconf.ini").read_text(
        encoding="utf-8")
    assert "favorites_check = お気に入り巡回" in sample
    # 一覧表示は巡回ラベル＋ツールチップ、新着は太字
    viewops = _src("viewops.py")
    assert "fav_patrol_label" in viewops
    assert "fav_patrol_tooltip" in viewops
    # 既読が進む／戻る経路でマークを追随させる
    assert _src("threadops.py").count(
        "_fav_patrol_note_read_changed") == 2
    assert "_fav_patrol_note_read_changed" in _src("contextmenus.py")
    # ミックスイン登録（app.pyは肥大化させない）
    assert "FavPatrolMixin" in _src("app.py")
