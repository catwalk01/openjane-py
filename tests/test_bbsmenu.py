"""bbsmenu.dat / bbsmenu.idx 形式のテスト。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.bbsmenu import BbsMenuStore
from openjane.dat import parse_bbsmenu

SAMPLE = """<HTML>
<HEAD><META http-equiv="Content-Type" content="text/html; charset=Shift_JIS">
<TITLE>BBS MENU for 5ch</TITLE></HEAD>
<BODY>
<font size=2>
<A HREF=https://www.5ch.io/ TARGET="_top">5chの入り口</A><br>
<br><br><B>地震</B><br>
<A HREF=https://egg.5ch.io/namazuplus/>地震速報</A><br>
<A HREF=https://mao.5ch.io/eq/>臨時地震</A>
<br><br><B>食文化</B><br>
<A HREF=https://kizuna.5ch.io/candy/>お菓子</A><br>
</FONT></BODY></HTML>
"""


def test_parse_bbsmenu_sample():
    boards = parse_bbsmenu(SAMPLE.encode("cp932"))
    by_name = {b.name: b for b in boards}
    assert by_name["地震速報"].url == "https://egg.5ch.io/namazuplus/"
    assert by_name["地震速報"].category == "地震"
    assert by_name["お菓子"].category == "食文化"


def test_bbsmenu_store(tmp_path):
    store = BbsMenuStore(tmp_path)
    assert store.load_boards() == []
    assert store.last_modified() is None
    store.save(SAMPLE.encode("cp932"), "Wed, 18 Mar 2026 09:00:00 GMT")
    # Jane互換の配置とidx書式
    assert (tmp_path / "2ch" / "bbsmenu.dat").exists()
    idx = (tmp_path / "2ch" / "bbsmenu.idx").read_text(encoding="ascii")
    assert idx == "2ch\nWed, 18 Mar 2026 09:00:00 GMT\n"
    assert store.last_modified() == "Wed, 18 Mar 2026 09:00:00 GMT"
    boards = store.load_boards()
    assert any(b.name == "お菓子" for b in boards)
