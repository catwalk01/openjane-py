"""メニューカスタマイズ（MenuConfig.ini）とアイコンのテスト。"""

from pathlib import Path

from openjane.config import Settings
from openjane.keyconf import DEFAULT_ACTIONS
from openjane.menuconfig import (MenuConfig, arrange, label_candidates,
                                 normalize_label)
from openjane.menuui import icon_kind_for

ROOT = Path(__file__).resolve().parents[1]


def test_normalize_label():
    assert normalize_label("このタブを閉じる(&C)") == "このタブを閉じる"
    assert normalize_label("タブサイズの設定…") == "タブサイズの設定"
    assert normalize_label(">>12 へレス") == ">>N へレス"
    assert "NGネームに追加" in label_candidates(
        "NGネームに追加「名無し」")
    assert "次スレ候補検索" in label_candidates(
        "次スレ候補検索（DAT落ち）")
    # 項目名自体の括弧は元の形でも照合できる
    assert "お気に入り巡回（更新チェック）" in label_candidates(
        "お気に入り巡回（更新チェック）(&C)")


def _arrange(items, hidden=(), order=()):
    config = MenuConfig(
        hidden={"main.thread": list(hidden)} if hidden else {},
        order={"main.thread": list(order)} if order else {})
    return arrange(items, "main.thread", config,
                   lambda it: None if it == "-" else [it])


def test_arrange_hidden_and_order():
    items = ["write", "-", "check_new", "close_tab"]
    assert _arrange(items, hidden=["write"]) == [
        "check_new", "close_tab"]
    assert _arrange(items, order=["close_tab", "write"]) == [
        "close_tab", "write", "-", "check_new"]
    # 未知の項目・重複は無視
    assert _arrange(items, hidden=["nope"],
                    order=["nope", "close_tab", "close_tab"]) == [
        "close_tab", "write", "-", "check_new"]


def test_arrange_never_empties_menu():
    items = ["write", "-", "check_new"]
    # 全項目を隠す指定は無視される
    assert _arrange(items, hidden=["write", "check_new"]) == items


def test_menu_config_roundtrip_and_broken(tmp_path):
    path = tmp_path / "MenuConfig.ini"
    config = MenuConfig(
        hidden={"main.thread": ["drafts_reply"],
                "context.thread_view": ["コピー"]},
        order={"main.thread": ["check_new", "write"]})
    config.save(path)
    loaded = MenuConfig.load(path)
    assert loaded.hidden == config.hidden
    assert loaded.order == config.order
    # 壊れたファイル・未知セクションは既定表示
    path.write_text("[unknown]\nhidden = x\n[main.thread\n",
                    encoding="utf-8")
    assert MenuConfig.load(path).is_empty()
    path.write_bytes(b"\xff\xfe\x00bad")
    assert MenuConfig.load(path).is_empty()
    assert MenuConfig.load(tmp_path / "none.ini").is_empty()


def test_icons_setting_and_actions():
    assert Settings().menu_icons_enabled is True
    assert "menu_customize" in DEFAULT_ACTIONS
    assert "menu_icons_toggle" in DEFAULT_ACTIONS
    # 既定キーなし（保存済み keyconf/mouse を変えない）
    assert DEFAULT_ACTIONS["menu_customize"][0] == ""
    assert DEFAULT_ACTIONS["menu_icons_toggle"][0] == ""
    assert icon_kind_for("check_new", "新着チェック") == "refresh"
    assert icon_kind_for(None, "NGワードに追加「x」") == "block"
    assert icon_kind_for(None, "スレタイをコピー") == "copy"
    assert icon_kind_for(None, "未知の項目") is None


def test_wiring():
    menus = (ROOT / "src/openjane/menus.py").read_text(
        encoding="utf-8")
    assert "reload_menu_config" in menus
    assert "customize_context_menu" in menus
    assert "toggle_menu_icons" in menus
    for name, kind in (
            ("contextmenus.py", "context.board_tab"),
            ("contextmenus.py", "context.thread_tab"),
            ("contextmenus.py", "context.thread_list"),
            ("contextmenus.py", "context.thread_view"),
            ("leftpane.py", "context.favorite"),
            ("popupops.py", "context.popup")):
        src = (ROOT / "src/openjane" / name).read_text(
            encoding="utf-8")
        assert f'customize_context_menu(menu, "{kind}")' in src, kind
    settings = (ROOT / "src/openjane/settings_dialog.py").read_text(
        encoding="utf-8")
    assert "_build_menu_page" in settings
    assert "menu_config_result" in settings
    assert "menu_icons_check" in settings
    app = (ROOT / "src/openjane/app.py").read_text(encoding="utf-8")
    assert "MenuConfig.ini" in app
    assert "apply_menu_customization" in app
