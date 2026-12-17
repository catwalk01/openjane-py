"""レス番／ID／選択ワード右クリックでの NG 追加。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.model import Res
from openjane.ng import (NGFilter, is_generic_ng_name,
                         ng_id_from_selection, normalize_ng_word)

SRC = Path(__file__).parent.parent / "src" / "openjane"


def test_add_duplicate_even_with_hits():
    ng = NGFilter()
    assert ng.add("name", "コテハン") is True
    # ヒット数が付いた後でも重複登録しない
    ng.check(Res(number=1, name="コテハン", mail="",
                 date_id="2026/01/01 ID:x", body="a"))
    assert ng.rules[0].hits == 1
    assert ng.add("name", " コテハン ") is False
    assert len(ng.rules) == 1
    assert ng.has("name", "コテハン")
    assert ng.add("word", "  ") is False


def test_generic_name_detection():
    assert is_generic_ng_name("名無しさん@転載禁止")
    assert is_generic_ng_name("以下、名無しにかわりましてVIPがお送りします")
    assert is_generic_ng_name("")
    assert not is_generic_ng_name("コテハン")
    # トリップ付きは個別扱い
    assert not is_generic_ng_name("名無し◆AbCdEfGh")


def test_normalize_ng_word():
    assert normalize_ng_word("  荒らし  ") == ("荒らし", "")
    # 改行含みは最初の非空行だけ（NGwords.txt は1行1件）
    assert normalize_ng_word("\n  一行目 \n二行目") == ("一行目", "")
    # QTextCursor.selectedText の段落区切り
    assert normalize_ng_word("一行目\u2029二行目") == ("一行目", "")
    pattern, error = normalize_ng_word("   ")
    assert pattern == "" and error
    pattern, error = normalize_ng_word("あ" * 101)
    assert pattern == "" and "長すぎ" in error


def test_ng_id_from_selection():
    assert ng_id_from_selection("ID:abcd1234") == ("abcd1234", "")
    assert ng_id_from_selection("ID:abcd1234 [1/2]") == ("abcd1234", "")
    assert ng_id_from_selection("abcd1234") == ("abcd1234", "")
    ident, error = ng_id_from_selection("ID:???")
    assert ident == "" and "IDなし" in error
    # IDらしくない選択は項目自体を出さない
    assert ng_id_from_selection("荒らし") == ("", "")
    assert ng_id_from_selection("") == ("", "")


def test_wiring():
    dialogs = (SRC / "dialogs.py").read_text(encoding="utf-8")
    # 右クリック位置のアンカー（resnum:N / id:xxxx）をメニューへ渡す
    assert "self.on_context_menu(event.pos(), anchor)" in dialogs
    menus = (SRC / "contextmenus.py").read_text(encoding="utf-8")
    assert "NGネームに追加" in menus
    assert "NGワードに追加" in menus
    assert "NGIDに追加" in menus
    # 返信ツリーはメニュー項目として残す（既存挙動）
    assert "返信ツリー表示" in menus
    assert "toggle_ref_tree" in menus
    # 対象レスは絞り込み前の res_list から番号で引く
    assert "r.number == number" in menus
    # IDなしは無効化＋理由、共通名は確認
    assert "IDなし（ID:???）" in menus
    assert "QMessageBox.question" in menus
    # 重複通知・保存・即時再描画
    assert "既に" in menus and "登録済み" in menus
    assert '_add_ng_rule("word", w)' in menus
    assert '_add_ng_rule("id", i)' in menus
    threadops = (SRC / "threadops.py").read_text(encoding="utf-8")
    assert "self._add_ng_rule(kind, pattern)" in threadops
    # 分離・重複タブでもアンカー付きでメニューを開く
    assert 'lambda pos, anchor=""' in threadops
    assert 'lambda pos, anchor=""' in menus
