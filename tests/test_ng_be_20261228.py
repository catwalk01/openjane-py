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


def test_ng_be_selection_rejects_id_internal_and_broken():
    # ID値の中の BE: は日付欄のBEではない（extract_be と同じ判定）。
    # 選択経路だけ拾うと、IDに BE:番号 を含む別人をNGしてしまう
    assert ng_be_from_selection("ID:abc/BE:123")[0] == ""
    assert ng_be_from_selection("ID:abc/BE:123")[1]
    # ID内BEの後ろに本物のBEがあればそちらを拾う
    assert ng_be_from_selection(
        "ID:abc/BE:999 BE:123-2BP(2000)") == ("123", "")
    # 壊れた接尾辞は途中まで一致させない（別人の番号にしない）
    for broken in ("BE:123-", "BE:123-2BP(2000)abc",
                   "BE:123-2BP(2000", "BE:123-2BP()",
                   "BE:123-(2000)"):
        number, error = ng_be_from_selection(broken)
        assert number == "" and error, broken
    # 通常の選択（日付欄ごと・括弧囲み）は従来どおり拾う
    assert ng_be_from_selection(
        "2026/12/28 ID:abcd BE:123-2BP(2000)") == ("123", "")
    assert ng_be_from_selection("「BE:123」") == ("123", "")


def test_ng_ex_be_variants_dedupe():
    # NGEx の be: 条件も表記ゆれ（先行ゼロ・BE:番号-2BP形式）で
    # 同じ条件を二重登録しない
    ng = NGFilter()
    assert ng.add("ex", "be:000123&word:x")
    assert not ng.add("ex", "be:123&word:x")
    assert not ng.add("ex", "be:BE:123-2BP(2000)&word:x")
    assert len(ng.rules) == 1
    assert ng.rules[0].pattern == "be:123&word:x"


def test_ng_be_late_migration(tmp_path, monkeypatch):
    # 移行マーカー導入後に増えた NGbe.txt / NGurls.txt は、
    # 移行済みの旧Logからでも1回だけ config へ移行される
    # （消した分は復活しない）
    import json
    from openjane.paths import migrate_to_config
    monkeypatch.chdir(tmp_path)
    app = tmp_path / "app"
    log = app / "Log"
    config = app / "config"
    log.mkdir(parents=True)
    config.mkdir(parents=True)
    (config / ".migrated-v1").write_text(json.dumps(
        {"sources": [str(log.resolve()), str(app.resolve())]}),
        encoding="utf-8")
    (log / "NGbe.txt").write_text("123\n", encoding="utf-8")
    (log / "NGurls.txt").write_text("example.com\n",
                                     encoding="utf-8")
    migrated, errors = migrate_to_config(config, [log], app_dir=app)
    assert errors == []
    assert (config / "NGbe.txt").read_text(
        encoding="utf-8") == "123\n"
    assert (config / "NGurls.txt").read_text(
        encoding="utf-8") == "example.com\n"
    (config / "NGbe.txt").unlink()
    migrate_to_config(config, [log], app_dir=app)
    assert not (config / "NGbe.txt").exists()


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
