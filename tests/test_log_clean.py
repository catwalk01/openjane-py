"""datログ一括削除（まっさら化）と初期状態のテスト。"""

from pathlib import Path

from openjane.external import ExternalBoards
from openjane.favorites import Favorites
from openjane.logclean import (delete_scanned, format_bytes,
                               is_external_board_url,
                               scan_log_dir, strip_external_boards)
from openjane.model import Board
from openjane.search import LogSearch

ROOT = Path(__file__).resolve().parents[1]


def _make_log(root: Path) -> None:
    kenmo = root / "2ch" / "雑談系２" / "ニュー速(嫌儲)"
    kenmo.mkdir(parents=True)
    (kenmo / "1234567890.dat").write_bytes(b"dat-body")
    (kenmo / "1234567890.idx").write_bytes(
        "スレタイ\r\n\r\n1\r\n0\r\n\r\n"
        "https://greta.5ch.io/poverty\r\n".encode("cp932"))
    (kenmo / "subject.txt").write_bytes(b"1234567890.dat<>title (1)\n")
    ext = root / "2ch" / "外部板" / "貧困板"
    ext.mkdir(parents=True)
    (ext / "1797480090.dat").write_bytes(b"ext-dat")
    (ext / "1797480090.idx").write_bytes(
        "外部スレ\r\n\r\n1\r\n0\r\n\r\n"
        "http://kenmo.org/poverty\r\n".encode("cp932"))
    (root / "2ch" / "bbsmenu.dat").write_bytes(b"<html>")
    (root / "2ch" / "bbsmenu.idx").write_bytes(b"2ch\r\n")
    cache = root / "VwCache"
    cache.mkdir()
    (cache / "img.vch").write_bytes(b"cache")
    # 消してはいけないもの
    (root / "mouse.dat").write_bytes(b"gesture")  # 旧設定
    (root / "config.json").write_text("{}", encoding="utf-8")
    (root / "crash.log").write_text("crash", encoding="utf-8")
    (root / "search.db").write_bytes(b"db")


def test_scan_counts_dat_boards_external_and_cache(tmp_path):
    _make_log(tmp_path)
    scan = scan_log_dir(tmp_path)
    assert scan.dat_count == 2
    assert scan.board_count == 2
    assert scan.external_board_count == 1
    assert scan.cache_files == 1
    # mouse.dat（旧設定）は対象に入らない
    assert all(p.name != "mouse.dat" for p in scan.log_paths)
    assert scan.log_bytes > 0


def test_delete_removes_logs_keeps_config_and_crash(tmp_path):
    _make_log(tmp_path)
    scan = scan_log_dir(tmp_path)
    result = delete_scanned(scan, tmp_path, include_cache=True)
    assert result.errors == []
    assert result.deleted_files == scan.total_files
    assert not list(tmp_path.rglob("*.dat")) or all(
        p.name == "mouse.dat" for p in tmp_path.rglob("*.dat"))
    assert (tmp_path / "mouse.dat").exists()
    assert (tmp_path / "config.json").exists()
    assert (tmp_path / "crash.log").exists()
    assert (tmp_path / "search.db").exists()  # 索引は中身だけ空に
    assert not (tmp_path / "VwCache").exists()
    assert not (tmp_path / "2ch").exists()  # 空フォルダは畳む


def test_delete_without_cache_keeps_vwcache(tmp_path):
    _make_log(tmp_path)
    scan = scan_log_dir(tmp_path)
    delete_scanned(scan, tmp_path, include_cache=False)
    assert (tmp_path / "VwCache" / "img.vch").exists()


def test_scan_empty_dir_is_clean(tmp_path):
    scan = scan_log_dir(tmp_path / "Log")
    assert scan.dat_count == 0
    assert scan.total_files == 0


def test_external_board_url_detection():
    assert is_external_board_url("http://kenmo.org/poverty/")
    assert is_external_board_url("https://eddibb.cc/live/")
    assert not is_external_board_url("https://greta.5ch.io/poverty/")
    assert not is_external_board_url("https://headline.5ch.io/bbynamazu/")
    assert not is_external_board_url("")
    assert not is_external_board_url("local://search")


