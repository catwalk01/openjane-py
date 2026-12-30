"""書き込み不可／新着なしタブの一括クローズの回帰テスト。"""

from pathlib import Path
from types import SimpleNamespace

from openjane.tabclose import has_no_new, is_write_ng, thread_is_write_ng

ROOT = Path(__file__).resolve().parents[1]


def _src(name: str) -> str:
    return (ROOT / "src" / "openjane" / name).read_text(
        encoding="utf-8")


def test_write_ng_judgement():
    assert is_write_ng(True, "", 10)
    assert is_write_ng(False, "DAT落ちスレッド", 10)
    assert is_write_ng(False, "", 1000)
    assert not is_write_ng(False, "", 999)
    assert not is_write_ng(False, "取得に失敗しました", 10)
    thread = SimpleNamespace(dat_dropped=False, notice="",
                             res_count=3, res_list=[object()] * 1000)
    assert thread_is_write_ng(thread)


def test_no_new_judgement():
    assert has_no_new(read=10, fetched=10, total=10)
    assert has_no_new(read=12, fetched=10, total=10)
    # 未読あり
    assert not has_no_new(read=9, fetched=10, total=10)
    # 未取得は有無不明なので対象外
    assert not has_no_new(read=0, fetched=0, total=10)
    assert not has_no_new(read=0, fetched=10, total=10)
    # subject既知数が先行＝未取得の新着あり
    assert not has_no_new(read=10, fetched=10, total=15)


def test_wiring_and_adjacent_paths():
    ctx = _src("contextmenus.py")
    body = ctx.split("def _close_tabs_matching")[1] \
        .split("def check_all_tabs_new")[0]
    # 分割両側が対象、分離は対象外で件数表示
    assert "thread_tabs_b" in body
    assert "分離ウィンドウの{detached}件は対象外です" in body
    # ロック・更新中は残して件数表示、対象なしは理由表示
    assert "locked_views" in body
    assert "_refreshing_threads" in body
    assert "はありません" in body
    # close_tab 経由（最近閉じた履歴・セッション保存）＋最後に保存予約
    assert "self.close_tab(i, group)" in body
    assert "_schedule_session_save()" in body
    # 右クリック「複数のタブを閉じる」配下
    assert "書き込み不可（DAT落ち）のタブを閉じる" in ctx
    assert "新着なしのタブを閉じる" in ctx
    # メインメニュー・keyconf・ジェスチャ登録（既定未割り当て）
    menus = _src("menus.py")
    assert 'a["close_write_ng_tabs"]' in menus
    assert 'a["close_no_new_tabs"]' in menus
    keyconf = _src("keyconf.py")
    assert '"close_write_ng_tabs": ("",' in keyconf
    assert '"close_no_new_tabs": ("",' in keyconf
    # タブ色と共通判定（色と対象がずれない）
    assert "from .tabclose import is_write_ng" in _src("tabcolorops.py")
    sample = (ROOT / "sample" / "keyconf.ini").read_text(
        encoding="utf-8")
    assert "close_write_ng_tabs" in sample
    assert "close_no_new_tabs" in sample


def test_write_ng_res_limit_only_5ch():
    # 外部板（上限が1000でない）では1000超でも書き込み不可に
    # しない（>>Nへレス可否と一致）。DAT落ちはホストによらない
    assert is_write_ng(False, "", 1000, "https://hayabusa9.5ch.io/news/")
    assert not is_write_ng(False, "", 1500, "https://example.com/board/")
    assert is_write_ng(True, "", 1500, "https://example.com/board/")
    thread = SimpleNamespace(
        dat_dropped=False, notice="", res_count=1500, res_list=[],
        board_url="https://example.com/board/")
    assert not thread_is_write_ng(thread)
    # 既知総数（subject/巡回）が先行していればそちらで判定
    thread.board_url = "https://hayabusa9.5ch.io/news/"
    thread.res_count = 999
    assert thread_is_write_ng(thread, total=1000)


