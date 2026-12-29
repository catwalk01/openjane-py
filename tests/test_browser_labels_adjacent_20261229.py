"""対象付き改名（cf452f2／a5908bd）の隣接監査の回帰テスト。

- 保存済み keyconf.ini の [Caption] に旧既定
  「ブラウザで開く」が残っていると、新しい既定名
  「スレッドをブラウザで開く」を上書きして素の名前に
  戻っていた（キー／ジェスチャ設定の表示名）。
  旧既定と完全一致する分だけ読み替えし、自分で付けた
  名前は残す。
- ポップアップ内の BE リンク右クリックが「URLをコピー／
  リンクを開く／リンクをブラウザで開く」で、本表示の
  「BEプロフィールURLをコピー／BEプロフィールを
  ブラウザで開く」と食い違っていた。しかも BE では
  「リンクを開く」とブラウザ行きが同じ先だった。
  MenuConfig のカタログにも BE 項目が無く、設定画面で
  隠す／並べ替え／表示文字ができなかった。
"""

from pathlib import Path

from openjane.keyconf import KeyConf, migrate_caption
from openjane.keyconfedit import KeyConfDocument
from openjane.menuconfig import CONTEXT_CATALOG

ROOT = Path(__file__).resolve().parents[1]


def _src(name):
    return (ROOT / "src/openjane" / name).read_text(
        encoding="utf-8")


def test_legacy_caption_migrates_only_exact_old_default():
    assert migrate_caption(
        "open_thread_browser", "ブラウザで開く") == \
        "スレッドをブラウザで開く"
    # 自分で付けた名前・別アクションの同名は触らない
    assert migrate_caption(
        "open_thread_browser", "外部で見る") == "外部で見る"
    assert migrate_caption(
        "open_selected_urls_browser", "ブラウザで開く") == \
        "ブラウザで開く"


def test_saved_keyconf_old_caption_does_not_revert_name(tmp_path):
    path = tmp_path / "keyconf.ini"
    path.write_text(
        "[Key]\nopen_thread_browser = Ctrl+Shift+B\n"
        "[Caption]\nopen_thread_browser = ブラウザで開く\n",
        encoding="utf-8")
    loaded = KeyConf.load(path)
    assert loaded.captions["open_thread_browser"] == \
        "スレッドをブラウザで開く"
    assert loaded.keys["open_thread_browser"] == "Ctrl+Shift+B"
    # 設定画面（キーコンフィグ編集）側の表示・適用も同じ
    doc = KeyConfDocument.from_bytes(path.read_bytes())
    assert doc.captions()["open_thread_browser"] == \
        "スレッドをブラウザで開く"
    # keyconf.ini更新（apply_keys）で旧名が書き戻らない
    doc.apply_keys(loaded.keys, loaded.captions)
    assert "open_thread_browser = スレッドをブラウザで開く" \
        in doc.to_bytes().decode("utf-8")


def test_custom_caption_survives(tmp_path):
    path = tmp_path / "keyconf.ini"
    path.write_text(
        "[Caption]\nopen_thread_browser = 外部で見る\n",
        encoding="utf-8")
    assert KeyConf.load(path).captions[
        "open_thread_browser"] == "外部で見る"
    doc = KeyConfDocument.from_bytes(path.read_bytes())
    assert doc.captions()["open_thread_browser"] == "外部で見る"


def test_popup_be_menu_names_match_thread_view():
    popup = _src("popupops.py")
    assert '"BEプロフィールURLをコピー" if is_be' in popup
    assert '"BEプロフィールをブラウザで開く" if is_be' in popup
    # BEでは同一先の「リンクを開く」を重ねない
    assert "if not is_be:" in popup
    # 通常リンク・mailto の出し分けは従来通り
    assert '"リンクをブラウザで開く"' in popup
    assert '"リンクを開く"' in popup


def test_be_items_in_menu_catalog():
    for kind in ("context.thread_view", "context.popup"):
        assert "BEプロフィールURLをコピー" in \
            CONTEXT_CATALOG[kind], kind
        assert "BEプロフィールをブラウザで開く" in \
            CONTEXT_CATALOG[kind], kind
