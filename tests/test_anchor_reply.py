"""レス番号右クリック「>>N へレス」の回帰テスト。

アンカー入りの書き込み／下書き／メモ欄を開く。既存の下書きは
上書きせずアンカーを足し、宛先は右クリックしたスレで確定する。
隣接監査（2026-12-19）分: 文中・範囲アンカーの二重挿入防止、
絵文字（UTF-16）でカーソルがずれないこと、DAT落ち等の
書けないスレの理由、保存失敗を完了表示で隠さない配線。
"""
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "openjane"
sys.path.insert(0, str(ROOT / "src"))

from openjane.anchorreply import (  # noqa: E402
    draft_matches_thread, find_anchor_line_end, find_reply_draft,
    has_anchor, insert_anchor_at, prepend_anchor,
    python_to_utf16_index, reply_blocked_reason, text_replacement,
    utf16_to_python_index)
from openjane.drafts import Draft  # noqa: E402


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def test_prepend_anchor_keeps_existing_body():
    assert prepend_anchor("", 5) == (">>5\n", True)
    assert prepend_anchor("本文", 5) == (">>5\n本文", True)
    assert prepend_anchor("\n\n本文", 5) == (">>5\n本文", True)
    # 既に入っていれば二重に入れない（繰り返し右クリック対策）
    assert prepend_anchor(">>5\n本文", 5) == (">>5\n本文", False)
    assert prepend_anchor("前文\n>>5 \n本文", 5)[1] is False
    # 別番号は足す
    assert prepend_anchor(">>3\n本文", 5) == (">>5\n>>3\n本文", True)
    assert has_anchor(">>55\n", 5) is False


def test_has_anchor_notations():
    # 文中・範囲・先行ゼロも参照済み（足すと二重になる）
    assert has_anchor(">>5です\n本文", 5) is True
    assert has_anchor("前文>>5後文", 5) is True
    assert has_anchor(">>3-7\n", 5) is True
    assert has_anchor(">>3-7\n", 8) is False
    assert has_anchor(">>05\n", 5) is True
    assert has_anchor("\t>>5　\n", 5) is True
    # 表示側でもアンカーにならない表記は入っている扱いにしない
    assert has_anchor("＞＞５\n", 5) is False
    assert has_anchor(">> 5\n", 5) is False
    # 巨大範囲は開始番号だけ（tree.anchor_targets と同じ）
    assert has_anchor(">>5-1000\n", 5) is True
    assert has_anchor(">>5-1000\n", 500) is False
    # 文中アンカーでも先頭へ足し直さない
    assert prepend_anchor(">>5です\n本文", 5)[1] is False


def test_insert_anchor_at_cursor():
    # 開いている下書きではカーソル位置へ入る
    text, pos, inserted, _at = insert_anchor_at("ab\ncd", 5, 3)
    assert (text, inserted) == ("ab\n>>5\ncd", True)
    assert text[pos:] == "cd"
    # 行の途中ならアンカーだけの行にする
    text, pos, inserted, _at = insert_anchor_at("abcd", 5, 2)
    assert text == "ab\n>>5\ncd"
    assert text[pos:] == "cd"
    # 末尾・空本文
    assert insert_anchor_at("ab\n", 5, 3)[0] == "ab\n>>5\n"
    assert insert_anchor_at("", 5, 0) == (">>5\n", 4, True, 0)
    # 既存アンカーは増殖しない
    assert insert_anchor_at(">>5\n本文", 5, 0)[2] is False
    # カーソルが既存アンカーの途中でも割らない（行末へ寄せる）
    text, pos, inserted, at = insert_anchor_at(">>3\n本文", 5, 2)
    assert text == ">>3\n>>5\n本文"
    assert text[pos:] == "本文"
    assert at == 3
    text, _pos, _ins, _at = insert_anchor_at("あ>>3い\n次", 5, 3)
    assert text == "あ>>3い\n>>5\n次"


def test_utf16_cursor_conversion():
    # QTextCursor は UTF-16 単位。絵文字2個の後ろ（Qt位置6）は
    # Python 基準では4。変換しないと挿入位置が末尾へずれる
    text = "😀😀abcd"
    assert utf16_to_python_index(text, 6) == 4
    assert python_to_utf16_index(text, 4) == 6
    assert utf16_to_python_index(text, 0) == 0
    assert utf16_to_python_index(text, 99) == len(text)
    assert python_to_utf16_index(text, 99) == 8
    # サロゲートペアの途中は文字の後ろへ寄せる（割らない）
    assert utf16_to_python_index("😀a", 1) == 1
    # 変換した位置へ入れるとカーソル直後へアンカーが入る
    pos = utf16_to_python_index(text, 6)
    new_text, cursor, inserted, _at = insert_anchor_at(text, 5, pos)
    assert inserted and new_text == "😀😀ab\n>>5\ncd"
    assert new_text[cursor:] == "cd"
    assert python_to_utf16_index(new_text, cursor) == 11


def test_find_anchor_line_end_and_replacement():
    assert find_anchor_line_end(">>5\n本文", 5) == 4
    assert find_anchor_line_end("前\n>>5です\n後", 5) == 8
    assert find_anchor_line_end(">>3-7\n本文", 5) == 6
    assert find_anchor_line_end("本文だけ", 5) is None
    assert find_anchor_line_end(">>5", 5) == 3
    # undo を消さない差分置換（setPlainText の代わり）
    old = "ab\ncd"
    new = "ab\n>>5\ncd"
    start, end, repl = text_replacement(old, new)
    assert old[:start] + repl + old[end:] == new
    assert (start, end) == (3, 3)
    old, new = "ab\n\ncd", "ab\n>>5\ncd"
    start, end, repl = text_replacement(old, new)
    assert old[:start] + repl + old[end:] == new


