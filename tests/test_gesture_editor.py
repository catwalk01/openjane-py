"""ジェスチャ編集まわりの回帰テスト（GUIなしで確認できる範囲）。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.keyconf import load_gestures, save_gestures

DIALOGS = (Path(__file__).resolve().parents[1]
            / "src" / "openjane" / "gesture_dialog.py").read_text(encoding="utf-8")


def test_delete_all_gestures_stays_empty(tmp_path):
    # 編集画面で全部削除して保存したら、再起動で既定が復活しない
    save_gestures(tmp_path / "mouse.dat", {})
    assert load_gestures(tmp_path / "mouse.dat") == {}


def test_broken_mouse_dat_falls_back_to_defaults(tmp_path):
    (tmp_path / "mouse.dat").write_text("garbage\n", encoding="utf-8")
    assert load_gestures(tmp_path / "mouse.dat")["←"] == "prev_tab"


def test_canvas_only_draws_while_button_held():
    # ボタンを離した後のホバーで軌跡が伸びない配線になっている
    assert "if self._drawing and event.buttons():" in DIALOGS
    assert "self._drawing = False" in DIALOGS


def test_gesture_table_is_read_only_row_select():
    # セル直接編集（保存に反映されない）を禁止し、行選択にする
    assert "EditTrigger.NoEditTriggers" in DIALOGS
    assert "SelectionBehavior.SelectRows" in DIALOGS
    # 描く/選ぶまで割り当てボタンは押せない（無言の無反応を防ぐ）
    assert "self.add_button.setEnabled(False)" in DIALOGS


OLD_DEFAULTS_TEXT = (
    "// マウスジェスチャ: 方向列=アクション名（右ボタンドラッグ）\n"
    "←=back\n→=forward\n↑=prev_tab\n↓=next_tab\n"
    "↓→=close_tab\n↑↓=check_new\n→↓=next_res\n→↑=prev_res\n"
)


def test_old_default_mouse_dat_migrates_to_new_defaults(tmp_path):
    # 旧既定のまま保存された mouse.dat は手で消さなくても新既定になる
    from openjane.keyconf import DEFAULT_GESTURES
    path = tmp_path / "mouse.dat"
    path.write_text(OLD_DEFAULTS_TEXT, encoding="utf-8")
    assert load_gestures(path) == DEFAULT_GESTURES
    # 書き戻されているので次回も新既定のまま
    assert "←=prev_tab" in path.read_text(encoding="utf-8")
    assert load_gestures(path) == DEFAULT_GESTURES


def test_custom_mouse_dat_is_not_migrated(tmp_path):
    # 一部でもカスタムしてあれば方向列は尊重し、廃止された
    # 戻る/進むだけ意味の近い現行アクションへ読み替える
    path = tmp_path / "mouse.dat"
    path.write_text(OLD_DEFAULTS_TEXT + "←→=reload\n", encoding="utf-8")
    gestures = load_gestures(path)
    assert gestures["←"] == "restore_closed_tab"
    assert gestures["→"] == "close_tab"
    assert gestures["↑"] == "prev_tab"
    assert gestures["←→"] == "reload"


def test_old_defaults_saved_by_editor_migrate(tmp_path):
    # 旧既定と完全一致する mouse.dat は、編集画面で保存された
    # ものでも新既定へ移行する（戻る/進むは廃止済みのため）
    from openjane.keyconf import DEFAULT_GESTURES
    old = {"←": "back", "→": "forward", "↑": "prev_tab",
           "↓": "next_tab", "↓→": "close_tab", "↑↓": "check_new",
           "→↓": "next_res", "→↑": "prev_res"}
    save_gestures(tmp_path / "mouse.dat", old)
    assert load_gestures(tmp_path / "mouse.dat") == DEFAULT_GESTURES


def test_previous_defaults_gain_restore_gesture(tmp_path):
    # 直前の既定（↓←なし）のままの mouse.dat は新既定へ移行し、
    # 直前に閉じたスレを戻すジェスチャが付く
    from openjane.keyconf import DEFAULT_GESTURES
    previous = {"←": "prev_tab", "→": "next_tab", "↑": "prev_res",
                "↓": "next_res", "↓→": "close_tab",
                "↑↓": "check_new", "↓↑": "list_reload",
                "→↓": "next_res", "→↑": "prev_res"}
    save_gestures(tmp_path / "mouse.dat", previous)
    gestures = load_gestures(tmp_path / "mouse.dat")
    assert gestures == DEFAULT_GESTURES
    assert gestures["↓←"] == "restore_closed_tab"
    assert gestures["↓→"] == "close_tab"


def test_sample_mouse_dat_matches_defaults():
    from openjane.keyconf import DEFAULT_GESTURES
    sample = (Path(__file__).resolve().parents[1]
              / "sample" / "mouse.dat")
    assert load_gestures(sample) == DEFAULT_GESTURES


def test_gesture_actions_report_why_nothing_happens():
    root = Path(__file__).resolve().parents[1] / "src" / "openjane"
    app = (root / "inputops.py").read_text(encoding="utf-8")
    boardops = (root / "boardops.py").read_text(encoding="utf-8")
    # 板一覧・スレ一覧でも未割り当てジェスチャは理由を表示して消費する
    assert "self.on_gesture(" in app  # 描いた場所(source)付き
    assert "開いているスレッドタブはありません" in \
        (root / "app.py").read_text(encoding="utf-8")
    assert "開いているスレッドはありません" in \
        (root / "threadops.py").read_text(encoding="utf-8")
    assert "先に板を開いてください" in boardops


# 後から増えた主要操作。既定ジェスチャ／既定キーは付けず、
# 編集画面で割り当てて使う（保存済み mouse.dat を壊さない）
NEW_GESTURE_ACTIONS = [
    "delete_log", "close_tab_unread", "close_other_tabs",
    "close_right_tabs", "close_duplicate_tabs", "close_board_tab",
    "open_thread_new_tab", "open_selected_threads",
    "open_thread_board", "check_new_only", "check_all_tabs_new",
    "copy_thread_title", "copy_thread_url", "open_thread_browser",
    "toggle_tab_lock", "scroll_top", "scroll_bottom",
    "font_bigger", "font_smaller",
    "ng_add_word_selection", "ng_add_id_selection",
    "ng_add_name_selection",
    "find_bar", "list_search_bar", "find_extract",
    "find_extract_tree", "ref_tree_off",
    "popular_toggle", "popular_threshold",
    "res_mode_normal", "res_mode_outline", "res_mode_tree",
    "multi_row_board_toggle", "multi_row_thread_toggle",
    "tab_size_board", "tab_size_thread", "unread_first_toggle",
    "theme_light", "theme_dark", "theme_toggle",
    "always_on_top_toggle", "id_colors",
    "follow_latest_toggle", "auto_reload_toggle",
    "gesture_edit", "drafts_reply", "drafts_thread",
    "close_image_viewer", "close_video_player", "save_session_now",
]


def test_new_actions_assignable_but_unassigned_by_default(tmp_path):
    from openjane.keyconf import DEFAULT_ACTIONS, DEFAULT_GESTURES
    for name in NEW_GESTURE_ACTIONS:
        assert name in DEFAULT_ACTIONS, name
        key, caption = DEFAULT_ACTIONS[name]
        assert key == "", name  # 既定キーは付けない
        assert caption, name
        assert name not in DEFAULT_GESTURES.values(), name
    assert DEFAULT_ACTIONS["delete_log"][1] == "ログを削除"
    # 編集画面は DEFAULT_ACTIONS から一覧を作るので自動で出る
    assert "DEFAULT_ACTIONS.items()" in DIALOGS
    # 割り当てれば mouse.dat に保存・読み戻しできる
    path = tmp_path / "mouse.dat"
    save_gestures(path, {"←↓": "delete_log", "→↑↓": "find_extract"})
    gestures = load_gestures(path)
    assert gestures == {"←↓": "delete_log",
                        "→↑↓": "find_extract"}


def test_custom_mouse_dat_unchanged_by_new_actions(tmp_path):
    # 既存ユーザーのカスタム割り当ては新アクション追加で変わらない
    path = tmp_path / "mouse.dat"
    path.write_text(
        "// マウスジェスチャ: 方向列=アクション名（右ボタンドラッグ）\n"
        "// gesture-defaults: 3\n"
        "←=prev_tab\n↓→=close_tab\n←→=reload\n", encoding="utf-8")
    assert load_gestures(path) == {
        "←": "prev_tab", "↓→": "close_tab", "←→": "reload"}


def test_every_action_has_a_handler():
    # アクション一覧だけ増えて実行経路が無い（無言の無反応）を防ぐ
    import ast
    from openjane.keyconf import DEFAULT_ACTIONS
    root = Path(__file__).resolve().parents[1] / "src" / "openjane"
    menus = (root / "menus.py").read_text(encoding="utf-8")
    handlers = None
    for node in ast.walk(ast.parse(menus)):
        if isinstance(node, ast.Assign) and \
                getattr(node.targets[0], "id", "") == "handlers":
            handlers = [k.value for k in node.value.keys]
    assert handlers is not None
    assert set(handlers) == set(DEFAULT_ACTIONS)
    # ハンドラの self.xxx は実在するメソッド（typoで起動時に落ちない）
    all_src = "\n".join(
        p.read_text(encoding="utf-8") for p in root.glob("*.py"))
    for node in ast.walk(ast.parse(menus)):
        if isinstance(node, ast.Assign) and \
                getattr(node.targets[0], "id", "") == "handlers":
            for value in node.value.values:
                if isinstance(value, ast.Attribute) and \
                        isinstance(value.value, ast.Name) and \
                        value.value.id == "self" and \
                        value.attr != "close":
                    assert f"def {value.attr}(" in all_src, value.attr


def test_delete_log_confirms_and_reports_reason():
    root = Path(__file__).resolve().parents[1] / "src" / "openjane"
    ctx = ((root / "contextmenus.py").read_text(encoding="utf-8") + (root / "logdeleteops.py").read_text(encoding="utf-8"))
    # 確認ダイアログ（既定は「やめる」、非表示設定あり）を
    # 通してから消す。共通ヘルパー側で既定ボタンを固定する
    assert "_confirm_log_delete" in ctx
    assert "削除しますか" in ctx
    helper = (root / "logdeleteconfirm.py").read_text(
        encoding="utf-8")
    assert "box.setDefaultButton(no_button)" in helper
    body = ctx.split("def _delete_thread_log")[1] \
        .split("def delete_log_action")[0]
    assert "板URL/キーがありません" in body
    # 一覧側は選択中、そうでなければ現在のスレが対象
    action = ctx.split("def delete_log_action")[1] \
        .split("def close_tab_unread_action")[0]
    assert "_selected_table_threads" in action
    assert "_current_thread_or_reason" in action
    assert "選択されていません" in action
    # 対象が無い新アクションは理由をステータスバーに出す
    for reason in ("開いているスレッドタブはありません",
                   "他のタブはありません", "右側のタブはありません",
                   "選択されていません", "返信ツリー表示中ではありません",
                   "画像ビューアは開いていません",
                   "動画プレイヤーは開いていません"):
        assert reason in ctx, reason
