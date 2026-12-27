"""設定画面の文言が簡潔に保たれることのテスト。"""
import ast
from pathlib import Path

SRC_DIR = (Path(__file__).resolve().parents[1]
           / "src" / "openjane")


def _strings():
    # 設定画面は settings_dialog.py と settings_pages.py に分割済み
    text = "".join((SRC_DIR / name).read_text(encoding="utf-8")
                   for name in ("settings_dialog.py",
                                "settings_pages.py"))
    tree = ast.parse(text)
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant)
            and isinstance(n.value, str)]


def test_settings_labels_are_plain():
    text = "\n".join(_strings())
    for label in ("前回開いていた板・スレを復元する",
                  "簡易校正を使う",
                  "タブの中クリックで閉じる",
                  "縦バー表示中は横バーを隠す",
                  "画像サムネイルの上限"):
        assert label in text
    for verbose in ("せり上がる", "本家textlint", "Qtのタブ",
                    "ホイールクリック（中クリック）",
                    "校正機能を使う（オン／オフ）",
                    "マーク(View型)", "文字色(Style型)"):
        assert verbose not in text


def test_settings_notes_stay_short():
    # 説明文（句点を含む日本語の文字列）は読み切れる長さに保つ。
    # docstring は対象外（改行を含むもの）。
    notes = [s for s in _strings()
             if "。" in s and "\n" not in s
             and any("\u3040" <= c <= "\u9fff" for c in s)]
    assert notes
    assert max(len(s) for s in notes) <= 130
