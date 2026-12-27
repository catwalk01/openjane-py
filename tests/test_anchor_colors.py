"""被アンカー色分け・リンク色・ID基本色の回帰テスト。"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.config import Settings
from openjane.model import Res, Thread
from openjane.render import body_to_html
from openjane.skin import (Skin, anchor_color_for, colorize_date,
                           id_popup_html, number_style)
from openjane.tree import anchor_counts

ROOT = Path(__file__).resolve().parent.parent
RULES = [(1, "#e91e63"), (3, "#c62828"), (10, "#ffffff")]


def _res(number, body="本文", date_id="2026 ID:abcd1234"):
    return Res(number=number, name="名無し", mail="",
               date_id=date_id, body=body, title="")


def _skin(tmp_path):
    (tmp_path / "Header.html").write_text(
        "<html><head></head><body>", encoding="utf-8")
    (tmp_path / "Res.html").write_text(
        '<div id="res<PLAINNUMBER/>"><NUMBER/> <DATE/> '
        "<MESSAGE/></div>", encoding="utf-8")
    (tmp_path / "PopupRes.html").write_text(
        "<div><NUMBER/> <DATE/> <MESSAGE/></div>", encoding="utf-8")
    return Skin(tmp_path)


def test_defaults_and_popular_sync(tmp_path):
    s = Settings()
    assert s.anchor_color_thresholds == [1, 3, 10]
    assert s.anchor_colors == ["#e91e63", "#c62828", "#ffffff"]
    assert s.popular_threshold == 3
    assert s.link_color == s.anchor_link_color == s.id_base_color == ""
    # 旧設定: 人気レス閾値が2段階目へ引き継がれる
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"popular_threshold": 5}),
                    encoding="utf-8")
    s = Settings.load(path)
    assert s.anchor_color_thresholds == [1, 5, 10]
    assert s.popular_threshold == 5
    # 両方あって食い違う手編集は被アンカー色側が正
    path.write_text(json.dumps({
        "popular_threshold": 3,
        "anchor_color_thresholds": [2, 4, 9]}), encoding="utf-8")
    s = Settings.load(path)
    assert s.popular_threshold == 4


def test_sanitize_broken_res_colors(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "anchor_color_thresholds": ["1", 3, -2],
        "anchor_colors": ["#111111", 'x"><script>', "white"],
        "link_color": "red;}", "anchor_link_color": "#123456",
        "id_base_color": 5,
    }), encoding="utf-8")
    s = Settings.load(path)
    assert s.anchor_color_thresholds == [1, 3, 10]
    assert s.anchor_colors == ["#111111", "#c62828", "white"]
    assert s.link_color == "" and s.anchor_link_color == "#123456"
    assert s.id_base_color == ""


def test_anchor_color_stages():
    assert anchor_color_for(0, RULES) == ""
    assert anchor_color_for(1, RULES) == "#e91e63"
    assert anchor_color_for(2, RULES) == "#e91e63"
    assert anchor_color_for(3, RULES) == "#c62828"
    assert anchor_color_for(9, RULES) == "#c62828"
    assert anchor_color_for(10, RULES) == "#ffffff"
    # 壊れたルールは無視
    assert anchor_color_for(5, [("3", "#c62828"), None]) == ""


def test_white_number_chip_on_light_plain_on_dark():
    light = number_style("#ffffff", "")
    assert "background-color:#333333" in light
    assert "background-color" not in number_style("#ffffff", "#002020")
    assert "background-color" not in number_style("#e91e63", "")


def test_render_number_colors_and_plainnumber_attr(tmp_path):
    skin = _skin(tmp_path)
    res = [_res(i) for i in range(1, 5)]
    thread = Thread(board_url="https://example.5ch.io/board/",
                    dat_name="1700000000", title="t", res_list=res)
    html = skin.render_thread(
        thread, {i: "x" for i in range(1, 5)},
        anchor_counts={1: 2, 2: 3, 3: 12},
        anchor_color_rules=RULES, link_color="#123456",
        id_base_color="#654321")
    assert 'style="color:#e91e63' in html      # 1〜2件ピンク
    assert 'style="color:#c62828' in html      # 3件以上赤
    assert "color:#ffffff;background-color:#333333" in html  # 白チップ
    assert 'title="被アンカー12件"' in html
    # 被アンカー無しの番号リンクはリンク色
    assert 'href="resnum:4" style="color:#123456"' in html
    # id属性内の PLAINNUMBER は素の数字のまま
    assert 'id="res1"' in html and 'id="res<span' not in html
    # ID基本色（書き込み数色分けルール無し）
    # ID本体は日時色（指定の無いスキンではテーマ文字色）を実色で
    assert ('style="color:#20242b;text-decoration:none">'
            '<span style="text-decoration:none">'
            '<span style="color:#654321;text-decoration:none">'
            'ID:</span>abcd1234' in html)


def test_id_base_color_loses_to_count_rules():
    out = colorize_date("2026 ID:abcd", {"abcd": 20},
                        [(20, "#c62828")], base_color="#654321")
    assert "#c62828" in out and "#654321" not in out
    out = colorize_date("2026 ID:abcd", {"abcd": 2},
                        [(20, "#c62828")], base_color="#654321")
    assert "#654321" in out
    # 1回だけのIDは基本色でなく濃いめグレー
    out = colorize_date("2026 ID:abcd", {"abcd": 1},
                        [(20, "#c62828")], base_color="#654321")
    assert "#654321" not in out
    assert '<span style="color:#454545;text-decoration:none">ID:</span>abcd</span>' in out


def test_link_colors_in_body():
    html = body_to_html(
        "&gt;&gt;3 https://example.com/",
        link_color="#123456", anchor_link_color="#654321")
    assert 'class="anchor" href="#res3" style="color:#654321"' in html
    assert 'class="url" href="https://example.com/" ' \
           'style="color:#123456"' in html
    # アンカー色未指定ならリンク色、両方未指定なら素のまま
    html = body_to_html("&gt;&gt;3", link_color="#123456")
    assert 'style="color:#123456"' in html
    assert "style=" not in body_to_html("&gt;&gt;3 https://e.com/")
    # 壊れた色は注入されない
    assert "script" not in body_to_html(
        "https://e.com/", link_color='x"><script>')


def test_popular_and_color_share_counting():
    # 同じレスからの複数アンカーは1回（人気レス抽出と同じ数え方）
    res = [_res(1), _res(2, "&gt;&gt;1 &gt;&gt;1"),
           _res(3, "&gt;&gt;1"), _res(4, "&gt;&gt;1")]
    counts = anchor_counts(res)
    assert counts == {1: 3}
    assert anchor_color_for(counts[1], RULES) == "#c62828"


def test_id_popup_colors(tmp_path):
    skin = _skin(tmp_path)
    res = [_res(1, "&gt;&gt;2"), _res(2)]
    out = id_popup_html(
        res, "abcd1234", [], skin=skin,
        anchor_counts={2: 1}, anchor_color_rules=RULES,
        link_color="#123456", anchor_link_color="#654321",
        id_base_color="#111111")
    assert "#e91e63" in out and "#654321" in out
    assert "#111111" in out


def test_wiring_settings_and_rerender():
    threadops = (ROOT / "src/openjane/threadops.py").read_text(
        encoding="utf-8")
    # 人気レスと色分けで同じ counts を共有
    assert "counts = anchor_counts(thread.res_list)" in threadops
    assert "anchor_counts=counts" in threadops
    viewops = (ROOT / "src/openjane/viewops.py").read_text(
        encoding="utf-8")
    # 人気レス閾値（三段階）変更で2段階目も同期し、抽出OFFでも再描画
    assert "self.settings.popular_threshold = values[1]" in viewops
    assert "def _rerender_all_tabs" in viewops
    # 表示メニューから閾値を変えた場合も設定画面と揃えて
    # 全タブへ反映する（他タブに古い被アンカー色を残さない）
    threshold_body = viewops[
        viewops.index("def set_popular_threshold"):
        viewops.index("def set_id_colors")]
    assert "self._rerender_all_tabs()" in threshold_body
    assert "self.render_thread_tab(self.current_thread)" \
        not in threshold_body
    dialog = ((ROOT / "src/openjane/settings_dialog.py").read_text(encoding="utf-8") + (ROOT / "src/openjane/settings_pages.py").read_text(encoding="utf-8"))
    assert "被アンカー色分け" in dialog
    assert "settings.popular_threshold = self._anchor_thresholds[1]" \
        in dialog
    assert "色と人気レスの段階を既定に戻す" in dialog
    popupops = ((ROOT / "src/openjane/popupops.py").read_text(encoding="utf-8") + (ROOT / "src/openjane/thumbnailops.py").read_text(encoding="utf-8"))
    assert "_res_color_kwargs(thread)" in popupops
