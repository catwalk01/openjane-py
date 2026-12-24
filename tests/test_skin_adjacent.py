"""スキン対応の隣接漏れの回帰テスト。

- PopupRes.html がアンカー/数字キー/IDポップアップで使われる
- 設定「スキン名」が解決に効く（死んだ設定にしない）
- スキン内ローカル画像（<SKINPATH/>・相対パス）が読める
- </head> 無し Header でも文字サイズ注入が効く
- CustomSkin.ini / 兄弟フォルダ Res.html の大文字小文字違い
"""

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.model import Res, Thread
from openjane.ng import NGFilter, NGRule
from openjane.skin import (Skin, has_res_html, id_popup_html,
                           inject_style_block, load_custom_skins,
                           resolve_skin_dir, resolve_skin_resource,
                           skin_for_thread)

ROOT = Path(__file__).resolve().parent.parent
RULES = [(2, "#2e7d32"), (3, "#1565c0")]

# 暗い背景 (#002020) + 基本文字色 #808080 の attrib.ini
ATTRIB = """[ATTRIBUTE]
TextAttrib0=00808080,0
[COLOR]
TextViewColor=00202000
"""


def _write_skin(folder: Path, *, popup=True, attrib=ATTRIB,
                res_name="Res.html") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "Header.html").write_text(
        '<html><body class="jane">', encoding="utf-8")
    (folder / res_name).write_text(
        '<div class="res-marker"><NUMBER/> <NAME/> <DATE/>'
        '<div><MESSAGE/></div>'
        '<img src="<SKINPATH/>res.png"><img src="rel.png"></div>',
        encoding="utf-8")
    if popup:
        (folder / "PopupRes.html").write_text(
            '<div class="popup-marker"><PLAINNUMBER/> <NAME/> '
            '<DATE/><div><MESSAGE/></div>'
            '<img src="<SKINPATH/>pop.png"></div>',
            encoding="utf-8")
    if attrib:
        (folder / "attrib.ini").write_text(attrib, encoding="utf-8")
    return folder


def _res(number, body="本文", date_id="2026 ID:abcd1234"):
    return Res(number=number, name="名無し</b>さん", mail="sage",
               date_id=date_id, body=body, title="")


def _thread(res_list):
    return Thread(board_url="https://example.5ch.io/board/",
                  dat_name="1700000000", title="テストスレ",
                  res_count=len(res_list), res_list=res_list)


# --- 1. PopupRes -------------------------------------------------

def test_render_popup_uses_popupres_and_colors(tmp_path):
    skin = Skin(_write_skin(tmp_path / "myskin"))
    out = skin.render_popup(
        _res(2, "ポップ本文"), "ポップ本文",
        id_color_rules=RULES, id_counts={"abcd1234": 2},
        id_ordinals={2: 2})
    assert "popup-marker" in out
    assert "res-marker" not in out
    # スキンの背景色・基本文字色が付く（白地に白文字にしない）
    assert "background-color:#002020" in out
    assert "color:#808080" in out
    assert "background:#002020" in skin.popup_stylesheet()
    # ID色分けと [何回目/総数]。名前の </b> 以降（ワッチョイ等の
    # サーバー付与部分）は通常文字、タグ自体は残らない
    assert "color:#2e7d32" in out
    assert "ID:</span>abcd1234 [2/2]" in out
    assert "<b>名無し</b>" in out
    assert '<span style="font-weight:normal">さん</span>' in out
    assert "</b>さん" not in out
    # <SKINPATH/> は file URI
    assert 'src="file://' in out and "pop.png" in out


def test_id_popup_uses_popupres_hides_ng_and_limits(tmp_path):
    skin = Skin(_write_skin(tmp_path / "myskin"))
    res = [_res(1, "通常本文"), _res(2, "NGワード入り"),
           _res(3, "三つ目")]
    ng = NGFilter(rules=[NGRule("word", "NGワード")])
    out = id_popup_html(res, "abcd1234", RULES, is_ng=ng.matches,
                        limit=2, skin=skin)
    assert "抽出ID:abcd1234 (3回)" in out
    assert "popup-marker" in out
    assert "background-color:#002020" in out
    assert "NGワード入り" not in out
    assert "<b>2</b> あぼーん" in out
    assert "…他 1 件" in out
    assert ng.rules[0].hits == 0


