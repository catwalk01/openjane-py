"""文字サイズ設定まわりの回帰テスト（Qt 不要の静的チェック）。

- ThreadView.__init__ の初期化（右クリック/ジェスチャ/ホバー/
  anchorClicked 接続）が wheelEvent の中に入り込んでいないこと
  （2026-12-14: Ctrl+ホイール追加時に混入し、スクロールするまで
  リンクが効かず、スクロール後は配線が初期値に戻っていた）
- テーマ QSS の * に font-size を書かないこと
  （各ウィジェットの setFont を上書きして文字サイズ設定が効かない）
- 起動時の apply_font_sizes が restore_session に紐付いていないこと
"""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "src" / "openjane"


def _method_source(file: str, cls: str, name: str) -> str:
    text = (ROOT / file).read_text(encoding="utf-8")
    tree = ast.parse(text)
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == cls:
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name == name:
                    return ast.get_source_segment(text, item) or ""
    raise AssertionError(f"{cls}.{name} not found in {file}")


def test_threadview_init_not_inside_wheel_event():
    init = _method_source("dialogs.py", "ThreadView", "__init__")
    wheel = _method_source("dialogs.py", "ThreadView", "wheelEvent")
    for marker in ("anchorClicked.connect", "self._gesture_points",
                   "self._digit_buffer", "self.on_context_menu",
                   "self.on_gesture", "self.on_hover"):
        assert marker in init, marker
        assert marker not in wheel, marker
    assert "on_font_size" in wheel


def test_theme_qss_has_no_universal_font_size():
    text = (ROOT / "theme.py").read_text(encoding="utf-8")
    assert "font-size" not in text


def test_apply_font_sizes_not_gated_by_restore_session():
    init = _method_source("app.py", "MainWindow", "__init__")
    assert "self.apply_font_sizes()" in init
    assert "if self.settings.restore_session:\n            self.apply_font_sizes()" not in init
