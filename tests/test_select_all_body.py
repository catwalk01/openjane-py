"""本文を全部選択（右クリック／Ctrl+A／ヒント欄）のテスト。

QtWidgets はこのVMで import できない（libEGLなし）ため、
選択ロジックは AST で取り出して偽ビューで実行し、
配線はソース検査する。
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "openjane"


def _src(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8")


def _select_all_body():
    tree = ast.parse(_src("dialogs.py"))
    cls = next(n for n in tree.body
               if isinstance(n, ast.ClassDef)
               and n.name == "ThreadView")
    fn = next(n for n in cls.body
              if isinstance(n, ast.FunctionDef)
              and n.name == "select_all_body")
    namespace: dict = {}
    exec(compile(ast.Module(body=[fn], type_ignores=[]),
                 "select_all_body", "exec"), namespace)
    return namespace["select_all_body"]


class _Bar:
    def __init__(self, value):
        self._value = value

    def value(self):
        return self._value

    def setValue(self, value):  # noqa: N802 - Qt名
        self._value = value


class _Doc:
    def __init__(self, count):
        self._count = count

    def characterCount(self):  # noqa: N802 - Qt名
        return self._count


class _Cursor:
    def __init__(self, text):
        self._text = text

    def selectedText(self):  # noqa: N802 - Qt名
        return self._text


class _View:
    """selectAll で末尾へ跳ぶ Qt の挙動を模した偽ビュー。"""

    def __init__(self, count, text):
        self._doc = _Doc(count)
        self._text = text
        self._selected = ""
        self._bar = _Bar(120)
        self._h_bar = _Bar(5)
        self.select_calls = 0

    def document(self):
        return self._doc

    def verticalScrollBar(self):  # noqa: N802 - Qt名
        return self._bar

    def horizontalScrollBar(self):  # noqa: N802 - Qt名
        return self._h_bar

    def selectAll(self):  # noqa: N802 - Qt名
        self.select_calls += 1
        self._selected = self._text
        self._bar.setValue(9999)  # 末尾へ跳ぶ想定
        self._h_bar.setValue(9999)

    def textCursor(self):  # noqa: N802 - Qt名
        return _Cursor(self._selected)


def test_select_all_body_selects_displayed_and_keeps_scroll():
    # 文書にあるのは表示分だけ（抽出中は抽出分）なので、
    # selectAll の対象もそのまま表示分になる
    view = _View(100, "1 名前\n本文 https://example.com/1.jpg\n"
                       "2 名前\nhttps://example.com/2.png")
    assert _select_all_body()(view) is True
    assert view.select_calls == 1
    # スクロール位置が末尾へ跳ばない
    assert view.verticalScrollBar().value() == 120
    assert view.horizontalScrollBar().value() == 5
    # 選択後にそのまま選択画像見開きへ渡せる
    from openjane.render import selected_image_urls
    assert selected_image_urls(view.textCursor().selectedText()) == [
        "https://example.com/1.jpg",
        "https://example.com/2.png"]


def test_select_all_body_empty_is_false_without_selecting():
    view = _View(1, "")
    assert _select_all_body()(view) is False
    assert view.select_calls == 0


def test_menu_ctrl_a_and_action_wiring():
    context = _src("contextmenus.py")
    dialogs = _src("dialogs.py")
    popup = _src("popupops.py")
    menus = _src("menus.py")
    # スレビュー右クリック: 選択の有無によらず、空は理由付き無効
    assert '"本文を全部選択"' in context
    assert "本文を全部選択（本文がありません）" in context
    assert "_select_all_view_body(v)" in context
    # Ctrl+A: スレビュー内（分離窓含む）で明示処理
    assert "Qt.Key.Key_A" in dialogs
    assert "self.select_all_body()" in dialogs
    # 全体アクションは入力欄・一覧の全選択を奪わない
    for cls in ("QLineEdit", "QPlainTextEdit", "QTextEdit",
                "QAbstractItemView", "QAbstractSpinBox", "QComboBox"):
        assert cls in context, cls
    assert "isinstance(focus, ThreadView)" in context
    # ジェスチャ中はフォーカス先の全選択に化けない
    assert "not self._action_context()" in context
    # 分割の非アクティブ側にフォーカスがあるときはそちらが対象
    # （全体ショートカットが keyPressEvent より先に届き、
    # アクティブ側を選択してしまう経路を塞ぐ）。選択テキスト
    # 取得（選択画像見開き・NG追加）も同じ対象解決を使う
    assert "_focused_thread_view" in context
    assert context.count("_focused_thread_view()") >= 2
    assert "focus.isVisible()" in context
    # タブバー上のジェスチャ等で隠れたタブが対象なら前面化してから選択
    assert "group.setCurrentWidget(view)" in context
    # フォーカス取得で末尾へ跳ばないよう、選択より先にフォーカス
    body = context.split("def _select_all_view_body")[1].split(
        "def select_all_thread_body_action")[0]
    assert body.index("view.setFocus()") < body.index(
        "view.select_all_body()")
    # 対象なし・空は理由表示（無反応にしない）
    assert "開いているスレッドタブはありません" in context
    assert "選択できる本文がありません" in context
    assert "本文を全部選択しました（表示中の分だけ）" in context
    # ヒント欄: 部分選択中でも「すべて選択」で全体へ広がる
    assert '"すべて選択"' in popup
    assert "if plain and not selected:" not in popup
    assert "w.setSelection(0, len(w.text()))" in popup
    # keyconf 既定 Ctrl+A・ジェスチャ割り当て可（既定ジェスチャ無し）
    from openjane.keyconf import DEFAULT_ACTIONS, DEFAULT_GESTURES
    assert DEFAULT_ACTIONS["select_all_thread"] == (
        "Ctrl+A", "本文を全部選択")
    assert "select_all_thread" not in DEFAULT_GESTURES.values()
    assert "select_all_thread_body_action" in menus
    assert 'thread_menu.addAction(a["select_all_thread"])' in menus
    # 既存割り当てと Ctrl+A が被っても ambiguous にしない
    assert "used_keys" in menus
    sample = (ROOT / "sample" / "keyconf.ini").read_text(
        encoding="utf-8")
    assert "select_all_thread = Ctrl+A\n" in sample
    assert "select_all_thread = 本文を全部選択\n" in sample
    # メニューカスタマイズのカタログ・アイコン
    from openjane.menuconfig import CONTEXT_CATALOG
    assert "本文を全部選択" in CONTEXT_CATALOG["context.thread_view"]
    assert "すべて選択" in CONTEXT_CATALOG["context.popup"]
    menuui = _src("menuui.py")
    assert '"select_all_thread": "copy"' in menuui
    assert '("全部選択", "copy")' in menuui
