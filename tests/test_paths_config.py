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
    monkeypatch.chdir(tmp_path)
    config = tmp_path / "config"
    log = tmp_path / "Log"
    config.mkdir()
    log.mkdir()
    (tmp_path / "BEIDList.txt").write_text("old", encoding="utf-8")
    (log / "BEIDList.txt").write_text("log", encoding="utf-8")
    (config / "BEIDList.txt").write_text("new", encoding="utf-8")
    assert find_be_list(config, log_dir=log) == \
        config / "BEIDList.txt"
    # config に無ければ旧配置へフォールバック
    (config / "BEIDList.txt").unlink()
    assert find_be_list(config, log_dir=log) == \
        tmp_path / "BEIDList.txt"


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
            assert name not in CONFIG_FILES, (fn, name)
    settings = _src("settings_dialog.py")
    assert "設定フォルダ" in settings
    assert "config_dir_label" in settings
    write = _src("write_dialog.py")
    assert "configフォルダのBEIDList.txt" in write
    assert "configフォルダに置いてください" in write
