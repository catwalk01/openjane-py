"""戻る/進む廃止と「直前に閉じたスレを戻す」の回帰テスト。

GUIなしで確認できる範囲: アクション定義・既定キー/ジェスチャ・
旧設定ファイルの耐性・配線と理由表示のソース検査。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.keyconf import DEFAULT_ACTIONS, DEFAULT_GESTURES, KeyConf

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"


def _source(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8")


def test_back_forward_actions_are_retired():
    assert "back" not in DEFAULT_ACTIONS
    assert "forward" not in DEFAULT_ACTIONS
    key, caption = DEFAULT_ACTIONS["restore_closed_tab"]
    assert key == "Ctrl+Shift+T"
    assert caption == "直前に閉じたスレを戻す"
    # スレを閉じる／戻すはジェスチャ既定にも入っている
    assert DEFAULT_GESTURES["↓→"] == "close_tab"
    assert DEFAULT_GESTURES["↓←"] == "restore_closed_tab"
    assert "back" not in DEFAULT_GESTURES.values()
    assert "forward" not in DEFAULT_GESTURES.values()


def test_old_keyconf_with_back_forward_loads(tmp_path):
    # 旧 keyconf.ini に back/forward が残っていても壊れず、
    # 既定キー（Ctrl+Shift+T）がそのまま効く
    (tmp_path / "keyconf.ini").write_text(
        "[Key]\nback = Alt+Left\nforward = Alt+Right\n"
        "close_tab = Ctrl+Shift+W\n"
        "[Caption]\nback = 戻る\nforward = 進む\n",
        encoding="utf-8")
    conf = KeyConf.load(tmp_path / "keyconf.ini")
    assert "back" not in conf.keys
    assert "forward" not in conf.keys
    assert conf.keys["restore_closed_tab"] == "Ctrl+Shift+T"
    assert conf.keys["close_tab"] == "Ctrl+Shift+W"
    # 書き出しにも廃止アクションは残らない
    conf.save(tmp_path / "out.ini")
    out = (tmp_path / "out.ini").read_text(encoding="utf-8")
    assert "restore_closed_tab = Ctrl+Shift+T" in out
    assert "\nback =" not in out
    assert "\nforward =" not in out


def test_restore_closed_tab_wiring_and_reasons():
    menus = _source("menus.py")
    assert '"restore_closed_tab": self.restore_closed_tab' in menus
    assert 'thread_menu.addAction(a["restore_closed_tab"])' in menus
    assert 'a["back"]' not in menus
    assert 'a["forward"]' not in menus

    threadops = _source("threadops.py")
    assert "def restore_closed_tab(self)" in threadops
    # RecentlyClosed の先頭を消費して開く（繰り返しで古い順に戻る）
    assert "entry = entries.pop(0)" in threadops
    assert "RecentlyClosed.dat" in threadops
    # 履歴保存に失敗しても開くこと自体は続け、理由を添える
    assert "履歴の保存に失敗" in threadops
    # 履歴なし・既に開いている・ロック中は理由を表示する
    assert "最近閉じたスレの履歴がありません" in threadops
    assert "既に開いているためそのタブへ移動しました" in threadops
    assert "ロック中のタブです" in threadops
    assert "直前に閉じたスレを戻しました" in threadops


def test_jump_back_forward_ui_is_gone():
    # レスジャンプ自体は残るが、戻る/進むUIと履歴は消えている
    app = _source("app.py")
    assert "def jump_to_res(self, number: int, view=None)" in app
    for name in ("app.py", "inputops.py", "dialogs.py", "menus.py"):
        source = _source(name)
        assert "jump_back" not in source, name
        assert "jump_forward" not in source, name
        assert "jump_history" not in source, name
