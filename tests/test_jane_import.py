"""既存Janeフォルダからのインポート。"""

from pathlib import Path

from openjane.favorites import Favorite, Favorites
from openjane.janeimport import (execute_import,
                                 parse_jane_favorites,
                                 scan_jane_folder)
from openjane.ng import NGFilter


def _make_jane(root: Path) -> Path:
    jane = root / "JaneStyle"
    board = jane / "Logs" / "2ch" / "カテゴリ" / "板A"
    board.mkdir(parents=True)
    (board / "1234567890.dat").write_bytes(
        "名無し<>sage<>2026/01/01<>本文 <>スレタイ\n"
        .encode("cp932"))
    (board / "1234567890.idx").write_bytes(b"title\r\n")
    (board / "subject.txt").write_bytes(b"1234567890.dat<>x\n")
    (jane / "Logs" / "VwCache").mkdir()
    (jane / "Logs" / "VwCache" / "cache.vch").write_bytes(b"x")
    (jane / "jane2ch.brd").write_bytes(b"0,1\n")
    (jane / "keyconf.ini").write_text("[x]\n", encoding="utf-8")
    (jane / "ReplaceStr.txt").write_text("a\tb\n", encoding="utf-8")
    (jane / "NGnames.txt").write_bytes(
        "荒らし\n".encode("cp932"))
    (jane / "NGwords.txt").write_text("禁止語\n", encoding="utf-8")
    (jane / "BEIDList.txt").write_text(
        "user@example.com:secret\n", encoding="utf-8")
    (jane / "Jane2ch.ini").write_text("[x]\n", encoding="utf-8")
    (jane / "account.cfg").write_text("secret", encoding="utf-8")
    (jane / "favorites.dat").write_bytes((
        '<favorite top="0" selected="-1">'
        '<folder name="スタートアップ" expanded="true">'
        '<item name="板A" category="カテゴリ" board="板A" '
        'host="example.5ch.io" bbs="boarda" datname=""/>'
        '</folder>'
        '<item name="スレタイ" category="カテゴリ" board="板A" '
        'host="example.5ch.io" bbs="boarda" '
        'datname="1234567890"/>'
        '</favorite>').encode("cp932"))
    skin = jane / "skin" / "myskin"
    skin.mkdir(parents=True)
    (skin / "Res.html").write_text("<MESSAGE/>", encoding="utf-8")
    return jane


def test_scan_and_import(tmp_path):
    jane = _make_jane(tmp_path)
    config = tmp_path / "app" / "config"
    log = tmp_path / "app" / "Log"
    config.mkdir(parents=True)
    # 既存分: 設定は上書き＋退避、ログは上書きしない
    (config / "keyconf.ini").write_text("old", encoding="utf-8")
    existing_log = log / "2ch" / "カテゴリ" / "板A" \
        / "1234567890.dat"
    existing_log.parent.mkdir(parents=True)
    existing_log.write_bytes(b"current")
    Favorites(items=[Favorite(
        "board", "既存板", "https://example.5ch.io/old/")]).save(
            config / "favorites.json")
    ng = NGFilter()
    ng.add("word", "既存NG")
    ng.save(config / "ng.json")

    plan = scan_jane_folder(jane, config, log)
    categories = {item.category for item in plan.items}
    assert categories == {"logs", "favorites", "ng", "config",
                          "skin", "be"}
    assert any("Jane2ch.ini" in w for w in plan.warnings)
    assert any("account.cfg" in w for w in plan.warnings)

    result = execute_import(plan)
    assert not result.errors
    assert result.imported["favorites"] == 2
    assert result.imported["ng"] == 2
    assert result.imported["be"] == 1
    assert result.be_accounts[0]["mail"] == "user@example.com"
    # BEIDList は config へコピーしない
    assert not (config / "BEIDList.txt").exists()
    # 設定は上書きされ、旧分は退避されている
    assert (config / "keyconf.ini").read_text(
        encoding="utf-8") == "[x]\n"
    assert result.backup_dir
    assert (Path(result.backup_dir) / "keyconf.ini").read_text(
        encoding="utf-8") == "old"
    # 既存ログは巻き戻らない。新規 idx/subject は入る
    assert existing_log.read_bytes() == b"current"
    assert (existing_log.parent / "1234567890.idx").exists()
    assert result.skipped["logs"] == 1
    # VwCache は運ばない
    assert not (log / "VwCache").exists()
    # お気に入りはフォルダ名付きでマージ
    favs = Favorites.load(config / "favorites.json").items
    assert [f.name for f in favs] == [
        "既存板", "スタートアップ/板A", "スレタイ"]
    assert favs[2].kind == "thread"
    assert favs[2].dat_name == "1234567890"
    # NG はマージ＋NG*.txt も config へ
    rules = {(r.kind, r.pattern)
             for r in NGFilter.load(config / "ng.json").rules}
    assert rules == {("word", "既存NG"), ("name", "荒らし"),
                     ("word", "禁止語")}
    assert (config / "NGnames.txt").exists()
    # スキンは config/skin/<名前> へ
    assert (config / "skin" / "myskin" / "Res.html").exists()
    # 元フォルダは不変
    assert (jane / "keyconf.ini").read_text(
        encoding="utf-8") == "[x]\n"

    # 再実行してもお気に入り・NGは増えない
    plan2 = scan_jane_folder(jane, config, log)
    result2 = execute_import(plan2)
    assert result2.imported["favorites"] == 0
    assert result2.imported["ng"] == 0
    assert len(Favorites.load(config / "favorites.json").items) == 3