def test_popup_falls_back_to_res_template(tmp_path):
    skin = Skin(_write_skin(tmp_path / "myskin", popup=False))
    out = skin.render_popup(_res(1), "本文")
    assert "res-marker" in out


def test_base_colors_contrast_fallback(tmp_path):
    dark = Skin(_write_skin(
        tmp_path / "dark",
        attrib="[COLOR]\nTextViewColor=00202000\n"))
    assert dark.base_colors() == ("#002020", "#ffffff")
    light = Skin(_write_skin(
        tmp_path / "light",
        attrib="[COLOR]\nTextViewColor=00FFFFFF\n"))
    assert light.base_colors() == ("#ffffff", "#000000")
    plain = Skin(_write_skin(tmp_path / "plain", attrib=""))
    assert plain.base_colors() == ("", "")
    assert plain.popup_stylesheet() == ""
    assert plain.popup_wrap("x") == "x"


def test_skin_for_thread_prefers_rendered_board_skin(tmp_path):
    main = Skin(_write_skin(tmp_path / "main"))
    board = Skin(_write_skin(tmp_path / "board"))
    thread = _thread([_res(1)])
    other = Thread(board_url=thread.board_url,
                   dat_name=thread.dat_name, title="別オブジェクト")
    tabs = [(other, SimpleNamespace(skin=board))]
    # 同じ板・同じdatのタブのスキン（板別）を使う
    assert skin_for_thread(tabs, thread, main) is board
    # 同一オブジェクトのタブが最優先
    tabs.append((thread, SimpleNamespace(skin=main)))
    assert skin_for_thread(tabs, thread, board) is main
    # 描画前（view.skin 無し）は既定スキン
    tabs = [(thread, SimpleNamespace())]
    assert skin_for_thread(tabs, thread, main) is main


# --- 2. スキン名の解決 -------------------------------------------

def _bare_skin(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "Res.html").write_text("<div><MESSAGE/></div>",
                                     encoding="utf-8")
    return folder


def test_resolve_skin_name_inside_skin_path(tmp_path):
    parent = tmp_path / "skins"
    _bare_skin(parent / "aaa")
    mine = _bare_skin(parent / "myskin")
    exe = tmp_path / "exe"
    exe.mkdir()
    default = _bare_skin(tmp_path / "default")
    # サブフォルダ探索の先頭 (aaa) ではなく同名を優先する
    got = resolve_skin_dir(parent, "myskin", exe_dir=exe,
                           default_skin=default)
    assert got.folder == mine and got.reason == "" and not got.fatal
    # 大文字小文字違いのフォルダ名も拾う
    got = resolve_skin_dir(parent, "MYSKIN", exe_dir=exe,
                           default_skin=default)
    assert got.folder == mine
    # skin_path 自体が同名スキンなら警告なし
    got = resolve_skin_dir(mine, "myskin", exe_dir=exe,
                           default_skin=default)
    assert got.folder == mine and got.reason == ""
    # 見つからなければ従来解決へフォールバック＋理由
    got = resolve_skin_dir(parent, "nosuch", exe_dir=exe,
                           default_skin=default)
    assert got.folder == parent / "aaa"
    assert "nosuch" in got.reason and not got.fatal


def test_resolve_skin_name_from_exe_dir(tmp_path):
    exe = tmp_path / "exe"
    in_skin = _bare_skin(exe / "skin" / "myskin")
    _bare_skin(exe / "myskin")
    default = _bare_skin(tmp_path / "default")
    # skin/<名前> を <名前> より優先する
    got = resolve_skin_dir("", "myskin", exe_dir=exe,
                           default_skin=default)
    assert got.folder == in_skin and got.reason == ""
    # skin/<名前> が無ければ実行ファイル直下の <名前>
    (exe / "skin" / "myskin" / "Res.html").unlink()
    got = resolve_skin_dir("", "myskin", exe_dir=exe,
                           default_skin=default)
    assert got.folder == exe / "myskin"
    # どちらも無ければ従来フォールバック＋理由
    # （exe直下に残った唯一のスキンフォルダ myskin を使う）
    got = resolve_skin_dir("", "nosuch", exe_dir=exe,
                           default_skin=default)
    assert got.folder == exe / "myskin"
    assert "nosuch" in got.reason and not got.fatal


