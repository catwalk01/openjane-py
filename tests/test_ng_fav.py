"""NG・あぼーんとお気に入りのテスト。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.favorites import Favorites
from openjane.model import Res
from openjane.ng import NGFilter


def _res(number=1, name="名無し", mail="", date_id="2026/12/13 ID:abcd",
         body="本文"):
    return Res(number=number, name=name, mail=mail, date_id=date_id,
               body=body)


def test_ng_word_abone():
    ng = NGFilter()
    ng.add("word", "荒らし")
    out = ng.apply([_res(1, body="普通のレス"), _res(2, body="荒らし行為")])
    assert out[0].body == "普通のレス"
    assert out[1].name == "あぼーん" and out[1].body == "あぼーん"


def test_ng_transparent():
    ng = NGFilter(transparent=True)
    ng.add("id", "abcd")
    out = ng.apply([_res(1), _res(2, date_id="2026/12/13 ID:xyz")])
    assert [r.number for r in out] == [2]


def test_ng_kinds():
    ng = NGFilter()
    ng.add("name", "コテハン")
    ng.add("regex", r"https?://spam\.example")
    assert ng.check(_res(name="コテハン太郎")) is not None
    assert ng.check(_res(body="見て https://spam.example/x")) is not None
    assert ng.check(_res()) is None


def test_ng_save_load(tmp_path):
    ng = NGFilter(transparent=True)
    ng.add("word", "テスト")
    path = tmp_path / "ng.json"
    ng.save(path)
    loaded = NGFilter.load(path)
    assert loaded.transparent
    assert loaded.rules[0].pattern == "テスト"
    assert NGFilter.load(tmp_path / "none.json").rules == []


def test_favorites(tmp_path):
    favs = Favorites()
    favs.add_board("ニュース速報VIP", "https://hayabusa9.5ch.net/news4vip/")
    favs.add_thread("テストスレ", "https://hayabusa9.5ch.net/news4vip/",
                    "1700000000")
    favs.add_board("ニュース速報VIP", "https://hayabusa9.5ch.net/news4vip/")
    assert len(favs.items) == 2  # 重複は入らない
    path = tmp_path / "favorites.json"
    favs.save(path)
    loaded = Favorites.load(path)
    assert loaded.items[1].kind == "thread"
    assert loaded.items[1].dat_name == "1700000000"
    loaded.remove(loaded.items[0])
    assert len(loaded.items) == 1
