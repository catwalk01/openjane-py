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
RULES = [(2, "#2e7d32"), (3, "#1565c0"), (10, "#e65100"), (20, "#c62828")]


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
    assert "#555555" in colorize_date("2026 ID:abcd", {"abcd": 1}, RULES)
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
        # ID本体は日付色を継承し、スキンの a 色に染まらない
        assert ('href="id:abcd" '
                'style="color:inherit;text-decoration:none"') in rendered


def test_settings_sanitizes_broken_id_colors(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "id_color_thresholds": ["2", 3, -1, True],
        "id_colors": ["#111111", 'x"><script>', 5],
    }), encoding="utf-8")
    s = Settings.load(path)
    assert s.id_color_thresholds == [2, 3, 10, 20]
    assert s.id_colors[0] == "#111111"
    assert s.id_colors[1] == "#1565c0"
    assert len(s.id_colors) == 4


def test_app_wires_full_counts_and_popup():
    app = (ROOT / "src/openjane/threadops.py").read_text(encoding="utf-8")
    assert "id_counts=count_ids(thread.res_list)" in app
    popupops = (ROOT / "src/openjane/popupops.py").read_text(encoding="utf-8")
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
    assert '<span style="color:#c62828;font-weight:bold">ID:</span>' \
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
        assert '<span style="color:#555555">ID:</span>abcd</a>' in out
        assert "#123456" not in out and "#654321" not in out
        assert "font-weight:bold" not in out
    # 2回以上で色分け未満なら基本色が「ID:」だけに付く
    base = colorize_date("2026 ID:abcd", {"abcd": 2},
                         [(3, "#1565c0")], base_color="#123456")
    assert '<span style="color:#123456">ID:</span>abcd [2]' in base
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
    assert '<span style="color:#555555">ID:</span>abcd</a>' in rendered
    # ポップアップでも2回以上なら従来通り「ID:」だけ着色
    rendered = skin.render_popup(
        _res(1, "2026 ID:abcd"), "x", id_color_rules=RULES,
        id_counts={"abcd": 2}, id_ordinals={1: 1},
        id_base_color="#123456")
    assert '<span style="color:#2e7d32;font-weight:bold">ID:</span>' \
        "abcd [1/2]" in rendered
    # 暗い背景では明るめグレーに寄せて読めるようにする
    thread = Thread(board_url="https://example.5ch.io/board/",
                    dat_name="1700000000", title="t", res_count=1,
                    res_list=[_res(1, "2026 ID:abcd")])
    rendered = skin.render_thread(
        thread, {1: "x"}, id_color_rules=RULES,
        id_counts={"abcd": 1}, background_override="#111111")
    assert '<span style="color:#a7aeb9">ID:</span>abcd</a>' in rendered
    # 壊れた single_color は既定グレーへ寄せる
    out = colorize_date("2026 ID:abcd", {"abcd": 1}, RULES,
                        single_color='red"><b>x')
    assert "#555555" in out and "<b>x" not in out
    # 設定プレビューは1回のグレーと2回以上の基本色を並べる
    settings = (ROOT / "src/openjane/settings_dialog.py").read_text(
        encoding="utf-8")
    assert "ID基本色（2回以上・色分け未満）" in settings
    assert "ID_SINGLE_COLOR" in settings
    assert '"abcd1234 [1/2]"' in settings
