"""簡易校正（textlint相当）の回帰テスト。

外部依存なしの簡易版。指摘は警告のみで投稿をブロックしない。
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "openjane"
sys.path.insert(0, str(ROOT / "src"))

from openjane.config import Settings  # noqa: E402
from openjane.proofread import (  # noqa: E402
    LONG_SENTENCE_LIMIT, RULE_IDS, apply_all_fixes, apply_fix,
    lint, sanitize_long_sentence_limit,
    sanitize_proofread_rules)


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def _rules_of(text, rules=None):
    return [issue.rule for issue in lint(text, rules)]


def test_typo_and_notation():
    issues = lint("こんにちわ、ふいんきが凄い。見て下さい。")
    assert _rules_of("こんにちわ") == ["typo"]
    fixed, count = apply_all_fixes(
        "こんにちわ、ふいんきが凄い。見て下さい。")
    assert fixed == "こんにちは、ふんいきがすごい。見てください。"
    assert count == len(issues) == 4


def test_double_particle():
    assert "double_particle" in _rules_of("私の本はは面白い")
    assert "double_particle" in _rules_of("猫がが好き")
    # 文頭の「はは」（母）は拾わない
    assert lint("ははが作ったご飯。") == []
    fixed, _ = apply_all_fixes("私の本はは面白い")
    assert fixed == "私の本は面白い"


def test_ra_nuki_sa_ire():
    fixed, _ = apply_all_fixes("食べれるし、読まさせて頂く。")
    assert fixed == "食べられるし、読ませていただく。"
    assert "ra_nuki" in _rules_of("見れない")
    # 正しい形は拾わない
    assert lint("食べられる。読ませていただく。") == []


def test_brackets_and_punctuation():
    assert "brackets" in _rules_of("「閉じてない")
    assert "brackets" in _rules_of("閉じだけ」")
    fixed, _ = apply_all_fixes("そうです。。次、、です")
    assert fixed == "そうです。次、です"
    assert lint("「対応している（括弧）」") == []


def test_long_sentence():
    # 既定200文字超だけ指摘。143文字程度では出ない
    assert LONG_SENTENCE_LIMIT == 200
    assert "long_sentence" not in _rules_of("あ" * 143 + "。")
    assert "long_sentence" not in _rules_of("あ" * 200 + "。")
    long_text = "あ" * 201 + "。短い。"
    issues = [i for i in lint(long_text)
              if i.rule == "long_sentence"]
    assert len(issues) == 1
    assert not issues[0].fixable
    assert "201文字" in issues[0].message
    assert lint("短い文です。") == []
    # 閾値は変更できる（小さくすれば143文字でも出る）
    assert "long_sentence" in [
        i.rule for i in lint("あ" * 143 + "。",
                             long_sentence_limit=100)]
    assert "long_sentence" not in [
        i.rule for i in lint("あ" * 300 + "。",
                             long_sentence_limit=1000)]
    # 改行も文の区切り（行ごとに数える）
    two_lines = "あ" * 150 + "\n" + "い" * 150 + "。"
    assert "long_sentence" not in _rules_of(two_lines)
    # 空白は数えない。URL・アンカーを含む長文も指摘は残る
    assert "long_sentence" not in _rules_of(
        "あ " * 150 + "。")
    assert "long_sentence" in _rules_of(
        ">>12 " + "あ" * 210 + " https://example.com/x 。")
    # 壊れた閾値は既定200へ、範囲外は寄せる
    assert sanitize_long_sentence_limit("x") == 200
    assert sanitize_long_sentence_limit(True) == 200
    assert sanitize_long_sentence_limit(float("nan")) == 200
    assert sanitize_long_sentence_limit(1) == 50
    assert sanitize_long_sentence_limit(99999) == 1000
    assert sanitize_long_sentence_limit(150.9) == 150


def test_mixed_width_and_spaces():
    fixed, _ = apply_all_fixes("ＡＢＣ１２３とｶﾀｶﾅが  混ざる  。")
    assert fixed == "ABC123とカタカナが 混ざる。"
    fixed, _ = apply_all_fixes("行末空白 \n\n\n\n空行多い")
    assert fixed == "行末空白\n\n空行多い"
    # 行頭の字下げ（AA等）は対象外
    assert lint("　　字下げ") == []


def test_anchor_and_url_excluded():
    text = ">>12 https://example.com/ＡＢＣ を見て下さい"
    issues = lint(text)
    assert [i.rule for i in issues] == ["typo"]
    assert text[issues[0].start:issues[0].end] == "下さい"


def test_rule_toggle_and_sanitize():
    text = "こんにちわ、食べれる。"
    assert set(_rules_of(text)) == {"typo", "ra_nuki"}
    assert _rules_of(text, {"ra_nuki": False}) == ["typo"]
    assert lint(text, {rule: False for rule in RULE_IDS}) == []
    # 壊れた値は全部オンへ寄せる（勝手に切れない）
    assert sanitize_proofread_rules(None) == {
        rule: True for rule in RULE_IDS}
    assert sanitize_proofread_rules({"typo": "no"})["typo"] is True
    assert sanitize_proofread_rules(
        {"typo": False, "bogus": False})["typo"] is False


def test_apply_fix_positions():
    text = "😀こんにちわ"
    issue = lint(text)[0]
    assert text[issue.start:issue.end] == "こんにちわ"
    assert apply_fix(text, issue) == "😀こんにちは"
    assert lint("") == []
    assert lint(None) == []


def test_config_roundtrip(tmp_path):
    path = tmp_path / "config.json"
    settings = Settings()
    assert settings.proofread_enabled is True
    settings.proofread_enabled = False
    settings.proofread_rules = {"typo": False}
    assert settings.proofread_long_sentence_limit == 200
    settings.proofread_long_sentence_limit = 150
    settings.save(path)
    loaded = Settings.load(path)
    assert loaded.proofread_enabled is False
    assert loaded.proofread_rules["typo"] is False
    assert loaded.proofread_rules["ra_nuki"] is True
    assert loaded.proofread_long_sentence_limit == 150
    # 手編集で壊れていても既定オンへ寄せる
    path.write_text(json.dumps(
        {"proofread_enabled": "no", "proofread_rules": "x",
         "proofread_long_sentence_limit": "x"}),
        encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.proofread_enabled is True
    assert all(loaded.proofread_rules.values())
    assert loaded.proofread_long_sentence_limit == 200


def test_ui_wiring():
    # 書き込み欄・下書き／メモ欄の両方に校正パネルが付く
    assert "ProofreadPanel" in _src("write_dialog.py")
    assert "ProofreadPanel" in _src("draft_editor.py")
    panel = _src("proofread_ui.py")
    # ハイライト・クリック選択・ワンクリック修正・すべて修正
    assert "setExtraSelections" in panel
    assert "itemClicked" in panel
    assert "_apply_issue_fix" in panel
    assert "_fix_all" in panel
    # 投稿経路には触らない（警告のみでブロックしない）
    assert "do_post" not in panel
    # 設定画面にオン/オフとルール個別チェック
    dialog = _src("settings_dialog.py")
    assert "proofread_check" in dialog
    assert "proofread_rule_checks" in dialog
    # 長文閾値のスピンと、UIへの受け渡し
    assert "proofread_long_sentence_limit" in dialog
    assert "_long_sentence_limit" in panel
    assert "self._lint(text)" in panel
