"""メニューカスタマイズ（MenuConfig.ini）とアイコンのテスト。"""

from pathlib import Path

from openjane.config import Settings
from openjane.keyconf import DEFAULT_ACTIONS
from openjane.menuconfig import (MenuConfig, arrange,
                                 display_custom_label,
                                 find_custom_label, label_candidates,
                                 merge_catalog_result, normalize_label,
                                 plain_label, sanitize_custom_label)
from openjane.menuui import icon_kind_for

ROOT = Path(__file__).resolve().parents[1]


def test_normalize_label():
    assert normalize_label("このタブを閉じる(&C)") == "このタブを閉じる"
    # 旧名称は新名称へ寄せる（保存済み MenuConfig の引き継ぎ）
    assert normalize_label("タブサイズの設定…") == \
        "タブ固定幅・サイズの設定"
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
    settings = ((ROOT / "src/openjane/settings_dialog.py").read_text(encoding="utf-8") + (ROOT / "src/openjane/settings_pages.py").read_text(encoding="utf-8"))
    assert "_build_menu_page" in settings
    assert "menu_config_result" in settings
    assert "menu_icons_check" in settings
    app = (ROOT / "src/openjane/app.py").read_text(encoding="utf-8")
    assert "MenuConfig.ini" in app
    assert "apply_menu_customization" in app


def test_custom_label_sanitize_and_display():
    # 空・空白・アクセスキーだけは既定に戻す
    assert sanitize_custom_label("") == ""
    assert sanitize_custom_label("  \t\n ") == ""
    assert sanitize_custom_label("(&X)") == ""
    # 改行・タブは空白へ（ショートカット表示の偽装防止）
    assert sanitize_custom_label("a\tb\nc") == "a b c"
    assert len(sanitize_custom_label("あ" * 200)) == 80
    # & はそのまま表示、末尾 (&X) だけアクセスキー
    assert display_custom_label("A&B") == "A&&B"
    assert display_custom_label("更新 (&U)") == "更新(&U)"
    assert plain_label("板覧(&B)") == "板覧"
    assert plain_label("A&&B") == "A&B"
    # 数字・引用の動的部分: {n}/{q} で入れられ、書かなければ補う
    assert display_custom_label(
        "返信 {n}", ">>12 へレス", ">>N へレス") == "返信 12"
    assert display_custom_label(
        "返信", ">>12 へレス", ">>N へレス") == "返信（>>12）"
    assert display_custom_label(
        "まとめて削除", "選択した3件のログ削除",
        "選択したN件のログ削除") == "まとめて削除（3件）"
    assert display_custom_label(
        "NG名前 {q}", "NGネームに追加「名無し」",
        "NGネームに追加") == "NG名前 「名無し」"
    assert display_custom_label(
        "NG名前", "NGネームに追加「名無し」",
        "NGネームに追加") == "NG名前（「名無し」）"
    # 無効理由の末尾括弧も消さない
    assert display_custom_label(
        "NGID", "NGIDに追加（IDなし）",
        "NGIDに追加") == "NGID（（IDなし））"
    assert display_custom_label(
        "巡回", "お気に入り巡回（更新チェック）",
        "お気に入り巡回（更新チェック）") == "巡回"
    # 固定の数字（新着を1つ開く）は補わない
    assert display_custom_label(
        "新着を開く", "新着を1つ開く", "open_one_new") == "新着を開く"


def test_menu_labels_roundtrip_and_broken(tmp_path):
    path = tmp_path / "MenuConfig.ini"
    config = MenuConfig(labels={
        "main.thread": {"check_new": "更新チェック (&U)"},
        "context.thread_view": {">>N へレス": "返信 {n}",
                                "コピー": "A&B;複写"}})
    config.save(path)
    loaded = MenuConfig.load(path)
    assert loaded.labels == config.labels
    assert not loaded.is_empty()
    # 重複指定は後勝ちで全体を落とさない。空は既定に戻す
    path.write_text(
        "[main.thread]\n"
        "label.check_new = 旧\n"
        "label.check_new = 新\n"
        "label.write = \n"
        "label. = 空キー\n"
        "[unknown]\nlabel.x = y\n",
        encoding="utf-8")
    loaded = MenuConfig.load(path)
    assert loaded.labels == {"main.thread": {"check_new": "新"}}
    # 照合は完全一致優先、別名（動的部分なし）でも当たる
    config = MenuConfig(labels={"context.thread_view": {
        "NGネームに追加": "NG名前"}})
    assert find_custom_label(
        config, "context.thread_view",
        label_candidates("NGネームに追加「名無し」")) == (
            "NGネームに追加", "NG名前")
    assert find_custom_label(
        config, "main.thread", ["check_new"]) is None


