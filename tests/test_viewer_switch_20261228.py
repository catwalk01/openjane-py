"""画像／動画ビューア切り替え（2026-12-28）。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from openjane.config import Settings
from openjane.keyconf import DEFAULT_ACTIONS, DEFAULT_GESTURES
from openjane.viewerswitch import (choose_viewer_kind,
                                   other_viewer_kind,
                                   sanitize_viewer_default_kind)

ROOT = Path(__file__).resolve().parent.parent


def test_choose_viewer_kind():
    assert choose_viewer_kind("last", "video", True, True) == "video"
    assert choose_viewer_kind("image", "video", True, True) == "image"
    assert choose_viewer_kind("video", "image", True, False) == "image"
    assert choose_viewer_kind("image", None, False, True) == "video"
    assert choose_viewer_kind("last", None, False, False) is None
    assert choose_viewer_kind("bogus", "image", True, True) == "image"
    assert other_viewer_kind("image") == "video"
    assert sanitize_viewer_default_kind("video") == "video"
    assert sanitize_viewer_default_kind(1) == "last"


def test_setting_roundtrip(tmp_path):
    settings = Settings()
    assert settings.viewer_default_kind == "last"
    settings.viewer_default_kind = "video"
    path = tmp_path / "config.json"
    settings.save(path)
    assert Settings.load(path).viewer_default_kind == "video"
    path.write_text('{"viewer_default_kind": "bogus"}',
                    encoding="utf-8")
    assert Settings.load(path).viewer_default_kind == "last"


def test_actions_and_wiring():
    for name in ("switch_media_viewer", "show_image_viewer",
                 "show_video_viewer"):
        assert DEFAULT_ACTIONS[name][0] == ""
        assert name not in DEFAULT_GESTURES.values()
    menus = (ROOT / "src/openjane/menus.py").read_text("utf-8")
    for name in ("switch_media_viewer", "show_image_viewer",
                 "show_video_viewer"):
        assert f'view_menu.addAction(a["{name}"])' in menus
    window = (ROOT / "src/openjane/windowops.py").read_text("utf-8")
    assert "def switch_media_viewer_action" in window
    assert "choose_viewer_kind" in window
    settings = (ROOT / "src/openjane/settings_dialog.py").read_text(
        "utf-8")
    assert "viewer_default_kind_combo" in settings
    assert "ビューア表示で出す方" in settings
    sample = (ROOT / "sample/keyconf.ini").read_text("utf-8")
    assert "switch_media_viewer = 画像／動画ビューアを切り替え" in sample
