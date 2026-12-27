"""ジェスチャ＋確認非表示でログ削除が無反応にならない回帰テスト。

実機報告: 確認ダイアログ非表示＋マウスジェスチャ割り当てで
ログ削除しても無反応・タブも閉じない。GUIはこのVMで起動
できないため、純粋ロジック（同一スレ判定・方向列）と
配線（ジェスチャ面・例外時の理由表示）を固定する。
"""

from pathlib import Path

from openjane.keyconf import gesture_sequence
from openjane.logdeleteconfirm import thread_identity

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src/openjane"


def read(name):
    text = (SRC / name).read_text(encoding="utf-8")
    _extra = {'popupops.py': 'thumbnailops.py', 'contextmenus.py': 'logdeleteops.py', 'settings_dialog.py': 'settings_pages.py'}.get(name)
    return text + ((SRC / _extra).read_text(encoding="utf-8") if _extra else "")


def test_thread_identity_absorbs_url_and_dat_variants():
    a = thread_identity("https://hayabusa9.5ch.io/news4vip/",
                        "1234567890")
    b = thread_identity("http://HAYABUSA9.5ch.io/news4vip",
                        "1234567890.dat")
    assert a == b
    assert a[1] == "1234567890"
    # 別板・別スレは別キー
    assert thread_identity(
        "https://hayabusa9.5ch.io/news4vip/", "999") != a
    assert thread_identity(
        "https://hayabusa9.5ch.io/other/", "1234567890") != a


def test_gesture_editor_uses_runtime_threshold():
    # 編集画面で描けた短いジェスチャが実画面で別方向列に
    # ならないよう、閾値は実行時と共通
    dialog = read("gesture_dialog.py")
    assert "threshold=16" not in dialog
    assert "gesture_sequence(self.points)" in dialog
    # 24px未満の小さい軌跡は方向列にならない（右クリック扱い）
    assert gesture_sequence([(0, 0), (10, 0), (10, 10)]) == ""
    assert gesture_sequence([(0, 0), (60, 0), (60, 60)]) == "→↓"


def test_gesture_surfaces_include_fav_and_tab_bars():
    ops = read("inputops.py")
    # お気に入り・タブバー・多段バー空き領域もジェスチャ面
    assert '"fav"' in ops
    assert "_gesture_surface_context" in ops
    assert "list_blank" in ops  # 一覧空白部は対象なし理由表示
    assert "list_thread" in ops  # 描き始めの行へ束縛
    tabbar = read("tabbar.py")
    assert "on_gesture" in tabbar
    assert "_button_context_menu" in tabbar
    viewops = read("viewops.py")
    assert "board_multi_bar.on_gesture" in viewops
    assert "thread_multi_bar.on_gesture" in viewops
    assert "bar_b.on_gesture" in viewops


def test_delete_log_never_silent():
    ctx = read("contextmenus.py")
    # 例外でも理由表示＋crash.log（無反応にしない）
    assert "_delete_log_action_inner" in ctx
    assert "ログを削除できませんでした" in ctx
    # お気に入り面の対象解決と理由表示
    assert 'source == "fav"' in ctx
    assert "お気に入りスレが" in ctx
    # 候補フォルダ全部から消し、不存在も注記する
    assert "_log_delete_folders" in ctx
    assert "ログファイルは既にありませんでした" in ctx
    # タブ照合は正規化キー、閉じた数は実タブで数える
    assert "thread_identity(tab_thread.board_url" in ctx
    assert "still_open" in ctx
    # dat削除後の部分失敗でも最終表示へ進む
    assert "step_errors" in ctx
    # スレビュー右クリックにもログ削除入口
    view_menu = ctx.split("def thread_view_menu")[1]
    assert "このログ削除" in view_menu
    left = read("leftpane.py")
    assert "_delete_favorite_logs" in left
    assert "このログ削除" in left


def test_action_trigger_bool_not_passed_to_handlers():
    menus = read("menus.py")
    assert "lambda _checked=False, h=handler: h()" in menus
    # run_action の例外も理由表示
    assert "実行できませんでした" in menus


def test_delete_key_plain_only_and_selection_fallback():
    ops = read("inputops.py")
    body = ops.split("def _thread_table_key")[1]
    assert "_delete_selected_logs()" in body
    # 修飾キー付きDeleteは通常削除にしない
    assert "ShiftModifier" in body.split("Key_Delete")[1][:400]
