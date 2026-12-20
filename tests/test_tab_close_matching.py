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
