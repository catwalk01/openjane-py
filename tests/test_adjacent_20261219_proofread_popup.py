"""2026-12-19午後分（簡易校正・ヒント欄右クリック）の隣接漏れ回帰。

- QAction.triggered(bool) が addAction の lambda 先頭の
  既定値引数（捕捉値）を False で上書きする問題
  （PySide6 の Signal(bool) で実測: lambda t='x' は False を受ける）
- 下書き切替で校正パネルが古い本文のままになる問題
- 直接投稿中に校正修正で本文を変えられる問題
- 長文指摘が文内の他指摘を潰す／URLマスクが日本語を飲む問題
- 数字キーポップアップ失効タイマーがメニュー表示中に閉じる問題
"""
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "openjane"
sys.path.insert(0, str(ROOT / "src"))

from openjane.proofread import (  # noqa: E402
    ProofIssue, apply_all_fixes, apply_fix, lint)


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def test_menu_lambda_checked_not_captured():
    # addAction/connect の lambda 先頭引数が既定値付き捕捉だと
    # triggered(bool)/clicked(bool) の False で上書きされる。
    # 先頭は _checked 等の受け口か、無引数でなければならない
    allowed = {"_checked", "_c", "checked", "_", "on"}
    bad = []
    for path in sorted(SRC.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr in ("addAction", "connect")):
                continue
            for arg in node.args:
                if not (isinstance(arg, ast.Lambda)
                        and arg.args.args):
                    continue
                first = arg.args.args[0].arg
                has_default = len(arg.args.defaults) \
                    >= len(arg.args.args)
                if has_default and first not in allowed:
                    bad.append(
                        f"{path.name}:{node.lineno} "
                        f"lambda {first}=...")
    assert bad == []


def test_draft_switch_refreshes_proofread():
    editor = _src("draft_editor.py")
    # blockSignals で本文を替える _load／空表示の両方から
    # 校正パネルを当て直す
    assert "_refresh_proofread" in editor
    assert editor.count("self._refresh_proofread()") >= 2
    # 直接投稿中は校正パネルも無効化する（修正ボタン経由で
    # 送信中の本文を変えられない）
    posting = editor.split("def set_direct_posting")[1]
    posting = posting.split("def _direct_post")[0]
    assert "self.proofread_panel" in posting
    assert "self.message_edit" in posting


def test_long_sentence_keeps_inner_issues():
    text = "こんにちわ" + "あ" * 210 + "。"
    rules = [issue.rule for issue in lint(text)]
    assert "long_sentence" in rules
    assert "typo" in rules
    fixed, count = apply_all_fixes(text)
    assert count >= 1
    assert fixed.startswith("こんにちは")


def test_url_mask_stops_before_japanese():
    # URL直後の日本語までマスクしない
    rules = [i.rule for i in lint(
        "https://example.comを見てこんにちわ")]
    assert "typo" in rules
    # 「URL」の閉じ括弧をマスクして誤警告しない
    assert lint("「https://example.com/」です") == []
    # URL内部（全角英数字含む）は従来通り対象外
    assert lint("https://example.com/ＡＢＣ") == []


def test_apply_fix_out_of_range_is_noop():
    issue = ProofIssue("typo", -1, 99, "x", fix="X")
    assert apply_fix("abc", issue) == "abc"


def test_fix_all_repeats_until_clean():
    # UIの「すべて修正」も apply_all_fixes と同じく繰り返す
    panel = _src("proofread_ui.py")
    fix_all = panel.split("def _fix_all")[1]
    assert "range(5)" in fix_all
    # 1パスでは残る例が apply_all_fixes では解消する
    for text in ("あ   。", "｡｡次"):
        fixed, _count = apply_all_fixes(text)
        assert [i for i in lint(fixed) if i.fixable] == []


def test_popup_expire_respects_menu_and_selection():
    popup = _src("popupops.py")
    expire = popup.split("def _expire_res_popup")[1]
    expire = expire.split("def _popup_body_html")[0]
    assert "_popup_menu_open" in expire
    assert "_popup_selecting" in expire
    # 選択ドラッグ中に閉じても次回表示へフラグを残さない
    # （_close_popups_from は共通ヘルパー経由で落とす）
    close = popup.split("def _close_popups_from")[1]
    close = close.split("def close_popups")[0]
    assert "_hide_popup_widget" in close
    helper = popup.split("def _hide_popup_widget")[1]
    helper = helper.split("def _popup_widget")[0]
    assert "_popup_selecting = False" in helper
    assert "_popup_drag_selected = False" in helper
    # 右クリックメニューではドラッグ誤爆防止を効かせない
    # （「リンクを開く」が無言で死なない）＋コピー改行変換
    menu = popup.split("def _popup_context_menu")[1]
    menu = menu.split("def _popup_link_hovered")[0]
    assert "_popup_drag_selected = False" in menu
    assert "\\u2029" in menu
