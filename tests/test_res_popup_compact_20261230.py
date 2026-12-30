"""アンカー・レス番号ポップアップのID同仕様化の回帰テスト。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.model import Res  # noqa: E402
from openjane.popupsize import (  # noqa: E402
    ID_POPUP_MAX_HEIGHT, ID_POPUP_WIDTH, RES_POPUP_MAX_HEIGHT,
    RES_POPUP_WIDTH)
from openjane.skin import Skin  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "openjane"


def test_res_popup_caps_match_id_popup():
    assert RES_POPUP_WIDTH == ID_POPUP_WIDTH == 560
    assert RES_POPUP_MAX_HEIGHT == ID_POPUP_MAX_HEIGHT == 520


def test_anchor_render_popup_compact_matches_id_style():
    skin = Skin(ROOT / "skins" / "default")
    res = Res(number=3, name="名無し", mail="",
              date_id="2026 ID:abcd1234", body="本文", title="")
    out = skin.render_popup(res, "本文", compact=True,
                            compact_font_size=12)
    assert ".res.popup{padding:2px 5px 3px 5px;font-size:12px" in out
    assert "padding:3px 5px" in out
    normal = skin.render_popup(res, "本文")
    assert ".res.popup{padding:2px" not in normal
    assert "padding:6px" in normal


def test_anchor_and_refs_use_shared_compact_path_and_setting():
    popupops = (SRC / "popupops.py").read_text(encoding="utf-8")
    anchor = popupops[popupops.index("def _show_res_popup_at"):]
    anchor = anchor[:anchor.index("def _id_ordinals")]
    assert "_show_compact_res_popup" in anchor
    assert "compact=True" in anchor
    assert "720" not in anchor

    refs = popupops[popupops.index("def show_refs_popup"):]
    refs = refs[:refs.index("# --- ホバー")]
    assert "id_popup_max_res" in refs
    assert "source_numbers[:limit]" in refs
    assert "…他 {len(source_numbers) - limit} 件" in refs
    assert "_show_compact_res_popup" in refs
    assert "compact=True" in refs
    # 旧仕様（最大20件・幅720・画面高まで）へ戻さない
    assert "720" not in refs
    assert "(20, 16, 13" not in refs

    helper = popupops[popupops.index("def _show_compact_res_popup"):]
    helper = helper[:helper.index("def _show_res_popup_at")]
    assert "RES_POPUP_WIDTH" in helper
    assert "max_height=RES_POPUP_MAX_HEIGHT" in helper
    assert "compact_font_candidates" in helper
    assert "choose_compact_font_size" in helper
    assert helper.count("self._show_popup(") == 1


def test_res_url_range_uses_shared_compact_path_and_setting():
    resurl = (SRC / "resurlops.py").read_text(encoding="utf-8")
    segment = resurl[resurl.index("def _show_res_range_popup"):]
    segment = segment[:segment.index("# --- 先読み取得")]
    assert "id_popup_max_res" in segment
    assert "_show_compact_res_popup" in segment
    assert "compact=True" in segment
    assert "720" not in segment
    assert "RES_URL_POPUP_LIMIT" not in resurl


def test_settings_label_covers_all_res_popups():
    dialog = (SRC / "settings_dialog.py").read_text(encoding="utf-8")
    assert "ID・アンカー・レス番号ポップアップの最大表示レス数" in dialog
    assert "settings.id_popup_max_res" in dialog
