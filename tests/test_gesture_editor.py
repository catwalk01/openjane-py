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
