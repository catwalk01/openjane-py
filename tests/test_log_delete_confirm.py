"""ログ削除確認ダイアログの表示／非表示設定のテスト。"""

import json
from pathlib import Path
from types import SimpleNamespace

from openjane.config import Settings
from openjane.logdeleteconfirm import (LogDeleteConfirmMixin,
                                       confirm_enabled,
                                       log_clean_options,
                                       message_box_yes,
                                       multi_delete_summary)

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
    # 画像キャッシュ同時削除は既定オフ（安全側）
    assert window._confirm_log_delete("消しますか？") == \
        (True, "", False)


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
    ctx = ((ROOT / "src/openjane/contextmenus.py").read_text(encoding="utf-8") + (ROOT / "src/openjane/logdeleteops.py").read_text(encoding="utf-8"))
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
    settings = ((ROOT / "src/openjane/settings_dialog.py").read_text(encoding="utf-8") + (ROOT / "src/openjane/settings_pages.py").read_text(encoding="utf-8"))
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
    assert "box.setDefaultButton(no_button)" in helper


def test_options_from_broken_settings_object():
    broken = SimpleNamespace(log_clean_include_cache="x")
    assert log_clean_options(broken)["include_cache"] is True
    assert confirm_enabled(None, "log_delete_confirm") is True


def test_message_box_yes_judged_by_value_not_identity():
    # QMessageBox.StandardButton.Yes=0x4000 / No=0x10000。
    # exec() の戻り値が int でも enum でも Yes だけ実行側
    assert message_box_yes(0x4000)
    assert message_box_yes(0, 0x4000)
    assert not message_box_yes(0x10000)
    assert not message_box_yes(0, 0x10000)
    assert not message_box_yes(None, None)
    assert not message_box_yes("yes", object())


def test_confirm_uses_exec_result_and_bulk_buttons_direct():
    helper = (ROOT / "src/openjane/logdeleteconfirm.py").read_text(
        encoding="utf-8")
    # clickedButton() の同一性（is）で判定しない
    assert "clickedButton() is" not in helper
    assert "message_box_yes(result, clicked_standard)" in helper
    assert "box.standardButton(clicked)" in helper
    ops = (ROOT / "src/openjane/logcleanops.py").read_text(
        encoding="utf-8")
    # 一括削除は Yes/No ボタン自体の clicked でも確定する
    assert "yes_button.clicked.connect(dialog.accept)" in ops
    assert "no_button.clicked.connect(dialog.reject)" in ops


def test_delete_closes_tabs_and_close_tab_survives_save_error():
    ctx = ((ROOT / "src/openjane/contextmenus.py").read_text(encoding="utf-8") + (ROOT / "src/openjane/logdeleteops.py").read_text(encoding="utf-8"))
    body = ctx.split("def _delete_thread_log")[1].split(
        "def delete_log_action")[0]
    assert "_close_tabs_for_deleted_thread(thread)" in body
    assert "ロック中タブ" in body
    threadops = (ROOT / "src/openjane/threadops.py").read_text(
        encoding="utf-8")
    close = threadops.split("def close_tab(")[1].split(
        "def restore_closed_tab")[0]
    # 履歴保存失敗で例外を上げてタブが閉じない経路が無い
    assert "raise" not in close
    assert "history_save_error" in close


def test_multi_delete_summary_keeps_partial_and_locked():
    # 個別表示が上書きされても、部分失敗・ロック中タブの
    # 残し・閉じたタブ数が最終表示に残る
    text = multi_delete_summary(
        2, 3, {"partial": 1, "closed_tabs": 2, "locked_tabs": 1},
        "（表示設定を保存できませんでした: x）")
    assert text.startswith("2件のログを削除しました")
    assert "1件は削除できませんでした" in text
    assert "1件は一部保存できませんでした" in text
    assert "タブ2件を閉じました" in text
    assert "ロック中タブ1件は残しました" in text
    assert "保存できませんでした" in text
    assert multi_delete_summary(3, 3, {}) == \
        "3件のログを削除しました"


def test_multi_delete_collects_stats_and_bulk_notes():
    ctx = ((ROOT / "src/openjane/contextmenus.py").read_text(encoding="utf-8") + (ROOT / "src/openjane/logdeleteops.py").read_text(encoding="utf-8"))
    # 複数削除は集計を受け取って最終表示に使う
    assert "stats=stats" in ctx
    assert "multi_delete_summary(" in ctx
    assert 'stats["locked_tabs"]' in ctx
    assert 'stats["partial"]' in ctx
    # 確認文はタブも閉じることを知らせる（単体・複数とも）
    assert ctx.count("開いているタブも閉じます") == 2
    ops = (ROOT / "src/openjane/logcleanops.py").read_text(
        encoding="utf-8")
    # 非表示時もキャッシュ対象外の理由が結果に残る
    assert "notes.append(scan.cache_skipped_reason)" in ops
    # 「次回から表示しない」は削除内容の選択肢の後
    assert ops.index("layout.addWidget(tabs_check)") < \
        ops.index("layout.addWidget(dont_show_check)")
