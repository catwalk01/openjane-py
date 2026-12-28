"""画像キャッシュビューワー（履歴・絞り込み・タグ・メモ）。"""

import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.cacheindex import (CacheEntry, CacheIndexStore,
                                 classify_kind, digest_for_key,
                                 filter_entries, format_size,
                                 merge_entries, parse_tags,
                                 scan_cache_files)
from openjane.keyconf import DEFAULT_ACTIONS
from openjane.paths import CONFIG_FILES

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def _entry(digest_char, url="", fetched=0.0, size=0,
           kind="image", tags=(), memo=""):
    return CacheEntry(
        digest=digest_char * 64, path=Path("/tmp/x.vch"),
        url=url, fetched_at=fetched, size=size, kind=kind,
        tags=tags, memo=memo)


def test_record_and_reload_keeps_tags_and_memo(tmp_path):
    store = CacheIndexStore(tmp_path)
    digest = store.record(
        "https://example.com/a.jpg",
        "https://example.com/a.jpg", 1234, fetched_at=1000.0)
    assert digest == digest_for_key("https://example.com/a.jpg")
    assert store.set_tags_memo(digest, "猫, 犬 猫", "メモです")
    assert store.save() == ""
    # 取り直し（再記録）でタグ・メモが消えない
    store.record("https://example.com/a.jpg",
                 "https://example.com/a.jpg", 2000,
                 fetched_at=2000.0)
    assert store.save() == ""
    loaded = CacheIndexStore(tmp_path)
    loaded.load()
    item = loaded.entries[digest]
    assert item["url"] == "https://example.com/a.jpg"
    assert item["size"] == 2000
    assert item["fetched_at"] == 2000.0
    assert item["tags"] == ["猫", "犬"]
    assert item["memo"] == "メモです"
    assert loaded.all_tags() == ["犬", "猫"]


def test_broken_index_is_tolerated(tmp_path):
    (tmp_path / "image_cache_index.json").write_text(
        "{壊れた", encoding="utf-8")
    store = CacheIndexStore(tmp_path)
    store.load()
    assert store.entries == {}
    assert store.load_error
    store.record("https://example.com/b.png",
                 "https://example.com/b.png", 10)
    assert store.save() == ""
    data = json.loads(
        (tmp_path / "image_cache_index.json").read_text(
            encoding="utf-8"))
    assert len(data["entries"]) == 1


def test_scan_and_merge_old_cache_without_index(tmp_path):
    cache = tmp_path / "VwCache"
    cache.mkdir()
    known = digest_for_key("https://example.com/a.jpg")
    old = "a" * 64
    (cache / f"{known}.vch").write_bytes(b"x" * 100)
    (cache / f"{old}.vch").write_bytes(b"y" * 50)
    (cache / "not-a-cache.txt").write_bytes(b"z")
    (cache / "short.vch").write_bytes(b"z")
    (cache / f"{'b' * 64}.vch").write_bytes(b"")  # 空は除く
    os.utime(cache / f"{old}.vch", (500.0, 500.0))
    scanned = scan_cache_files(cache)
    assert {d for d, _p, _m, _s in scanned} == {known, old}
    index = {known: {"url": "https://example.com/a.jpg",
                     "fetched_at": 900.0, "size": 999,
                     "kind": "image", "tags": ["猫"],
                     "memo": "m"}}
    entries = {e.digest: e
               for e in merge_entries(scanned, index)}
    # サイズは実ファイル優先、取得日時は索引優先
    assert entries[known].size == 100
    assert entries[known].fetched_at == 900.0
    assert entries[known].tags == ("猫",)
    # 索引の無い旧キャッシュはURL不明・更新日時で出る
    assert entries[old].url == ""
    assert entries[old].kind == "unknown"
    assert entries[old].fetched_at == 500.0
    assert scan_cache_files(tmp_path / "無い") == []
    assert scan_cache_files(None) == []