def test_parse_favorites_uri_and_dat_suffix(tmp_path):
    path = tmp_path / "favorites.dat"
    path.write_text(
        '<favorite><item name="スレ" '
        'URI="https://example.5ch.io/test/read.cgi/boarda/'
        '1234567890/" datName="1234567890.dat"/></favorite>',
        encoding="utf-8")
    favs = parse_jane_favorites(path)
    assert favs == [Favorite(
        "thread", "スレ", "https://example.5ch.io/boarda/",
        "1234567890")]


def test_scan_rejects_current_folders_and_empty(tmp_path):
    config = tmp_path / "config"
    log = tmp_path / "Log"
    config.mkdir()
    log.mkdir()
    plan = scan_jane_folder(config, config, log)
    assert not plan.items
    assert plan.warnings
    empty = tmp_path / "empty"
    empty.mkdir()
    plan = scan_jane_folder(empty, config, log)
    assert not plan.items
    assert any("見つかりません" in w for w in plan.warnings)


def test_settings_page_wiring():
    src = (Path(__file__).resolve().parents[1]
           / "src" / "openjane" / "settings_dialog.py").read_text(
               encoding="utf-8")
    assert 'add_page("データと接続", "Janeからインポート"' in src
    assert "scan_jane_folder" in src
    assert "execute_import" in src
    assert "setDefaultButton(QMessageBox.StandardButton.No)" in src


def test_scan_cancel_and_many_files(tmp_path):
    jane = tmp_path / "Jane"
    board = jane / "Logs" / "2ch" / "cat" / "board"
    board.mkdir(parents=True)
    for i in range(600):
        (board / f"{1000000000 + i}.dat").write_bytes(b"x" * 10)
    config = tmp_path / "config"
    log = tmp_path / "Log"
    config.mkdir()
    seen = []
    plan = scan_jane_folder(
        jane, config, log,
        progress=lambda count, size: seen.append((count, size)) or True)
    assert not plan.cancelled
    logs = [i for i in plan.items if i.category == "logs"][0]
    assert logs.count == 600
    assert logs.size == 6000
    assert seen  # 走査途中で進捗が来る
    # キャンセルすると部分計画では取り込めない
    plan = scan_jane_folder(
        jane, config, log, progress=lambda count, size: False)
    assert plan.cancelled
    assert not plan.items


def test_execute_byte_progress_and_cancel_mid_file(tmp_path):
    jane = tmp_path / "Jane"
    board = jane / "Logs" / "2ch" / "cat" / "board"
    board.mkdir(parents=True)
    big = board / "1234567890.dat"
    big.write_bytes(b"x" * (3 * 1024 * 1024))
    config = tmp_path / "config"
    log = tmp_path / "Log"
    config.mkdir()
    plan = scan_jane_folder(jane, config, log)
    calls = []
    result = execute_import(
        plan, progress=lambda done, total:
        calls.append((done, total)) or done < 1024 * 1024)
    assert result.cancelled
    dest = log / "2ch" / "cat" / "board" / "1234567890.dat"
    # 途中で止めたファイルは残らない（一時ファイルも）
    assert not dest.exists()
    assert not list(log.rglob("*.import-tmp"))
    assert calls and calls[-1][1] == 3 * 1024 * 1024
    # 最後まで行けばバイト進捗が満了する
    plan = scan_jane_folder(jane, config, log)
    calls.clear()
    result = execute_import(
        plan, progress=lambda done, total:
        calls.append((done, total)) or True)
    assert not result.cancelled
    assert dest.stat().st_size == 3 * 1024 * 1024
    assert calls[-1] == (3 * 1024 * 1024, 3 * 1024 * 1024)


def test_import_runs_in_worker_wiring():
    root = Path(__file__).resolve().parents[1]
    src = (root / "src" / "openjane"
           / "settings_dialog.py").read_text(encoding="utf-8")
    # 計画・実行ともGUIスレッド同期ではなくワーカー経由
    assert src.count("run_async_cancellable") >= 2
    assert "processEvents" not in src
    assert "progress.canceled.connect(cancel.set)" in src
    core = (root / "src" / "openjane"
            / "janeimport.py").read_text(encoding="utf-8")
    # 全件リスト化する rglob を使わない
    assert ".rglob(" not in core