def test_resolve_skin_default_and_invalid_path(tmp_path):
    exe = tmp_path / "exe"
    exe.mkdir()
    default = _bare_skin(tmp_path / "default")
    # default は従来通り: exe直下 skin が無ければ既定スキン
    got = resolve_skin_dir("", "default", exe_dir=exe,
                           default_skin=default)
    assert got.folder == default and got.reason == ""
    got = resolve_skin_dir("", "", exe_dir=exe,
                           default_skin=default)
    assert got.folder == default and got.reason == ""
    # exe直下 skin があればそちら（従来挙動）
    placed = _bare_skin(exe / "skin")
    got = resolve_skin_dir("", "default", exe_dir=exe,
                           default_skin=default)
    assert got.folder == placed
    # 設定フォルダ自体が使えなければ fatal＋従来フォールバック先
    got = resolve_skin_dir(tmp_path / "nowhere", "myskin",
                           exe_dir=exe, default_skin=default)
    assert got.fatal and got.folder == placed
    assert "見つかりません" in got.reason
    # パス区切り入りのスキン名は外へ出さない
    got = resolve_skin_dir("", "../myskin", exe_dir=exe,
                           default_skin=default)
    assert got.folder == placed and "使えません" in got.reason


# --- 3. スキン内ローカル画像 -------------------------------------

def test_skinpath_is_file_uri(tmp_path):
    skin = Skin(_write_skin(tmp_path / "my skin"))
    html = skin.render_thread(_thread([_res(1)]), {1: "本文"})
    assert 'src="file://' in html
    assert "res.png" in html
    # 生パスのまま置換されていない
    assert f'src="{tmp_path}' not in html
    assert skin.skinpath_uri.endswith("/")


def test_resolve_skin_resource_inside_only(tmp_path):
    folder = _write_skin(tmp_path / "myskin")
    (folder / "img.png").write_bytes(b"png")
    (folder / "sub").mkdir()
    (folder / "sub" / "pic.jpg").write_bytes(b"jpg")
    (folder / "style.css").write_text("body{}", encoding="utf-8")
    (folder / "note.txt").write_text("x", encoding="utf-8")
    (tmp_path / "secret.png").write_bytes(b"secret")
    skin = Skin(folder)
    dirs = [skin.folder]
    uri = skin.skinpath_uri
    assert resolve_skin_resource(uri + "img.png", dirs) \
        == folder / "img.png"
    # <SKINPATH/>/img.png の二重スラッシュも可
    assert resolve_skin_resource(uri + "/img.png", dirs) \
        == folder / "img.png"
    # 相対パスはスキンフォルダ基準、大文字小文字違いも可
    assert resolve_skin_resource("img.png", dirs) == folder / "img.png"
    assert resolve_skin_resource("./sub/pic.jpg", dirs) \
        == folder / "sub" / "pic.jpg"
    assert resolve_skin_resource("IMG.PNG", dirs) == folder / "img.png"
    assert resolve_skin_resource("style.css", dirs) \
        == folder / "style.css"
    # スキンフォルダ外・外部URL・対象外拡張子は読めない
    assert resolve_skin_resource("../secret.png", dirs) is None
    assert resolve_skin_resource(uri + "../secret.png", dirs) is None
    assert resolve_skin_resource(
        str(tmp_path / "secret.png"), dirs) is None
    assert resolve_skin_resource(
        "https://example.com/img.png", dirs) is None
    assert resolve_skin_resource("data:image/png;base64,xx", dirs) \
        is None
    assert resolve_skin_resource("note.txt", dirs) is None
    assert resolve_skin_resource("missing.png", dirs) is None
    assert resolve_skin_resource("", dirs) is None
    assert resolve_skin_resource("img.png", []) is None


