"""校正オン／オフの入口と即反映の回帰テスト。

設定→基本→書き込みの奥に埋もれて見つけられなかったため、
専用ページ化＋スレメニュー＋校正欄「オフにする」を追加し、
設定保存・切替が開いているパネルへ即反映されることを固定する。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "openjane"
sys.path.insert(0, str(ROOT / "src"))

from openjane.config import Settings  # noqa: E402
from openjane.keyconf import DEFAULT_ACTIONS  # noqa: E402


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def test_settings_has_dedicated_proofread_page():
    dialog = _src("settings_dialog.py")
    assert 'add_page("基本", "校正"' in dialog
    assert "校正機能を使う（オン／オフ）" in dialog
    # オフの間はルール個別・目安を操作できない
    assert "_sync_proofread_controls" in dialog
    assert "self.proofread_check.toggled.connect" in dialog
    # 保存は従来どおり proofread_enabled へ
    assert "settings.proofread_enabled" in dialog
    assert "self.proofread_check.isChecked()" in dialog


def test_menu_and_keyconf_toggle_registered():
    assert DEFAULT_ACTIONS["proofread_toggle"][0] == ""
    menus = _src("menus.py")
    assert '"proofread_toggle": lambda: self.toggle_proofread()' \
        in menus
    assert "self.proofread_action.setCheckable(True)" in menus
    assert "thread_menu.addAction(self.proofread_action)" in menus
    sample = (ROOT / "sample" / "keyconf.ini").read_text(
        encoding="utf-8")
    assert "proofread_toggle = \n" in sample
    assert "proofread_toggle = 簡易校正" in sample


def test_toggle_saves_and_refreshes_open_panels():
    writeops = _src("writeops.py")
    assert "def set_proofread_enabled" in writeops
    assert "self.settings.proofread_enabled = bool(enabled)" \
        in writeops
    assert 'self.settings.save(self.config_dir / "config.json")' \
        in writeops
    assert "self.refresh_proofread_panels()" in writeops
    assert "self.findChildren(ProofreadPanel)" in writeops
    # 設定保存直後にも即反映＋メニュー同期
    app = _src("app.py")
    assert "self.refresh_proofread_panels()" in app
    assert "self._sync_proofread_action()" in app


def test_panel_off_button_and_off_cleanup():
    panel = _src("proofread_ui.py")
    assert '"オフにする"' in panel
    assert "on_disable" in panel
    # オフで欄・一覧・ハイライト・予約済み校正を消す
    off = panel.split("if not self._enabled():", 1)[1]
    assert "self._timer.stop()" in off
    assert "self.setVisible(False)" in off
    assert "self._edit.setExtraSelections([])" in off
    # オフのまま修正ボタン経路が本文を変えない
    assert "if not self._enabled() or not issue.fixable" in panel
    for name in ("draft_editor.py", "write_dialog.py"):
        assert "set_proofread_enabled" in _src(name)


def test_off_state_survives_restart(tmp_path=None):
    import tempfile
    settings = Settings()
    settings.proofread_enabled = False
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.json"
        settings.save(path)
        loaded = Settings.load(path)
    assert loaded.proofread_enabled is False


def test_toggle_save_failure_not_clobbered():
    # 保存失敗の理由を先に出すと直後のオン／オフ表示に
    # 上書きされて消え、保存できていないことに気づけない
    # まま再起動で戻ってしまう。最後の表示に含めること
    writeops = _src("writeops.py")
    body = writeops.split("def set_proofread_enabled")[1]
    body = body.split("def toggle_proofread")[0]
    assert "save_error = e" in body
    assert "ただし設定を保存できませんでした" in body
    assert "再起動すると戻ります" in body
    # showMessage は最後の1回だけ（途中表示で上書きしない）
    assert body.count("showMessage") == 1


def test_off_restores_focus_and_guards_stale_clicks():
    panel = _src("proofread_ui.py")
    # 「オフにする」／一覧にフォーカスがあるまま欄を消すと
    # フォーカスが行き先不明になる。欄内にあった場合だけ
    # 本文欄へ戻し、別の場所を見ていたときは奪わない
    off = panel.split("if not self._enabled():", 1)[1]
    off = off.split("self.setVisible(True)")[0]
    assert "focus_in_panel" in off
    assert "self.isAncestorOf(focus)" in off
    assert "self._edit.setFocus()" in off
    # オフ切替直後の遅延クリックで一覧復活・古い指摘への
    # 選択ジャンプをしない（修正ボタン側のガードと揃える）
    toggle = panel.split("def _toggle_panel")[1]
    toggle = toggle.split("def _on_item_clicked")[0]
    assert "if not self._enabled():" in toggle
    clicked = panel.split("def _on_item_clicked")[1]
    clicked = clicked.split("def _select_issue")[0]
    assert "if not self._enabled():" in clicked
