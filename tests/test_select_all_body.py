"""スレ全体を全部選択（右クリック／Ctrl+A／ヒント欄）のテスト。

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
    assert '"スレ全体を全部選択"' in context
    assert "スレ全体を全部選択（本文がありません）" in context
    # 旧名のまま残っていない（レス単位と混同しない）
    assert '"本文を全部選択"' not in context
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
    assert "スレ全体を全部選択しました（表示中の分だけ）" in context
    # ヒント欄: 部分選択中でも「すべて選択」で全体へ広がる
    assert '"すべて選択"' in popup
    assert "if plain and not selected:" not in popup
    assert "w.setSelection(0, len(w.text()))" in popup
    # keyconf 既定 Ctrl+A・ジェスチャ割り当て可（既定ジェスチャ無し）
    from openjane.keyconf import DEFAULT_ACTIONS, DEFAULT_GESTURES
    # Ctrl+A は標準通りスレ全体（アクション名は互換のため据置）
    assert DEFAULT_ACTIONS["select_all_thread"] == (
        "Ctrl+A", "スレ全体を全部選択")
    assert "select_all_thread" not in DEFAULT_GESTURES.values()
    assert "select_all_thread_body_action" in menus
    assert 'thread_menu.addAction(a["select_all_thread"])' in menus
    # 既存割り当てと Ctrl+A が被っても ambiguous にしない
    assert "used_keys" in menus
    sample = (ROOT / "sample" / "keyconf.ini").read_text(
        encoding="utf-8")
    assert "select_all_thread = Ctrl+A\n" in sample
    assert "select_all_thread = スレ全体を全部選択\n" in sample
    # メニューカスタマイズのカタログ・アイコン
    from openjane.menuconfig import CONTEXT_CATALOG
    assert "スレ全体を全部選択" in CONTEXT_CATALOG["context.thread_view"]
    assert ">>N このレスを全部選択" in \
        CONTEXT_CATALOG["context.thread_view"]
    assert ">>N このレスを全部選択" in CONTEXT_CATALOG["context.popup"]
    assert "すべて選択" in CONTEXT_CATALOG["context.popup"]
    menuui = _src("menuui.py")
    assert '"select_all_thread": "copy"' in menuui
    assert '("全部選択", "copy")' in menuui


def test_res_selection_range_only_that_res():
    from openjane.resselect import (
        res_number_at_position, res_selection_range)
    text = "スレタイ\n1 名前\n本文1\n2 名前\n本文2 https://example.com/2.jpg\n3 名前\n本文3"
    # (番号, 開始, 終了, 番号アンカー, ブロック開始)
    p1, p2, p3 = (text.index(f"{n} 名前") for n in (1, 2, 3))
    entries = [
        (1, p1, p2, p1, p1),
        (2, p2, p3, p2, p2),
        (3, p3, len(text), p3, p3),
    ]
    start, end = res_selection_range(entries, 2, len(text), text)
    assert text[start:end] == \
        "2 名前\n本文2 https://example.com/2.jpg"
    # 前後のレス・スレタイを巻き込まない
    assert "本文1" not in text[start:end]
    assert "本文3" not in text[start:end]
    assert "スレタイ" not in text[start:end]
    # 表示に無いレスは None（別レスや全体に化けない）
    assert res_selection_range(entries, 99, len(text), text) is None
    # 本文位置→レス番号、レス外（スレタイ）は None
    assert res_number_at_position(
        entries, text.index("本文2"), len(text), text) == 2
    assert res_number_at_position(entries, 0, len(text), text) is None


def test_res_selection_range_anchor_fallback():
    from openjane.resselect import res_selection_range
    # 境界マーカーが落ちた場合: 番号アンカーから次レス開始まで。
    # 名前が番号より前にあるスキンではブロック先頭から
    text = "名前1 1 本文1\n名前2 2 本文2"
    entries = [
        (1, None, None, text.index("1 本文1"), 0),
        (2, None, None, text.index("2 本文2"),
         text.index("名前2")),
    ]
    start, end = res_selection_range(entries, 2, len(text), text)
    assert text[start:end] == "名前2 2 本文2"
    # 先頭レスでブロックが文書先頭ならスレタイを巻き込まない
    start, end = res_selection_range(entries, 1, len(text), text)
    assert text[start:end].startswith("1 ")


def test_popup_res_segments_ng_and_replacestr_do_not_leak():
    from openjane.popup_chain import popup_plain_text, popup_res_segments
    from openjane.skin import aboon_label
    # 表示済みHTML（NGあぼーん・ReplaceStr適用後）だけが材料。
    # 伏せた元の名前・本文・URLは選択範囲に入らない
    html_text = (
        '<a name="ojresstart1"></a><div>1 名前 2026/01/01<br>'
        '置換後の本文 https://example.com/1.jpg</div>'
        '<a name="ojresend1"></a><br>'
        + aboon_label(2)
        + '<br><a name="ojresstart3"></a><div>3 名前<br>本文3</div>'
        '<a name="ojresend3"></a>')
    plain = popup_plain_text(html_text)
    segments = popup_res_segments(html_text, plain)
    assert set(segments) == {1, 2, 3}
    start, length = segments[1]
    assert "置換後の本文" in plain[start:start + length]
    assert "本文3" not in plain[start:start + length]
    start, length = segments[2]
    assert plain[start:start + length] == "2 あぼーん"
    for secret in ("秘密の名前", "秘密の本文", "secret.example"):
        assert secret not in plain


def test_popup_body_right_click_select_res_wiring():
    popup = _src("popupops.py")
    # 本文上（番号・アンカー以外）でも表示レスを選べる。
    # 複数レス表示では番号サブメニュー
    assert 'menu.addMenu("このレスを全部選択")' in popup
    assert "_popup_res_segments" in popup
    from openjane.menuconfig import CONTEXT_CATALOG
    assert "このレスを全部選択" in CONTEXT_CATALOG["context.popup"]
