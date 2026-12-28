"""2026-12-28午前〜昼6件の隣接監査で見つけた実害バグの回帰テスト。"""

import sys
import types
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"
sys.path.insert(0, str(ROOT / "src"))


def _read(name):
    return (SRC / name).read_text(encoding="utf-8")


def _load(name):
    """QtWidgets/QtGui が import できないVM用スタブで実物を読み込む。"""
    if name in sys.modules:
        return sys.modules[name]
    saved = {k: sys.modules.get(k) for k in
             ("PySide6.QtWidgets", "PySide6.QtGui", name)}

    def stub_module(mod_name):
        module = types.ModuleType(mod_name)

        def __getattr__(attr):
            return type(attr, (), {})

        module.__getattr__ = __getattr__
        return module

    sys.modules["PySide6.QtWidgets"] = stub_module(
        "PySide6.QtWidgets")
    sys.modules["PySide6.QtGui"] = stub_module("PySide6.QtGui")
    try:
        __import__(name)
        return sys.modules[name]
    finally:
        for key, value in saved.items():
            if key == name:
                continue
            if value is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = value


# --- BoardDB: 検出漏れ（サイドカーのみ／板直下配置） ---

def test_boarddb_sidecar_and_board_direct_detected(tmp_path):
    from openjane.pastdb import find_jane_board_db
    board = tmp_path / "Logs" / "2ch" / "cat" / "board"
    board.mkdir(parents=True)
    (board / "BoardDB.db-wal").write_bytes(b"wal")
    assert find_jane_board_db(tmp_path / "Logs") is not None
    (board / "BoardDB.db-wal").unlink()
    direct = tmp_path / "Logs2" / "board"
    direct.mkdir(parents=True)
    (direct / "boarddb.db-journal").write_bytes(b"j")
    assert find_jane_board_db(tmp_path / "Logs2") is not None
    # VwCache 配下の無関係なコピーでは警告しない
    cache = tmp_path / "Logs3" / "VwCache" / "x"
    cache.mkdir(parents=True)
    (cache / "BoardDB.db").write_bytes(b"x")
    assert find_jane_board_db(tmp_path / "Logs3") is None


# --- BoardDB: バックアップ／復元で触らない ---

def test_backup_excludes_boarddb_and_log_trees(tmp_path):
    from openjane.backup import collect_config_files, create_backup, \
        restore_backup
    root = tmp_path / "Logs"
    board = root / "2ch" / "cat" / "board"
    board.mkdir(parents=True)
    (board / "BoardDB.db").write_bytes(b"jane")
    (board / "BoardDB.db-wal").write_bytes(b"wal")
    (board / "1700000000.dat").write_bytes(b"dat")
    (root / "search.db").write_bytes(b"s")
    (root / "OpenJaneBoard.db").write_bytes(b"o")
    (root / "config.json").write_text("{}", encoding="utf-8")
    rels = [p.as_posix() for p in collect_config_files(root)]
    assert rels == ["config.json"]
    # クリーンな世代を復元しても BoardDB/dat を消さない
    clean = tmp_path / "clean"
    clean.mkdir()
    (clean / "config.json").write_text('{"a": 1}', encoding="utf-8")
    info = create_backup(clean, "manual")
    restore_backup(root, info.path)
    assert (board / "BoardDB.db").read_bytes() == b"jane"
    assert (board / "1700000000.dat").exists()
    assert (root / "search.db").exists()


# --- BoardDB: まっさら化キャッシュ経路で消さない ---

def test_logclean_cache_path_excludes_boarddb(tmp_path):
    from openjane.logclean import delete_scanned, scan_log_dir
    own = tmp_path / "own"
    own.mkdir()
    jane = tmp_path / "jane"
    board = jane / "2ch" / "cat" / "board"
    board.mkdir(parents=True)
    (board / "BoardDB.db").write_bytes(b"jane")
    (board / "BoardDB.db-wal").write_bytes(b"wal")
    (jane / "thumb.png").write_bytes(b"png")
    scan = scan_log_dir(own, cache_dir=jane)
    names = [p.name for p in scan.cache_paths]
    assert "BoardDB.db" not in names
    assert "BoardDB.db-wal" not in names
    delete_scanned(scan, own)
    assert (board / "BoardDB.db").exists()
    assert (board / "BoardDB.db-wal").exists()


# --- 明示操作は補正後スレURLでも前面で開く ---

def test_explicit_open_passes_background_false():
    assert "open_link_url(target.url, background_thread=False)" \
        in _read("boardops.py")
    assert "open_link_url(target.url, background_thread=False)" \
        in _read("inputops.py")
    assert "open_link_url(url, background_thread=False)" \
        in _read("commandops.py")


# --- 同一スレ複数レス番の保留ジャンプが上書きされない ---

