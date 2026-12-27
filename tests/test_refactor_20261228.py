"""2026-12-28 リファクタリングの回帰テスト。

肥大化モジュールの分割（継承で元のクラス名・メソッド集合を維持）、
共通ヘルパー集約（textdoc）、死にコード削除を固定する。
GUIは起動しない（importのみ）。
"""
import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "openjane"


def _methods(filename):
    tree = ast.parse((SRC / filename).read_text(encoding="utf-8"))
    return {n.name for c in tree.body if isinstance(c, ast.ClassDef)
            for n in c.body
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}


def test_split_mixins_keep_method_sets():
    # 分割先と合わせて元のメソッドが全部ある（重複定義なし）
    for original, companion, samples in (
            ("popupops.py", "thumbnailops.py",
             {"_show_popup", "show_id_popup", "_flush_thumbnails",
              "delete_image_cache_urls", "_load_inline_thumbnails"}),
            ("contextmenus.py", "logdeleteops.py",
             {"thread_view_menu", "_purge_thread_log", "_delete_logs",
              "check_all_tabs_new"}),
            ("settings_dialog.py", "settings_pages.py",
             {"apply_to", "_build_color_font_page",
              "_build_tab_color_page", "_build_menu_page"})):
        a, b = _methods(original), _methods(companion)
        assert not (a & b), (original, a & b)
        assert samples <= (a | b), (original, samples - (a | b))


def test_split_classes_inherit_companions():
    popup = (SRC / "popupops.py").read_text(encoding="utf-8")
    assert "class PopupOpsMixin(ImageThumbnailOpsMixin):" in popup
    menus = (SRC / "contextmenus.py").read_text(encoding="utf-8")
    assert "class ContextMenuMixin(LogDeleteOpsMixin):" in menus
    settings = (SRC / "settings_dialog.py").read_text(encoding="utf-8")
    assert "class SettingsDialog(SettingsPagesMixin, QDialog):" \
        in settings


def test_textdoc_shared_helpers():
    from openjane.textdoc import (decode_dat_text, detect_encoding,
                                  disk_changed_since)
    assert decode_dat_text("あ".encode("utf-8")) == "あ"
    assert decode_dat_text("あ".encode("cp932")) == "あ"
    assert detect_encoding(b"\xef\xbb\xbfabc") == ("abc", "utf-8-sig")
    assert detect_encoding("あ".encode("cp932"))[1] == "cp932"
    assert disk_changed_since(None, None) is False


def test_edit_documents_share_textdoc_mixin():
    from openjane.commandedit import CommandDocument
    from openjane.keyconfedit import KeyConfDocument
    from openjane.textdoc import TextDocumentMixin
    assert issubclass(CommandDocument, TextDocumentMixin)
    assert issubclass(KeyConfDocument, TextDocumentMixin)
    # cp932で読んでそのまま書き戻せる
    raw = "名前=cmd\n".encode("cp932")
    doc = CommandDocument.from_bytes(raw)
    assert doc.encoding == "cp932"
    assert doc.to_bytes() == raw
    assert CommandDocument.from_bytes(None).existed is False


def test_dead_code_removed():
    assert "def exe_skin_dir" not in \
        (SRC / "app.py").read_text(encoding="utf-8")
    assert "def copy_backup_to" not in \
        (SRC / "backup.py").read_text(encoding="utf-8")
    assert "def legacy_log_dir" not in \
        (SRC / "paths.py").read_text(encoding="utf-8")
