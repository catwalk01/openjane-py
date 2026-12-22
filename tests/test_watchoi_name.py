"""ワッチョイ表示（Jane仕様）の回帰テスト。

本物のワッチョイは dat 上で ``名前 </b>(ﾜﾁｮ xxxx-xxxx)<b>``
と </b>…<b> で挟まれ通常文字。名前欄に書き込んで偽装した
ワッチョイ風文字列には区切りが無いので太字のままとなり、
本物と区別できる。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from openjane.model import Res, Thread  # noqa: E402
from openjane.skin import Skin, id_popup_html, name_to_html  # noqa: E402

DEFAULT = ROOT / "skins" / "default"
NORMAL = '<span style="font-weight:normal">'


def _res(number, name, mail=""):
    return Res(number=number, name=name, mail=mail,
               date_id="2026/12/22(火) 12:00:00 ID:abcd1234",
               body="本文", title="")


def test_real_watchoi_is_normal_weight():
    out = name_to_html("名無しさん </b>(ﾜﾁｮ CrFW-JcVy)<b>")
    assert out == ("<b>名無しさん </b>"
                   f"{NORMAL}(ﾜﾁｮ CrFW-JcVy)</span>")


def test_fake_watchoi_stays_bold():
    # 名前欄に書き込んだ偽装ワッチョイ（区切り無し）は太字
    out = name_to_html("名無しさん (ﾜﾁｮ CrFW-JcVy)")
    assert out == "<b>名無しさん (ﾜﾁｮ CrFW-JcVy)</b>"
    assert "font-weight:normal" not in out


def test_fake_then_real_watchoi():
    # 偽装部分は太字、後ろに付いた本物だけ通常文字
    out = name_to_html(
        "名無し (ﾜﾁｮ CrFW-JcVy) </b>(ﾜｯﾁｮｲW 1234-AbCd)<b>")
    assert "<b>名無し (ﾜﾁｮ CrFW-JcVy) </b>" in out
    assert f"{NORMAL}(ﾜｯﾁｮｲW 1234-AbCd)</span>" in out


def test_plain_name_and_other_tags():
    assert name_to_html("コテハン◆AbCdEfGh") == \
        "<b>コテハン◆AbCdEfGh</b>"
    # <font>/<small> 等は除去、テキストはエスケープ
    out = name_to_html('<font color="red"><b>キャップ ★</b></font>')
    assert out == "<b>キャップ ★</b>"
    out = name_to_html("47の素敵な</b>(dion軍)<b> <small></small>")
    assert out == f"<b>47の素敵な</b>{NORMAL}(dion軍)</span><b> </b>"
    assert name_to_html("a<b>c") == "<b>ac</b>"
    assert name_to_html("a & b") == "<b>a &amp; b</b>"
    assert name_to_html("") == ""
    assert name_to_html(None) == ""


def test_thread_and_popup_rendering():
    skin = Skin(DEFAULT)
    res_list = [
        _res(1, "名無しさん </b>(ﾜﾁｮ CrFW-JcVy)<b>"),
        _res(2, "名無しさん (ﾜﾁｮ CrFW-JcVy)", mail="hoge@example.jp"),
    ]
    thread = Thread(board_url="https://example.5ch.io/board/",
                    dat_name="1700000000", title="テストスレ",
                    res_count=2, res_list=res_list)
    out = skin.render_thread(thread, {1: "本文", 2: "本文"})
    assert f"{NORMAL}(ﾜﾁｮ CrFW-JcVy)</span>" in out
    # メールリンク付きでも偽装は太字のまま
    assert "<b>名無しさん (ﾜﾁｮ CrFW-JcVy)</b></a>" in out
    # ポップアップ内も同じ
    popup = skin.render_popup(res_list[0], "本文")
    assert f"{NORMAL}(ﾜﾁｮ CrFW-JcVy)</span>" in popup
    # IDポップアップ（スキン無しフォールバック）も同じ区切り
    id_popup = id_popup_html(res_list, "abcd1234", [])
    assert f"{NORMAL}(ﾜﾁｮ CrFW-JcVy)</span>" in id_popup
    assert "<b>名無しさん (ﾜﾁｮ CrFW-JcVy)</b>" in id_popup
