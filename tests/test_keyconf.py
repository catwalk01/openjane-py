"""keyconf.ini / mouse.dat のテスト。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.keyconf import (DEFAULT_ACTIONS, KeyConf, gesture_sequence,
                              load_gestures, save_gestures)


def test_keyconf_defaults_and_override(tmp_path):
    conf = KeyConf.load(tmp_path / "keyconf.ini")  # 無ければデフォルト
    assert conf.keys["close_tab"] == "Ctrl+W"
    assert conf.keys["check_new"] == "Ctrl+R"
    assert conf.keys["next_tab"] == "Ctrl+PgDown"
    # 上書き
    (tmp_path / "keyconf.ini").write_text(
        "[Key]\nclose_tab = Ctrl+Shift+W\n[Caption]\nclose_tab = 閉じる\n",
        encoding="utf-8")
    conf = KeyConf.load(tmp_path / "keyconf.ini")
    assert conf.keys["close_tab"] == "Ctrl+Shift+W"
    assert conf.captions["close_tab"] == "閉じる"
    assert conf.keys["reload"] == "F5"  # 他はデフォルト維持
    # 書き出し→再読込で全アクション保持
    conf.save(tmp_path / "out.ini")
    again = KeyConf.load(tmp_path / "out.ini")
    assert set(again.keys) == set(DEFAULT_ACTIONS)
    assert again.keys["close_tab"] == "Ctrl+Shift+W"


def test_gestures(tmp_path):
    gestures = load_gestures(tmp_path / "mouse.dat")
    assert gestures["←"] == "prev_tab"
    assert gestures["↓→"] == "close_tab"
    save_gestures(tmp_path / "mouse.dat", {"←→": "reload"})
    assert load_gestures(tmp_path / "mouse.dat") == {"←→": "reload"}


def test_gesture_sequence():
    assert gesture_sequence([(0, 0), (100, 5)]) == "→"
    assert gesture_sequence([(100, 0), (0, 5), (5, 100)]) == "←↓"
    assert gesture_sequence([(0, 0), (3, 3)]) == ""  # 閾値未満
    # 同方向の連続は1つに圧縮
    assert gesture_sequence([(0, 0), (50, 0), (120, 0)]) == "→"
