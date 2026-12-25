"""GIFサムネイル再生（設定・上限・表示中のみ・配線）。"""

import ast
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.config import Settings

SRC = Path(__file__).resolve().parent.parent / "src" / "openjane"


def _logic():
    tree = ast.parse((SRC / "gifthumb.py").read_text(encoding="utf-8"))
    names = {"gif_thumbnail_candidate", "rect_intersects",
             "select_animation_slots", "should_update_frame"}
    nodes = [n for n in tree.body
             if isinstance(n, ast.FunctionDef) and n.name in names]
    assert {n.name for n in nodes} == names
    consts = [n for n in tree.body if isinstance(n, ast.Assign)
              and getattr(n.targets[0], "id", "").startswith(
                  ("MAX_", "MIN_"))]
    namespace: dict = {}
    exec(compile(ast.Module(body=consts + nodes, type_ignores=[]),
                 "gifthumb_logic", "exec"), namespace)
    return namespace


def test_candidate_caps():
    candidate = _logic()["gif_thumbnail_candidate"]
    # アニメーションGIFだけ再生候補
    assert candidate(1000, (320, 240, 2)) is True
    assert candidate(1000, (320, 240, 1)) is False  # 静止画GIF
    assert candidate(1000, None) is False
    assert candidate(0, (320, 240, 2)) is False
    assert candidate("1000", (320, 240, 2)) is False
    # 大きすぎるGIFは静止画のまま（ビューアより厳しめ）
    assert candidate(17 * 1024 * 1024, (320, 240, 2)) is False
    assert candidate(1000, (4000, 3000, 2)) is False
    assert candidate(16 * 1024 * 1024, (320, 240, 2)) is True


def test_visible_selection_and_throttle():
    logic = _logic()
    intersects = logic["rect_intersects"]
    assert intersects((0, 0, 100, 100), (50, 50, 100, 100))
    assert not intersects((0, 0, 100, 100), (100, 0, 100, 100))
    assert not intersects((0, 500, 100, 100), (0, 0, 100, 400))
    select = logic["select_animation_slots"]
    # 表示中だけ・同時再生上限まで・登録順
    assert select([True, False, True, True], limit=2) == [0, 2]
    assert select([False, False]) == []
    assert select([True] * 20) == list(range(8))
    update = logic["should_update_frame"]
    assert update(None, 0.0) is True
    assert update(1.0, 1.01) is False
    assert update(1.0, 1.06) is True


def test_setting_default_off_and_roundtrip(tmp_path):
    # 重さ配慮で既定オフ（明示的にオンにしたときだけ再生）
    assert Settings().animate_gif_thumbnails is False
    path = tmp_path / "config.json"
    settings = Settings()
    settings.animate_gif_thumbnails = True
    settings.save(path)
    assert Settings.load(path).animate_gif_thumbnails is True
    # 手編集で壊れた値は既定オフへ（勝手に再生しない）
    data = json.loads(path.read_text(encoding="utf-8"))
    data["animate_gif_thumbnails"] = "yes"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert Settings.load(path).animate_gif_thumbnails is False


def test_wiring():
    dialog = (SRC / "settings_dialog.py").read_text(encoding="utf-8")
    assert "animate_gif_thumbnails_check" in dialog
    assert "GIFサムネイルを再生する" in dialog
    assert "settings.animate_gif_thumbnails" in dialog

    player = (SRC / "gifthumb.py").read_text(encoding="utf-8")
    # 型宣言スロット（素のlambdaでは実機で列挙型を変換できない）
    assert "@Slot(QImageReader.ImageReaderError)" in player
    assert "movie.error.connect(self._movie_error_slot)" in player
    assert "movie.finished.connect(self._movie_finished_slot)" in player
    assert "movie.frameChanged.connect(self._movie_frame_slot)" in player
    assert "@Slot(int)" in player
    assert "QMovie.CacheMode.CacheNone" in player
    # ループはビューアと共通判定、正常終了はエラーにしない
    assert "gif_should_repeat(" in player
    assert "entry.finished = True" in player
    # 表示中判定・同時上限・間引き
    assert "select_animation_slots(visible_flags)" in player
    assert "should_update_frame(" in player
    assert "isMinimized" in player

    popup = (SRC / "popupops.py").read_text(encoding="utf-8")
    assert "_register_gif_thumbnail(" in popup
    assert "begin_view(" in popup
    assert "forget_urls(all_keys)" in popup
    # BEアイコン・YouTubeは静止画のまま、旧世代結果は当てない
    assert "is_be_icon_https_url(url)" in popup
    assert "_thumbnail_generation_current(view, generation)" in popup

    threadops = (SRC / "threadops.py").read_text(encoding="utf-8")
    # サムネイル埋め込みオフでも再生が残らない
    assert "_gif_player.begin_view(view, None, False)" in threadops
    for name in ("logcleanops.py", "image_replace_ops.py"):
        text = (SRC / name).read_text(encoding="utf-8")
        assert "_gif_player.clear_all()" in text