def test_close_matching_adjacent_paths():
    ctx = _src("contextmenus.py")
    body = ctx.split("def _close_tabs_matching")[1] \
        .split("def check_all_tabs_new")[0]
    # 既知総数は重複・subject・巡回・一覧の最大値
    assert "_board_thread_counts" in body
    assert "_fav_patrol_state" in body
    assert "board_threads" in body
    # local:// は対象外＋件数表示（戻せないため）
    assert "ログ検索結果の{local_excluded}件は対象外です" in body
    # 手動しおり未到達・板/巡回更新中は新着なしで閉じない
    assert "bookmark" in body
    assert "_loading_boards" in body
    assert "_fav_patrol_checking" in body
    # 現在タブの閲覧位置を最後に記録し直す／保存失敗で止まらない
    assert "current_anchor" in body
    assert "except OSError" in body
    # subject更新は重複タブ全枚へ当てる
    boardops = _src("boardops.py")
    assert "open_by_dat.setdefault" in boardops
    # タブ色も board_url 付きで共通判定
    assert 'getattr(thread, "board_url", "")' in _src("tabcolorops.py")


def test_extract_tab_not_closed_by_bulk_or_duplicate():
    ctx = _src("contextmenus.py")
    # 重複判定は抽出状態まで含める（元タブと抽出タブは別ビュー）
    dup = ctx.split("def close_duplicate_tabs")[1] \
        .split("def close_write_ng_tabs")[0]
    assert "_view_extract_state" in dup
    assert "_view_ref_tree_state" in dup
    assert "thread.dat_name," in dup
    assert "state, ref_state" in dup
    # 一括クローズは抽出タブを対象外にして件数を知らせる
    body = ctx.split("def _close_tabs_matching")[1] \
        .split("def check_all_tabs_new")[0]
    assert "別タブ抽出・返信ツリーの{extract_excluded}件は対象外です" in body
    assert "not is_extract(id(view))" in body


def test_duplicate_close_refreshing_and_failure_paths():
    ctx = _src("contextmenus.py")
    dup = ctx.split("def close_duplicate_tabs")[1] \
        .split("def close_write_ng_tabs")[0]
    # 取得中タブは閉じない（取得完了の描画で復活するため）
    assert "_refreshing_threads" in dup
    assert "更新中の{busy}件は残しています" in dup
    # 履歴保存失敗で途中中断しない／分離の重複も知らせる
    assert "except OSError" in dup
    assert "分離ウィンドウの重複{detached_dup}件は対象外です" in dup
    # 操作対象グループが反対側へ跳んだら戻す（一括側も）
    assert "prev_active" in dup
    body = ctx.split("def _close_tabs_matching")[1] \
        .split("def check_all_tabs_new")[0]
    assert "prev_active" in body
    # 抽出タブの位置を元スレの閲覧位置にしない
    assert "not is_extract(id(view))" in body
    # 履歴保存失敗時はメモリ上の履歴も巻き戻す
    threadops = _src("threadops.py")
    assert "prev_entries" in threadops
    assert "self.recent_closed.entries = prev_entries" in threadops


def test_no_new_lazy_tab_with_known_total():
    # 起動時復元の遅延タブ（本文未読込 fetched=0）でも、
    # 既知総数に既読が追いついていれば新着なし
    assert has_no_new(read=100, fetched=0, total=100)
    assert has_no_new(read=100, fetched=0, total=90)
    # 既知総数が無ければ有無不明で対象外
    assert not has_no_new(read=100, fetched=0, total=0)
    # 既知総数が既読より多ければ未取得の新着あり
    assert not has_no_new(read=100, fetched=0, total=101)
    assert not has_no_new(read=0, fetched=0, total=100)


def test_close_matching_freshness_and_reasons():
    ctx = _src("contextmenus.py")
    body = ctx.split("def _close_tabs_matching")[1] \
        .split("def check_all_tabs_new")[0]
    # 重複タブの取得済み分・表記ゆれ吸収で判定する
    assert "def fetched_count" in body
    assert "thread_identity" in body
    # dat取得成功より古いsubject/巡回材料は使わない
    assert "fetched_at" in body
    assert "_board_thread_counts_at" in body
    # 巡回 gone は書き込み不可（遅延タブのDAT落ち）
    assert 'entry.status == "gone"' in body
    # 残る理由（判定材料なし／しおり）を件数で知らせる
    assert "未読込で新着の有無が分からない" in body
    assert "手動しおり未到達の" in body
    # 取得成功時刻の記録経路
    assert "thread.fetched_at = _time.time()" in _src("threadops.py")
    assert "_board_thread_counts_at" in _src("boardops.py")
