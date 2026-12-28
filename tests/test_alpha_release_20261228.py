"""α版表記・注意書き・報告導線の回帰テスト（2026-12-28）。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def test_version_is_alpha_everywhere():
    import sys
    sys.path.insert(0, str(ROOT / "src"))
    from openjane import VERSION_LABEL, __version__
    assert __version__ == "0.1.0a1"
    assert VERSION_LABEL == "0.1.0 α版"
    assert 'version = "0.1.0a1"' in _read("pyproject.toml")
    vi = _read("packaging/version_info.txt")
    assert "0.1.0 alpha" in vi and "α版" in vi
    assert "flags=0x02" in vi  # VS_FF_PRERELEASE
    menus = _read("src/openjane/menus.py")
    assert "VERSION_LABEL" in menus and "α版です" in menus


def test_readme_alpha_warnings():
    readme = _read("README.md")
    for needle in ("α版について", "バックアップしてから",
                   "同時共有・同時起動", "UPLIFT", "DPAPI",
                   "未署名", "SmartScreen", "詳細情報",
                   "Logs/crash.log", "パスワード・BEID・Cookie"):
        assert needle in readme, needle


def test_docs_and_issue_template():
    assert "α版" in _read("docs/spec.md")
    ts = _read("docs/troubleshooting.md")
    assert "SmartScreen" in ts and "crash.log" in ts
    tmpl = _read(".github/ISSUE_TEMPLATE/bug_report.md")
    assert "crash.log" in tmpl and "バージョン" in tmpl
    assert "パスワード・BEID・Cookie" in tmpl


def test_ci_runs_tests_independent_of_build():
    wf = _read(".github/workflows/blank.yml")
    if "pytest tests" not in wf:
        # workflow更新はコネクタ権限外（403）のため、リポジトリ
        # 所有者がWeb UIで貼るまで未反映。その間は理由付きでskip
        import pytest
        pytest.skip("CIテスト追加はworkflow権限待ち（所有者の貼り付け待ち）")
    # テスト失敗でexe成果物を止めない（needsで縛らない）
    assert "needs:" not in wf
