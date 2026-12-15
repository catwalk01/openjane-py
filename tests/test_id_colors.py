"""ID色分けの回帰テスト（表示絞り込み・ポップアップ・壊れた設定）。"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.config import Settings
from openjane.model import Res, Thread
from openjane.skin import Skin, colorize_date, count_ids, extract_id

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
    assert "#c62828" in html and "ID:abcd1234(20)" in html


def test_colorize_date_tolerates_broken_rules():
    out = colorize_date("2026 ID:abcd", {"abcd": 5},
                        [("3", "#1565c0"), (2, 'red"><b>x'),
                         None, (3, "#1565c0")])
    assert "#1565c0" in out and "<b>x" not in out
    # 閾値未満・ID非表示は色付けしない
    assert "span" not in colorize_date("2026 ID:abcd", {"abcd": 1}, RULES)
    assert "span" not in colorize_date("2026 ID:???", {"???": 99}, RULES)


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
    app = (ROOT / "src/openjane/app.py").read_text(encoding="utf-8")
    assert "id_counts=count_ids(thread.res_list)" in app
    assert "popup_date = colorize_date(" in app
    viewops = (ROOT / "src/openjane/viewops.py").read_text(encoding="utf-8")
    assert "thread_tabs_b" in viewops
    assert "開いている全タブへ反映" in viewops
