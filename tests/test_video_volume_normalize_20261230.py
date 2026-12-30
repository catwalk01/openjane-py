"""動画ボリュームノーマライズ（2026-12-30追加）。

純粋ロジックは実値で、Qt配線はソース検査で確認する
（VMにlibEGLが無くGUIを起動できないため）。
"""

import math
import struct
from pathlib import Path

from openjane.config import Settings
from openjane.keyconf import DEFAULT_ACTIONS, DEFAULT_GESTURES
from openjane.videonorm import (
    AudioLevel, VolumeNormalizeController, level_from_pcm,
    sanitize_volume_normalize)

ROOT = Path(__file__).resolve().parents[1]


def _read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def _feed(controller, level, *, manual=0.8, seconds=20):
    value = None
    for _ in range(seconds * 10):
        value = controller.update(
            level, manual_volume=manual, duration_ms=100)
    return value


def test_sanitize_and_config_default_off(tmp_path):
    assert sanitize_volume_normalize(True) is True
    assert sanitize_volume_normalize("yes") is False
    assert sanitize_volume_normalize(1) is False
    settings = Settings()
    assert settings.video_volume_normalize is False
    path = tmp_path / "config.json"
    settings.video_volume_normalize = True
    settings.save(path)
    assert Settings.load(path).video_volume_normalize is True
    path.write_text(
        '{"video_volume_normalize": "yes"}', encoding="utf-8")
    assert Settings.load(path).video_volume_normalize is False


def test_level_from_pcm_formats():
    cases = [
        ("Int16", struct.pack("<3h", 0, 16384, -16384)),
        ("Int32", struct.pack("<3i", 0, 2 ** 30, -2 ** 30)),
        ("Float", struct.pack("<3f", 0.0, 0.5, -0.5)),
        ("UInt8", bytes([128, 192, 64])),
    ]
    for name, data in cases:
        level = level_from_pcm(data, name)
        assert level is not None
        assert math.isclose(level.peak, 0.5, abs_tol=0.01)
        assert math.isclose(
            level.rms, math.sqrt(0.5 / 3), abs_tol=0.01)
    assert level_from_pcm(b"", "Int16") is None
    assert level_from_pcm(b"\x00\x00", "Unknown") is None
    assert level_from_pcm(None, "Float") is None


def test_loud_video_is_turned_down_quiet_up_to_unity():
    loud = VolumeNormalizeController()
    # RMS -10dBFS、手動0.8（目標RMS 0.08）→ 約0.25
    assert math.isclose(
        _feed(loud, AudioLevel(0.316, 0.9)), 0.253, abs_tol=0.01)
    quiet = VolumeNormalizeController()
    # 極端に小さい動画は等倍（1.0）が上限
    assert _feed(quiet, AudioLevel(0.01, 0.03)) == 1.0
    target = VolumeNormalizeController()
    # 目標RMSちょうどの動画は等倍（出力RMS=目標）
    assert math.isclose(
        _feed(target, AudioLevel(0.08, 0.3)), 1.0, abs_tol=0.05)


def test_silence_and_manual_volume_do_not_fight():
    controller = VolumeNormalizeController()
    assert controller.effective_volume(0.8) == 0.8
    # 無音では測定済みにならず手動音量のまま
    assert _feed(controller, AudioLevel(0.0001, 0.001)) == 0.8
    assert not controller.measured
    _feed(controller, AudioLevel(0.316, 0.9))
    before = controller.effective_volume(0.8)
    # スライダーを半分にすれば実効音量もほぼ半分
    after = controller.manual_changed(0.4)
    assert math.isclose(after, before / 2, rel_tol=0.05)
    assert controller.manual_changed(0.0) == 0.0


def test_gain_moves_gently_and_reset_keeps_volume():
    controller = VolumeNormalizeController()
    first = controller.update(
        AudioLevel(0.316, 0.9), manual_volume=0.8,
        duration_ms=20)
    # 1バッファでは急に下げない
    assert first > 0.75
    _feed(controller, AudioLevel(0.316, 0.9))
    lowered = controller.effective_volume(0.8)
    controller.reset()
    # シーク直後も実効音量は保持（急な大音量を避ける）
    assert controller.effective_volume(0.8) == lowered


def test_wiring_settings_menu_and_player():
    player = _read("src/openjane/video_player.py")
    ops = _read("src/openjane/videoops.py")
    settings = _read("src/openjane/settings_dialog.py")
    menus = _read("src/openjane/menus.py")
    sample = _read("sample/keyconf.ini")
    # レベル監視はオンのときだけ付ける
    assert "QAudioBufferOutput" in player
    assert "setAudioBufferOutput" in player
    assert "audioBufferReceived.connect" in player
    # 保存するのは手動音量（実効音量で上書きしない）
    assert "self.manual_volume, self.player.playbackRate()" in player
    assert "self.audio.volume(), self.player.playbackRate()" \
        not in player
    assert "volume_normalize=getattr(" in ops
    assert "def toggle_video_volume_normalize_action" in ops
    assert "player.set_volume_normalize(" in ops
    assert "self.video_volume_normalize_check" in settings
    assert "settings.video_volume_normalize = \\" in settings
    assert '"toggle_video_volume_normalize":' in menus
    assert "self.video_volume_normalize_action.setCheckable(True)" \
        in menus
    assert DEFAULT_ACTIONS["toggle_video_volume_normalize"][0] == ""
    assert "toggle_video_volume_normalize" \
        not in DEFAULT_GESTURES.values()
    assert "toggle_video_volume_normalize = \n" in sample
