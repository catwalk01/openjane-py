"""ID色分けの回帰テスト（表示絞り込み・ポップアップ・壊れた設定）。"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.config import Settings
from openjane.model import Res, Thread
from openjane.ng import NGFilter, NGRule
from openjane.skin import (Skin, clamp_popup_pos, colorize_date,
                           count_ids, extract_id, id_ordinals,
                           id_popup_html)

ROOT = Path(__file__).resolve().parent.parent
# 既定のID色分け（2〜4回目はJaneXenoの薄赤 #ff7d7d）
RULES = [(2, "#ff7d7d"), (5, "#1565c0"), (10, "#e65100"), (20, "#c62828")]


def _res(number, date_id):
    return Res(number=number, name="名無し", mail="", date_id=date_id,
               body="本文", title="")


def test_extract_id_excludes_hidden_and_strips_bracket():
    assert extract_id("2026/12/15 ID:abcd1234") == "abcd1234"
    assert extract_id("2026/12/15 ID:???") is None
    assert extract_id("(ID:abcd1234)") == "abcd1234"
    assert extract_id("あぼーん") is None


def test_count_ids_ignores_hidden():
    res = [_res(i, "2026 ID:???") for i in range(1, 25)]
    res += [_res(30, "2026 ID:abcd"), _res(31, "2026 ID:abcd")]
    assert count_ids(res) == {"abcd": 2}


def test_render_uses_full_thread_counts(tmp_path):
    (tmp_path / "Header.html").write_text(
        "<html><head></head><body>", encoding="utf-8")
    (tmp_path / "Res.html").write_text(
        "<div><DATE/> <MESSAGE/></div>", encoding="utf-8")
    skin = Skin(tmp_path)
    # 表示は1レスだけ（NG・人気レス抽出後）でも、スレ全体で20レス
    # 書いているIDは赤（20段階）になる
    thread = Thread(board_url="https://example.5ch.io/board/",
                    dat_name="1700000000", title="t", res_count=20,
                    res_list=[_res(1, "2026 ID:abcd1234")])
    html = skin.render_thread(thread, {1: "x"}, id_color_rules=RULES,
                              id_counts={"abcd1234": 20})
    assert "#c62828" in html and "ID:</span>abcd1234 [20]" in html


def test_colorize_date_tolerates_broken_rules():
    out = colorize_date("2026 ID:abcd", {"abcd": 5},
                        [("3", "#1565c0"), (2, 'red"><b>x'),
                         None, (3, "#1565c0")])
    assert "#1565c0" in out and "<b>x" not in out
    # 1回だけは濃いめグレー、ID非表示は色付けしない
    assert "#454545" in colorize_date("2026 ID:abcd", {"abcd": 1}, RULES)
    assert "span" not in colorize_date("2026 ID:???", {"???": 99}, RULES)


def test_id_link_has_no_underline_in_any_color_state(tmp_path):
    # 色分けなし・基本色・書き込み数色分けのどれでも、IDリンク
    # 自体に下線なしを指定する（ホバー／クリックは維持）
    for out in (
            colorize_date("2026 ID:abcd", {"abcd": 1}, RULES),
            colorize_date("2026 ID:abcd", {"abcd": 1}, RULES,
                          base_color="#123456"),
            colorize_date("2026 ID:abcd", {"abcd": 20}, RULES)):
        assert 'href="id:abcd"' in out
        assert "text-decoration:none" in out
    colored = colorize_date("2026 ID:abcd", {"abcd": 20}, RULES)
    assert "color:#c62828" in colored and "font-weight:bold" in colored
    # Jane系スキンがリンク全体へ下線を付けたり、DATE を <u> で
    # 包んだりしても、IDリンクのインライン指定が残る
    (tmp_path / "Header.html").write_text(
        "<html><head><style>a{color:#0000ff;"
        "text-decoration:underline}</style>"
        "</head><body>", encoding="utf-8")
    (tmp_path / "Res.html").write_text(
        "<div><u><DATE/></u> <MESSAGE/></div>", encoding="utf-8")
    (tmp_path / "PopupRes.html").write_text(
        "<div><u><DATE/></u> <MESSAGE/></div>", encoding="utf-8")
    skin = Skin(tmp_path)
    thread = Thread(board_url="https://example.5ch.io/board/",
                    dat_name="1700000000", title="t", res_count=1,
                    res_list=[_res(1, "2026 ID:abcd")])
    for rendered in (
            skin.render_thread(thread, {1: "x"}, id_color_rules=RULES,
                               id_counts={"abcd": 1}),
            skin.render_popup(thread.res_list[0], "x",
                              id_color_rules=RULES,
                              id_counts={"abcd": 1})):
        # ID本体は日時色を実色で明示し（color:inherit は Qt が
        # 解釈せず黒に落ちる）、スキンの a 色に染まらない。
        # このスキンは日時色指定が無いのでテーマ文字色
        assert ('href="id:abcd" '
                'style="color:#20242b;text-decoration:none"') in rendered
        assert "color:inherit" not in rendered


def test_settings_sanitizes_broken_id_colors(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "id_color_thresholds": ["2", "3", -1, True],
        "id_colors": ["#111111", 'x"><script>', 5],
    }), encoding="utf-8")
    s = Settings.load(path)
    assert s.id_color_thresholds == [2, 5, 10, 20]
    assert s.id_colors[0] == "#111111"
    assert s.id_colors[1] == "#1565c0"
    assert len(s.id_colors) == 4


def test_app_wires_full_counts_and_popup():
    app = (ROOT / "src/openjane/threadops.py").read_text(encoding="utf-8")
    assert "id_counts=count_ids(thread.res_list)" in app
    popupops = ((ROOT / "src/openjane/popupops.py").read_text(encoding="utf-8") + (ROOT / "src/openjane/thumbnailops.py").read_text(encoding="utf-8"))
    # ポップアップは固定HTMLではなく PopupRes テンプレートで描く
    assert "skin.render_popup(" in popupops
    assert "popup_date = colorize_date(" not in popupops
    viewops = (ROOT / "src/openjane/viewops.py").read_text(encoding="utf-8")
    assert "thread_tabs_b" in viewops
    assert "開いている全タブへ反映" in viewops


def test_id_ordinals_counts_per_id():
    res = [_res(1, "2026 ID:aaaa"), _res(2, "2026 ID:bbbb"),
           _res(3, "2026 ID:aaaa"), _res(4, "2026 ID:???")]
    assert id_ordinals(res) == {1: 1, 2: 1, 3: 2}


def test_id_popup_hides_ng_and_limits():
    res = [_res(i, "2026 ID:abcd1234") for i in range(1, 26)]
    res[1].body = "NGワード入り"
    ng = NGFilter(rules=[NGRule("word", "NGワード")])
    out = id_popup_html(res, "abcd1234", RULES, is_ng=ng.matches,
                        limit=20)
    assert "抽出ID:abcd1234 (25回)" in out
    assert "[2/25]" not in out and "NGワード入り" not in out
    assert "<b>2</b> あぼーん" in out
    assert "…他 5 件" in out
    # ポップアップ判定でNGヒット数を水増ししない
    assert ng.rules[0].hits == 0
    assert id_popup_html(res, "none", RULES) is None


def test_clamp_popup_pos_stays_on_screen():
    assert clamp_popup_pos(100, 100, 300, 200, 0, 0, 1920, 1080) \
        == (112, 116)
    x, y = clamp_popup_pos(1900, 1050, 720, 600, 0, 0, 1920, 1080)
    assert x + 720 <= 1920 and y + 600 <= 1080 and x >= 0 and y >= 0
    x, y = clamp_popup_pos(500, 500, 2000, 1200, 0, 0, 1920, 1080)
    assert (x, y) == (0, 0)


def test_single_post_has_no_ordinal_and_gray_prefix(tmp_path):
    # 1回だけの書き込みでは [1/1] を出さない
    out = colorize_date("2026 ID:abcd", {"abcd": 1}, RULES, ordinal=1)
    assert "[1/1]" not in out and "[" not in out
    assert 'href="id:abcd"' in out  # ホバー用リンクは維持
    # 2回以上では [何回目/総数] を出す
    out = colorize_date("2026 ID:abcd", {"abcd": 2}, RULES, ordinal=1)
    assert "[1/2]" in out
    # 着色は「ID:」だけ（書き込み数色分け・基本色とも）。
    # リンク自体に色を付けるとID本体まで染まるので付けない
    colored = colorize_date("2026 ID:abcd", {"abcd": 20}, RULES,
                            ordinal=3)
    assert '<span style="color:#c62828;font-weight:bold;text-decoration:none">ID:</span>' \
        in colored
    assert 'style="color:inherit;text-decoration:none">' in colored
    assert "color:#c62828" not in colored.split("<span")[0]
    # 1回だけのIDはJane風に濃いめグレーで「ID:」だけ着色
    # （基本色や閾値1の色分けルールより優先）。ID本体は通常色
    for out in (
            colorize_date("2026 ID:abcd", {"abcd": 1}, RULES,
                          base_color="#123456"),
            colorize_date("2026 ID:abcd", {"abcd": 1},
                          [(1, "#123456")], base_color="#654321")):
        assert '<span style="color:#454545;text-decoration:none">ID:</span>abcd</span></a>' in out
        assert "#123456" not in out and "#654321" not in out
        assert "font-weight:bold" not in out
    # 2回以上で色分け未満なら基本色が「ID:」だけに付く
    base = colorize_date("2026 ID:abcd", {"abcd": 2},
                         [(3, "#1565c0")], base_color="#123456")
    assert '<span style="color:#123456;text-decoration:none">ID:</span>abcd [2]</span>' in base
    # ポップアップ内も同じ（1回だけなら回数表示なし・グレー）
    (tmp_path / "PopupRes.html").write_text(
        "<div><DATE/> <MESSAGE/></div>", encoding="utf-8")
    skin = Skin(tmp_path)
    rendered = skin.render_popup(
        _res(1, "2026 ID:abcd"), "x", id_color_rules=RULES,
        id_counts={"abcd": 1}, id_ordinals={1: 1},
        id_base_color="#123456")
    assert "[1/1]" not in rendered
    assert "#123456" not in rendered
    assert '<span style="color:#454545;text-decoration:none">ID:</span>abcd</span></a>' in rendered
    # ポップアップでも2回目ならJaneXenoの薄赤で「ID:」だけ着色
    rendered = skin.render_popup(
        _res(1, "2026 ID:abcd"), "x", id_color_rules=RULES,
        id_counts={"abcd": 2}, id_ordinals={1: 1},
        id_base_color="#123456")
    assert '<span style="color:#ff7d7d;font-weight:bold;text-decoration:none">ID:</span>' \
        "abcd [1/2]" in rendered
    # 暗い背景でも明るめへ寄せず #454545 のまま（JaneXeno風）
    thread = Thread(board_url="https://example.5ch.io/board/",
                    dat_name="1700000000", title="t", res_count=1,
                    res_list=[_res(1, "2026 ID:abcd")])
    rendered = skin.render_thread(
        thread, {1: "x"}, id_color_rules=RULES,
        id_counts={"abcd": 1}, background_override="#111111")
    assert '<span style="color:#454545;text-decoration:none">ID:</span>abcd</span></a>' in rendered
    # 壊れた single_color は既定グレーへ寄せる
    out = colorize_date("2026 ID:abcd", {"abcd": 1}, RULES,
                        single_color='red"><b>x')
    assert "#454545" in out and "<b>x" not in out
    # 設定プレビューは1回のグレーと2回以上の基本色を並べる
    settings = ((ROOT / "src/openjane/settings_dialog.py").read_text(encoding="utf-8") + (ROOT / "src/openjane/settings_pages.py").read_text(encoding="utf-8"))
    assert "IDの基本色" in settings
    assert "ID_SINGLE_COLOR" in settings
    assert '"abcd1234 [1/2]</span>"' in settings
    # プレビューのID本体も日時の銀色グレーで示す
    assert 'THEME_CSS_PALETTES' in settings


def test_popup_single_gray_ignores_thread_background_override(tmp_path):
    # 本表示の背景上書き（色・フォント設定）がポップアップの
    # 単発IDグレーに影響しない（背景によらず #454545）
    for theme, main_override, expected in (
            ("light", "#111111", "#454545"),
            ("dark", "#ffffff", "#454545")):
        skin = Skin(ROOT / "skins" / "default", theme=theme)
        thread = Thread(board_url="https://example.5ch.io/board/",
                        dat_name="1700000000", title="t", res_count=1,
                        res_list=[_res(1, "2026 ID:abcd")])
        skin.render_thread(thread, {1: "x"}, id_color_rules=RULES,
                           id_counts={"abcd": 1},
                           background_override=main_override)
        popup = skin.render_popup(
            thread.res_list[0], "x", id_color_rules=RULES,
            id_counts={"abcd": 1}, id_ordinals={1: 1})
        assert f'<span style="color:{expected};text-decoration:none">ID:</span>abcd</span></a>' \
            in popup
    # ヒント背景が暗くても #454545 のまま（スキン背景なし想定）
    (tmp_path / "PopupRes.html").write_text(
        "<div><DATE/> <MESSAGE/></div>", encoding="utf-8")
    skin = Skin(tmp_path)
    popup = skin.render_popup(
        _res(1, "2026 ID:abcd"), "x", id_counts={"abcd": 1},
        background_override="#111111")
    assert '<span style="color:#454545;text-decoration:none">ID:</span>abcd</span></a>' in popup
    # IDポップアップのスキン無しフォールバックも同じ判定
    out = id_popup_html([_res(1, "2026 ID:abcd")], "abcd", RULES,
                        background_override="#111111")
    assert '<span style="color:#454545;text-decoration:none">ID:</span>abcd</span></a>' in out


def test_jane_skin_dark_background_single_gray(tmp_path):
    # attrib.ini の無い Jane 系スキンでも、CSS の暗い背景や
    # アプリのダークテーマ（色指定なし＝テーマ地）でも
    # 単発IDは明るめへ寄せず #454545 のまま（JaneXeno風）
    (tmp_path / "Header.html").write_text(
        "<html><head><style>body{background-color:#101216}"
        "</style></head><body>", encoding="utf-8")
    (tmp_path / "Res.html").write_text(
        "<div><DATE/> <MESSAGE/></div>", encoding="utf-8")
    thread = Thread(board_url="https://example.5ch.io/board/",
                    dat_name="1700000000", title="t", res_count=1,
                    res_list=[_res(1, "2026 ID:abcd")])
    out = Skin(tmp_path).render_thread(
        thread, {1: "x"}, id_counts={"abcd": 1})
    assert '<span style="color:#454545;text-decoration:none">ID:</span>abcd</span></a>' in out
    # CSS 背景も無いスキンをダークテーマで使う場合
    (tmp_path / "Header.html").write_text(
        "<html><body>", encoding="utf-8")
    out = Skin(tmp_path, theme="dark").render_thread(
        thread, {1: "x"}, id_counts={"abcd": 1})
    assert '<span style="color:#454545;text-decoration:none">ID:</span>abcd</span></a>' in out
    out = Skin(tmp_path, theme="light").render_thread(
        thread, {1: "x"}, id_counts={"abcd": 1})
    assert '<span style="color:#454545;text-decoration:none">ID:</span>abcd</span></a>' in out
    # 設定プレビューもテーマによらず #454545 で示す
    settings = ((ROOT / "src/openjane/settings_dialog.py").read_text(encoding="utf-8") + (ROOT / "src/openjane/settings_pages.py").read_text(encoding="utf-8"))
    assert "ID_SINGLE_COLOR_DARK_BG" not in settings
    assert "_refresh_res_preview" in settings


def test_id_body_matches_date_color_everywhere(tmp_path):
    # 既定スキン: 日時は銀色グレー（ライト #626b78 /
    # ダーク #a7aeb9）。ID本体・回数表示も完全に同じ色で、
    # 黒（color:inherit の Qt 落ち）にならない
    thread = Thread(board_url="https://example.5ch.io/board/",
                    dat_name="1700000000", title="t", res_count=2,
                    res_list=[_res(1, "2026/12/22 12:00 ID:abcd"),
                              _res(2, "2026/12/22 12:01 ID:abcd")])
    for theme, muted in (("light", "#626b78"), ("dark", "#a7aeb9")):
        skin = Skin(ROOT / "skins" / "default", theme=theme)
        for rendered in (
                skin.render_thread(
                    thread, {1: "x", 2: "y"}, id_color_rules=RULES,
                    id_counts={"abcd": 2}, id_ordinals={1: 1, 2: 2}),
                skin.render_popup(
                    thread.res_list[0], "x", id_color_rules=RULES,
                    id_counts={"abcd": 2}, id_ordinals={1: 1}),
                id_popup_html(thread.res_list, "abcd", RULES,
                              skin=skin)):
            assert f'style="color:{muted};text-decoration:none">' \
                in rendered
            assert "color:inherit" not in rendered
        # 1回だけでも本体は日時色、「ID:」だけ濃いめグレー
        popup = skin.render_popup(
            thread.res_list[0], "x", id_color_rules=RULES,
            id_counts={"abcd": 1})
        assert f'style="color:{muted};text-decoration:none">' \
            in popup
    # Jane系スキンの日時色指定（font color / inline / class /
    # 子孫セレクタ / SA / attrib 基本色 / body CSS）に追随する
    cases = [
        ("<html><body>", '<font color="#778899"><DATE/></font>', "", ""),
        ("<html><body>",
         '<span style="color:rgb(119,136,153)"><DATE/></span>', "", ""),
        ("<html><head><style>.dt{color:#778899}</style></head><body>",
         '<span class="dt"><DATE/></span>', "", ""),
        ("<html><body>",
         '<div class="head"><span class="date"><DATE/></span></div>',
         ".head{color:#111111}.head .date{color:#778899}", ""),
        ("<html><body>", "<SA i=3><DATE/>", "",
         "TextAttrib3=998877,0\n"),
        ("<html><body>", "<DATE/>", "",
         "TextAttrib0=998877,0\nTextViewColor=ffffff\n"),
        ("<html><head><style>body{color:#778899}</style></head><body>",
         "<DATE/>", "", ""),
    ]
    for header, res_tmpl, css, attrib in cases:
        (tmp_path / "Header.html").write_text(header, encoding="utf-8")
        (tmp_path / "Res.html").write_text(res_tmpl, encoding="utf-8")
        (tmp_path / "PopupRes.html").write_text(
            res_tmpl, encoding="utf-8")
        (tmp_path / "style.css").write_text(css, encoding="utf-8")
        (tmp_path / "attrib.ini").write_text(attrib, encoding="utf-8")
        skin = Skin(tmp_path)
        assert skin.date_color(skin.res) == "#778899", res_tmpl
        rendered = skin.render_popup(
            thread.res_list[0], "x", id_counts={"abcd": 2},
            id_ordinals={1: 1})
        assert 'style="color:#778899;text-decoration:none">' in rendered
    # スキン無しフォールバックも日時とID本体が同じ銀色グレー
    out = id_popup_html(thread.res_list, "abcd", RULES)
    assert '<span style="color:#626b78">' in out
    assert 'style="color:#626b78;text-decoration:none">' in out
    # ヒント文字色の明示があれば日時・ID本体ともそちら
    out = id_popup_html(thread.res_list, "abcd", RULES,
                        foreground_override="#445566")
    assert '<span style="color:#445566">' in out
    assert 'style="color:#445566;text-decoration:none">' in out
    # 壊れた date_color は inherit へ寄せて落とさない
    out = colorize_date("2026 ID:abcd", {"abcd": 1}, RULES,
                        date_color='red"><b>x')
    assert "color:inherit" in out and "<b>x" not in out


def test_janexeno_id_colors_and_old_default_migration(tmp_path):
    # JaneXenoスクリーンショット（暗い地 #002020）から抽出:
    # 1回目の「ID:」#454545、2回目の「ID:」#ff7d7d。
    # 下線はJaneXeno側の仕様で、こちらは下線なしを維持する
    from openjane.skin import ID_SECOND_COLOR, ID_SINGLE_COLOR, \
        single_id_color
    assert ID_SINGLE_COLOR == "#454545"
    assert ID_SECOND_COLOR == "#ff7d7d"
    # 暗い背景でも明るめへ寄せない
    assert single_id_color("#002020") == "#454545"
    assert single_id_color("#ffffff") == "#454545"
    # 既定は2〜4回目が薄赤（閾値2/5/10/20）
    assert Settings().id_color_thresholds == [2, 5, 10, 20]
    assert Settings().id_colors[0] == "#ff7d7d"
    out = colorize_date("2026 ID:abcd", {"abcd": 2}, RULES, ordinal=2)
    assert ('<span style="color:#ff7d7d;font-weight:bold;'
            'text-decoration:none">ID:</span>abcd [2/2]</span>') in out
    # 下線なしは <a> と内側spanの両方に明示（スキンの a 規則や
    # <u> 包みでもID全体に下線が出ないように）
    assert out.count("text-decoration:none") >= 3
    assert "text-decoration:underline" not in out
    # 旧既定のまま保存された設定だけ薄赤へ移行する
    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "id_color_thresholds": [2, 3, 10, 20],
        "id_colors": ["#2e7d32", "#1565c0", "#e65100", "#c62828"],
    }), encoding="utf-8")
    s = Settings.load(path)
    assert s.id_colors == ["#ff7d7d", "#1565c0", "#e65100", "#c62828"]
    assert s.id_color_thresholds == [2, 5, 10, 20]
    # 移行後に意図的に旧色へ戻して保存しても再移行しない
    s.id_colors[0] = "#2e7d32"
    s.save(path)
    assert Settings.load(path).id_colors[0] == "#2e7d32"
    # カスタムした色は移行で触らない
    path.write_text(json.dumps({
        "id_color_thresholds": [2, 3, 10, 20],
        "id_colors": ["#2e7d32", "#0000ff", "#e65100", "#c62828"],
    }), encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.id_colors[0] == "#2e7d32"
    assert loaded.id_color_thresholds == [2, 3, 10, 20]


def test_id_color_2_to_4_same_and_threshold_migration(tmp_path):
    # 2〜4レスは同じ薄赤、5レスから青（以降は従来の段階）
    for count, color in ((2, "#ff7d7d"), (3, "#ff7d7d"),
                         (4, "#ff7d7d"), (5, "#1565c0"),
                         (9, "#1565c0"), (10, "#e65100"),
                         (19, "#e65100"), (20, "#c62828")):
        out = colorize_date("2026 ID:abcd", {"abcd": count}, RULES,
                            ordinal=count, date_color="#626b78")
        assert (f'<span style="color:{color};font-weight:bold;'
                'text-decoration:none">ID:</span>abcd') in out
        # ID本体は日時色のまま
        assert 'style="color:#626b78;text-decoration:none"' in out
    # 1回目は #454545 のまま
    out = colorize_date("2026 ID:abcd", {"abcd": 1}, RULES)
    assert '<span style="color:#454545;' in out

    path = tmp_path / "config.json"
    # 前回既定（薄赤・閾値2/3/10/20、移行目印あり）も移行する
    path.write_text(json.dumps({
        "id_color_thresholds": [2, 3, 10, 20],
        "id_colors": ["#ff7d7d", "#1565c0", "#e65100", "#c62828"],
        "extra": {"id_second_color_janexeno": True},
    }), encoding="utf-8")
    s = Settings.load(path)
    assert s.id_color_thresholds == [2, 5, 10, 20]
    # 移行後に意図的に旧閾値へ戻して保存しても再移行しない
    s.id_color_thresholds = [2, 3, 10, 20]
    s.save(path)
    assert Settings.load(path).id_color_thresholds == [2, 3, 10, 20]
    # カスタムした閾値は色が既定でも触らない
    path.write_text(json.dumps({
        "id_color_thresholds": [2, 4, 10, 20],
        "id_colors": ["#ff7d7d", "#1565c0", "#e65100", "#c62828"],
    }), encoding="utf-8")
    assert Settings.load(path).id_color_thresholds == [2, 4, 10, 20]
    # BEリンクは2回目に当たる段階の色に追随する
    from openjane.skin import be_link_color
    assert be_link_color(RULES) == "#ff7d7d"
    assert be_link_color([(2, "#00aa00"), (5, "#1565c0")]) == "#00aa00"


def test_date_color_adjacent_skin_paths(tmp_path):
    # マーカーで出し分けるラッパーは、出ていないレスの
    # ID本体色に使わない（本表示・ポップアップ共通）
    (tmp_path / "Header.html").write_text(
        "<html><body>", encoding="utf-8")
    (tmp_path / "Res.html").write_text(
        '<!--MYPOSTBEGIN/><font color="#ff0000"><MYPOSTEND/-->'
        "<DATE/> <MESSAGE/>", encoding="utf-8")
    (tmp_path / "PopupRes.html").write_text(
        '<!--MYPOSTBEGIN/><font color="#ff0000"><MYPOSTEND/-->'
        "<DATE/> <MESSAGE/>", encoding="utf-8")
    skin = Skin(tmp_path)
    thread = Thread(board_url="https://example.5ch.io/board/",
                    dat_name="1700000000", title="t", res_count=1,
                    res_list=[_res(1, "2026 ID:abcd")])
    for rendered in (
            skin.render_thread(thread, {1: "x"},
                               id_color_rules=RULES,
                               id_counts={"abcd": 2},
                               id_ordinals={1: 1}),
            skin.render_popup(thread.res_list[0], "x",
                              id_color_rules=RULES,
                              id_counts={"abcd": 2},
                              id_ordinals={1: 1})):
        assert "#ff0000" not in rendered
        assert 'style="color:#20242b;text-decoration:none">' \
            in rendered
    rendered = skin.render_thread(
        thread, {1: "x"}, id_color_rules=RULES,
        id_counts={"abcd": 2}, id_ordinals={1: 1},
        my_post_numbers={1})
    assert 'style="color:#ff0000;text-decoration:none">' in rendered

    # @media 等の中の規則は無条件に拾わない（Qt が解釈せず
    # 日時には付かないため）。@規則の後ろの通常規則は拾う
    (tmp_path / "Res.html").write_text(
        '<span class="date"><DATE/></span>', encoding="utf-8")
    (tmp_path / "style.css").write_text(
        "@media (prefers-color-scheme: dark)"
        "{.date{color:#778899}}", encoding="utf-8")
    assert Skin(tmp_path).date_color(
        '<span class="date"><DATE/></span>') == "#20242b"
    (tmp_path / "style.css").write_text(
        "@media x{.date{color:#778899}}"
        ".date{color:#445566}", encoding="utf-8")
    assert Skin(tmp_path).date_color(
        '<span class="date"><DATE/></span>') == "#445566"

    # Header の <style> と style.css の同順位規則は、後ろに
    # 差し込まれる style.css が勝つ（描画順と一致）
    (tmp_path / "Header.html").write_text(
        "<html><head><style>.date{color:#111111}</style>"
        "</head><body>", encoding="utf-8")
    (tmp_path / "style.css").write_text(
        ".date{color:#778899}", encoding="utf-8")
    assert Skin(tmp_path).date_color(
        '<span class="date"><DATE/></span>') == "#778899"

    # 子セレクタ > は直下だけ（子孫として扱わない）
    (tmp_path / "Header.html").write_text(
        "<html><body>", encoding="utf-8")
    (tmp_path / "style.css").write_text(
        ".head > .date{color:#778899}", encoding="utf-8")
    skin = Skin(tmp_path)
    assert skin.date_color(
        '<div class="head"><span class="date"><DATE/></span>'
        "</div>") == "#778899"
    assert skin.date_color(
        '<div class="head"><span><span class="date"><DATE/>'
        "</span></span></div>") == "#20242b"

    # Header の body class を祖先として数える
    (tmp_path / "Header.html").write_text(
        '<html><body class="dark">', encoding="utf-8")
    (tmp_path / "style.css").write_text(
        ".dark .date{color:#778899}", encoding="utf-8")
    assert Skin(tmp_path).date_color(
        '<span class="date"><DATE/></span>') == "#778899"

    # style.css の body 規則は attrib 基本色より優先
    # （基本色の body 指定より後ろに差し込まれるため）
    (tmp_path / "Header.html").write_text(
        "<html><body>", encoding="utf-8")
    (tmp_path / "style.css").write_text(
        "body{color:#778899}", encoding="utf-8")
    (tmp_path / "attrib.ini").write_text(
        "TextAttrib0=332211,0\nTextViewColor=ffffff\n",
        encoding="utf-8")
    assert Skin(tmp_path).date_color("<DATE/>") == "#778899"

    # 設定プレビューは基本色の例に色分け未満の場合と明記し、
    # ID色分けダイアログは1回目グレー固定を明記する
    settings = ((ROOT / "src/openjane/settings_dialog.py").read_text(encoding="utf-8") + (ROOT / "src/openjane/settings_pages.py").read_text(encoding="utf-8"))
    assert "色分け未満の場合" in settings
    viewops = (ROOT / "src/openjane/viewops.py").read_text(
        encoding="utf-8")
    assert "1回だけのIDはグレー固定" in viewops


def test_id_color_migration_adjacent_patterns(tmp_path):
    path = tmp_path / "config.json"
    # 大文字表記の旧既定色でも移行する
    path.write_text(json.dumps({
        "id_color_thresholds": [2, 3, 10, 20],
        "id_colors": ["#FF7D7D", "#1565C0", "#E65100", "#C62828"],
    }), encoding="utf-8")
    assert Settings.load(path).id_color_thresholds == [2, 5, 10, 20]
    # 旧々既定（緑＋閾値2/3/10/20）は色と閾値の両方が移行する
    path.write_text(json.dumps({
        "id_color_thresholds": [2, 3, 10, 20],
        "id_colors": ["#2E7D32", "#1565c0", "#e65100", "#c62828"],
    }), encoding="utf-8")
    s = Settings.load(path)
    assert s.id_colors[0] == "#ff7d7d"
    assert s.id_color_thresholds == [2, 5, 10, 20]
    # 色を1段階だけ変えたカスタムは閾値も触らない
    path.write_text(json.dumps({
        "id_color_thresholds": [2, 3, 10, 20],
        "id_colors": ["#ff7d7d", "#1565c0", "#e65100", "#000000"],
    }), encoding="utf-8")
    assert Settings.load(path).id_color_thresholds == [2, 3, 10, 20]
    # 移行マーカーがある設定で意図的に旧閾値へ戻したら保持する
    # （バックアップ復元でマーカーごと戻る場合も同じ）
    path.write_text(json.dumps({
        "id_color_thresholds": [2, 3, 10, 20],
        "id_colors": ["#ff7d7d", "#1565c0", "#e65100", "#c62828"],
        "extra": {"id_second_color_janexeno": True,
                  "id_color_2_to_4_same": True},
    }), encoding="utf-8")
    assert Settings.load(path).id_color_thresholds == [2, 3, 10, 20]
