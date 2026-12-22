"""Jane Style 系スキン（マーカー/SA/attrib.ini）と即時反映のテスト。

ユーザーの実スキンを再現する:
- Res.html に MYPOST/REPLY/MARK/NOMARK マーカーと <SA i=N>
- <font =KleeAA> という face= 抜けの不正な font タグ
- Header.html に </head> が無い
- attrib.ini の TextAttrib / TextViewColor（末尾に余分な行付き）
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.model import Res, Thread
from openjane.skin import Skin, apply_markers, find_skin_dir, parse_attrib

ROOT = Path(__file__).resolve().parent.parent

RES_HTML = (
    "<dt><NUMBER/> "
    "<!--MYPOSTBEGIN/><font color=navy><b>自分</b></font><MYPOSTEND/-->"
    "<!--REPLYBEGIN/><font color=deeppink><b>返信</b></font><REPLYEND/-->"
    "<!--MARKBEGIN/><font color=crimson><b>重要</b></font><MARKEND/-->"
    "<!--NOMARKBEGIN/>名前<NOMARKEND/-->："
    "<SA i=2><b><NAME/></b></b><SA i=0>[<MAIL/>] 投稿日：<DATE/></dt>"
    "<dd><font =KleeAA><MESSAGE/></font><br><br></dd>")
POPUP_HTML = RES_HTML.replace("<font =KleeAA>", "<font color=white>")
NEW_HTML = RES_HTML.replace("<dt><NUMBER/>", "<dt><b><NUMBER/></b>")
HEADER_HTML = '<html><body><font face="MaruGoR-AA">'
BOOKMARK_HTML = (
    "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━<br>\n"
    "　　　　　　　　　　　　　　　　　　　ここまで読んだ<br>\n"
    "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━<br><br>\n")
ATTRIB_INI = """[ATTRIBUTE]
TextAttrib0=00808080,0
TextAttrib1=007D7DFF,4
TextAttrib2=00008000,0
TextAttrib3=FFFFFF00,0
TextAttrib14=00FF0000,4
TextAttrib15=00992066,4