def test_filter_by_date_size_tag_kind_and_query():
    now = time.time()
    entries = [
        _entry("1", "https://example.com/cat.jpg",
               now - 3600, 2 * 1024 * 1024, tags=("猫",),
               memo="かわいい"),
        _entry("2", "https://example.com/dog.jpg",
               now - 40 * 86400, 100, tags=("犬",)),
        _entry("3", "https://img.5ch.io/ico/x.gif",
               now - 60, 300, kind="be"),
        _entry("4", "", now - 120, 5 * 1024 * 1024,
               kind="unknown"),
    ]
    # 既定は取得日時の新しい順
    assert [e.digest[0] for e in filter_entries(entries)] == \
        ["3", "4", "1", "2"]
    assert [e.digest[0] for e in filter_entries(
        entries, sort="size_desc")] == ["4", "1", "3", "2"]
    assert [e.digest[0] for e in filter_entries(
        entries, date_from=now - 7 * 86400)] == ["3", "4", "1"]
    assert [e.digest[0] for e in filter_entries(
        entries, size_min=1024 * 1024)] == ["4", "1"]
    assert [e.digest[0] for e in filter_entries(
        entries, size_max=1000)] == ["3", "2"]
    assert [e.digest[0] for e in filter_entries(
        entries, tag="猫")] == ["1"]
    assert [e.digest[0] for e in filter_entries(
        entries, kind="be")] == ["3"]
    assert [e.digest[0] for e in filter_entries(
        entries, query="かわいい")] == ["1"]
    assert [e.digest[0] for e in filter_entries(
        entries, query="example 猫")] == ["1"]
    assert filter_entries(entries, query="存在しない") == []


def test_classify_and_parse_tags_and_format():
    assert classify_kind("https://example.com/a.jpg") == "image"
    assert classify_kind(
        "https://i.ytimg.com/vi/x/hqdefault.jpg") == "youtube"
    assert classify_kind("sssp://img.5ch.io/ico/x.gif") == "be"
    assert classify_kind(
        "https://example.com/v.mp4",
        "https://example.com/v.mp4#video-thumb") == "video_frame"
    assert parse_tags(" 猫、犬  猫 #鳥 ") == ("猫", "犬", "鳥")
    assert parse_tags("") == ()
    assert format_size(512) == "512B"
    assert format_size(1536) == "1.5KB"
    assert format_size(3 * 1024 * 1024) == "3.0MB"


def test_prune_keeps_tagged_and_present(tmp_path, monkeypatch):
    import openjane.cacheindex as cacheindex
    monkeypatch.setattr(cacheindex, "MAX_INDEX_ENTRIES", 2)
    store = CacheIndexStore(tmp_path)
    digests = []
    for i in range(4):
        digests.append(store.record(
            f"https://example.com/{i}.jpg",
            f"https://example.com/{i}.jpg", 10,
            fetched_at=float(i)))
    store.set_tags_memo(digests[0], "残す", "")
    removed = store.prune({digests[3]})
    assert removed == 2
    assert digests[0] in store.entries  # タグ付きは残る
    assert digests[3] in store.entries  # 実体ありは残る


def test_wiring_menu_keyconf_and_recording_paths():
    assert DEFAULT_ACTIONS["show_cache_viewer"][1] == \
        "画像キャッシュ履歴を表示"
    assert DEFAULT_ACTIONS["show_cache_viewer"][0] == ""
    assert "image_cache_index.json" in CONFIG_FILES
    menus = _src("menus.py")
    assert '"show_cache_viewer"' in menus
    assert 'view_menu.addAction(a["show_cache_viewer"])' in menus
    app = _src("app.py")
    assert "CacheViewerOpsMixin" in app
    assert "close_cache_viewer_for_exit" in app
    # 取得経路すべてが履歴へ記録する
    assert "record_image_cache" in _src("thumbnailops.py")
    assert "on_cache_saved" in _src("image_viewer.py")
    assert 'kind="video_frame"' in _src("videoops.py")
    # まっさら化でキャッシュごと消すときは索引も消す
    assert "clear_all" in _src("logcleanops.py")
    # プロファイル複製で履歴を写さない
    assert "image_cache_index" not in _src("profiles.py")
