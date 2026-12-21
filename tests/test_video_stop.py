"""動画プレイヤーの停止ボタン（先頭に戻す）のテスト。

GUIはこのVMで起動確認できない（libEGLなし）ため、配線は
ソース検査で確認する（test_video_repeat.py と同方式）。
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "openjane"
sys.path.insert(0, str(ROOT / "src"))


def _stop_body(player: str) -> str:
    return player.split("def stop_playback(self) -> bool:")[1] \
        .split("def is_playing")[0]


def test_stop_button_and_behavior():
    player = (SRC / "video_player.py").read_text(encoding="utf-8")
    # 再生ボタンの隣に停止ボタン。Space誤爆防止でフォーカスなし
    assert 'self.stop_btn = QPushButton("停止", self)' in player
    assert "lambda _checked=False: self.stop_playback()" in player
    assert "self.stop_btn.setFocusPolicy" in player
    body = _stop_body(player)
    # 一時停止との違い: 止めて先頭へ戻し、ソースは解放しない
    assert "self.player.pause()" in body
    assert "self.player.setPosition(0)" in body
    assert "setSource" not in body
    assert "self._ended = False" in body
    # A-B区間・リピート設定は保持する（触らない）
    assert "self.ab_a" not in body
    assert "self.ab_repeat =" not in body
    assert "self.repeat =" not in body
    # GIF切り出し中に停止したら終了時に再生を再開しない
    assert 'self._gif_export["was_playing"] = False' in body
    # YouTube・再生不可では理由を出して何もしない
    assert "このタブでは停止できません" in body
    # 表示も先頭へそろえる（positionChanged が来なくても）
    assert "seek.setValue(0)" in body
    assert 'play_btn.setText("再生")' in body
    assert "停止しました（先頭に戻りました）" in body


def test_stop_entry_points():
    player = (SRC / "video_player.py").read_text(encoding="utf-8")
    ops = (SRC / "videoops.py").read_text(encoding="utf-8")
    menus = (SRC / "menus.py").read_text(encoding="utf-8")
    menuui = (SRC / "menuui.py").read_text(encoding="utf-8")
    sample = (ROOT / "sample" / "keyconf.ini").read_text(
        encoding="utf-8")
    # プレイヤー内 S キー（速度コンボを奪わない）・タブ右クリック
    assert "Qt.Key.Key_S" in player
    assert '"停止（先頭に戻す） (S)"' in player
    assert "lambda _c=False: page.stop_playback()" in player
    # keyconf・ジェスチャ（handlers）・アイコン・sample
    from openjane.keyconf import DEFAULT_ACTIONS, DEFAULT_GESTURES
    assert DEFAULT_ACTIONS["video_stop"] == \
        ("", "動画を停止（先頭に戻す）")
    assert "video_stop" not in DEFAULT_GESTURES.values()
    assert '"video_stop": self.video_stop_action' in menus
    assert "def video_stop_action" in ops
    assert "動画タブを開いてから停止してください" in ops
    assert '"video_stop": "stop"' in menuui
    assert "video_stop = \n" in sample
    assert "video_stop = 動画を停止（先頭に戻す）" in sample
    # タブを閉じる stop()（ソース解放）とは別物として残る
    assert "def stop(self) -> None:" in player
    assert "page.stop()" in player
