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
    assert "self.on_gesture(seq)" in app
    assert "開いているスレッドタブはありません" in \
        (root / "app.py").read_text(encoding="utf-8")
    assert "開いているスレッドはありません" in \
        (root / "threadops.py").read_text(encoding="utf-8")
    assert "先に板を開いてください" in boardops
