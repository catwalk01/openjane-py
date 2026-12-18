"""レス番／ID／選択ワード右クリックでの NG 追加。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.model import Res
from openjane.ng import (NGFilter, NGRule, clean_ng_name,
                         is_generic_ng_name, ng_id_from_selection,
                         ng_pattern_broad, ng_pattern_error,
                         normalize_ng_word)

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


def _res(number=1, name="コテハン", date_id="2026/01/01 ID:abcd1234",
         body="本文"):
    return Res(number=number, name=name, mail="", date_id=date_id,
               body=body)


def test_tagged_name_generic_and_matching():
    # dat の <b>名前</b> 形式でも共通名確認をすり抜けない
    assert is_generic_ng_name("<b>名無しさん@転載禁止</b>")
    assert is_generic_ng_name("風吹けば名無し")
    assert clean_ng_name("<b>コテハン ◆AbCd</b>") == "コテハン ◆AbCd"
    assert clean_ng_name("<b></b>") == ""
    ng = NGFilter()
    assert ng.add("name", "<b>コテハン</b>")
    # 登録パターンにタグは残らず、タグ有無どちらの名前にも当たる
    assert ng.rules[0].pattern == "コテハン"
    assert ng.matches(_res(name="コテハン"))
    assert ng.matches(_res(name="<b>コテハン</b>"))
    assert ng.has("name", "<b>コテハン</b>")
    # 旧ルールのタグ付きパターンもタグ無し名前に当たる
    assert NGRule("name", "<b>コテハン</b>").matches(_res())


def test_ng_id_exact_match():
    ng = NGFilter()
    ng.add("id", "abcd")
    # 接頭辞が同じだけの別ID・ID中に含むだけのIDには当たらない
    assert not ng.matches(_res())
    assert not ng.matches(_res(date_id="2026 ID:xabcdy"))
    assert ng.matches(_res(date_id="2026 ID:abcd"))
    # ID: 付きで登録・取り込んでも素のIDとして当たる
    ng2 = NGFilter()
    ng2.add("id", "ID:abcd1234")
    assert ng2.rules[0].pattern == "abcd1234"
    assert ng2.matches(_res())
    assert ng2.has("id", "abcd1234")
    # IDなしには当たらない
    assert not ng2.matches(_res(date_id="2026 ID:???"))


def test_ng_id_from_selection_boundaries():
    # 後ろの日本語・括弧・句読点をIDに含めない
    assert ng_id_from_selection("ID:abcd1234です") == ("abcd1234", "")
    assert ng_id_from_selection("「ID:abcd1234」") == ("abcd1234", "")
    assert ng_id_from_selection("ID:abcd1234。") == ("abcd1234", "")
    assert ng_id_from_selection("(ID:abcd1234)") == ("abcd1234", "")
    ident, error = ng_id_from_selection("ID:???です")
    assert ident == "" and "IDなし" in error
    # 通常ワード・日付・数字だけは素のIDと誤認しない
    assert ng_id_from_selection("password") == ("", "")
    assert ng_id_from_selection("2026/12/18") == ("", "")
    assert ng_id_from_selection("12345678") == ("", "")
    assert ng_id_from_selection("abcd1234") == ("abcd1234", "")


def test_ng_word_whitespace_matching():
    # 表示側で空白が潰れた選択でも元の本文に当たる
    assert normalize_ng_word("荒らし\u00a0行為") == ("荒らし 行為", "")
    ng = NGFilter()
    ng.add("word", "荒らし 行為")
    assert ng.matches(_res(body="荒らし  行為です"))
    assert ng.matches(_res(body="荒らし\u00a0行為です"))
    assert not ng.matches(_res(body="荒らしな行為"))


def test_apply_does_not_inflate_hits():
    ng = NGFilter()
    ng.add("word", "荒らし")
    for _ in range(3):  # 全タブ再描画・重複タブ相当
        out = ng.apply([_res(body="荒らし行為")])
        assert out[0].name == "あぼーん"
    assert ng.rules[0].hits == 0


def test_export_empty_clears_old_and_import_cp932(tmp_path):
    (tmp_path / "NGwords.txt").write_text("旧ワード\n",
                                          encoding="utf-8")
    NGFilter().export_jane_txt(tmp_path)
    # 削除したNGが旧ファイルから復活しない
    assert (tmp_path / "NGwords.txt").read_text(
        encoding="utf-8") == ""
    ng = NGFilter()
    assert ng.import_jane_txt(tmp_path) == 0
    # Jane 由来の Shift_JIS ファイルも読める
    (tmp_path / "NGnames.txt").write_bytes(
        "コテハン\n".encode("cp932"))
    (tmp_path / "NGid.txt").write_text("ID:abcd1234\n",
                                       encoding="utf-8")
    assert ng.import_jane_txt(tmp_path) == 2
    assert ng.has("name", "コテハン")
    assert ng.has("id", "abcd1234")


def test_load_corrupt_and_save_atomic(tmp_path):
    path = tmp_path / "ng.json"
    path.write_text("{broken", encoding="utf-8")
    assert NGFilter.load(path).rules == []  # 起動を落とさない
    path.write_text(
        '{"rules": [{"kind": "word"}, "x",'
        ' {"kind": "word", "pattern": "荒らし", "hits": "多"}]}',
        encoding="utf-8")
    loaded = NGFilter.load(path)
    assert [r.pattern for r in loaded.rules] == ["荒らし"]
    assert loaded.rules[0].hits == 0
    loaded.save(path)
    assert NGFilter.load(path).rules[0].pattern == "荒らし"
    assert not (tmp_path / "ng.json.tmp").exists()


def test_adjacent_wiring():
    menus = (SRC / "contextmenus.py").read_text(encoding="utf-8")
    # 保存失敗時は追加を取り消して知らせる
    assert "を保存できませんでした" in menus
    # 登録後は表示中ポップアップを閉じる（あぼーん漏れ防止）
    assert "_hide_ng_popup" in menus
    # 共通名確認は _add_ng_rule 集約（NG追加ダイアログ経由でも効く）
    add_rule = menus[menus.index("def _add_ng_rule"):
                     menus.index("def _add_ng_name")]
    assert "is_generic_ng_name" in add_rule
    assert "clean_ng_name(res.name)" in menus
    dialogs = (SRC / "dialogs.py").read_text(encoding="utf-8")
    # NG管理の削除は表示文字列でなく実パターン（UserRole）で引く
    assert "Qt.ItemDataRole.UserRole, rule.pattern" in dialogs
    assert "既に登録済みです" in dialogs
    app = (SRC / "app.py").read_text(encoding="utf-8")
    manage = app[app.index("def manage_ng"):app.index("def log_path")]
    assert "OSError" in manage and "_hide_ng_popup" in manage


def test_generic_name_substring_and_broad_patterns():
    # 部分一致なので共通名の一部・短い名前も確認対象
    for name in ("名", "無し", "さん", "転載禁止", "あ",
                 "Anonymous", "名・無・しさん", "名無しさん★"):
        assert is_generic_ng_name(name), name
    assert not is_generic_ng_name("コテハン")
    assert not is_generic_ng_name("名無し◆AbCdEfGh")
    # 短いNGワード・sage・広い正規表現も確認対象
    assert ng_pattern_broad("word", "あ")
    assert ng_pattern_broad("word", "。。")
    assert not ng_pattern_broad("word", "荒らし行為")
    assert ng_pattern_broad("mail", "sage")
    assert ng_pattern_broad("regex", ".*")
    assert not ng_pattern_broad("regex", "荒らし+")


def test_invalid_patterns_rejected():
    assert ng_pattern_error("id", "ID:???")
    assert ng_pattern_error("id", "abcd [1/2]")
    assert ng_pattern_error("regex", "(")
    assert ng_pattern_error("ex", "foo:bar")
    assert ng_pattern_error("word", "一行目\n二行目")
    assert not ng_pattern_error("id", "abcd1234")
    ng = NGFilter()
    assert not ng.add("id", "ID:???")
    assert not ng.add("regex", "(")
    assert ng.rules == []
    # 選択の置換文字・あぼーん表示は登録しない
    assert normalize_ng_word("\ufffc")[0] == ""
    assert normalize_ng_word("あぼーん")[0] == ""
    # ID選択の切り詰めは別ID登録を防ぐ
    ident, error = ng_id_from_selection("ID:abcd!efg")
    assert ident == "" and error
    assert ng_id_from_selection("ID:abcd1234です") == \
        ("abcd1234", "")


def test_word_whitespace_duplicate_and_load_dedupe(tmp_path):
    ng = NGFilter()
    assert ng.add("word", "荒らし  行為")
    assert ng.has("word", "荒らし 行為")
    assert not ng.add("word", "荒らし\u00a0行為")
    path = tmp_path / "ng.json"
    path.write_text(
        '{"rules": [{"kind": "word", "pattern": "荒らし"},'
        ' {"kind": "word", "pattern": "荒らし"}]}',
        encoding="utf-8")
    assert len(NGFilter.load(path).rules) == 1


def test_import_partial_failure_rolls_back(tmp_path):
    (tmp_path / "NGnames.txt").write_text(
        "コテハン\n", encoding="utf-8")
    # 読めないファイル（ディレクトリ）で途中失敗させる
    (tmp_path / "NGwords.txt").mkdir()
    ng = NGFilter()
    try:
        ng.import_jane_txt(tmp_path)
        raise AssertionError("OSError expected")
    except OSError:
        pass
    assert ng.rules == []  # 部分取り込みを残さない


def test_ng_adjacent_wiring2():
    menus = (SRC / "contextmenus.py").read_text(encoding="utf-8")
    # & はメニュー表示で消えないよう逃がす
    assert 'replace("&", "&&")' in menus
    # 複数行選択は1行目のみと明示、NGワードは本文のみと明示
    assert "1行目のみ" in menus
    assert "NGワードに追加（本文）" in menus
    # >>N アンカーでも対象レスを引く
    assert "internal_res_number(anchor)" in menus
    # あぼーん中は元の名前・IDをメニューで再表示しない
    assert "NGネームに追加（あぼーん中）" in menus
    assert "NGIDに追加（あぼーん中）" in menus
    # 選択範囲外の右クリックで選択ワードを混ぜない
    assert "selectionStart()" in menus
    # 広いパターンの確認と再描画失敗の切り分け
    assert "ng_pattern_broad" in menus
    assert "再描画に失敗" in menus
    # NGThread は一覧へ即反映
    boardops = (SRC / "boardops.py").read_text(encoding="utf-8")
    assert "def _refresh_thread_list_for_ng" in boardops
    dialogs = (SRC / "dialogs.py").read_text(encoding="utf-8")
    assert "書き出されません" in dialogs
