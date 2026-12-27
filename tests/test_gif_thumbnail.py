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
    names = {"gif_thumbnail_candidate", "gif_thumbnail_static_reason",
             "rect_intersects", "select_animation_slots",
             "should_update_frame"}
    nodes = [n for n in tree.body
             if isinstance(n, ast.FunctionDef) and n.name in names]
    assert {n.name for n in nodes} == names
    consts = [n for n in tree.body if isinstance(n, ast.Assign)
              and getattr(n.targets[0], "id", "").startswith(
                  ("MAX_", "MIN_", "DEFAULT_"))]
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
    # 既定上限32MB: 17.1MB級は再生候補（旧固定16MBで
    # 静止画のままだった実機報告の回帰防止）
    assert candidate(int(17.1 * 1024 * 1024), (320, 240, 2)) is True
    assert candidate(32 * 1024 * 1024, (320, 240, 2)) is True
    assert candidate(33 * 1024 * 1024, (320, 240, 2)) is False
    # サイズ上限は設定で変更できる
    assert candidate(33 * 1024 * 1024, (320, 240, 2),
                     max_bytes=64 * 1024 * 1024) is True
    assert candidate(int(17.1 * 1024 * 1024), (320, 240, 2),
                     max_bytes=16 * 1024 * 1024) is False
    # 画素上限はビューアと同等（約1600万画素）
    assert candidate(1000, (4000, 3000, 2)) is True
    assert candidate(1000, (5000, 4000, 2)) is False
    # 上限超えは理由が出る（静止画GIFには理由なし）
    reason = _logic()["gif_thumbnail_static_reason"]
    assert "32MB" in reason(33 * 1024 * 1024, (320, 240, 2))
    assert reason(int(17.1 * 1024 * 1024), (320, 240, 2)) == ""
    assert reason(1000, (320, 240, 1)) == ""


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
    # 大きいGIFが複数あっても同時再生の合計量で抑える
    # （入らない分は待ち、後ろの小さい分は再生する）
    mb = 1024 * 1024
    assert select([True] * 4, weights=[(30 * mb, 0), (30 * mb, 0),
                                       (30 * mb, 0), (1 * mb, 0)]
                  ) == [0, 1, 3]
    # サイズ上限を上げたら合計上限も追随して1件は必ず動く
    assert select([True, True], weights=[(100 * mb, 0), (1 * mb, 0)],
                  total_byte_budget=128 * mb) == [0, 1]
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
    # サイズ上限は既定32MB・設定で変更・壊れた値は既定へ
    assert Settings().gif_thumbnail_max_mb == 32
    settings.gif_thumbnail_max_mb = 64
    settings.save(path)
    assert Settings.load(path).gif_thumbnail_max_mb == 64
    data = json.loads(path.read_text(encoding="utf-8"))
    data["gif_thumbnail_max_mb"] = "big"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert Settings.load(path).gif_thumbnail_max_mb == 32
    data["gif_thumbnail_max_mb"] = 9999
    path.write_text(json.dumps(data), encoding="utf-8")
    assert Settings.load(path).gif_thumbnail_max_mb == 128


def test_wiring():
    dialog = ((SRC / "settings_dialog.py").read_text(encoding="utf-8") + (SRC / "settings_pages.py").read_text(encoding="utf-8"))
    assert "animate_gif_thumbnails_check" in dialog
    assert "GIFサムネイルを再生する" in dialog
    assert "settings.animate_gif_thumbnails" in dialog
    assert "gif_thumbnail_max_mb_spin" in dialog
    assert "GIFサムネイルのサイズ上限" in dialog
    assert "settings.gif_thumbnail_max_mb" in dialog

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
    assert "select_animation_slots(" in player
    assert "def set_max_bytes" in player
    assert "take_static_reason" in player
    assert "should_update_frame(" in player
    assert "isMinimized" in player

    popup = ((SRC / "popupops.py").read_text(encoding="utf-8") + (SRC / "thumbnailops.py").read_text(encoding="utf-8"))
    assert "_register_gif_thumbnail(" in popup
    assert "begin_view(" in popup
    assert "forget_urls(all_keys)" in popup
    # BEアイコン・YouTubeは静止画のまま、旧世代結果は当てない
    assert "is_be_icon_https_url(url)" in popup
    assert "_thumbnail_generation_current(view, generation)" in popup
    # 設定の上限をプレイヤーとキャッシュ読み込みへ同期する
    assert "player.set_max_bytes(" in popup
    assert "path.stat().st_size > player.max_bytes" in popup
    assert "take_static_reason(url, body)" in popup

    threadops = (SRC / "threadops.py").read_text(encoding="utf-8")
    # サムネイル埋め込みオフでも再生が残らない
    assert "_gif_player.begin_view(view, None, False)" in threadops
    for name in ("logcleanops.py", "image_replace_ops.py"):
        text = (SRC / name).read_text(encoding="utf-8")
        assert "_gif_player.clear_all()" in text


def test_adjacent_audit_20261225():
    # 自己監査（再ビルド前）で見つけた相互作用の回帰防止
    player = (SRC / "gifthumb.py").read_text(encoding="utf-8")
    # 理由表示（DAT落ち等）へ差し替えたビューだけ捨てる経路。
    # 全体設定を変える begin_view(False) では他タブまで止まる
    assert "def discard_view(self, view)" in player
    threadops = (SRC / "threadops.py").read_text(encoding="utf-8")
    assert "_gif_player.discard_view(view)" in threadops
    # 設定オフでは止めるだけでなく entry を全部捨てる。残すと
    # 閉じたタブのビュー・文書とGIF本文を保持し続け、タイマー
    # 停止後は掃除の機会も無くなる（本文保持だけ上限つきで残す）
    begin = player.split("def begin_view", 1)[1].split(
        "def register", 1)[0]
    assert "self._entries.clear()" in begin
    assert "self.stop_all()" not in begin
    # 開始済みなのに正常終了でも意図的停止でもなく止まった分は
    # 表示判定のたびに再開を繰り返さず静止画へ縮退する
    # （ビューアの gif_stopped_unexpectedly と共通判定）
    assert "gif_stopped_unexpectedly(" in player
    start = player.split("def _start", 1)[1].split(
        "def _fail", 1)[0]
    assert "self._fail(entry)" in start
    # 最終フレームは間引きで落とさない（ループしないGIFが
    # 1つ前のフレームで止まって見えるのを防ぐ）
    finished = player.split("def _movie_finished_slot", 1)[1].split(
        "def _movie_frame_slot", 1)[0]
    assert "movie.currentPixmap()" in finished
    assert "self._show_pixmap(entry, pixmap)" in finished
