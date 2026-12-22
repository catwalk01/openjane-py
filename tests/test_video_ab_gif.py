"""動画A-B区間リピートとGIF切り出しのテスト。

GUIはこのVMで起動確認できない（libEGLなし）ため、判定
ロジックとGIF書き出しは直接、配線はソース検査で確認する。
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "openjane"
sys.path.insert(0, str(ROOT / "src"))

from openjane.video import (ab_loop_target, gif_export_problem,
                            gif_filename, gif_frame_timestamps,
                            normalize_ab, sanitize_gif_fps,
                            sanitize_gif_width, scaled_gif_size)


def test_normalize_ab():
    assert normalize_ab(1000, 5000) == (1000, 5000)
    assert normalize_ab(None, 5000) is None
    assert normalize_ab(1000, None) is None
    assert normalize_ab(5000, 1000) is None      # 逆転
    assert normalize_ab(1000, 1050) is None      # 短すぎ
    assert normalize_ab(-5, 5000) == (0, 5000)
    assert normalize_ab(1000, 99999, 4000) == (1000, 4000)
    assert normalize_ab("x", 5000) is None


def test_ab_loop_target_only_visible_current():
    kw = dict(enabled=True, is_current=True, is_visible=True)
    assert ab_loop_target(4999, 1000, 5000, **kw) is None
    assert ab_loop_target(5000, 1000, 5000, **kw) == 1000
    assert ab_loop_target(9000, 1000, 5000, **kw) == 1000
    # オフ・見ていないタブ・隠れた窓では戻さない（音を出さない）
    assert ab_loop_target(5000, 1000, 5000, enabled=False,
                          is_current=True, is_visible=True) is None
    assert ab_loop_target(5000, 1000, 5000, enabled=True,
                          is_current=False, is_visible=True) is None
    assert ab_loop_target(5000, 1000, 5000, enabled=True,
                          is_current=True, is_visible=False) is None
    # 区間が不正なら戻さない
    assert ab_loop_target(5000, None, 5000, **kw) is None


def test_gif_timestamps_and_problem():
    assert gif_frame_timestamps(1000, 2000, 10) == [
        1000 + i * 100 for i in range(10)]
    assert gif_frame_timestamps(0, 1000, 5) == [
        0, 200, 400, 600, 800]
    assert gif_frame_timestamps(2000, 1000, 10) == []
    assert gif_export_problem(0, 5000, 10) == ""
    assert "短すぎ" in gif_export_problem(0, 50, 10)
    assert "長すぎ" in gif_export_problem(0, 61000, 5)
    assert "フレーム数" in gif_export_problem(0, 30000, 20)


def test_gif_sanitize_and_size_and_name():
    assert sanitize_gif_fps(10) == 10
    assert sanitize_gif_fps(12) == 10
    assert sanitize_gif_fps("x") == 10
    assert sanitize_gif_width(480) == 480
    assert sanitize_gif_width(0) == 0
    assert sanitize_gif_width(None) == 480
    assert scaled_gif_size(1920, 1080, 480) == (480, 270)
    assert scaled_gif_size(320, 240, 480) == (320, 240)  # 拡大しない
    assert scaled_gif_size(1920, 1080, 0) == (800, 450)  # 原寸上限
    assert scaled_gif_size(0, 0, 480) == (0, 0)
    assert gif_filename(
        "https://example.jp/movie.mp4", 65000, 70000) == \
        "movie_1-05_1-10.gif"


def test_write_gif_roundtrip(tmp_path):
    from openjane.videogif import write_gif
    frames = [(4, 2, bytes([255, 0, 0] * 8)),
              (4, 2, bytes([0, 0, 255] * 8))]
    path = tmp_path / "out.gif"
    size = write_gif(path, frames, 10)
    assert size > 0 and path.stat().st_size == size
    assert path.read_bytes()[:6] in (b"GIF87a", b"GIF89a")
    from PIL import Image
    with Image.open(path) as image:
        assert image.n_frames == 2
        assert image.info.get("loop") == 0
    # フレーム無し・サイズ不一致は理由付きで失敗し残骸を残さない
    import pytest
    with pytest.raises(RuntimeError):
        write_gif(tmp_path / "x.gif", [], 10)
    with pytest.raises(RuntimeError):
        write_gif(tmp_path / "y.gif",
                  [(4, 2, bytes(24)), (2, 2, bytes(12))], 10)


def test_config_roundtrip(tmp_path):
    from openjane.config import Settings
    settings = Settings()
    assert (settings.video_gif_fps, settings.video_gif_width) \
        == (10, 480)
    settings.video_gif_fps = 15
    settings.video_gif_width = 0
    path = tmp_path / "config.json"
    settings.save(path)
    loaded = Settings.load(path)
    assert (loaded.video_gif_fps, loaded.video_gif_width) == (15, 0)
    path.write_text(
        '{"video_gif_fps": "x", "video_gif_width": -9}',
        encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.video_gif_fps == 10
    assert loaded.video_gif_width == 0  # 最も近い選択肢へ寄せる


def test_ab_gif_wiring():
    player = (SRC / "video_player.py").read_text(encoding="utf-8")
    ops = (SRC / "videoops.py").read_text(encoding="utf-8")
    menus = (SRC / "menus.py").read_text(encoding="utf-8")
    keyconf = (SRC / "keyconf.py").read_text(encoding="utf-8")
    settings = (SRC / "settings_dialog.py").read_text(
        encoding="utf-8")
    sample = (ROOT / "sample" / "keyconf.ini").read_text(
        encoding="utf-8")
    spec = (ROOT / "packaging" / "openjane.spec").read_text(
        encoding="utf-8")
    # UI: A/B/リピート/解除/GIF、区間帯表示、I/Oキー
    for text in ('"A点"', '"B点"', '"A-Bリピート"', '"区間解除"',
                 '"GIF切り出し"', "class _SeekSlider",
                 "Qt.Key.Key_I", "Qt.Key.Key_O",
                 "A-B区間リピートが全体リピートより優先",
                 "QVideoSink", "setMuted(True)",
                 "QProgressDialog", "progress.canceled"):
        assert text in player, text
    # 入口: keyconf・ジェスチャ（handlers）・設定画面・sample
    for name in ("video_ab_set_a", "video_ab_set_b",
                 "video_ab_repeat_toggle", "video_ab_clear",
                 "video_gif_export"):
        assert f'"{name}"' in keyconf, name
        assert f'"{name}"' in menus, name
        assert f"{name} = \n" in sample, name
    assert "def video_gif_export_action" in ops
    assert "gif_fps=self.settings.video_gif_fps" in ops
    assert "video_gif_fps_combo" in settings
    # Pillow同梱（遅延importをPyInstallerに拾わせる）
    assert '"PIL.Image"' in spec


def test_ab_loop_current_page_ancestor_walk():
    # 回帰: ページは QStackedWidget へ入れると親がスタックへ
    # 付け替わる。直接の親に current_page を聞くと常に
    # 「表示中ではない」になり A-Bリピートが一切効かなかった
    player = (SRC / "video_player.py").read_text(encoding="utf-8")
    body = player.split("def _is_current_visible")[1] \
        .split("def _ab_timer_tick")[0]
    assert "while ancestor is not None" in body
    assert "ancestor = ancestor.parent()" in body
    assert "ancestor.current_page() is self" in body
    assert "parent.current_page()" not in body
    # positionChanged の粒度に頼らない定期監視もある
    assert "self._ab_timer.timeout.connect(self._ab_timer_tick)" \
        in player
    assert "self._ab_timer.setInterval(100)" in player


def test_adjacent_audit_regressions(tmp_path):
    from openjane.video import scaled_gif_size
    from openjane.videogif import write_gif
    # 縦長でも高さ上限800
    w, h = scaled_gif_size(720, 1280, 480)
    assert h <= 800 and w <= 480
    # 書き出し失敗で既存ファイルを消さない
    target = tmp_path / "keep.gif"
    target.write_bytes(b"old")
    try:
        write_gif(target, [(2, 2, b"\x00" * 3)], 10)
    except RuntimeError:
        pass
    assert target.read_bytes() == b"old"
    player = (SRC / "video_player.py").read_text(encoding="utf-8")
    assert "self.repeat_btn.setFocusPolicy" in player
    assert 'state["writing"] = True' in player
    assert "A-B区間が短すぎます" in player
    ops = (SRC / "videoops.py").read_text(encoding="utf-8")
    assert "動画プレイヤーを表示してから" in ops
