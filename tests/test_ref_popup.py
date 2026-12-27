"""レス番号ホバー/左クリック=アンカー元、右クリック=メニュー（返信ツリー／NG追加）。"""
from pathlib import Path

from openjane.model import Res, Thread
from openjane.skin import Skin
from openjane.tree import anchor_sources

SRC = Path(__file__).parent.parent / "src" / "openjane"


def _res(n, body):
    return Res(number=n, name="名無し", mail="",
               date_id="2026/01/01 ID:x", body=body)


def test_anchor_sources():
    res_list = [_res(1, "a"), _res(2, "&gt;&gt;1 &gt;&gt;1"),
                _res(3, ">>1-2"), _res(4, ">>99 >>4")]
    assert anchor_sources(res_list) == {1: [2, 3], 2: [3]}


def test_number_link_is_resnum_not_anchor(tmp_path):
    (tmp_path / "Res.html").write_text(
        "<NUMBER/> <PLAINNUMBER/> <MESSAGE/>", encoding="cp932")
    skin = Skin(tmp_path)
    thread = Thread(board_url="https://x/", dat_name="1", title="t",
                    res_list=[_res(1, "a")])
    html = skin.render_thread(thread, {1: "a"})
    assert 'name="res1" href="resnum:1"' in html
    assert 'href="#res1"' not in html


def test_wiring():
    popup = ((SRC / "popupops.py").read_text(encoding="utf-8") + (SRC / "thumbnailops.py").read_text(encoding="utf-8"))
    assert "def show_refs_popup" in popup
    assert 'url_text.startswith("resnum:")' in popup
    # NGは伏せる
    assert "あぼーん" in popup.split("def show_refs_popup")[1]
    dialogs = (SRC / "dialogs.py").read_text(encoding="utf-8")
    assert 'f"refs:{int(text[7:])}"' in dialogs
    # レス番号右クリックはメニュー（返信ツリー／NG追加）。
    # アンカー文字列をメニュー側へ渡す
    assert "self.on_context_menu(event.pos(), anchor)" in dialogs
    menus = ((SRC / "contextmenus.py").read_text(encoding="utf-8") + (SRC / "logdeleteops.py").read_text(encoding="utf-8"))
    assert "返信ツリー表示" in menus and "toggle_ref_tree" in menus
    inp = (SRC / "inputops.py").read_text(encoding="utf-8")
    assert 'payload.startswith("refs:")' in inp
    assert 'payload.startswith("reftree:")' in inp
    threadops = (SRC / "threadops.py").read_text(encoding="utf-8")
    assert "def toggle_ref_tree" in threadops
    assert "extract_numbers(" in threadops
    assert "visible, {ref_root}, tree=True" in threadops
    # 起点が透明あぼーんで消えたら返信ツリーを解除する
    assert "self._ref_tree = None" in threadops