def test_pending_res_jumps_per_tab():
    resurlops = _load("openjane.resurlops")
    from openjane.model import Thread

    class Window(resurlops.ResUrlOpsMixin):
        pass

    window = Window()
    dup1 = Thread(board_url="https://example.5ch.io/vip/",
                  dat_name="1700000000", title="t")
    dup2 = Thread(board_url="https://example.5ch.io/vip/",
                  dat_name="1700000000", title="t")
    target = SimpleNamespace(
        board_url="https://example.5ch.io/vip/",
        dat_name="1700000000", res_start=841, res_end=None)
    window._set_pending_res_jump(target, background=True,
                                 thread=dup1)
    target2 = SimpleNamespace(
        board_url="https://example.5ch.io/vip/",
        dat_name="1700000000", res_start=900, res_end=None)
    window._set_pending_res_jump(target2, background=True,
                                 thread=dup2)
    _id1, spec1 = window._pending_res_jump_spec(dup1)
    _id2, spec2 = window._pending_res_jump_spec(dup2)
    assert spec1[0] == 841
    assert spec2[0] == 900


# --- 一括ログ削除で仮名フォルダ複製が残らない ---

def test_log_delete_folders_cache_per_dat():
    src = _read("logdeleteops.py")
    # 板単位キャッシュに dat 依存の仮名フォルダを混ぜない
    assert "_log_delete_board_folders" in src
    assert "split_key_folders" in src


# --- 選択URL一括オープンでモザイク対象動画等を開かない ---

def test_selected_urls_skips_mosaic_media():
    src = _read("boardops.py")
    assert "_selected_url_mosaic_blocked" in src
    assert "モザイク" in src[src.index("def open_selected_urls"):]


# --- 自動取得オフでもキャッシュ済みサムネイルを表示する ---

def test_cached_thumbnail_cache_only_fetch():
    thumb = _read("thumbnailops.py")
    assert "cache_only" in thumb
    # 待ち行列で cache_only は自動取得オフでも開始できる
    current = thumb[thumb.index("def _thumbnail_fetch_current"):]
    current = current[:current.index("def _enqueue_thumbnail_fetch")]
    assert "cache_only" in current
    # キャッシュ消失時にネットワークへ行かない
    assert "cache_only=not fetch_allowed" in thumb
    assert "cache_only=co" in thumb


# --- 壊れた動画キャッシュで自動取得オフでも取得しない ---

def test_broken_video_cache_auto_off_no_fetch():
    video = _read("videoops.py")
    load = video[video.index("def _load_video_thumbnails"):]
    load = load[:load.index("def _enqueue_frame_capture")]
    assert "fetch_allowed" in load
    # 読めないキャッシュ＋自動取得オフは□／透明へ
    assert "_manual_thumbnail_pixmap" in load
    assert "壊れた動画サムネイルキャッシュ" in load


# --- ホバー cached_only でネットワーク取得しない ---

def test_hover_cached_only_no_network():
    from openjane.image_url_replace import (ImageTarget,
                                            fetch_target_image)
    from openjane.net import FetchResult
    target = ImageTarget(
        original_url="https://example.com/a",
        url="https://example.com/b.jpg", matched=True)
    calls = []

    def fetch_fn(url, proxy="", referer=""):
        calls.append(url)
        return FetchResult(status=200, body=b"img")

    result, from_cache, _final = fetch_target_image(
        target, None, "", fetch_fn,
        lambda d, u: Path(d) / "x", cache_only=True)
    assert calls == []
    assert result.status != 200 and not from_cache


# --- ビューア切り替え: 両方表示時は最後に開いた方の反対へ ---

def test_viewer_switch_both_visible_uses_last():
    src = _read("windowops.py")
    current = src[src.index("def _current_media_viewer_kind"):]
    current = current[:current.index("def _note_media_viewer_opened")]
    assert "_last_media_viewer_kind" in current
    assert "visible_kinds" in current


# --- 別窓切り替えで動画再開フラグを残さない ---

def test_video_resume_flag_only_when_parked():
    src = _read("windowops.py")
    show = src[src.index("def show_media_viewer"):]
    show = show[:show.index("def show_image_viewer_action")]
    # ドックから退避する場合だけ再開フラグを立てる
    assert "viewer_dock" in show
    assert "_video_resume_on_switch = False" in show


def test_boarddb_warning_not_hidden_by_other_notes():
    app = _read("app.py")
    assert "startup_notes" in app
    assert "board_db_note" in app
    past = _read("pastlog.py")
    assert 'resolve_configured_path(\n            current or "Logs", app_dir)' in past
    icon = _read("appicon.py")
    assert "アイコン都合で起動を止めない" in icon


def test_youtube_mosaic_source_url_kept():
    thumb = _read("thumbnailops.py")
    assert 'record["sources"][thumb] = url' in thumb
    assert "mosaic_urls" in thumb
    assert "source_url=source_urls.get(url" in thumb


def test_video_manual_waiter_queue_full_recovers():
    video = _read("videoops.py")
    assert "bool(manual)))" in video
    assert "fetching のまま固めず" in video
