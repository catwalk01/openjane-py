"""NGBE（BE基礎番号でNG）のテスト。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.model import Res
from openjane.ng import (NGFilter, ng_be_from_selection,
                         ng_pattern_error, normalize_ng_pattern)

SRC = Path(__file__).resolve().parents[1] / "src" / "openjane"


def _res(number=1, date_id="2026/12/28 ID:abcd BE:662593167-2BP(2000)",
         body="本文"):
    return Res(number=number, name="名無し", mail="",
               date_id=date_id, body=body)


def test_ng_be_matches_base_number_only():
    ng = NGFilter()
    assert ng.add("be", "BE:662593167-2BP(2000)")
    assert ng.rules[0].pattern == "662593167"
    out = ng.apply([
        _res(1),
        _res(2, date_id="2026/12/28 ID:xyz BE:662593167-BRS(500)"),
        _res(3, date_id="2026/12/28 ID:xyz BE:662593168-2BP(2000)"),
        _res(4, date_id="2026/12/28 ID:xyz"),
        # 本文の偽装・ID値の中のBEは対象にしない
        _res(5, date_id="2026/12/28 ID:xyz",
             body="BE:662593167-2BP(2000)"),
        _res(6, date_id="2026/12/28 ID:BE:662593167"),
    ])
    assert [r.number for r in out if r.body != "あぼーん"] == [3, 4, 5, 6]


def test_ng_be_normalize_and_error():
    assert normalize_ng_pattern("be", " 662593167 ") == "662593167"
    assert normalize_ng_pattern("be", "be:000123") == "123"
    assert ng_pattern_error("be", "662593167") == ""
    assert ng_pattern_error("be", "abc")
    assert ng_pattern_error("be", "1" * 21)
    ng = NGFilter()
    assert not ng.add("be", "abc")
    assert ng.add("be", "123")
    assert not ng.add("be", "BE:123-2BP(2000)")  # 重複


def test_ng_be_selection_and_ex():
    assert ng_be_from_selection("BE:662593167-2BP(2000)") == (
        "662593167", "")
    assert ng_be_from_selection("662593167") == ("", "")
    assert ng_be_from_selection("BE:abc")[1]
    ng = NGFilter()
    assert ng.add("ex", "be:662593167&word:荒らし")
    assert ng.matches(_res(body="荒らし"))
    assert not ng.matches(_res(body="普通"))


def test_ng_be_txt_roundtrip(tmp_path):
    ng = NGFilter()
    ng.add("be", "662593167")
    ng.export_jane_txt(tmp_path)
    assert (tmp_path / "NGbe.txt").read_text(
        encoding="utf-8") == "662593167\n"
    loaded = NGFilter()
    assert loaded.import_jane_txt(tmp_path) == 1
    assert loaded.rules[0].kind == "be"


def test_ng_be_entry_points_wired():
    context = (SRC / "contextmenus.py").read_text(encoding="utf-8")
    assert "このBEをNGに追加" in context
    assert 'anchor.startswith("be:")' in context
    assert "ng_add_be_selection" in (
        SRC / "keyconf.py").read_text(encoding="utf-8")
    assert "ng_add_be_selection" in (
        SRC / "menus.py").read_text(encoding="utf-8")
    assert '"be"' in (SRC / "dialogs.py").read_text(encoding="utf-8")
    for name in ("backup.py", "janeimport.py", "paths.py"):
        assert "NGbe.txt" in (SRC / name).read_text(encoding="utf-8")