def test_resolve_skin_resource_board_skin_dirs(tmp_path):
    board = _write_skin(tmp_path / "boardskin")
    main = _write_skin(tmp_path / "mainskin")
    (board / "only-board.png").write_bytes(b"b")
    (main / "only-main.png").write_bytes(b"m")
    (board / "both.png").write_bytes(b"board")
    (main / "both.png").write_bytes(b"main")
    dirs = [board, main]
    # 板別スキンのフォルダも、既定スキンのフォルダも対象。
    # 同名なら板別（先頭）を優先する
    assert resolve_skin_resource("only-board.png", dirs) \
        == board / "only-board.png"
    assert resolve_skin_resource("only-main.png", dirs) \
        == main / "only-main.png"
    assert resolve_skin_resource("both.png", dirs) \
        == board / "both.png"


def test_resolve_skin_resource_symlink_escape(tmp_path):
    folder = _write_skin(tmp_path / "myskin")
    (tmp_path / "secret.png").write_bytes(b"secret")
    link = folder / "link.png"
    try:
        link.symlink_to(tmp_path / "secret.png")
    except OSError:
        return  # シンボリックリンクを作れない環境では対象外
    assert resolve_skin_resource("link.png", [folder]) is None


# --- 4. 文字サイズ注入 -------------------------------------------

def test_inject_style_block_positions():
    style = "<style>body{font-size:20px}</style>"
    out = inject_style_block(
        "<html><head><title>t</title></head><body>x", style)
    assert out.index(style) < out.index("</head>")
    out = inject_style_block("<HTML><HEAD></HEAD><BODY>x", style)
    assert out.index(style) < out.index("</HEAD>")
    # </head> 無し Jane 系 Header は <head> を作ってその中へ
    # （Qt は body 内の <style> を文書スタイルとして読まない）
    out = inject_style_block('<html><body class="jane">本文', style)
    assert out.index("<head>") < out.index(style) \
        < out.index("</head>") < out.index("<body")
    out = inject_style_block("<html>本文", style)
    assert out.index(style) < out.index("本文")
    assert inject_style_block("本文", style) == \
        "<head>" + style + "</head>本文"
    assert inject_style_block("本文", "") == "本文"


def test_font_size_style_after_body_in_jane_header(tmp_path):
    skin = Skin(_write_skin(tmp_path / "myskin"))
    html = skin.render_thread(_thread([_res(1)]), {1: "本文その1"})
    # Header に </head> が無くても描画時に <head> が作られる
    assert "</head>" in html
    styled = inject_style_block(
        html, "<style>body{font-size:20px}</style>")
    assert styled.index("font-size:20px") \
        < styled.index("</head>") \
        < styled.index("本文その1")


# --- 5. CustomSkin.ini / 兄弟フォルダの大文字小文字 --------------

def test_load_custom_skins_case_insensitive_ini(tmp_path):
    for ini_name in ("customskin.ini", "CUSTOMSKIN.INI"):
        folder = _write_skin(tmp_path / ini_name.replace(".", "_"))
        (folder / ini_name).write_text(
            "[BoardSkin]\n"
            "res=<div class=\"custom-res\"><MESSAGE/></div>\n"
            "popupres=<div class=\"custom-popup\">"
            "<PLAINNUMBER/> <MESSAGE/></div>\n",
            encoding="utf-8")
        skins = load_custom_skins(folder)
        assert "BoardSkin" in skins, ini_name
        out = skins["BoardSkin"].render_popup(_res(1), "本文")
        assert "custom-popup" in out


def test_has_res_html_case_insensitive(tmp_path):
    folder = tmp_path / "lower"
    folder.mkdir()
    assert not has_res_html(folder)
    (folder / "res.HTML").write_text("<div></div>", encoding="utf-8")
    assert has_res_html(folder)
    assert not has_res_html(tmp_path / "nowhere")


# --- 配線（GUIはこのVMで起動できないためソースで確認） ------------

