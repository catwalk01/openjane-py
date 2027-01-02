"""末尾が書き込み途中の dat でヘッダだけのレスが残らないこと。

投稿直後に取得すると、最終行がヘッダだけ・本文の途中までで
末尾の <> と改行がまだ無い dat を受け取ることがある。そのまま
表示・保存・既読化すると本文だけ表示されず、次回も
If-Modified-Since の 304 で本文が来ないまま固定される。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.dat import parse_dat, split_incomplete_dat_tail  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"

COMPLETE = (
    "名無し<><>2026/12/26(土) 01:00:00 ID:aaa<> 一つ目 <>題\n"
    "名無し<><>2026/12/26(土) 01:01:00 ID:bbb<> 二つ目 <>\n"
).encode("cp932")


def test_header_only_tail_is_incomplete():
    raw = COMPLETE + \
        "名無し<><>2026/12/26(土) 01:02:00 ID:ccc<>".encode("cp932")
    # 従来はヘッダだけ・本文空の3レス目として表示されていた
    assert parse_dat(raw)[-1].body == ""
    complete, incomplete = split_incomplete_dat_tail(raw)
    assert incomplete
    assert complete == COMPLETE
    assert [r.body for r in parse_dat(complete)] == ["一つ目", "二つ目"]


def test_partial_body_tail_is_incomplete():
    raw = COMPLETE + \
        "名無し<><>2026/12/26(土) 01:02:00 ID:ccc<> 途中ま".encode(
            "cp932")
    complete, incomplete = split_incomplete_dat_tail(raw)
    assert incomplete
    assert complete == COMPLETE


def test_complete_dat_is_untouched():
    assert split_incomplete_dat_tail(COMPLETE) == (COMPLETE, False)
    # 改行なしでも欄がそろった最終行は完全として扱う
    no_newline = COMPLETE.rstrip(b"\n")
    assert split_incomplete_dat_tail(no_newline) == (no_newline, False)
    assert split_incomplete_dat_tail(b"") == (b"", False)
    # 1レス目しかなく、それが不完全なら完全な部分は空
    only = "名無し<><>2026/12/26(土) 01:00:00 ID:aaa<>".encode("cp932")
    assert split_incomplete_dat_tail(only) == (b"", True)


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def test_fetch_paths_do_not_keep_incomplete_tail():
    threadops = _src("threadops.py")
    # ローカルに不完全行が残っていても IMS で 304 に固定されず、
    # 完全な部分の続きから差分を取り直す（初回・新着チェック両方）
    # 初回・新着チェック共通の _fetch_dat_job に1か所だけある
    assert threadops.count(
        "old, old_incomplete = split_incomplete_dat_tail(old)") == 1
    assert "ims = None if old_incomplete else last_modified" \
        in threadops
    assert threadops.count("self._fetch_dat_job(thread)") == 2
    # 取得結果が不完全なら取り直し、だめなら完全な部分だけを
    # 表示して理由を出し、Last-Modified を残さない
    on_dat = threadops[threadops.index("def on_dat"):]
    on_dat = on_dat[:on_dat.index("def _fetch_kako")]
    assert "_incomplete_retries < 2" in on_dat
    assert "最終レスの本文を取得できなかったため" in on_dat
    assert on_dat.index("split_incomplete_dat_tail(raw)") < \
        on_dat.index("_save_dat_and_record(")
    # 先読みでも不完全行を表示・保存しない
    assert "split_incomplete_dat_tail" in _src("resurlops.py")
    # 200（Range無視の全量）は差分結合しない
    assert "old and result.status == 206" in on_dat
