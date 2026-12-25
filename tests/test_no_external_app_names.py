"""既存アプリ名を機能名として使わないことの回帰テスト。

検索機能は「ログ検索」と呼び、他製品名で言い表さない。
UI・docs・README・コメント・テストのどこにも残っていないか走査する。
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SELF = Path(__file__).resolve()

# 走査対象（ユーザーに見える文言と、それを説明する文書・コメント）
TARGETS = [
    "src",
    "docs",
    "tests",
    "sample",
    "skins",
    "packaging",
    "README.md",
    "WINDOWS-CHECK.md",
    "THIRD_PARTY_NOTICES.md",
    "gui-mockup.html",
]
TEXT_SUFFIXES = {
    ".py", ".md", ".txt", ".html", ".css", ".ini", ".dat", ".toml",
    ".yml", ".yaml", ".bat", ".ps1", ".spec", ".json",
}
# このファイル自身が検索語で引っかからないよう分割して組み立てる
NEEDLES = [
    "every" + "thing",
    "everty" + "thing",
    "エブリ" + "シング",
    "エヴリ" + "シング",
]


def _iter_files():
    for target in TARGETS:
        path = ROOT / target
        if path.is_file():
            yield path
        elif path.is_dir():
            for child in sorted(path.rglob("*")):
                if "__pycache__" in child.parts:
                    continue
                if child.is_file() and child.suffix.lower() in TEXT_SUFFIXES:
                    yield child


def test_no_external_search_app_name_anywhere():
    hits = []
    for path in _iter_files():
        if path.resolve() == SELF:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore").lower()
        for needle in NEEDLES:
            if needle in text:
                hits.append(f"{path.relative_to(ROOT)}: {needle}")
    assert hits == [], "既存アプリ名が残っている: " + ", ".join(hits)
