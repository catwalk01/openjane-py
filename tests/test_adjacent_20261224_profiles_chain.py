"""2026-12-24 隣接監査（プロファイル／連鎖NG）の回帰テスト。"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.profiles import ProfileError, ProfileStore

ROOT = Path(__file__).resolve().parents[1]


def test_added_profile_logclean_keeps_legacy_copies(tmp_path):
    """追加プロファイルのまっさら化は既定側の旧配置を消さない。"""
    from openjane.logclean import delete_legacy_state_copies
    app = tmp_path
    log = app / "Log"
    config = app / "profiles" / "x" / "config"
    log.mkdir()
    config.mkdir(parents=True)
    # 既定プロファイルの移行元（Log直下・exe直下）
    (log / "favorites.json").write_text("[]", encoding="utf-8")
    (app / "favorites.json").write_text("[]", encoding="utf-8")
    (log / "readstate.json").write_text("{}", encoding="utf-8")
    # 追加プロファイル自身の本体と世代バックアップ
    (config / "favorites.json").write_text("[]", encoding="utf-8")
    (config / "favorites.json.bak").write_text("[]",
                                               encoding="utf-8")
    errors = delete_legacy_state_copies(
        ["favorites.json", "readstate.json"], log, config,
        app_dir=app, include_legacy_bases=False)
    assert errors == []
    assert (log / "favorites.json").exists()
    assert (app / "favorites.json").exists()
    assert (log / "readstate.json").exists()
    assert (config / "favorites.json").exists()  # 本体は残す
    assert not (config / "favorites.json.bak").exists()
    # 既定プロファイル（従来）は旧配置コピーも消える
    errors = delete_legacy_state_copies(
        ["favorites.json", "readstate.json"], log,
        app / "config", app_dir=app)
    assert errors == []
    assert not (log / "favorites.json").exists()
    assert not (app / "favorites.json").exists()
    assert not (log / "readstate.json").exists()


def test_logcleanops_gates_legacy_by_profile():
    ops = (ROOT / "src/openjane/logcleanops.py").read_text(
        encoding="utf-8")
    assert "include_legacy_bases=not added_profile" in ops


def test_broken_registry_is_not_overwritten(tmp_path):
    """壊れた profiles.json を既定だけの内容で上書きしない。"""
    folder = tmp_path / "profiles"
    folder.mkdir()
    broken = "{broken"
    (folder / "profiles.json").write_text(broken,
                                          encoding="utf-8")
    # 実フォルダが残っている追加プロファイル（孤児化防止）
    (folder / "work" / "config").mkdir(parents=True)
    store = ProfileStore(tmp_path)
    registry = store.load()
    assert registry.error
    with pytest.raises(ProfileError):
        store.create(registry, "新規")
    with pytest.raises(ProfileError):
        store.rename(registry, "default", "メイン")
    with pytest.raises(ProfileError):
        store.set_ask_on_startup(registry, True)
    # 一覧ファイルも実フォルダもそのまま
    assert (folder / "profiles.json").read_text(
        encoding="utf-8") == broken
    assert (folder / "work" / "config").is_dir()
    # 作成失敗で作りかけフォルダも残らない
    assert sorted(p.name for p in folder.iterdir()) == [
        "profiles.json", "work"]


def test_switch_remembers_only_after_launch():
    ops = (ROOT / "src/openjane/profileops.py").read_text(
        encoding="utf-8")
    launch = ops.index("QProcess.startDetached")
    remember = ops.index("store.remember(registry, target.id)")
    assert launch < remember


def test_is_ng_res_cache_follows_res_list_identity():
    """同件数の再取得で差し替えたら古い連鎖集合を使わない。

    threadops は QtWidgets を import するため、このVM
    （libEGLなし）では直接読めない。既存の配線テストと
    同じくソース照合で、キャッシュがリスト同一性を見る
    ことを固定する（id() だけに戻すと落ちる）。
    """
    ops = (ROOT / "src/openjane/threadops.py").read_text(
        encoding="utf-8")
    assert "cache[1] is not thread.res_list" in ops
    assert "id(thread.res_list)" not in ops
