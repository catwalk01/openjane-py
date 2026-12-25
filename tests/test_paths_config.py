"""config フォルダ分離と旧配置からの移行のテスト。"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _src(name):
    return (ROOT / "src" / "openjane" / name).read_text(
        encoding="utf-8")


def test_migrate_old_layout_copy_not_move(tmp_path):
    from openjane.paths import migrate_to_config
    app = tmp_path / "app"
    log = app / "Log"
    config = app / "config"
    log.mkdir(parents=True)
    (app / "jane2ch.brd").write_bytes(b"brd")
    (app / "BEIDList.txt").write_text("a@example.jp:pw\n",
                                      encoding="utf-8")
    (log / "config.json").write_text('{"theme":"dark"}',
                                     encoding="utf-8")
    (log / "config.json.bak").write_text("{}", encoding="utf-8")
    (log / "favorites.json").write_text("[]", encoding="utf-8")
    (log / "mouse.dat").write_text("gesture", encoding="utf-8")
    (log / "Susie").mkdir()
    (log / "Susie" / "iftest.spi").write_bytes(b"spi")
    (log / "Sound").mkdir()
    (log / "Sound" / "new.wav").write_bytes(b"wav")
    # ログ寄りは移行しない
    (log / "search.db").write_bytes(b"db")
    (log / "crash.log").write_text("crash", encoding="utf-8")

    migrated, errors = migrate_to_config(config, [log], app_dir=app)
    assert errors == []
    assert (config / "jane2ch.brd").read_bytes() == b"brd"
    assert (config / "BEIDList.txt").exists()
    assert (config / "config.json").exists()
    assert (config / "config.json.bak").exists()
    assert (config / "favorites.json").exists()
    assert (config / "mouse.dat").exists()
    assert (config / "Susie" / "iftest.spi").exists()
    assert (config / "Sound" / "new.wav").exists()
    assert not (config / "search.db").exists()
    assert not (config / "crash.log").exists()
    # 元は消さない
    assert (app / "jane2ch.brd").exists()
    assert (log / "config.json").exists()
    assert "jane2ch.brd" in migrated


def test_new_config_wins_and_no_overwrite(tmp_path):
    from openjane.paths import migrate_to_config
    app = tmp_path / "app"
    log = app / "Log"
    config = app / "config"
    log.mkdir(parents=True)
    config.mkdir()
    (log / "config.json").write_text("old", encoding="utf-8")
    (config / "config.json").write_text("new", encoding="utf-8")
    (app / "jane2ch.brd").write_bytes(b"old")
    (config / "jane2ch.brd").write_bytes(b"new")
    migrate_to_config(config, [log], app_dir=app)
    assert (config / "config.json").read_text(
        encoding="utf-8") == "new"
    assert (config / "jane2ch.brd").read_bytes() == b"new"


def test_custom_log_dir_migrates_state_config_stays(tmp_path):
    from openjane.paths import prepare_paths
    app = tmp_path / "app"
    custom = tmp_path / "elsewhere" / "MyLog"
    custom.mkdir(parents=True)
    app.mkdir()
    (custom / "readstate.json").write_text("{}", encoding="utf-8")
    (custom / "drafts.json").write_text("[]", encoding="utf-8")
    paths = prepare_paths(custom, app / "config", app_dir=app)
    assert paths.log_dir == custom
    assert paths.config_dir == app / "config"
    assert (app / "config" / "readstate.json").exists()
    assert (app / "config" / "drafts.json").exists()
    assert paths.errors == []


def test_be_variant_name_normalized(tmp_path, monkeypatch):
    from openjane.paths import migrate_to_config
    app = tmp_path / "app"
    log = app / "Log"
    log.mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    (app / "beidlist.txt").write_text("a@example.jp:pw\n",
                                      encoding="utf-8")
    migrate_to_config(app / "config", [log], app_dir=app)
    assert (app / "config" / "BEIDList.txt").exists()


def test_find_be_list_prefers_config(tmp_path, monkeypatch):
    from openjane.be import find_be_list
    app = tmp_path / "app"
    config = app / "config"
    log = app / "Log"
    config.mkdir(parents=True)
    log.mkdir()
    (app / "BEIDList.txt").write_text("old", encoding="utf-8")
    (log / "BEIDList.txt").write_text("log", encoding="utf-8")
    (config / "BEIDList.txt").write_text("new", encoding="utf-8")
    assert find_be_list(config, log_dir=log, app_dir=app) == \
        config / "BEIDList.txt"
    # config に無ければ exe直下の旧配置へフォールバック
    (config / "BEIDList.txt").unlink()
    assert find_be_list(config, log_dir=log, app_dir=app) == \
        app / "BEIDList.txt"
    # 作業フォルダ（cwd）の BEIDList は拾わない
    work = tmp_path / "old-jane"
    work.mkdir()
    (work / "BEIDList.txt").write_text("cwd", encoding="utf-8")
    monkeypatch.chdir(work)
    (app / "BEIDList.txt").unlink()
    (log / "BEIDList.txt").unlink()
    assert find_be_list(config, log_dir=log, app_dir=app) is None


def test_legacy_config_dat_not_indexed(tmp_path):
    from openjane.paths import is_legacy_config_file
    from openjane.search import LogSearch
    log = tmp_path / "Log"
    board = log / "2ch" / "cat" / "board"
    board.mkdir(parents=True)
    (log / "mouse.dat").write_text("gesture", encoding="utf-8")
    dat = ("名無し<>sage<>2026/01/01(木) 00:00:00 ID:x<> "
           "本文テスト <>タイトル\n")
    (board / "1700000000.dat").write_bytes(
        dat.encode("cp932"))
    assert is_legacy_config_file(log / "mouse.dat", log)
    assert not is_legacy_config_file(board / "mouse.dat", log)
    searcher = LogSearch(log, log / "search.db")
    searcher.index_all()
    hits = searcher.search("本文テスト")
    assert len(hits) == 1
    assert hits[0].board == "board"


def test_config_skin_preferred_over_exe_skin(tmp_path):
    from openjane.skin import resolve_skin_dir
    exe = tmp_path / "app"
    for base in (exe / "skin", exe / "config" / "skin"):
        base.mkdir(parents=True)
        (base / "Res.html").write_text("<html></html>",
                                       encoding="utf-8")
    got = resolve_skin_dir("", "default", exe_dir=exe,
                           default_skin=tmp_path / "default")
    assert got.folder == exe / "config" / "skin"


def test_wiring_config_dir_everywhere():
    app = _src("app.py")
    assert "prepare_paths" in app
    assert 'BrdStore(self.config_dir)' in app
    assert 'CommandSet.load(self.config_dir)' in app
    assert 'BbsMenuStore(self.log_dir)' in app
    assert '"--config-dir"' in app
    # 設定・状態ファイルが Log 側へ書かれる経路が残っていない
    import glob
    import re
    from openjane.paths import CONFIG_FILES
    for fn in glob.glob(str(ROOT / "src" / "openjane" / "*.py")):
        text = Path(fn).read_text(encoding="utf-8")
        for name in re.findall(r'log_dir / "([^"]+)"', text):
            # exe直下Logの旧config.jsonからカスタムログ指定を
            # 読む移行用ポインタだけは例外（書き込みではない）
            if Path(fn).name == "app.py" and name == "config.json":
                continue
            assert name not in CONFIG_FILES, (fn, name)
    settings = _src("settings_dialog.py")
    assert "設定フォルダ" in settings
    assert "config_dir_label" in settings
    write = _src("write_dialog.py")
    assert "configフォルダのBEIDList.txt" in write
    assert "configフォルダに置いてください" in write


def test_portable_no_cwd_migration(tmp_path, monkeypatch):
    """作業フォルダが旧Janeでも brd/BE を拾わない。"""
    from openjane.paths import migrate_to_config
    app = tmp_path / "fresh-exe"
    log = app / "Log"
    log.mkdir(parents=True)
    work = tmp_path / "old-jane"
    work.mkdir()
    (work / "jane2ch.brd").write_bytes(b"kenmo")
    (work / "BEIDList.txt").write_text("a@example.jp:pw\n",
                                       encoding="utf-8")
    monkeypatch.chdir(work)
    migrated, errors = migrate_to_config(
        app / "config", [log], app_dir=app)
    assert errors == []
    assert migrated == []
    assert not (app / "config" / "jane2ch.brd").exists()
    assert not (app / "config" / "BEIDList.txt").exists()
    # exe直下の旧配置は従来どおり移行する
    (app / "jane2ch.brd").write_bytes(b"exe-brd")
    (app / "config" / ".migrated-v1").unlink()
    migrate_to_config(app / "config", [log], app_dir=app)
    assert (app / "config" / "jane2ch.brd").read_bytes() == b"exe-brd"


def test_portable_relative_paths_use_app_dir(tmp_path, monkeypatch):
    from openjane.paths import (default_app_dir, default_config_dir,
                                default_log_dir, prepare_paths,
                                resolve_configured_path)
    work = tmp_path / "old-jane"
    work.mkdir()
    monkeypatch.chdir(work)
    app = tmp_path / "app"
    app.mkdir()
    assert resolve_configured_path("MyLog", app) == app / "MyLog"
    assert resolve_configured_path(tmp_path / "abs", app) == \
        tmp_path / "abs"
    paths = prepare_paths("Log", "config", app_dir=app)
    assert paths.log_dir == app / "Log"
    assert paths.config_dir == app / "config"
    assert not (work / "Log").exists()
    assert not (work / "config").exists()
    # 既定も cwd 基準ではない
    assert default_app_dir() == ROOT
    assert default_log_dir() == ROOT / "Logs"
    assert default_config_dir() == ROOT / "config"


def test_portable_skin_relative_and_no_cwd(tmp_path, monkeypatch):
    from openjane.skin import resolve_skin_dir
    app = tmp_path / "app"
    (app / "myskin").mkdir(parents=True)
    (app / "myskin" / "Res.html").write_text(
        "<html></html>", encoding="utf-8")
    work = tmp_path / "old-jane"
    (work / "skin").mkdir(parents=True)
    (work / "skin" / "Res.html").write_text(
        "<html>cwd</html>", encoding="utf-8")
    monkeypatch.chdir(work)
    got = resolve_skin_dir("myskin", "default", exe_dir=app,
                           default_skin=tmp_path / "default")
    assert got.folder == app / "myskin"
    # 無指定では cwd の skin を拾わず既定へ落ちる
    # （exe直下の任意名スキンフォルダは従来どおり拾うので
    # 空の exe フォルダで確認する）
    empty_app = tmp_path / "empty-app"
    empty_app.mkdir()
    got = resolve_skin_dir("", "default", exe_dir=empty_app,
                           default_skin=tmp_path / "default")
    assert got.folder == tmp_path / "default"


def test_portable_logclean_does_not_touch_cwd(tmp_path, monkeypatch):
    from openjane.logclean import delete_legacy_state_copies
    app = tmp_path / "app"
    log = app / "Log"
    config = app / "config"
    log.mkdir(parents=True)
    config.mkdir()
    work = tmp_path / "old-jane"
    work.mkdir()
    for folder in (app, log, work):
        (folder / "favorites.json").write_text("[]", encoding="utf-8")
    monkeypatch.chdir(work)
    errors = delete_legacy_state_copies(
        ["favorites.json"], log, config, app_dir=app)
    assert errors == []
    assert not (app / "favorites.json").exists()
    assert not (log / "favorites.json").exists()
    assert (work / "favorites.json").exists()


def test_portable_no_appdata_or_cwd_search_in_code():
    for name in ("app.py", "paths.py", "be.py", "loglayout.py",
                 "skin.py", "logclean.py"):
        text = _src(name)
        assert "Path.cwd()" not in text, name
        assert "os.getcwd" not in text, name
        assert "migrate_legacy_log_dir" not in text, name
    assert 'environ.get("APPDATA"' not in _src("loglayout.py")
    assert "実行ファイル直下に保存されます" in _src("settings_dialog.py")
    assert "手動でコピー" in _src("settings_dialog.py")


def test_migration_marker_prevents_revival(tmp_path, monkeypatch):
    # config 側で消したファイルが旧配置から復活しない。
    # 後から増えた旧配置（カスタムログ）は移行される
    from openjane.paths import migrate_to_config
    monkeypatch.chdir(tmp_path)
    app = tmp_path / "app"
    log = app / "Log"
    config = app / "config"
    log.mkdir(parents=True)
    (log / "external_boards.json").write_text(
        '[{"name": "x", "url": "http://kenmo.org/poverty/"}]',
        encoding="utf-8")
    (app / "BEIDList.txt").write_text("a@example.jp:pw\n",
                                      encoding="utf-8")
    (log / "Susie").mkdir()
    (log / "Susie" / "iftest.spi").write_bytes(b"spi")
    migrated, errors = migrate_to_config(config, [log], app_dir=app)
    assert errors == []
    assert (config / ".migrated-v1").exists()
    # ユーザーが config 側で消した分は復活しない
    (config / "external_boards.json").unlink()
    (config / "BEIDList.txt").unlink()
    (config / "Susie" / "iftest.spi").unlink()
    migrate_to_config(config, [log], app_dir=app)
    assert not (config / "external_boards.json").exists()
    assert not (config / "BEIDList.txt").exists()
    assert not (config / "Susie" / "iftest.spi").exists()
    # 新しい旧配置（カスタムログ）からは移行される
    custom = tmp_path / "custom"
    custom.mkdir()
    (custom / "favorites.json").write_text("[]", encoding="utf-8")
    migrate_to_config(config, [custom, log], app_dir=app)
    assert (config / "favorites.json").exists()
    # マーカーを消せば取り込み直せる
    (config / ".migrated-v1").unlink()
    migrate_to_config(config, [log], app_dir=app)
    assert (config / "external_boards.json").exists()


def test_migration_error_does_not_record_marker(tmp_path,
                                               monkeypatch):
    from openjane.paths import migrate_to_config
    monkeypatch.chdir(tmp_path)
    app = tmp_path / "app"
    log = app / "Log"
    config = app / "config"
    log.mkdir(parents=True)
    config.mkdir(parents=True)
    (log / "config.json").write_text("{}", encoding="utf-8")
    (config / "config.json").mkdir()  # 同名フォルダで移行失敗
    _migrated, errors = migrate_to_config(config, [log],
                                          app_dir=app)
    assert errors
    assert not (config / ".migrated-v1").exists()


def test_be_list_marker_blocks_old_fallback(tmp_path, monkeypatch):
    from openjane.be import find_be_list
    monkeypatch.chdir(tmp_path)
    config = tmp_path / "config"
    log = tmp_path / "Log"
    config.mkdir()
    log.mkdir()
    (log / "BEIDList.txt").write_text("old", encoding="utf-8")
    (config / ".migrated-v1").write_text("{}", encoding="utf-8")
    # 移行済みで config に無ければ旧配置へフォールバックしない
    assert find_be_list(config, log_dir=log) is None


def test_search_db_from_other_log_root_is_cleared(tmp_path):
    """別フォルダの search.db を持ち込んでも旧本文が出ない。"""
    from openjane.search import LogSearch
    old_log = tmp_path / "old" / "Log"
    board = old_log / "2ch" / "cat" / "board"
    board.mkdir(parents=True)
    dat = ("名無し<>sage<>2026/01/01(木) 00:00:00 ID:x<> "
           "旧ログ本文 <>タイトル\n")
    (board / "1700000000.dat").write_bytes(dat.encode("cp932"))
    searcher = LogSearch(old_log, old_log / "search.db")
    searcher.index_all()
    assert len(searcher.search("旧ログ本文")) == 1
    searcher.db.close()
    # さらの Log へ search.db だけコピーされた状態
    import shutil
    new_log = tmp_path / "fresh" / "Log"
    new_log.mkdir(parents=True)
    shutil.copy2(old_log / "search.db", new_log / "search.db")
    fresh = LogSearch(new_log, new_log / "search.db")
    assert fresh.search("旧ログ本文") == []


def test_late_config_files_migrate_despite_old_marker(
        tmp_path, monkeypatch):
    # .migrated-v1 導入後に追加した command.dat /
    # ImageViewURLReplace.dat は、移行済みマーカーのある
    # 既存ユーザーでも旧配置から1回だけ移行される。
    # 移行後に config 側で消した分は復活しない
    import json
    from openjane.paths import migrate_to_config
    monkeypatch.chdir(tmp_path)
    app = tmp_path / "app"
    log = app / "Log"
    config = app / "config"
    log.mkdir(parents=True)
    config.mkdir(parents=True)
    (config / ".migrated-v1").write_text(json.dumps(
        {"sources": [str(log.resolve()), str(app.resolve())]}),
        encoding="utf-8")
    (app / "Command.dat").write_text("cmd", encoding="utf-8")
    (log / "ImageViewURLReplace.dat").write_text(
        "ivur", encoding="utf-8")
    (log / "favorites.json").write_text("[]", encoding="utf-8")
    migrated, errors = migrate_to_config(config, [log], app_dir=app)
    assert errors == []
    assert (config / "command.dat").read_text(
        encoding="utf-8") == "cmd"
    assert (config / "ImageViewURLReplace.dat").read_text(
        encoding="utf-8") == "ivur"
    # 後追加でないファイルは従来どおり移行済み扱い
    assert not (config / "favorites.json").exists()
    # 消した分は旧配置から復活しない
    (config / "command.dat").unlink()
    (config / "ImageViewURLReplace.dat").unlink()
    migrate_to_config(config, [log], app_dir=app)
    assert not (config / "command.dat").exists()
    assert not (config / "ImageViewURLReplace.dat").exists()
    # 後から増えた旧配置（カスタムログ）からは移行される
    custom = tmp_path / "custom"
    custom.mkdir()
    (custom / "command.dat").write_text("cmd2", encoding="utf-8")
    migrate_to_config(config, [custom, log], app_dir=app)
    assert (config / "command.dat").read_text(
        encoding="utf-8") == "cmd2"
