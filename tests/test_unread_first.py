"""取得済み新着スレの上位表示の回帰テスト。

純粋ロジックは直接、GUI配線は既存テストと同じくソース検査で確認する
（このVMはlibEGLなしでGUI起動不可）。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.config import Settings
from openjane.list_order import has_fetched_unread, unread_first_order

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def test_has_fetched_unread():
    assert has_fetched_unread(10, 15) is True   # 取得済み・新着あり
    assert has_fetched_unread(15, 15) is False  # 取得済み・新着なし
    assert has_fetched_unread(0, 15) is False   # 未取得は数えない
    assert has_fetched_unread(0, 0) is False
    assert has_fetched_unread(10, 0) is False   # レス数不明


def test_unread_first_order_is_stable_partition():
    # 現在のソート順を各グループ内で保つ（副キーとして効く）
    assert unread_first_order(
        [False, True, False, True, False]) == [1, 3, 0, 2, 4]
    assert unread_first_order([True, True]) == [0, 1]
    assert unread_first_order([False, False]) == [0, 1]
    assert unread_first_order([]) == []


def test_setting_default_off_and_roundtrip(tmp_path):
    assert Settings().unread_first is False
    path = tmp_path / "config.json"
    Settings(unread_first=True).save(path)
    assert Settings.load(path).unread_first is True
    # 手編集で壊れた値は既定（オフ）へ寄せる
    path.write_text(json.dumps({"unread_first": "yes"}),
                    encoding="utf-8")
    assert Settings.load(path).unread_first is False


def test_menu_toggle_wiring():
    menus = _src("menus.py")
    assert '"取得済み新着スレを上位に並べる"' in menus
    assert "self.unread_first_action.setCheckable(True)" in menus
    assert "self.unread_first_action.setChecked(" \
        "self.settings.unread_first)" in menus
    assert "lambda on: self.set_unread_first(on)" in menus


def test_apply_after_sort_and_fill():
    boardops = _src("boardops.py")
    after = boardops[boardops.index("def _after_thread_sort"):]
    after = after[:after.index("def _apply_unread_first")]
    # 見出しクリック/Sキーのソート後に分割し、絞り込み・選択復元へ続く
    assert "self._apply_unread_first()" in after
    assert after.index("self._apply_unread_first()") < \
        after.index("self._filter_thread_list")
    fill = boardops[boardops.index("def _fill_thread_table"):]
    fill = fill[:fill.index("def _note_server_date")]
    # 再読み込み・板切替でも、ソート有効化の後に分割する
    assert fill.index("self.thread_table.setSortingEnabled(True)") < \
        fill.index("self._apply_unread_first()")
    # 新着判定は既存の read/unread 計算と同じ材料を使う
    # 過去ログ行だけ新着判定から外す
    assert "fetched_unread = not past and has_fetched_unread(" in fill
    assert "UserRole + 3" in fill


def test_apply_does_not_resort_away_partition():
    boardops = _src("boardops.py")
    body = boardops[boardops.index("def _apply_unread_first"):]
    body = body[:body.index("def set_unread_first")]
    # 設定オフ時は現行の並びを変えない
    assert 'getattr(self.settings, "unread_first", False)' in body
    # 既に分割済みなら何もしない（選択を壊さない）
    assert "if order == list(range(len(past_flags))):" in body
    # setSortingEnabled(True) の即時再ソートで分割が打ち消されないよう
    # インジケータを -1 に退避し、信号も止める
    assert "QSignalBlocker(header)" in body
    assert "header.setSortIndicator(-1, sort_order)" in body
    assert "header.setSortIndicator(section, sort_order)" in body
    # 隠れた行の状態も行と一緒に運ぶ（絞り込みと食い違わない）
    assert "table.isRowHidden(row)" in body
    assert "table.setRowHidden(new_row, hidden)" in body


def test_indicator_shelved_before_moving_rows():
    # 行移動の途中で例外が出ても、finally の再有効化が半端に
    # 移動した行を再ソートしないよう、退避は takeItem より前
    boardops = _src("boardops.py")
    body = boardops[boardops.index("def _apply_unread_first"):]
    body = body[:body.index("def set_unread_first")]
    assert body.index("header.setSortIndicator(-1, sort_order)") < \
        body.index("table.takeItem(row, col)")
    assert body.index("table.setSortingEnabled(False)") < \
        body.index("table.takeItem(row, col)")


def test_read_change_syncs_list_row():
    # 既読が変わる全経路で一覧行を同期する（読み終わったスレが
    # 上位グループに残らない・未読に戻したら外れる）
    app = _src("threadops.py")
    on_dat = app[app.index("def on_dat"):]
    on_dat = on_dat[:on_dat.index("def _fetch_kako")]
    assert on_dat.index("self.read_state.mark_read(") < \
        on_dat.index("self._sync_thread_list_row(thread)")
    # 過去ログ取得でも既読を記録して同期する
    on_kako = app[app.index("def on_kako"):]
    on_kako = on_kako[:on_kako.index("def render_current_thread")]
    assert "self.read_state.mark_read(" in on_kako
    assert "self._sync_thread_list_row(thread)" in on_kako
    ctx = _src("contextmenus.py")
    close_unread = ctx[ctx.index("def _close_tab_unread"):]
    close_unread = close_unread[:close_unread.index(
        "def _close_other_thread_tabs")]
    # mark_read(0) は巻き戻らないため専用の clear_read で消す
    assert "clear_read(thread.board_url" in close_unread
    assert "self._sync_thread_list_row(thread)" in close_unread


def test_sync_row_repartitions_without_scrolling():
    boardops = _src("boardops.py")
    body = boardops[boardops.index("def _sync_thread_list_row"):]
    body = body[:body.index("def _fill_thread_table")]
    # 板URL/キーなし（ログ一覧等）と一覧に居ないスレは何もしない
    assert "not thread.board_url or not thread.dat_name" in body
    assert "if not rows:" in body
    # 取得・新着・判定を当て直す（判定は fill と同じ材料）
    assert "has_fetched_unread(read, res_count)" in body
    assert "Qt.ItemDataRole.UserRole + 3" in body
    # オフのときは並びを変えない
    off = body.index(
        'if not getattr(self.settings, "unread_first", False):')
    assert off < body.index("table.sortItems(section, sort_order)")
    # ソートだけの並びに戻してから分割し直し、絞り込み・行色・
    # 選択を当て直す。一覧は勝手にスクロールさせない
    assert body.index("table.sortItems(section, sort_order)") < \
        body.index("self._apply_unread_first()")
    assert "self._filter_thread_list(search.currentText())" in body
    assert "scroll=False" in body
    restore = boardops[boardops.index("def _restore_thread_selections"):]
    restore = restore[:restore.index("def _restore_thread_selection(")]
    assert "scroll: bool = False" in restore
    assert "if item is not None and scroll:" in restore


def test_toggle_saves_and_restores_selection_and_colors():
    boardops = _src("boardops.py")
    body = boardops[boardops.index("def set_unread_first"):]
    body = body[:body.index("def _fill_thread_table")]
    assert "self.settings.unread_first = bool(on)" in body
    assert 'self.settings.save(self.config_dir / "config.json")' in body
    # オフに戻したら現在のソートだけの並びへ戻す
    assert "self.thread_table.sortItems(" in body
    # 絞り込み・行色偶奇・選択保持を当て直す
    assert "self._filter_thread_list(search.currentText())" in body
    assert "self._refresh_thread_row_colors()" in body
    assert "self._restore_thread_selections(" in body


def test_no_scroll_jump_to_selection():
    # 再読み込み・ソート・新着上位適用・絞り込みで、水色の
    # 選択行へ表示が飛ばず、見ていた位置が保たれる
    boardops = _src("boardops.py")
    assert "def _thread_list_scroll" in boardops
    assert "def _restore_thread_list_scroll" in boardops
    restore = boardops[boardops.index("def _restore_thread_selections"):]
    restore = restore[:restore.index("def _restore_thread_selection(")]
    # 既定は選択行へスクロールしない。現在行へ寄せた分も戻す
    assert "scroll: bool = False" in restore
    assert "self._restore_thread_list_scroll(pos)" in restore
    # 全経路が scroll=False で選択を戻し、位置も復元する
    assert boardops.count("scroll=False") >= 5
    after = boardops[boardops.index("def _after_thread_sort"):]
    after = after[:after.index("def _apply_unread_first")]
    assert "self._restore_thread_list_scroll(pos)" in after
    # ソート前に位置を覚える（見出しクリック・Sキー共通）
    remember = boardops[boardops.index(
        "def _remember_thread_selection"):]
    remember = remember[:remember.index("def _find_thread_row")]
    assert "self._thread_list_scroll()" in remember
    fill = boardops[boardops.index("def _fill_thread_table"):]
    fill = fill[:fill.index("def _note_server_date")]
    assert "preserve_scroll: bool = True" in fill
    assert "self._restore_thread_list_scroll(pos)" in fill
    # 板切替では先頭、同じ板の再読み込みでは位置保持
    show = boardops[boardops.index("def _show_subject"):]
    show = show[:show.index("def _thread_list_scroll")]
    assert "preserve_scroll=same_board" in show
    app = _src("app.py") + _src("pastlog.py")  # ログ一覧は pastlog
    assert app.count("preserve_scroll=False") >= 2  # お気に入り/ログ
    filt = boardops[boardops.index("def _filter_thread_list"):]
    assert "self._restore_thread_list_scroll(pos)" in filt


def test_fetched_unread_emphasis():
    # ChMate式: 取得済み新着ありはタイトル太字＋新着列アクセント色。
    # 行背景・絞り込みハイライトは従来通り優先される
    boardops = _src("boardops.py")
    body = boardops[boardops.index(
        "def _refresh_thread_row_colors"):]
    body = body[:body.index("def _filter_thread_list")]
    assert "Qt.ItemDataRole.UserRole + 3" in body
    # 太字は新着（タイトル・新着列）と勢い着色で共通処理
    assert "momentum_hot if col == COL_MOMENTUM" in body
    assert "else fetched_unread" in body
    assert "if fetched_unread and col == 4:" in body
    assert "fg = unread_fg" in body
    # ダーク/ライトで読める色に切り替える
    assert "#ff8a80" in body and "#c62828" in body
    # 絞り込みハイライトが新着色より優先（if 側にある）
    assert body.index("QColor(filter_bg)") < \
        body.index("fg = unread_fg")
    # 文字サイズ変更でも太字が表フォントに追随する
    viewops = _src("viewops.py")
    apply_fonts = viewops[viewops.index("def apply_font_sizes"):]
    apply_fonts = apply_fonts[:apply_fonts.index(
        "def change_thread_font")]
    assert "_refresh_thread_row_colors" in apply_fonts
