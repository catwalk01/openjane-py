"""画像／動画ビューア切り替え（2026-12-28）。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from openjane.config import Settings
from openjane.keyconf import DEFAULT_ACTIONS, DEFAULT_GESTURES
from openjane.viewerswitch import (choose_viewer_kind,
                                   other_viewer_kind,
                                   sanitize_viewer_default_kind,
                                   switch_button_label,
                                   switch_button_state)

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


def test_switch_button_label_and_state():
    # ボタンは行き先を名乗る
    assert switch_button_label("video") == "動画ビューアへ"
    assert switch_button_label("image") == "画像ビューアへ"
    enabled, tip = switch_button_state("video", True)
    assert enabled and "動画ビューアへ切り替える" in tip
    # 開いていない方は無効＋理由と開き方
    enabled, tip = switch_button_state("video", False)
    assert not enabled
    assert "動画ビューアは開いていません" in tip
    assert "動画を開くと" in tip
    enabled, tip = switch_button_state("image", False)
    assert not enabled and "画像を開くと" in tip
    # 単独利用（切り替え先なし）も理由付きで無効
    enabled, tip = switch_button_state(
        "video", True, has_handler=False)
    assert not enabled and "切り替え先" in tip


def test_switch_button_wiring():
    image = (ROOT / "src/openjane/image_viewer.py").read_text("utf-8")
    video = (ROOT / "src/openjane/video_player.py").read_text("utf-8")
    for src, target in ((image, "video"), (video, "image")):
        assert "self.switch_btn = QPushButton(" in src
        assert f'switch_button_label("{target}")' in src
        # Space（GIF一時停止／再生）を奪わない
        assert "switch_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)" \
            in src
        assert "switch_btn.setAutoDefault(False)" in src
        assert "def request_switch_viewer" in src
        assert "def refresh_switch_button" in src
        # 右クリックメニューにも同じ切り替えがある
        assert "}切り替え" in src
    window = (ROOT / "src/openjane/windowops.py").read_text("utf-8")
    assert "def _wire_media_viewer_switch" in window
    assert "def _refresh_media_viewer_switch_buttons" in window
    # ボタンは行き先明示（トグル判定に頼らない）
    assert "setter(self.show_media_viewer" in window
    thumb = (ROOT / "src/openjane/thumbnailops.py").read_text("utf-8")
    assert "_wire_media_viewer_switch(self._image_viewer)" in thumb
    vops = (ROOT / "src/openjane/videoops.py").read_text("utf-8")
    assert "_wire_media_viewer_switch(player)" in vops


def test_switch_buttons_real_qt():
    """実Qtが使える環境だけ（libEGL無しVMではskip）。"""
    import pytest
    try:
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        from openjane.image_viewer import ImageViewerWidget
        from openjane.video_player import VideoPlayerWidget
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"QtWidgets unavailable: {e}")
    app = QApplication.instance() or QApplication([])
    calls = []
    available = {"image": False, "video": False}
    image = ImageViewerWidget(
        on_switch_viewer=lambda kind: calls.append(kind) or True,
        switch_target_available=lambda kind: available[kind])
    video = VideoPlayerWidget(
        on_switch_viewer=lambda kind: calls.append(kind) or True,
        switch_target_available=lambda kind: available[kind])
    try:
        assert image.switch_btn.text() == "動画ビューアへ"
        assert video.switch_btn.text() == "画像ビューアへ"
        for widget in (image, video):
            assert widget.switch_btn.focusPolicy() == \
                Qt.FocusPolicy.NoFocus
            # 相手が開いていない間は無効＋理由ツールチップ
            assert not widget.switch_btn.isEnabled()
            assert "開いていません" in widget.switch_btn.toolTip()
        available["video"] = True
        image.refresh_switch_button()
        assert image.switch_btn.isEnabled()
        image.switch_btn.click()
        assert calls == ["video"]
        available["image"] = True
        video.refresh_switch_button()
        assert video.switch_btn.isEnabled()
        video.switch_btn.click()
        assert calls == ["video", "image"]
        # ハンドラ無し単独利用は理由付きで無効
        solo = ImageViewerWidget()
        try:
            assert not solo.switch_btn.isEnabled()
            assert "切り替え先" in solo.switch_btn.toolTip()
            assert solo.request_switch_viewer() is False
        finally:
            solo.deleteLater()
    finally:
        image.deleteLater()
        video.deleteLater()
        app.processEvents()
