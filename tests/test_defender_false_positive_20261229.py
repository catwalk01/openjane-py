"""Defender 誤検知対策の下準備の回帰テスト（2026-12-29）。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def test_submission_doc_has_text_and_procedure():
    doc = _read("docs/defender-false-positive.md")
    for needle in ("Trojan:Win32/Wacatac.B!ml", "Software developer",
                   "Incorrectly detected as malware",
                   "Get-FileHash", "certutil -hashfile",
                   "SHA-256", "そのビルドのハッシュだけ",
                   "false positive", "誤検知"):
        assert needle in doc, needle


def test_signpath_preparation_and_policy():
    doc = _read("docs/defender-false-positive.md")
    for needle in ("SignPath Foundation", "MIT", "GitHub Actions",
                   "既にリリース済み", "MFA", "手動承認",
                   "Free code signing provided by SignPath.io"):
        assert needle in doc, needle
    readme = _read("README.md")
    assert "コード署名ポリシー" in readme
    assert "ローカルでビルドしたバイナリは" in readme
    assert "defender-false-positive.md" in readme


def test_user_emergency_steps_in_troubleshooting():
    ts = _read("docs/troubleshooting.md")
    for needle in ("Trojan:Win32/Wacatac.B!ml", "保護の履歴",
                   "復元", "展開先フォルダだけ", "rartemp",
                   "Defender 自体の無効化"):
        assert needle in ts, needle


def test_build_side_mitigations_stay():
    spec = _read("packaging/openjane.spec")
    # UPX は EXE / COLLECT 両方で無効のまま
    assert spec.count("upx=False") >= 2
    assert "upx=True" not in spec
    # 既定は onedir（onefile は環境変数で明示したときだけ）
    assert 'os.environ.get("ONEFILE") == "1"' in spec
    # UAC 昇格を要求しない
    assert "uac_admin=True" not in spec
    vi = _read("packaging/version_info.txt")
    for needle in ("CompanyName", "FileDescription", "FileVersion",
                   "ProductName", "OriginalFilename", "Comments",
                   "github.com/catwalk01/openjane-py"):
        assert needle in vi, needle