def test_strip_external_boards_keeps_5ch_custom():
    boards = [
        Board(name="嫌儲.org", url="https://kenmo.org/poverty/",
              category="外部板"),
        Board(name="ニュー速(嫌儲)",
              url="https://greta.5ch.io/poverty/",
              category="雑談系２"),
        Board(name="地震速報",
              url="https://headline.5ch.io/bbynamazu/",
              category="お気に入り板"),
    ]
    kept, custom, removed = strip_external_boards(
        boards, {"外部板", "お気に入り板"})
    assert removed == 1
    assert [b.name for b in kept] == ["ニュー速(嫌儲)", "地震速報"]
    # 空になった外部板カテゴリは落とし、5chだけのカスタムは残す
    assert custom == {"お気に入り板"}


def test_format_bytes():
    assert format_bytes(0) == "0 B"
    assert format_bytes(512) == "512 B"
    assert format_bytes(2048) == "2.0 KB"
    assert format_bytes(3 * 1024 * 1024) == "3.0 MB"


def test_fresh_install_defaults_are_empty(tmp_path):
    # 新規インストール相当: 設定ファイルが無ければ
    # 外部板・お気に入りとも空で始まる
    assert ExternalBoards.load(
        tmp_path / "external_boards.json").boards == []
    assert Favorites.load(tmp_path / "favorites.json").items == []
    scan = scan_log_dir(tmp_path / "Log")
    assert scan.dat_count == 0


def test_no_bundled_dat_logs_or_external_defaults():
    # sample / skins / packaging に datログや外部板の既定登録を
    # 同梱していない（嫌儲・kenmo等の初期投入が無い）
    for folder in ("sample", "skins", "packaging"):
        for path in (ROOT / folder).rglob("*"):
            if not path.is_file() \
                    or "__pycache__" in path.parts:
                continue
            if path.suffix.lower() == ".dat":
                # 設定サンプル（mouse/command/URLExec）だけ許す
                assert path.name in (
                    "mouse.dat", "command.dat", "URLExec.dat"), path
            if path.suffix.lower() in (".txt", ".ini", ".py",
                                       ".spec", ".html", ".css"):
                text = path.read_text(
                    encoding="utf-8", errors="replace")
                assert "kenmo.org" not in text, path
                assert "ニュー速(嫌儲)" not in text, path
    spec = (ROOT / "packaging" / "openjane.spec").read_text(
        encoding="utf-8")
    assert "Log" not in spec.split("datas=")[1].split("]")[0]
    assert "sample" not in spec.split("datas=")[1].split("]")[0]


def test_search_clear_all_empties_index(tmp_path):
    log = tmp_path / "2ch" / "カテゴリ" / "板"
    log.mkdir(parents=True)
    (log / "111.dat").write_bytes(
        "名無し<>sage<>2026/01/01 ID:x<> 本文テストです <>タイトル\n"
        .encode("cp932"))
    searcher = LogSearch(tmp_path, tmp_path / "search.db")
    assert searcher.index_all() >= 1
    assert searcher.search("本文テスト")
    searcher.clear_all()
    assert searcher.search("本文テスト") == []


def test_clean_action_wiring():
    # メニュー／keyconf／ジェスチャ登録と確認既定いいえ
    menus = (ROOT / "src/openjane/menus.py").read_text(
        encoding="utf-8")
    assert '"clean_all_logs": self.clean_all_logs_action' in menus
    assert 'tool_menu.addAction(a["clean_all_logs"])' in menus
    keyconf = (ROOT / "src/openjane/keyconf.py").read_text(
        encoding="utf-8")
    assert '"clean_all_logs": ("", ' in keyconf  # 既定未割り当て
    ops = (ROOT / "src/openjane/logcleanops.py").read_text(
        encoding="utf-8")
    assert "setDefault(True)" in ops  # やめるが既定
    assert "favorites_check.setChecked(False)" in ops
    assert "external_check.setChecked(True)" in ops
    app = (ROOT / "src/openjane/app.py").read_text(encoding="utf-8")
    assert "LogCleanOpsMixin" in app
