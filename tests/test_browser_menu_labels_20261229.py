"""「ブラウザで開く」を対象付き名へ改めた回帰テスト。

選択したURL／リンクをブラウザで開く項目が増えたため、
スレURL用は「スレッドをブラウザで開く」、板用は
「板をブラウザで開く」。MenuConfig.ini の旧名指定は
メニューの種類ごとに新名へ引き継ぐ。
"""

from pathlib import Path

from openjane.menuconfig import (CONTEXT_CATALOG, MenuConfig, arrange,
                                 find_custom_label, label_candidates,
                                 merge_catalog_result, normalize_label,
                                 wanted_variants)

ROOT = Path(__file__).resolve().parents[1]


def _src(name):
    return (ROOT / "src/openjane" / name).read_text(encoding="utf-8")


def test_menu_labels_name_their_target():
    contextmenus = _src("contextmenus.py")
    assert contextmenus.count(
        '"板をブラウザで開く(&Z)"') == 1
    assert contextmenus.count(
        '"スレッドをブラウザで開く(&Z)"') == 3
    assert '"ブラウザで開く(&Z)"' not in contextmenus
    # 隣接する対象付き名も統一
    assert '"BEプロフィールをブラウザで開く"' in contextmenus
    assert '"画像をブラウザで開く"' in _src("image_viewer.py")
    assert _src("video_player.py").count(
        '"動画をブラウザで開く"') == 2
    # キー／ジェスチャ設定の表示名とサンプルも同じ名前
    assert '"スレッドをブラウザで開く"' in _src("keyconf.py")
    sample = (ROOT / "sample/keyconf.ini").read_text(
        encoding="utf-8")
    assert "open_thread_browser = スレッドをブラウザで開く" \
        in sample


def test_catalog_uses_new_names():
    assert "板をブラウザで開く" in \
        CONTEXT_CATALOG["context.board_tab"]
    for kind in ("context.thread_tab", "context.thread_list",
                 "context.thread_view"):
        assert "スレッドをブラウザで開く" in \
            CONTEXT_CATALOG[kind], kind
    for items in CONTEXT_CATALOG.values():
        assert "ブラウザで開く" not in items


def test_legacy_name_maps_per_menu_kind():
    # 同じ旧名でも種類で対象が違う
    assert normalize_label(
        "ブラウザで開く(&Z)", "context.board_tab") == \
        "板をブラウザで開く"
    for kind in ("context.thread_tab", "context.thread_list",
                 "context.thread_view"):
        assert normalize_label("ブラウザで開く", kind) == \
            "スレッドをブラウザで開く", kind
    # 種類なし・対象外の種類では寄せない
    assert normalize_label("ブラウザで開く") == "ブラウザで開く"
    assert normalize_label(
        "ブラウザで開く", "context.popup") == "ブラウザで開く"
    # 新名はそのまま
    assert normalize_label(
        "板をブラウザで開く", "context.thread_view") == \
        "板をブラウザで開く"


def _ids(label, kind):
    return label_candidates(label, kind)


def test_legacy_hidden_order_and_label_survive():
    # hidden: 旧名で隠した板／スレ項目が新名でも隠れる
    for kind, label in (
            ("context.board_tab", "板をブラウザで開く(&Z)"),
            ("context.thread_view",
             "スレッドをブラウザで開く(&Z)")):
        config = MenuConfig(hidden={kind: ["ブラウザで開く"]})
        items = [label, "コピー(&L)"]
        out = arrange(items, kind, config,
                      lambda it, k=kind: _ids(it, k))
        assert out == ["コピー(&L)"], kind
    # order: 旧名指定が先頭へ来る
    kind = "context.thread_tab"
    config = MenuConfig(order={kind: ["ブラウザで開く"]})
    items = ["コピー(&L)", "スレッドをブラウザで開く(&Z)"]
    assert arrange(items, kind, config,
                   lambda it: _ids(it, kind))[0].startswith(
                       "スレッドを")
    # label.旧名 の表示文字も当たる
    config = MenuConfig(labels={
        "context.board_tab": {"ブラウザで開く": "板を外部で"},
        "context.thread_view": {"ブラウザで開く": "スレを外部で"}})
    assert find_custom_label(
        config, "context.board_tab",
        _ids("板をブラウザで開く(&Z)", "context.board_tab")) == \
        ("ブラウザで開く", "板を外部で")
    assert find_custom_label(
        config, "context.thread_view",
        _ids("スレッドをブラウザで開く(&Z)",
             "context.thread_view")) == \
        ("ブラウザで開く", "スレを外部で")
    # 別種類の新名を書いても誤って当たらない
    assert "板をブラウザで開く" not in wanted_variants(
        "ブラウザで開く", "context.thread_view")
    assert find_custom_label(
        MenuConfig(labels={"context.thread_view": {
            "板をブラウザで開く": "誤爆"}}),
        "context.thread_view",
        _ids("スレッドをブラウザで開く(&Z)",
             "context.thread_view")) is None


def test_legacy_name_survives_settings_save():
    # 設定画面で保存しても旧名の手編集分が二重に残らない
    # （カタログ項目に当たる指定は画面側が正）
    original = MenuConfig(
        hidden={"context.board_tab": ["ブラウザで開く"]},
        labels={"context.thread_view": {
            "ブラウザで開く": "スレを外部で"}})
    result = merge_catalog_result(original, {
        "context.board_tab": [
            ["板をブラウザで開く", "板をブラウザで開く",
             True, 0, ""],
            ["コピー", "コピー", False, 1, ""]],
        "context.thread_view": [
            ["スレッドをブラウザで開く",
             "スレッドをブラウザで開く", False, 0, "スレを外部で"],
            ["コピー", "コピー", False, 1, ""]]})
    assert result.hidden == {
        "context.board_tab": ["板をブラウザで開く"]}
    assert result.labels == {"context.thread_view": {
        "スレッドをブラウザで開く": "スレを外部で"}}
