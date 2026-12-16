"""スキン共通キーワードと最前面固定の回帰テスト。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.model import Res, Thread
from openjane.skin import Skin

ROOT = Path(__file__).resolve().parent.parent


def _skin(tmp_path):
    (tmp_path / "Header.html").write_text(
        "<html><head></head><body><THREADNAME/> <GETRESCOUNT/>",
        encoding="utf-8")
    (tmp_path / "Res.html").write_text(
        "<div><NUMBER/> <MESSAGENOBR></div>", encoding="utf-8")
    (tmp_path / "NewRes.html").write_text(
        "<div>new <NUMBER/></div>", encoding="utf-8")
    (tmp_path / "BookMark.html").write_text(
        "<div>bookmark <THREADNAME/> <GETRESCOUNT/> <THREADURL/></div>",
        encoding="utf-8")
    (tmp_path / "NewMark.html").write_text(
        "<div>newmark <GETRESCOUNT/></div>", encoding="utf-8")
    return Skin(tmp_path)


def _thread():
    res = [Res(number=i, name="名無し", mail="", date_id="",
               body=f"本文{i}", title="") for i in (1, 2, 3)]
    return Thread(board_url="https://example.5ch.io/board/",
                  dat_name="1700000000", title="テストスレ",
                  res_count=100, res_list=res)


def test_common_keywords_in_marks_and_total_count(tmp_path):
    skin = _skin(tmp_path)
    html = skin.render_thread(
        _thread(), {1: "a<br>b", 2: "c", 3: "d"},
        new_from=3, bookmark_at=1, total_count=100)
    # 絞り込み表示でも既読数は取得済み総数
    assert "テストスレ 100" in html
    assert "bookmark テストスレ 100" in html
    assert "newmark 100" in html
    assert "read.cgi/board/1700000000" in html
    assert "<THREADNAME/>" not in html
    assert "<GETRESCOUNT/>" not in html


def test_messagenobr_without_slash(tmp_path):
    skin = _skin(tmp_path)
    html = skin.render_thread(_thread(), {1: "a<br>b", 2: "c", 3: "d"})
    assert "a b" in html
    assert "<MESSAGENOBR>" not in html


def test_tree_mode_keeps_marks(tmp_path):
    skin = _skin(tmp_path)
    html = skin.render_thread(
        _thread(), {1: "a", 2: "b", 3: "c"},
        new_from=3, bookmark_at=1, view_mode="tree", total_count=100)
    assert "bookmark テストスレ 100" in html
    assert "newmark 100" in html


def test_on_top_preserves_window_state():
    dialogs = (ROOT / "src" / "openjane" / "dialogs.py").read_text(
        encoding="utf-8")
    assert "def set_window_on_top" in dialogs
    assert "WindowMaximized" in dialogs
    assert "set_window_on_top(self, checked)" in dialogs
    app = (ROOT / "src" / "openjane" / "threadops.py").read_text(
        encoding="utf-8")
    viewops = (ROOT / "src" / "openjane" / "viewops.py").read_text(
        encoding="utf-8")
    assert "set_window_on_top(window, on)" in viewops
    assert "total_count=max(thread.res_count" in app