def test_merge_catalog_labels():
    original = MenuConfig(labels={
        "main.thread": {"check_new": "旧文字",
                        "hand_only": "手編集は残る"},
        "main.view": {"media_toggle": "画像だけ"}})
    result = merge_catalog_result(original, {
        "main.thread": [
            ["check_new", "新着チェック", False, 0, "更新"],
            ["write", "レス", False, 1, "レス"]],  # 既定と同じ=なし
        "main.view": [
            ["media_toggle", "画像・動画レスのみ抽出",
             False, 0, ""]]})
    assert result.labels["main.thread"] == {
        "check_new": "更新", "hand_only": "手編集は残る"}
    # 画面で空に戻した項目は手編集分も消える
    assert "main.view" not in result.labels
    # 既定に戻す種類は手編集分も引き継がない
    result = merge_catalog_result(
        original,
        {"main.thread": [["check_new", "新着チェック",
                          False, 0, ""]]},
        reset_kinds={"main.thread"})
    assert result.labels == {}


def test_label_wiring():
    menuui = (ROOT / "src/openjane/menuui.py").read_text(
        encoding="utf-8")
    # 照合・アイコンは既定文字、指定が無ければ既定へ戻す
    assert "_oj_original_text" in menuui
    assert "relabel_actions" in menuui
    assert "used_mnemonics" in menuui
    menus = (ROOT / "src/openjane/menus.py").read_text(
        encoding="utf-8")
    # 共有アクションでもメニューごとに文字を当て直す
    assert "aboutToShow.connect" in menus
    assert "_relabel_main_menu" in menus
    assert "find_custom_label" in menus
    settings = ((ROOT / "src/openjane/settings_dialog.py").read_text(encoding="utf-8") + (ROOT / "src/openjane/settings_pages.py").read_text(encoding="utf-8"))
    assert "ItemIsEditable" in settings
    assert "選択項目の文字を既定に戻す" in settings
    assert "項目のダブルクリックで表示文字も編集できます" in settings


def test_custom_label_paren_not_duplicated_for_action_name():
    # アクション名で当たった項目の末尾括弧は項目名の一部。
    # 改名で「巡回（（更新チェック））」と二重に補わない
    assert display_custom_label(
        "巡回", "お気に入り巡回（更新チェック）",
        "favorites_check") == "巡回"
    # ラベル由来キーで理由括弧がキー外なら従来通り補う
    assert display_custom_label(
        "次スレ", "次スレ候補検索（DAT落ち）",
        "次スレ候補検索") == "次スレ（（DAT落ち））"


def test_relabel_mnemonic_not_duplicated_with_later_default():
    from openjane.menuui import relabel_actions

    class FakeAction:
        def __init__(self, text):
            self._text = text

        def isSeparator(self):
            return False

        def text(self):
            return self._text

        def setText(self, text):
            self._text = text

    first = FakeAction("新着チェック(&C)")
    later = FakeAction("更新だけチェック(&U)")
    config = MenuConfig(labels={
        "main.thread": {"新着チェック": "更新 (&U)"}})
    relabel_actions([first, later], "main.thread", config)
    # 既定側の (&U) を優先し、カスタム側の重複を落とす
    assert first.text() == "更新"
    assert later.text() == "更新だけチェック(&U)"


def test_catalog_order_label_alias_survives_settings_save():
    # order をラベルで手編集した場合もカタログがその順で
    # 出て、設定保存（merge）で順序が消えないこと。
    # menus.menu_catalog の照合IDにラベル候補が要る
    menus = (ROOT / "src/openjane/menus.py").read_text(
        encoding="utf-8")
    assert "label_candidates(item[1], k)" in menus
    original = MenuConfig(order={
        "main.thread": ["レス", "新着チェック"]})
    # カタログ順（レスが先）で画面に出た状態の保存
    result = merge_catalog_result(original, {
        "main.thread": [
            ["write", "レス", False, 1, ""],
            ["check_new", "新着チェック", False, 0, ""]]})
    assert result.order == {
        "main.thread": ["write", "check_new"]}


def test_menu_config_save_is_atomic(tmp_path):
    path = tmp_path / "MenuConfig.ini"
    MenuConfig(labels={
        "main.thread": {"check_new": "更新"}}).save(path)
    assert MenuConfig.load(path).labels == {
        "main.thread": {"check_new": "更新"}}
    assert not (tmp_path / "MenuConfig.ini.tmp").exists()
    # 起動後に足すペイン表示トグルにも設定を当て直す
    app = (ROOT / "src/openjane/app.py").read_text(
        encoding="utf-8")
    insert = app.index("insertAction(list_act, board_act)")
    assert "apply_menu_customization()" in app[insert:insert + 400]


def test_menu_config_save_failure_not_overwritten():
    # 保存失敗の理由が最後の「設定を保存しました／スキン: …」
    # で上書きされて見えなくならないこと
    app = (ROOT / "src/openjane/app.py").read_text(
        encoding="utf-8")
    assert "menu_error" in app
    assert 'message = f"{menu_error}／{message}"' in app
