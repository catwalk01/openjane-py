"""DAT落ち・取得失敗でスレ欄が真っ白にならないことの回帰テスト。

GUIはこのVMで起動できない（libEGLなし）ため、既存テストと同じく
ソース検査で不変条件を確認する。
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def _body(name, start, end):
    src = _src(name)
    body = src[src.index(start):]
    return body[:body.index(end)]


def test_notice_is_kept_on_thread_and_rerendered():
    assert 'notice: str = ""' in _src("model.py")
    threadops = _src("threadops.py")
    render = threadops[threadops.index("def render_thread_tab"):]
    # テーマ・文字サイズ変更等の再描画でも理由が消えない
    assert "if not thread.res_list and thread.notice:" in render
    assert "_html.escape(thread.notice)" in render


def test_fetch_failure_without_local_log_shows_reason_not_blank():
    on_dat = _body("threadops.py", "def on_dat", "def _fetch_kako")
    assert "スレッドを取得できませんでした" in on_dat
    # 失敗表示が末尾の「0 レス」で上書きされない
    assert "fail_note or" in on_dat
    # ローカルログがあるDAT落ちは、その旨を明示して表示する
    assert "DAT落ち（ローカルログを表示中）" in on_dat


def test_304_without_local_log_refetches_unconditionally():
    on_dat = _body("threadops.py", "def on_dat", "def _fetch_kako")
    assert "result.status == 304 and not old and thread.last_modified" in on_dat


def test_empty_or_non_dat_response_is_not_saved():
    on_dat = _body("threadops.py", "def on_dat", "def _fetch_kako")
    empty = on_dat.index("if not thread.res_list:")
    save = on_dat.index("_save_dat_and_record(")
    assert empty < save
    on_kako = _body("threadops.py", "def on_kako", "def render_current_thread")
    assert on_kako.index("if not thread.res_list:") < on_kako.index("_save_dat_and_record(")
    assert "過去ログ倉庫にも見つかりませんでした" in on_kako


def test_broken_kako_gzip_falls_through_to_next_candidate():
    # 取得本体は archive.fetch_archive_dat（EOFError /
    # zlib.error は OSError ではないので広く捕まえる）
    archive = _src("archive.py")
    assert "except Exception:" in archive
    fetch_kako = _body("threadops.py", "def _fetch_kako", "def on_kako")
    assert "fetch_archive_dat" in fetch_kako


def test_reopening_open_thread_syncs_notice_and_fresh_res():
    open_tab = _body("threadops.py", "def open_tab", "def close_tab")
    # 一覧から開き直した空の Thread で DAT落ち理由を潰さない
    assert "thread.notice = existing.notice" in open_tab
    # 取得済みの新規側は既存タブ側へ反映し、再描画で古くならない
    assert "existing.res_list = thread.res_list" in open_tab
    assert "existing.notice = thread.notice" in open_tab
    # 条件付き取得用の Last-Modified も引き継ぐ
    assert "thread.last_modified = existing.last_modified" in open_tab


def test_duplicate_tab_keeps_notice():
    menus = _src("contextmenus.py")
    # 遅延復元の重複タブ以外は理由表示を引き継ぐ
    assert 'notice="" if lazy else source.notice' in menus
    assert "if dup.res_list or dup.notice:" in menus
