"""動画プレイヤーのリピート（ループ）再生のテスト。

QtWidgets/QtMultimedia はこのVMで起動確認できない（libEGLなし）
ため、判定ロジックは直接、配線はソース検査で確認する。
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "openjane"
sys.path.insert(0, str(ROOT / "src"))

from openjane.video import sanitize_repeat, should_repeat_on_end


def test_repeat_decision_only_visible_current_tab():
    assert should_repeat_on_end(
        True, is_current=True, is_visible=True)
    # オフでは従来通り終端で止まる
    assert not should_repeat_on_end(
        False, is_current=True, is_visible=True)
    # 見ていないタブ・隠れた窓／ドックでは音を出さない
    assert not should_repeat_on_end(
        True, is_current=False, is_visible=True)
    assert not should_repeat_on_end(
        True, is_current=True, is_visible=False)
    assert not should_repeat_on_end(
        True, is_current=False, is_visible=False)


def test_sanitize_repeat_only_explicit_true():
    assert sanitize_repeat(True) is True
    for value in (False, None, 1, "true", "オン", []):
        assert sanitize_repeat(value) is False, value


def test_config_roundtrip_and_sanitize(tmp_path):
    from openjane.config import Settings
    settings = Settings()
    assert settings.video_repeat is False  # 既定オフ
    settings.video_repeat = True
    path = tmp_path / "config.json"
    settings.save(path)
    assert Settings.load(path).video_repeat is True
    path.write_text('{"video_repeat": "yes"}', encoding="utf-8")
    assert Settings.load(path).video_repeat is False


def test_repeat_wiring():
    player = (SRC / "video_player.py").read_text(encoding="utf-8")
    ops = (SRC / "videoops.py").read_text(encoding="utf-8")
    menus = (SRC / "menus.py").read_text(encoding="utf-8")
    settings = (SRC / "settings_dialog.py").read_text(
        encoding="utf-8")
    app = (SRC / "app.py").read_text(encoding="utf-8")
    # プレイヤーUI: チェック式ボタン＋終端で頭から
    assert '"リピート中" if self.repeat else "リピート"' in player
    assert "repeat_btn.setCheckable(True)" in player
    assert "repeat_btn.toggled.connect(self._repeat_toggled)" \
        in player
    assert "MediaStatus.EndOfMedia" in player
    assert "should_repeat_on_end(" in player
    # 全タブ同期・タブ右クリック・Lキー
    assert "def set_repeat(self, repeat: bool" in player
    assert "for page in self.pages:" in player
    assert 'menu.addAction("リピート再生")' in player
    assert "Qt.Key.Key_L" in player
    # 設定の保存・復元経路（音量・速度と同じコールバック）
    assert "repeat=self.settings.video_repeat" in ops
    assert "self.settings.video_repeat = repeat is True" in ops
    assert "def toggle_video_repeat_action" in ops
    assert "def apply_video_repeat_setting" in ops
    # 表示メニュー（チェック同期）・keyconf・ジェスチャ
    assert '"toggle_video_repeat":' in menus
    assert "lambda: self.toggle_video_repeat_action()" in menus
    assert "self.video_repeat_action.setCheckable(True)" in menus
    assert "view_menu.addAction(self.video_repeat_action)" in menus
    from openjane.keyconf import DEFAULT_ACTIONS, DEFAULT_GESTURES
    assert DEFAULT_ACTIONS["toggle_video_repeat"][0] == ""
    assert "toggle_video_repeat" not in DEFAULT_GESTURES.values()
    sample = (ROOT / "sample" / "keyconf.ini").read_text(
        encoding="utf-8")
    assert "toggle_video_repeat = \n" in sample
    assert "toggle_video_repeat = 動画リピート再生の切替" in sample
    menuui = (SRC / "menuui.py").read_text(encoding="utf-8")
    assert '"toggle_video_repeat": "refresh"' in menuui
    # 設定画面のチェックとOK後の即反映
    assert "self.video_repeat_check" in settings
    assert "settings.video_repeat = \\" in settings
    assert "self.apply_video_repeat_setting()" in app
