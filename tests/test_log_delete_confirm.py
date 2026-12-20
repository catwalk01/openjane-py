"""ログ削除確認ダイアログの表示／非表示設定のテスト。"""

import json
from pathlib import Path
from types import SimpleNamespace

from openjane.config import Settings
from openjane.logdeleteconfirm import (LogDeleteConfirmMixin,
                                       confirm_enabled,
                                       log_clean_options)

ROOT = Path(__file__).resolve().parents[1]


class _Window(LogDeleteConfirmMixin):
    def __init__(self, tmp_path, settings):
        self.config_dir = tmp_path
        self.settings = settings


def test_defaults_show_both_dialogs():
    settings = Settings()
    assert settings.log_delete_confirm is True
    assert settings.log_clean_confirm is True
    assert log_clean_options(settings) == {
        "include_cache": True,
        "clear_external": True,
        "clear_favorites": False,
        "close_tabs": True,
    }


def test_broken_values_fall_back_to_showing(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "log_delete_confirm": "false",
        "log_clean_confirm": 0,
        "log_clean_include_cache": "yes",
        "log_clean_clear_favorites": 1,
    }), encoding="utf-8")
    settings = Settings.load(path)
    # 壊れた値で確認なし削除にならない
    assert settings.log_delete_confirm is True
    assert settings.log_clean_confirm is True
    assert settings.log_clean_include_cache is True
    assert settings.log_clean_clear_favorites is False


def test_hidden_setting_persists_and_is_separate(tmp_path):
    path = tmp_path / "config.json"
    Settings(log_delete_confirm=False).save(path)
    loaded = Settings.load(path)
    assert loaded.log_delete_confirm is False
    # 単体を隠しても一括削除は確認する
    assert loaded.log_clean_confirm is True
    assert not confirm_enabled(loaded, "log_delete_confirm")
    assert confirm_enabled(loaded, "log_clean_confirm")


def test_hidden_single_delete_needs_no_dialog(tmp_path):
    window = _Window(tmp_path, Settings(log_delete_confirm=False))
    # QMessageBox を開かずに実行可になる（開けばGUI無しで落ちる）
    assert window._confirm_log_delete("消しますか？") == (True, "")


def test_remember_bulk_choices_and_dont_show(tmp_path):
    settings = Settings()
    window = _Window(tmp_path, settings)
    note = window._remember_log_clean_choices(
        {"include_cache": False, "clear_external": False,
         "clear_favorites": True, "close_tabs": False},
        dont_show_again=True)
    assert note == ""
    loaded = Settings.load(tmp_path / "config.json")
    assert loaded.log_clean_confirm is False
    # 単体側は表示のまま
    assert loaded.log_delete_confirm is True
    assert log_clean_options(loaded) == {
        "include_cache": False,
        "clear_external": False,
        "clear_favorites": True,
        "close_tabs": False,
    }


def test_save_failure_reverts_to_showing(tmp_path):
    settings = Settings()
    window = _Window(tmp_path / "missing", settings)
    note = window._save_confirm_setting(
        {"log_delete_confirm": False})
    assert "保存できませんでした" in note
    # 保存できないのにメモリだけ非表示にしない
    assert settings.log_delete_confirm is True


def test_wiring_all_entry_points():
    ctx = (ROOT / "src/openjane/contextmenus.py").read_text(
        encoding="utf-8")
    # 単体と複数選択の両方が共通確認を通る
    assert ctx.count("self._confirm_log_delete(") == 2
    assert "QMessageBox.question" not in ctx.split(
        "def delete_log_action")[1].split(
            "def close_tab_unread_action")[0]
    ops = (ROOT / "src/openjane/logcleanops.py").read_text(
        encoding="utf-8")
    assert "LOG_CLEAN_CONFIRM_FIELD" in ops
    assert "dont_show_check" in ops
    assert "_remember_log_clean_choices" in ops
    # 非表示時は覚えた選択肢で実行し、結果はステータスバー
    assert "self._execute_log_clean(scan, **options)" in ops
    assert "datログを一括削除しました" in ops
    settings = (ROOT / "src/openjane/settings_dialog.py").read_text(
        encoding="utf-8")
    assert "log_delete_confirm_check" in settings
    assert "log_clean_confirm_check" in settings
    assert "settings.log_delete_confirm = " in settings
    assert "settings.log_clean_confirm = " in settings
    app = (ROOT / "src/openjane/app.py").read_text(encoding="utf-8")
    assert "LogDeleteConfirmMixin" in app
    # QMessageBox.setCheckBox は実在メソッド（スタブで確認済み）
    helper = (ROOT / "src/openjane/logdeleteconfirm.py").read_text(
        encoding="utf-8")
    assert "box.setCheckBox(dont_show)" in helper
    assert "setDefaultButton(QMessageBox.StandardButton.No)" in helper


def test_options_from_broken_settings_object():
    broken = SimpleNamespace(log_clean_include_cache="x")
    assert log_clean_options(broken)["include_cache"] is True
    assert confirm_enabled(None, "log_delete_confirm") is True
