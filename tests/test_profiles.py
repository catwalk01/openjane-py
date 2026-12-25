"""プロファイル分離の回帰テスト。"""

import json
from pathlib import Path

import pytest

from openjane.profiles import (
    DEFAULT_PROFILE_ID,
    ProfileError,
    ProfileStore,
)

ROOT = Path(__file__).resolve().parents[1]


def test_default_profile_is_existing_config(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "config.json").write_text(
        "{}", encoding="utf-8")
    store = ProfileStore(tmp_path)
    registry = store.load()
    assert [p.id for p in registry.profiles] == [DEFAULT_PROFILE_ID]
    assert store.config_dir_for(registry.profiles[0]) == \
        tmp_path / "config"
    assert registry.last_profile == DEFAULT_PROFILE_ID
    assert not registry.ask_on_startup


def test_create_rename_delete_and_registry_roundtrip(tmp_path):
    store = ProfileStore(tmp_path)
    registry = store.load()
    profile = store.create(registry, "仕事用")
    config = store.config_dir_for(profile)
    assert config == tmp_path / "profiles" / profile.id / "config"
    assert config.is_dir()
    # 旧配置フォールバックを見ない印が入る
    assert (config / ".migrated-v1").exists()
    store.rename(registry, profile.id, "副業用")
    store.remember(registry, profile.id)
    store.set_ask_on_startup(registry, True)
    loaded = ProfileStore(tmp_path).load()
    assert [p.name for p in loaded.profiles] == ["既定", "副業用"]
    assert loaded.last_profile == profile.id
    assert loaded.ask_on_startup
    # 名前でもIDでも引ける（--profile 指定）
    assert store.find(loaded, "副業用").id == profile.id
    assert store.find(loaded, profile.id).name == "副業用"
    with pytest.raises(ProfileError):
        store.create(loaded, "副業用")
    with pytest.raises(ProfileError):
        store.delete(loaded, profile.id, profile.id)  # 使用中
    with pytest.raises(ProfileError):
        store.delete(loaded, DEFAULT_PROFILE_ID, profile.id)
    store.delete(loaded, profile.id, DEFAULT_PROFILE_ID)
    assert not (tmp_path / "profiles" / profile.id).exists()
    assert loaded.last_profile == DEFAULT_PROFILE_ID
    assert [p.id for p in ProfileStore(tmp_path).load().profiles] \
        == [DEFAULT_PROFILE_ID]


def test_create_copy_settings_strips_secrets_and_state(tmp_path):
    source = tmp_path / "config"
    source.mkdir()
    (source / "config.json").write_text(json.dumps({
        "theme": "dark", "account_password": "x",
        "be_password": "y", "session_id": "z",
        "log_dir_path": "profiles/other/Log"}), encoding="utf-8")
    (source / "keyconf.ini").write_text("[Key]\n", encoding="utf-8")
    (source / "favorites.json").write_text("[]", encoding="utf-8")
    (source / "BEIDList.txt").write_text("a:b\n", encoding="utf-8")
    (source / "cookies.txt").write_text("c", encoding="utf-8")
    store = ProfileStore(tmp_path)
    registry = store.load()
    profile = store.create(registry, "コピー先",
                           copy_from_config=source)
    config = store.config_dir_for(profile)
    data = json.loads((config / "config.json").read_text(
        encoding="utf-8"))
    assert data == {"theme": "dark"}
    assert (config / "keyconf.ini").exists()
    assert not (config / "favorites.json").exists()
    assert not (config / "BEIDList.txt").exists()
    assert not (config / "cookies.txt").exists()


def test_create_separate_log_sets_log_dir_path(tmp_path):
    store = ProfileStore(tmp_path)
    registry = store.load()
    profile = store.create(registry, "分離", separate_log=True)
    config = store.config_dir_for(profile)
    data = json.loads((config / "config.json").read_text(
        encoding="utf-8"))
    assert data["log_dir_path"] == f"profiles/{profile.id}/Logs"
    assert (tmp_path / "profiles" / profile.id / "Logs").is_dir()


