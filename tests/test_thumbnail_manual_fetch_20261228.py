"""□クリックでサムネイルだけ手動取得する設定。"""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.config import Settings
from openjane.thumblimits import thumbnail_manual_fetch_enabled

SRC = Path(__file__).resolve().parent.parent / "src" / "openjane"
ROOT = Path(__file__).resolve().parent.parent


def _read(name):
    return (SRC / name).read_text(encoding="utf-8")


def test_default_on_and_broken_value_falls_back(tmp_path):
    assert Settings().thumbnail_manual_fetch is True
    assert thumbnail_manual_fetch_enabled(SimpleNamespace())
    assert not thumbnail_manual_fetch_enabled(
        SimpleNamespace(thumbnail_manual_fetch=False))
    path = tmp_path / "config.json"
    settings = Settings()
    settings.thumbnail_manual_fetch = False
    settings.save(path)
    assert Settings.load(path).thumbnail_manual_fetch is False
    data = json.loads(path.read_text(encoding="utf-8"))
    data["thumbnail_manual_fetch"] = "オフ"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert Settings.load(path).thumbnail_manual_fetch is True


def test_settings_page_wiring():
    dialog = _read("settings_dialog.py")
    assert "小さな□をクリックしてサムネイルを手動で取得する" in dialog
    assert "thumbnail_manual_fetch_check" in dialog
    assert "settings.thumbnail_manual_fetch" in dialog
    # 自動取得オフで効く項目なので、全体オフで無効化しない
    timing = dialog[dialog.index("def _sync_thumbnail_fetch_timing"):]
    timing = timing[:timing.index("def _sync_board_hover")]
    assert "thumbnail_manual_fetch_check" not in timing


def test_placeholder_and_click_paths():
    thumb = _read("thumbnailops.py")
    assert "_manual_thumbnail_pixmap" in thumb
    assert '"manual": {}' in thumb
    assert "def _manual_thumbnail_click" in thumb
    # BEアイコンは□にせず、画像上限0でも□を出さない
    assert "manual and url not in icon_set" in thumb
    assert "and limits.image > 0" in thumb
    # 明示取得は自動取得オフでも待ち行列で開始できる
    assert "manual=len(entry) > 9" in thumb
    assert "if not manual and not cache_only and (" in thumb
    # 失敗したら□クリックで取り直せる状態へ戻す
    assert thumb.count('"pending")') >= 3
    video = _read("videoops.py")
    assert '"kind": "video"' in video
    assert "video_limit > 0" in video
    assert "_clear_manual_thumbnail" in video
    dialogs = _read("dialogs.py")
    assert "on_thumbnail_placeholder" in dialogs
    assert "_image_resource_at" in dialogs
    # ドラッグ選択では消費しない
    assert "manhattanLength()" in dialogs
    for name in ("threadops.py", "contextmenus.py"):
        assert "on_thumbnail_placeholder" in _read(name)


def test_docs_match():
    spec = (ROOT / "docs" / "spec.md").read_text(encoding="utf-8")
    assert "小さな□をクリックしてサムネイルを手動で取得する" in spec
    assert "大きな画像や動画は開かない" in spec