def test_reply_blocked_reason():
    def thread(**kw):
        base = dict(board_url="https://hayabusa9.5ch.io/news4vip/",
                    dat_name="1700000000", title="スレ",
                    res_count=10, res_list=[object()] * 10,
                    notice="", dat_dropped=False)
        base.update(kw)
        return SimpleNamespace(**base)

    assert reply_blocked_reason(thread(), 5) == ""
    assert reply_blocked_reason(thread(), 0) != ""
    assert reply_blocked_reason(None, 5) != ""
    # ログ検索結果
    assert "書き込めません" in reply_blocked_reason(
        thread(board_url="local://search/1"), 5)
    # DAT落ち（フラグ・notice どちらでも）
    assert "DAT落ち" in reply_blocked_reason(
        thread(dat_dropped=True), 5)
    assert "DAT落ち" in reply_blocked_reason(
        thread(notice="DAT落ちスレッド"), 5)
    # 5chの1000レス到達。外部板は上限が違うので止めない
    assert "1000" in reply_blocked_reason(
        thread(res_count=1000), 5)
    assert reply_blocked_reason(
        thread(board_url="http://kenmo.org/poverty/",
               res_count=1500), 5) == ""


def test_find_reply_draft_matches_destination_thread():
    target = Draft(kind="reply", message="書きかけ",
                   board_url="http://kenmo.org/poverty/",
                   dat_name="1797480090", thread_title="スレ")
    other_thread = Draft(kind="reply",
                         board_url="http://kenmo.org/poverty/",
                         dat_name="1111111111")
    other_board = Draft(kind="reply",
                        board_url="https://hayabusa9.5ch.io/news4vip/",
                        dat_name="1797480090")
    thread_draft = Draft(kind="thread",
                         board_url="http://kenmo.org/poverty/",
                         dat_name="1797480090")
    unspecified = Draft(kind="reply", board_url="", dat_name="")
    drafts = [other_thread, other_board, thread_draft,
              unspecified, target]
    # https・末尾スラッシュ違いでも同じ板として拾う
    assert find_reply_draft(
        drafts, "https://kenmo.org/poverty",
        "1797480090") is target
    assert find_reply_draft(
        drafts, "http://kenmo.org/poverty/", "9999999999") is None
    # 宛先欄にスレURLが保存された下書きも拾う
    url_draft = Draft(
        kind="reply",
        board_url="http://kenmo.org/test/read.cgi/poverty/"
                  "1797480090/",
        dat_name="")
    assert draft_matches_thread(
        url_draft, "http://kenmo.org/poverty/", "1797480090")
    # dat と宛先URLのスレが食い違う壊れた下書きは拾わない
    broken = Draft(
        kind="reply",
        board_url="http://kenmo.org/test/read.cgi/poverty/"
                  "1797480090/",
        dat_name="1111111111")
    assert not draft_matches_thread(
        broken, "http://kenmo.org/poverty/", "1797480090")


def test_menu_and_routing_wiring():
    menus = _src("contextmenus.py")
    # レス番号（本文中の >>N アンカー含む）右クリックの先頭項目
    assert 'f">>{number} へレス"' in menus
    assert "self.reply_to_res(t, n)" in menus
    # 書けないスレは理由付きで無効（通常レス項目も同じ判定）
    assert "reply_blocked_reason(thread, number)" in menus
    assert "reply_blocked_reason(thread)" in menus

    writeops = _src("writeops.py")
    body = writeops[writeops.index("def reply_to_res"):]
    body = body[:body.index("def open_write_dialog")]
    # メモ欄オン時はパネル、オフ時は書き込み画面
    assert 'self.show_memo_panel("reply")' in body
    assert "editor.open_reply_anchor(thread, number)" in body
    assert "initial_message=anchor_line(number)" in body
    # 既存下書きへは上書きせず足して開く。送信中は触らない。
    # カーソルはアンカー行の直後（anchor_number を渡す）
    assert "prepend_anchor(draft.message, number)" in body
    assert "self.open_draft(draft, anchor_number=number)" in body
    assert "_direct_posting_draft" in body
    assert "reply_blocked_reason(thread, number)" in body

    editor = _src("draft_editor.py")
    body = editor[editor.index("def open_reply_anchor"):]
    body = body[:body.index("def _move_cursor_after_anchor")]
    # 宛先は右クリックしたスレで確定（現在の板・スレに寄せない）
    assert "board_url=thread.board_url" in body
    assert "dat_name=thread.dat_name" in body
    assert "find_reply_draft(" in body
    assert "insert_anchor_at(" in body
    assert "_direct_posting" in body
    # 編集中の下書きが宛先一致ならそちらを優先する
    assert "draft_matches_thread(" in body
    # UTF-16 変換と、undo/選択を消さない差分挿入
    assert "utf16_to_python_index(" in body
    assert "python_to_utf16_index(" in body
    assert "insertText(replacement)" in body
    assert "setPlainText(new_text)" not in body
    # 保存失敗を完了表示で隠さない
    assert "_anchor_status(" in body
    assert "save_error=save_error" in body
    # 同じ下書きの再表示でカーソル・選択・undo を消さない
    load = editor[editor.index("def _load"):]
    load = load[:load.index("def _on_select")]
    assert "same = draft is self._current" in load

    dialog = _src("write_dialog.py")
    assert "initial_message: str = \"\"" in dialog
    assert "self.message_edit.setPlainText(initial_message)" in dialog
    # 既存下書きではアンカー行直後へカーソル（先頭で壊さない）
    assert "anchor_number: int | None = None" in dialog
    assert "find_anchor_line_end(" in dialog
