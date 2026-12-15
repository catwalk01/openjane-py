from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_notices_bundled_in_exe():
    spec = (ROOT / "packaging" / "openjane.spec").read_text(encoding="utf-8")
    assert "THIRD_PARTY_NOTICES.md" in spec
    assert (ROOT / "THIRD_PARTY_NOTICES.md").exists()


def test_about_states_non_affiliation_and_lgpl():
    app = (ROOT / "src" / "openjane" / "menus.py").read_text(encoding="utf-8")
    assert "非公式な再実装" in app
    assert "LGPLv3" in app
