"""レス番号右クリック「>>N へレス」の回帰テスト。

アンカー入りの書き込み／下書き／メモ欄を開く。既存の下書きは
上書きせずアンカーを足し、宛先は右クリックしたスレで確定する。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "openjane"
sys.path.insert(0, str(ROOT / "src"))

from openjane.anchorreply import (  # noqa: E402
    draft_matches_thread, find_reply_draft, has_anchor,
    insert_anchor_at, prepend_anchor)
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
    assert has_anchor(">>5-7\n", 5) is False


def test_insert_anchor_at_cursor():
    # 開いている下書きではカーソル位置へ入る
    text, pos, inserted = insert_anchor_at("ab\ncd", 5, 3)
    assert (text, inserted) == ("ab\n>>5\ncd", True)
    assert text[pos:] == "cd"
    # 行の途中ならアンカーだけの行にする
    text, pos, inserted = insert_anchor_at("abcd", 5, 2)
    assert text == "ab\n>>5\ncd"
    assert text[pos:] == "cd"
    # 末尾・空本文
    assert insert_anchor_at("ab\n", 5, 3)[0] == "ab\n>>5\n"
    assert insert_anchor_at("", 5, 0) == (">>5\n", 4, True)
    # 既存アンカーは増殖しない
    assert insert_anchor_at(">>5\n本文", 5, 0)[2] is False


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
    # ログ検索結果など書けないスレでは理由付きで無効
    assert "へレス\"\\n                        \"（このスレには書き込めません）\"" \
        in menus or "このスレには書き込めません" in menus

    writeops = _src("writeops.py")
    body = writeops[writeops.index("def reply_to_res"):]
    body = body[:body.index("def open_write_dialog")]
    # メモ欄オン時はパネル、オフ時は書き込み画面
    assert 'self.show_memo_panel("reply")' in body
    assert "editor.open_reply_anchor(thread, number)" in body
    assert "initial_message=anchor_line(number)" in body
    # 既存下書きへは上書きせず足して開く。送信中は触らない
    assert "prepend_anchor(draft.message, number)" in body
    assert "self.open_draft(draft)" in body
    assert "_direct_posting_draft" in body

    editor = _src("draft_editor.py")
    body = editor[editor.index("def open_reply_anchor"):]
    body = body[:body.index("def _move_cursor_after_anchor")]
    # 宛先は右クリックしたスレで確定（現在の板・スレに寄せない）
    assert "board_url=thread.board_url" in body
    assert "dat_name=thread.dat_name" in body
    assert "find_reply_draft(" in body
    assert "insert_anchor_at(" in body
    assert "_direct_posting" in body

    dialog = _src("write_dialog.py")
    assert "initial_message: str = \"\"" in dialog
    assert "self.message_edit.setPlainText(initial_message)" in dialog
