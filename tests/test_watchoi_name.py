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


def test_entity_escaped_fake_watchoi_stays_bold():
    # 名前欄に </b>(ﾜﾁｮ …)<b> と書いた偽装は dat 上で
    # &lt;/b&gt;…&lt;b&gt; にエスケープされて入る（推定）。
    # 実体参照をほどいて生タグに化けさせると本物と区別
    # できなくなるので、文字のまま太字で出す
    from openjane.dat import parse_dat_line
    from openjane.ng import clean_ng_name
    fake = parse_dat_line(
        "名無し &lt;/b&gt;(ﾜﾁｮ CrFW-JcVy)&lt;b&gt;<><>"
        "2026 ID:abcd<> 本文 <>", 1)
    out = name_to_html(fake.name)
    assert out == "<b>名無し &lt;/b&gt;(ﾜﾁｮ CrFW-JcVy)&lt;b&gt;</b>"
    assert "font-weight:normal" not in out
    # 本物（生タグ）は通常文字のまま
    real = parse_dat_line(
        "名無し </b>(ﾜﾁｮ CrFW-JcVy)<b><><>2026 ID:abcd<> 本文 <>", 1)
    assert f"{NORMAL}(ﾜﾁｮ CrFW-JcVy)</span>" in name_to_html(real.name)
    # プレーン表示（ログ検索結果・NG名）ではタグを落とし、
    # エスケープ済み偽装は文字として残す
    assert clean_ng_name(real.name) == "名無し (ﾜﾁｮ CrFW-JcVy)"
    assert clean_ng_name(fake.name) == \
        "名無し </b>(ﾜﾁｮ CrFW-JcVy)<b>"
    # &amp;lt;（文字として書かれた &lt;）は二重にほどかない
    literal = parse_dat_line(
        "a &amp;lt; b<><>2026 ID:abcd<> 本文 <>", 1)
    assert name_to_html(literal.name) == "<b>a &amp;lt; b</b>"
    assert clean_ng_name(literal.name) == "a &lt; b"
    # キャップ等の生 font タグは従来通り除去して表示
    cap = parse_dat_line(
        '<font color="red"><b>キャップ ★</b></font><><>'
        "2026 ID:abcd<> 本文 <>", 1)
    assert name_to_html(cap.name) == "<b>キャップ ★</b>"