[COLOR]
TextViewColor=00202000
</style> <dl>
"""


def _write_sample_skin(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    # Jane 系スキンは Shift_JIS のことが多い
    for name, text in (("Res.html", RES_HTML),
                       ("PopupRes.html", POPUP_HTML),
                       ("NewRes.html", NEW_HTML),
                       ("Header.html", HEADER_HTML),
                       ("BookMark.html", BOOKMARK_HTML),
                       ("attrib.ini", ATTRIB_INI)):
        (folder / name).write_bytes(text.encode("cp932"))
    return folder


def _thread():
    res = [
        Res(number=1, name="名無しさん", mail="sage",
            date_id="2026/12/15(火) 14:21:59.60 ID:Mcgrgsqp0",
            body="本文その1", title="テストスレ"),
        Res(number=2, name="名無しさん", mail="",
            date_id="2026/12/15(火) 14:24:20.54 ID:Mcgrgsqp0",
            body="本文その2"),
    ]
    return Thread(board_url="https://example.5ch.io/board/",
                  dat_name="1700000000", title="テストスレ",
                  res_count=2, res_list=res)


def test_jane_sample_skin_renders(tmp_path):
    skin = Skin(_write_sample_skin(tmp_path / "myskin"))
    assert skin.is_valid, skin.load_error
    html = skin.render_thread(
        _thread(), {1: "本文その1", 2: "本文その2"},
        id_color_rules=[(2, "#2e7d32")],
        id_counts={"Mcgrgsqp0": 2},
        id_ordinals={1: 1, 2: 2})
    # 本文・名前・日付が表示される
    assert "本文その1" in html and "本文その2" in html
    assert "名無しさん" in html
    assert "2026/12/15(火) 14:21:59.60" in html
    # NOMARK の中身は出て、自分/返信/重要の印は通常レスでは出ない
    assert "名前：" in html
    assert "自分" not in html
    assert "返信" not in html
    assert "重要" not in html
    assert "MYPOST" not in html and "NOMARK" not in html
    # <SA i=2> は attrib.ini の緑 (#008000) に、<SA i=0> は灰色に
    assert "color:#008000" in html
    assert "color:#808080" in html
    assert "<SA" not in html
    # 不正な <font =KleeAA> は face= に読み替え
    assert '<font face="KleeAA">' in html
    # attrib.ini の背景色 (00202000 -> #002020) が
    # </head> の無い Header にも注入される。Qt の body に効く
    # bgcolor / text 属性でも付き、<style> は作った <head> 内
    assert "background-color:#002020" in html
    assert 'bgcolor="#002020"' in html
    assert 'text="#808080"' in html
    assert html.index("<style>") < html.index("</head>") \
        < html.index("<body")
    # ID色分けと [何回目/総数] が効く
    assert "color:#2e7d32" in html
    assert "ID:</span>Mcgrgsqp0 [1/2]" in html
    assert "ID:</span>Mcgrgsqp0 [2/2]" in html


def test_markers_shown_when_flagged():
    text = ("<!--MYPOSTBEGIN/>自分<MYPOSTEND/-->"
            "<!--NOMARKBEGIN/>名前<NOMARKEND/-->")
    assert apply_markers(text) == "名前"
    assert apply_markers(text, my_post=True) == "自分"
    assert apply_markers(text, reply=True) == ""
    assert apply_markers(text, marked=True) == ""


def test_parse_attrib_colorref():
    attribs, background = parse_attrib(ATTRIB_INI)
    # 00BBGGRR 形式: 00008000 は緑、00FF0000 は青
    assert attribs[2] == ("#008000", 0)
    assert attribs[14] == ("#0000ff", 4)
    assert background == "#002020"


def test_find_skin_dir_subfolder_and_file(tmp_path):
    skin_dir = _write_sample_skin(tmp_path / "skins" / "myskin")
    # 親フォルダを指定してもサブフォルダを探す
    found, reason = find_skin_dir(tmp_path / "skins")
    assert found == skin_dir, reason
    # 2階層上からでも探す
    found, reason = find_skin_dir(tmp_path)
    assert found == skin_dir, reason
    # Res.html 自体を指定してもよい
    found, reason = find_skin_dir(skin_dir / "Res.html")
    assert found == skin_dir, reason
    # Skin クラス自体もサブフォルダを解決する
    assert Skin(tmp_path / "skins").is_valid


def test_find_skin_dir_missing_reason(tmp_path):
    found, reason = find_skin_dir(tmp_path / "nowhere")
    assert found is None and "見つかりません" in reason
    empty = tmp_path / "empty"
    empty.mkdir()
    found, reason = find_skin_dir(empty)
    assert found is None and "Res.html" in reason


def test_invalid_skin_not_blank(tmp_path):
    skin = Skin(tmp_path / "nowhere")
    assert not skin.is_valid and skin.load_error
    html = skin.render_thread(_thread(), {1: "本文その1", 2: "本文その2"})
    assert "本文その1" in html  # 真っ白にはならない


def test_case_insensitive_skin_files(tmp_path):
    folder = tmp_path / "lower"
    folder.mkdir()
    (folder / "res.html").write_text(
        "<div><NUMBER/> <MESSAGE/></div>", encoding="utf-8")
    skin = Skin(folder)
    assert skin.is_valid, skin.load_error
    html = skin.render_thread(_thread(), {1: "x", 2: "y"})
    assert "x" in html


def test_settings_reload_skin_wiring():
    app = (ROOT / "src" / "openjane" / "app.py").read_text(
        encoding="utf-8")
    # 設定保存で再起動なしにスキンを再読み込みする
    assert "skin_message = self.reload_skin()" in app
    assert "def reload_skin" in app
    # スキンフォルダ＋スキン名の解決は起動時と共通の純粋関数
    assert app.count("resolve_skin_dir(") >= 2
    assert "self.settings.skin_name" in app
    assert "configured_name" in app
    # 反映できない理由をステータスバーに出す
    assert "スキンを反映できません" in app
    dialog = (ROOT / "src" / "openjane"
              / "settings_dialog.py").read_text(encoding="utf-8")
    assert "再起動後に反映" not in dialog.split("skin_path")[1][:200]


def test_new_res_message_font_unified_with_res(tmp_path):
    # Res の本文だけ <font face> で包み NewRes は素、という
    # Jane スキンで新着レスだけフォントが変わらないこと
    from openjane.skin import unify_new_res_message_font
    res = '<dd><font face="KleeAA" size="2"><MESSAGE/></font></dd>'
    new = '<dd><MESSAGE/><br></dd>'
    assert unify_new_res_message_font(res, new) == \
        '<dd><font face="KleeAA" size="2"><MESSAGE/></font><br></dd>'
    # NewRes 側の color は残し face/size だけ Res に揃える
    new2 = '<dd><font color="red" face="Other"><MESSAGE/></font></dd>'
    out = unify_new_res_message_font(res, new2)
    assert 'color="red"' in out and 'face="KleeAA"' in out
    assert 'Other' not in out
    # Res が素なら NewRes だけの指定を外す
    out = unify_new_res_message_font(
        '<dd><MESSAGE/></dd>', new2)
    assert 'face=' not in out and 'color="red"' in out
    # 実スキン再現: NewRes が素の MESSAGE でも両方 KleeAA
    folder = tmp_path / "plainnew"
    folder.mkdir()
    new_plain = RES_HTML.replace(
        "<dt><NUMBER/>", "<dt><b><NUMBER/></b>").replace(
        "<font =KleeAA><MESSAGE/></font>", "<MESSAGE/>")
    (folder / "Res.html").write_bytes(RES_HTML.encode("cp932"))
    (folder / "NewRes.html").write_bytes(new_plain.encode("cp932"))
    (folder / "Header.html").write_bytes(HEADER_HTML.encode("cp932"))
    skin = Skin(folder)
    html = skin.render_thread(
        _thread(), {1: "本文その1", 2: "本文その2"}, new_from=2)
    assert html.count('<font face="KleeAA">') == 2