def test_app_and_dialogs_wiring():
    app = (ROOT / "src/openjane/app.py").read_text(encoding="utf-8")
    popupops = (ROOT / "src/openjane/popupops.py").read_text(
        encoding="utf-8")
    threadops = (ROOT / "src/openjane/threadops.py").read_text(
        encoding="utf-8")
    # ポップアップ経路は PopupRes 描画＋そのスレのスキン
    # （アンカー/数字キー/重ね子段は _show_res_popup_at 共通）
    assert "def _show_res_popup_at" in popupops
    assert popupops.count("skin.render_popup(") >= 1
    assert "skin=skin" in popupops  # IDポップアップ・_show_popup
    assert "self._skin_for_thread(thread)" in popupops
    assert "view.skin = skin" in threadops
    assert "view.set_skin_dirs(" in threadops
    # フォント注入は共通ヘルパー（</head> 無しでも効く）。
    # body 指定だけでは中身に効かないため本文要素へ直接指定する
    assert "thread_font_style_block(family, size)" in threadops
    assert "inject_style_block(" in threadops
    # スキン名解決は reload_skin と main の両方で共通関数
    assert app.count("resolve_skin_dir(") >= 2
    dialogs = (ROOT / "src/openjane/dialogs.py").read_text(
        encoding="utf-8")
    assert "resolve_skin_resource(" in dialogs
    assert "self.skin_dirs" in dialogs
    menus = (ROOT / "src/openjane/contextmenus.py").read_text(
        encoding="utf-8")
    assert "has_res_html(folder)" in menus
    assert '(folder / "Res.html")' not in menus
    dialog = (ROOT / "src/openjane/settings_dialog.py").read_text(
        encoding="utf-8")
    assert "default で既定のスキン" in dialog


# --- 6. 背景色が実際に見える経路 ----------------------------------
# 「スキンフォルダを指定しても反映されない」対策:
# Qt の body に効くのは CSS でなく bgcolor 属性で、テーマ QSS が
# ビューポートを塗り戻すためビュー自体にも色を当てる。

def test_apply_body_colors():
    from openjane.skin import apply_body_colors
    out = apply_body_colors(
        '<html><body class="jane" bgcolor="#ffffff">本文',
        "#002020", "#808080")
    assert 'class="jane"' in out
    assert 'bgcolor="#002020"' in out
    assert "#ffffff" not in out  # 既存 bgcolor は上書き
    assert 'text="#808080"' in out
    # body が無ければ作る / 色が無ければそのまま / 不正な色は無視
    assert apply_body_colors("本文", "#002020", "").startswith(
        '<body bgcolor="#002020">')
    assert apply_body_colors("<body>本文", "", "") == "<body>本文"
    assert apply_body_colors("<body>本文", "red;}", "") == \
        "<body>本文"


def test_render_thread_body_colors_and_head_style(tmp_path):
    skin = Skin(_write_skin(tmp_path / "myskin"))
    html = skin.render_thread(_thread([_res(1)]), {1: "本文"})
    assert 'bgcolor="#002020"' in html
    assert 'text="#808080"' in html
    assert html.index("<style>") < html.index("</head>")


def test_exe_adjacent_named_skin_folder(tmp_path):
    # 実行ファイル直下に任意名のスキンフォルダを置いた場合
    exe_dir = tmp_path / "exe"
    _write_skin(exe_dir / "Doe")
    (exe_dir / "Log").mkdir(parents=True)
    default = _write_skin(tmp_path / "default")
    resolved = resolve_skin_dir(
        "", "default", exe_dir=exe_dir, default_skin=default)
    assert resolved.folder == exe_dir / "Doe"
    # 候補が複数あれば曖昧なので既定へ
    _write_skin(exe_dir / "Other")
    resolved = resolve_skin_dir(
        "", "default", exe_dir=exe_dir, default_skin=default)
    assert resolved.folder == default
    # skin フォルダがあればそちらが優先
    _write_skin(exe_dir / "skin")
    resolved = resolve_skin_dir(
        "", "default", exe_dir=exe_dir, default_skin=default)
    assert resolved.folder == exe_dir / "skin"


def test_skin_colors_view_wiring():
    app = (ROOT / "src/openjane/app.py").read_text(encoding="utf-8")
    threadops = (ROOT / "src/openjane/threadops.py").read_text(
        encoding="utf-8")
    # 通常描画と DAT落ち表示の両方でビューへ色を当てる
    assert threadops.count("view.set_skin_colors(") >= 2
    assert "base_colors()" in threadops
    # 板別スキンの上書きは設定保存時に分かるようにする
    assert "板別スキン" in app and "上書き中" in app
    dialogs = (ROOT / "src/openjane/dialogs.py").read_text(
        encoding="utf-8")
    assert "def set_skin_colors" in dialogs
    assert "QTextBrowser{" in dialogs
