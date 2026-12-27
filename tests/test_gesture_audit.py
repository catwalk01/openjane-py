"""新アクション（ジェスチャ48件追加）の自己監査の回帰テスト。

GUIなしで確認できる範囲: 履歴パージの実ロジックと、
対象解決・空状態・確認経路の配線。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

ROOT = Path(__file__).resolve().parents[1] / "src" / "openjane"


def _src(name: str) -> str:
    text = (ROOT / name).read_text(encoding="utf-8")
    _extra = {'popupops.py': 'thumbnailops.py', 'contextmenus.py': 'logdeleteops.py', 'settings_dialog.py': 'settings_pages.py'}.get(name)
    return text + ((ROOT / _extra).read_text(encoding="utf-8") if _extra else "")


def test_recent_list_remove_only_target():
    from openjane.session import RecentList
    recent = RecentList()
    recent.add("https://h/board/", "111", "A")
    recent.add("https://h/board/", "222", "B")
    recent.add("https://h/other/", "111", "C")
    assert recent.remove("https://h/board/", "111") is True
    assert [(e.board_url, e.dat_name) for e in recent.entries] == [
        ("https://h/other/", "111"), ("https://h/board/", "222")]
    # 無いものは False（保存を無駄に走らせない）
    assert recent.remove("https://h/board/", "111") is False


def test_gesture_context_targets_origin_view_and_thread():
    ctx = _src("contextmenus.py")
    threadops = _src("threadops.py")
    inputops = _src("inputops.py")
    # スレ表示（通常・重複タブ）のジェスチャはビュー／スレ束縛
    assert threadops.count('source="thread"') == 1
    assert ctx.count('source="thread"') == 1
    # 一覧／板一覧／お気に入り／タブバーで描いた場所も渡す
    assert '"source": "list"' in inputops
    assert '("board_tree", "board")' in inputops
    assert '("fav_tree", "fav")' in inputops
    # 実行中だけ文脈を入れ、終わったら戻す
    assert "_gesture_context" in inputops
    assert "finally:" in inputops.split("def on_gesture")[1] \
        .split("def on_res_key")[0]
    # 対象解決はジェスチャ元優先（分離・分割の反対側・一覧）
    for helper in ("def _action_thread", "def _action_view",
                   "def _action_group_index"):
        assert helper in ctx, helper
    delete = ctx.split("def delete_log_action")[1] \
        .split("def close_tab_unread_action")[0]
    assert 'source == "list"' in delete
    # スクロール・ロック等はジェスチャ元ビューを見る。
    # NG選択（_selected_thread_text）と本文全選択は
    # ジェスチャ元＞フォーカスのある側＞アクティブ側の順
    # （分割の非アクティブ側でキー実行しても反対側を対象に
    # しないため。ジェスチャ元が最優先なのは変わらない）
    assert ctx.count("view = self._action_view()") == 3
    assert ctx.count("_focused_thread_view()") >= 2
    assert 'self._action_context().get("view")' in ctx.split(
        "def _selected_thread_text")[1].split(
        "def ng_add_word_selection_action")[0]


def test_delete_log_purges_history_and_stays_deleted():
    ctx = _src("contextmenus.py")
    threadops = _src("threadops.py")
    body = ctx.split("def _delete_thread_log")[1] \
        .split("def _action_context")[0]
    # ログ検索結果からは消せない（別フォルダを見て嘘をつかない）
    assert "local://" in body
    assert "ログ検索結果からは削除できません" in body
    # 消せないときは既読だけ消して成功扱いにしない
    assert "except OSError" in body
    assert "ログを削除できませんでした" in body
    # 履歴3種から外す
    for name in ("recent_closed", "recent_read", "recent_wrote"):
        assert name in body, name
    assert "_log_deleted_keys" in body
    # 削除後に閉じても最近閉じた履歴へ入れない
    assert "_log_deleted_keys" in threadops.split(
        "def close_tab")[1].split("def restore_closed_tab")[0]
    # オートリロードでは取り直さず、手動では取り直せる
    check = threadops.split("def check_new_only")[1] \
        .split("def _is_current_thread")[0]
    assert "not notify_busy" in check
    # 表記ゆれでも削除済み印が効き、手動では全部外れる
    assert "thread_key_in(deleted" in check
    assert "discard_thread_key(deleted" in check
    # Deleteキー・一覧右クリック・ジェスチャが同じ複数削除経路
    assert "_delete_selected_logs()" in _src("inputops.py")
    assert "選択した{len(selected)}件のログ削除" in ctx


def test_local_thread_not_refetched_or_copied_as_url():
    ctx = _src("contextmenus.py")
    threadops = _src("threadops.py")
    # 全タブチェックは重複を1回にし local を外す
    check_all = ctx.split("def check_all_tabs_new(self)")[1]
    assert "seen" in check_all and "local://" in check_all
    assert "-> int" in ctx.split("def check_all_tabs_new(self)")[1][:80]
    # load_thread / 更新だけチェックも local を取りに行かない
    assert "ログ検索結果は更新できません" in threadops
    # スレURLは板未登録でも組み立て、local は空（理由表示）
    url = ctx.split("def _thread_url")[1].split("def _copy_thread_url")[0]
    assert "board_registry" not in url
    assert "local://" in url
    assert "URLはコピーできません" in ctx
    assert "ブラウザで開けません" in ctx
    # 空コピーでクリップボードを消さない
    copy = ctx.split("def _copy_text")[1].split("def _thread_url")[0]
    assert "コピーする内容がありません" in copy
    # 板未登録でも板を開ける／local は理由表示
    board = ctx.split("def _open_thread_board")[1] \
        .split("def _delete_thread_log")[0]
    assert "Board(name=key" in board
    assert "このスレの板は開けません" in board


def test_tab_close_actions_report_locked_and_keep_visible():
    ctx = _src("contextmenus.py")
    # 他／右側／板タブの一括クローズはロック残りを要約する
    assert ctx.count("_report_tabs_closed(closed, locked)") == 4
    assert "ロック中の{locked}件は残しています" in ctx
    # 重複はロック中＞表示中を残し、無ければ理由を出す
    dup = ctx.split("def close_duplicate_tabs")[1] \
        .split("def check_all_tabs_new(self)")[0]
    assert "locked_views" in dup
    assert "currentWidget() is e[2]" in dup
    assert "重複タブはありません" in dup
    # 分離窓からのタブ操作は理由表示（メイン側を閉じない）
    for reason in ("分離ウィンドウでは未読として閉じられません",
                   "分離ウィンドウでは他のタブを閉じられません",
                   "分離ウィンドウでは右側のタブを閉じられません"):
        assert reason in ctx, reason


def test_toggle_and_misc_adjacent_paths():
    menus = _src("menus.py")
    ctx = _src("contextmenus.py")
    # 表示メニューのテーマも保存する（ジェスチャと揃える）
    assert 'set_theme_action("light")' in menus
    assert 'set_theme_action("dark")' in menus
    assert "apply_theme(" not in menus
    # 返信ツリーのタブが閉じた後でも解除が有効化に化けない
    ref = ctx.split("def ref_tree_off_action")[1] \
        .split("def close_image_viewer_action")[0]
    assert "self._ref_tree = None" in ref
    # セッション保存は復元オフ時に誤解させない
    save = ctx.split("def save_session_now_action")[1] \
        .split("def _thread_list_menu")[0]
    assert "restore_session" in save
    # ジェスチャ保存失敗でメモリだけ差し替えない
    edit = _src("inputops.py").split("def edit_gestures")[1] \
        .split("def dragEnterEvent")[0]
    assert "except OSError" in edit
    assert edit.index("save_gestures") < edit.index(
        "self.gestures = dialog.gestures")
    # NG複数行選択は1行目のみと知らせる
    assert ctx.count("（1行目のみ）") >= 2
    # 右クリックしたビューの更新だけチェックはそのスレが対象
    assert "lambda: self.check_new_only(thread)" in ctx


def test_delete_log_adjacent_round2():
    ctx = _src("contextmenus.py")
    threadops = _src("threadops.py")
    sessionops = _src("sessionops.py")
    # 板一覧上で描いた delete_log は表示中スレを消さない
    delete = ctx.split("def delete_log_action")[1] \
        .split("def close_tab_unread_action")[0]
    assert 'source == "board"' in delete
    assert "板一覧からはログを削除できません" in delete
    # 絞り込みで隠れた現在行は対象にしない
    assert "isRowHidden(row)" in delete
    # dat成功・idx失敗の部分失敗を表示と実態で揃える
    body = ctx.split("def _delete_thread_log")[1] \
        .split("def _action_context")[0]
    assert "dat_error" in body and "idx_error" in body
    assert "idxは削除できませんでした" in body
    # 履歴保存失敗を無言にしない
    assert "履歴を保存できませんでした" in body
    # 取得中に削除したら完了で保存・既読・履歴へ復活させない
    assert "_log_deleted_during_fetch" in threadops
    on_dat = threadops.split("def on_dat")[1].split("def _fetch_kako")[0]
    assert on_dat.index("_log_deleted_during_fetch") \
        < on_dat.index("save_dat")
    on_kako = threadops.split("def on_kako")[1] \
        .split("def _rerender_same_thread_tabs")[0]
    assert on_kako.index("_log_deleted_during_fetch") \
        < on_kako.index("save_dat")
    # 再起動のセッション復元でも削除済みタブを復活させない
    assert "_log_deleted_keys" in sessionops
    # 全タブチェックは削除済み・更新中を外し件数も実態に合わせる
    check_all = ctx.split("def check_all_tabs_new(self)")[1]
    assert "thread_key_in(deleted" in check_all
    assert "key in refreshing" in check_all
    # 分離窓のロック中タブはタブへ戻さず理由表示
    close_view = ctx.split("def _close_thread_view")[1] \
        .split("# --- NG追加")[0]
    assert close_view.index("locked_views") \
        < close_view.index("window.close()")
    # オートリロードでは対象なし理由でステータスを上書きしない
    check = threadops.split("def check_new_only")[1] \
        .split("def _is_current_thread")[0]
    assert check.count("if notify_busy:") >= 3