def test_broken_registry_falls_back_to_default(tmp_path):
    folder = tmp_path / "profiles"
    folder.mkdir()
    (folder / "profiles.json").write_text("{broken",
                                          encoding="utf-8")
    registry = ProfileStore(tmp_path).load()
    assert [p.id for p in registry.profiles] == [DEFAULT_PROFILE_ID]
    assert registry.error


def test_registry_skips_bad_entries(tmp_path):
    folder = tmp_path / "profiles"
    folder.mkdir()
    (folder / "profiles.json").write_text(json.dumps({
        "last_profile": "../evil", "ask_on_startup": "yes",
        "profiles": [
            {"id": "../evil", "name": "悪"},
            {"id": "ok", "name": "正常"},
            {"id": "ok", "name": "重複ID"},
            {"id": "ok2", "name": "正常"},
        ]}), encoding="utf-8")
    registry = ProfileStore(tmp_path).load()
    assert [p.id for p in registry.profiles] == [
        DEFAULT_PROFILE_ID, "ok"]
    assert registry.last_profile == DEFAULT_PROFILE_ID
    assert not registry.ask_on_startup


def test_new_profile_does_not_migrate_legacy(tmp_path):
    """追加プロファイルへ既定の中身（旧配置）が漏れない。"""
    from openjane.paths import prepare_paths
    app = tmp_path
    (app / "Log").mkdir()
    (app / "Log" / "favorites.json").write_text(
        "[]", encoding="utf-8")
    (app / "BEIDList.txt").write_text("a:b\n", encoding="utf-8")
    store = ProfileStore(app)
    registry = store.load()
    profile = store.create(registry, "新規")
    paths = prepare_paths(app / "Log", store.config_dir_for(profile),
                          app_dir=app, migrate_legacy=False)
    assert not (paths.config_dir / "favorites.json").exists()
    assert not (paths.config_dir / "BEIDList.txt").exists()
    # BE探索も旧配置へ落ちない
    from openjane.be import find_be_list
    assert find_be_list(paths.config_dir, log_dir=app / "Log",
                        app_dir=app) is None


def test_profiles_dir_is_not_log(tmp_path):
    """log_dir=exe直下でも他プロファイル設定をログ扱いしない。"""
    from openjane.logclean import scan_log_dir
    from openjane.paths import is_non_log_path
    target = tmp_path / "profiles" / "x" / "config" / "mouse.dat"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"x")
    assert is_non_log_path(target, tmp_path, tmp_path / "config")
    scan = scan_log_dir(tmp_path, config_dir=tmp_path / "config")
    assert all("profiles" not in p.parts
               for p in scan.log_paths)


def test_launch_command():
    from openjane.profiles import launch_command
    program, args = launch_command("work")
    assert args[-2:] == ["--profile", "work"]
    program, args = launch_command("work", skin="skin/x")
    assert args[-2:] == ["--skin", "skin/x"]


def test_profile_wiring():
    app = (ROOT / "src/openjane/app.py").read_text(encoding="utf-8")
    assert '"--profile"' in app
    assert '"--choose-profile"' in app
    assert "migrate_legacy=migrate_legacy" in app
    assert "ProfilePickerDialog" in app
    menus = (ROOT / "src/openjane/menus.py").read_text(
        encoding="utf-8")
    assert '"プロファイル"' in menus
    assert "refresh_profile_menu" in menus
    assert '"profile_manage": self.manage_profiles_action' in menus
    keyconf = (ROOT / "src/openjane/keyconf.py").read_text(
        encoding="utf-8")
    assert '"profile_manage"' in keyconf
    assert '"profile_create"' in keyconf
    sample = (ROOT / "sample/keyconf.ini").read_text(
        encoding="utf-8")
    assert "profile_manage = " in sample
