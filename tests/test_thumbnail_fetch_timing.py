"""サムネイル取得タイミング設定（自動／描画時／ホバー時）。"""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.config import Settings
from openjane.thumblimits import (centered_res_indices,
                                  thumbnail_fetch_allowed,
                                  viewport_res_indices)

SRC = Path(__file__).resolve().parent.parent / "src" / "openjane"


def test_defaults_preserve_previous_behaviour():
    settings = Settings()
    assert settings.thumbnail_auto_fetch is True
    assert settings.thumbnail_fetch_on_render is True
    assert settings.thumbnail_fetch_on_hover is True
    assert thumbnail_fetch_allowed(settings, "render")
    assert thumbnail_fetch_allowed(settings, "hover")
    # 旧設定（項目なし）でも従来通り
    assert thumbnail_fetch_allowed(SimpleNamespace(), "render")
    assert thumbnail_fetch_allowed(SimpleNamespace(), "hover")


def test_master_switch_blocks_both_triggers():
    settings = SimpleNamespace(
        thumbnail_auto_fetch=False,
        thumbnail_fetch_on_render=True,
        thumbnail_fetch_on_hover=True)
    assert not thumbnail_fetch_allowed(settings, "render")
    assert not thumbnail_fetch_allowed(settings, "hover")


def test_each_trigger_is_independent():
    settings = SimpleNamespace(
        thumbnail_auto_fetch=True,
        thumbnail_fetch_on_render=False,
        thumbnail_fetch_on_hover=True)
    assert not thumbnail_fetch_allowed(settings, "render")
    assert thumbnail_fetch_allowed(settings, "hover")
    settings.thumbnail_fetch_on_render = True
    settings.thumbnail_fetch_on_hover = False
    assert thumbnail_fetch_allowed(settings, "render")
    assert not thumbnail_fetch_allowed(settings, "hover")
    # 未知の契機では取得しない
    assert not thumbnail_fetch_allowed(settings, "click")


def test_broken_values_fall_back_to_on(tmp_path):
    path = tmp_path / "config.json"
    settings = Settings()
    settings.thumbnail_auto_fetch = False
    settings.thumbnail_fetch_on_render = False
    settings.thumbnail_fetch_on_hover = False
    settings.save(path)
    loaded = Settings.load(path)
    assert loaded.thumbnail_auto_fetch is False
    assert loaded.thumbnail_fetch_on_render is False
    assert loaded.thumbnail_fetch_on_hover is False
    data = json.loads(path.read_text(encoding="utf-8"))
    data["thumbnail_auto_fetch"] = "オフ"
    data["thumbnail_fetch_on_render"] = 0
    data["thumbnail_fetch_on_hover"] = None
    path.write_text(json.dumps(data), encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.thumbnail_auto_fetch is True
    assert loaded.thumbnail_fetch_on_render is True
    assert loaded.thumbnail_fetch_on_hover is True


def test_wiring_settings_render_and_hover_paths():
    dialog = ((SRC / "settings_dialog.py").read_text(encoding="utf-8") + (SRC / "settings_pages.py").read_text(encoding="utf-8"))
    for label in ("サムネイルを自動で取得する",
                  "レスを描画したら自動で取得する",
                  "マウスオーバーで取得する"):
        assert label in dialog
    for name in ("thumbnail_auto_fetch_check",
                 "thumbnail_fetch_on_render_check",
                 "thumbnail_fetch_on_hover_check"):
        assert name in dialog
    popup = ((SRC / "popupops.py").read_text(encoding="utf-8") + (SRC / "thumbnailops.py").read_text(encoding="utf-8"))
    # 描画時はキャッシュ済みだけ、ホバー時は cached_only
    assert 'thumbnail_fetch_allowed(\n            getattr(self, "settings", None), "render")' \
        in popup
    assert "_thumbnail_hover_cached_only" in popup
    assert popup.count(
        "cached_only=self._thumbnail_hover_cached_only()") \
        + popup.count("self._thumbnail_hover_cached_only())") >= 4
    # 自動取得オフ時は取得失敗表示を出さない
    assert "サムネイル自動取得がオフのため" not in popup
    assert "_blank_thumbnail_pixmap" in popup
    video = (SRC / "videoops.py").read_text(encoding="utf-8")
    assert "fetch_allowed: bool = True" in video
    assert "_blank_thumbnail_pixmap" in video
    # $CHOTTO 等の明示操作は cached_only を渡さず従来通り取得
    command = (SRC / "commandops.py").read_text(encoding="utf-8")
    assert "cached_only" not in command


def test_render_fetch_is_viewport_window_not_whole_thread():
    # 100レスが100px間隔、画面500px・上端5000px。
    # 前後1画面の先読み込みでも全体ではなく一部だけ
    positions = [(i + 1, i * 100) for i in range(100)]
    indices = viewport_res_indices(positions, 5000, 500)
    assert indices[0] == 45  # 上端より上で本文が掛かる分
    assert indices[-1] == 60
    assert len(indices) < len(positions) // 4
    # 末尾固定では末尾側だけ
    indices = viewport_res_indices(positions, 9500, 500)
    assert indices[-1] == 99 and 0 not in indices
    # 測れない・非表示相当では取得対象なし
    assert viewport_res_indices(positions, 0, 0) == []
    assert viewport_res_indices([], 0, 500) == []
    # アンカー無しスキンの代替も中心前後だけ
    assert centered_res_indices(1000, 500) == list(range(470, 531))
    assert centered_res_indices(10, 99) == list(range(10))


def test_viewport_wiring_scroll_show_resize():
    popup = ((SRC / "popupops.py").read_text(encoding="utf-8") + (SRC / "thumbnailops.py").read_text(encoding="utf-8"))
    assert "_load_thumbnail_window" in popup
    assert "viewport_res_indices" in popup
    assert '"windowed": set()' in popup
    assert "view.on_viewport_changed" in popup
    dialogs = (SRC / "dialogs.py").read_text(encoding="utf-8")
    assert dialogs.count("_schedule_viewport_changed()") >= 3
    assert "on_viewport_changed" in dialogs
