"""IDポップアップのコンパクト化・件数・サイズ設定の回帰テスト。"""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.config import Settings  # noqa: E402
from openjane.model import Res  # noqa: E402
from openjane.popupsize import (  # noqa: E402
    effective_popup_max_height, id_popup_limit_candidates,
    id_popup_settings, sanitize_id_popup_max_height,
    sanitize_id_popup_max_res, sanitize_id_popup_width)
from openjane.skin import Skin, id_popup_html  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RULES = [(2, "#ff7d7d"), (5, "#1565c0")]


def _res(number):
    return Res(number=number, name="名無し", mail="",
               date_id="2026 ID:abcd1234", body=f"本文{number}",
               title="")


def test_defaults_are_seven_res_560_by_520():
    settings = Settings()
    assert (settings.id_popup_max_res, settings.id_popup_width,
            settings.id_popup_max_height) == (7, 560, 520)
    assert id_popup_settings(settings) == (7, 560, 520)
    # 旧設定（項目なし）でも既定へ寄せる
    assert id_popup_settings(SimpleNamespace()) == (7, 560, 520)
    assert id_popup_settings(None) == (7, 560, 520)


def test_sanitize_ranges_and_broken_values():
    assert sanitize_id_popup_max_res(0) == 1
    assert sanitize_id_popup_max_res(99) == 20
    assert sanitize_id_popup_max_res("7") == 7
    assert sanitize_id_popup_max_res(True) == 7
    assert sanitize_id_popup_max_res(float("nan")) == 7
    assert sanitize_id_popup_width(100) == 320
    assert sanitize_id_popup_width(9999) == 1200
    assert sanitize_id_popup_width(None) == 560
    assert sanitize_id_popup_max_height(100) == 240
    assert sanitize_id_popup_max_height(float("inf")) == 520


def test_limit_candidates_reduce_one_by_one():
    # 少しはみ出しただけで7→5へ落とさず、6件を試す
    assert id_popup_limit_candidates(7) == [7, 6, 5, 4, 3, 2, 1]
    assert id_popup_limit_candidates(1) == [1]
    assert id_popup_limit_candidates(99)[0] == 20


def test_effective_height_uses_smaller_of_setting_and_screen():
    assert effective_popup_max_height(520, 1080) == 520
    assert effective_popup_max_height(520, 400) == 400
    assert effective_popup_max_height(520, None) == 520
    assert effective_popup_max_height(None, 400) == 400
    assert effective_popup_max_height(None, None) is None


def test_config_roundtrip_and_broken_values(tmp_path):
    path = tmp_path / "config.json"
    settings = Settings(id_popup_max_res=9, id_popup_width=640,
                        id_popup_max_height=600)
    settings.save(path)
    loaded = Settings.load(path)
    assert (loaded.id_popup_max_res, loaded.id_popup_width,
            loaded.id_popup_max_height) == (9, 640, 600)

    path.write_text(json.dumps({
        "id_popup_max_res": "たくさん",
        "id_popup_width": 99999,
        "id_popup_max_height": None,
    }), encoding="utf-8")
    loaded = Settings.load(path)
    assert (loaded.id_popup_max_res, loaded.id_popup_width,
            loaded.id_popup_max_height) == (7, 1200, 520)


def test_id_popup_html_defaults_to_seven_and_compact():
    res = [_res(i) for i in range(1, 11)]
    skin = Skin(ROOT / "skins" / "default")
    out = id_popup_html(res, "abcd1234", RULES, skin=skin,
                        compact=True)
    assert "抽出ID:abcd1234 (10回)" in out
    assert "本文7" in out and "本文8" not in out
    assert "…他 3 件" in out
    # コンパクト専用の余白・行間が入り、ブロック間の
    # <br> 空行は入らない
    assert ".res.popup{padding:2px 5px 3px 5px;font-size:13px" in out
    assert ".res-body{font-size:13px;line-height:1.3" in out
    assert "padding:3px 5px" in out
    assert "</div><br><div" not in out

    # 通常表示（アンカー等と共通の包み）は従来の余白のまま
    normal = skin.popup_wrap("x")
    assert "padding:6px" in normal
    assert ".res.popup{padding:2px" not in normal
    assert "padding:6px" in skin.popup_stylesheet()
    assert "padding:3px 5px" in skin.popup_stylesheet(compact=True)


def test_id_popup_wiring_uses_settings_and_compact():
    popupops = (ROOT / "src/openjane/popupops.py").read_text(
        encoding="utf-8")
    show_id = popupops[popupops.index("def show_id_popup"):]
    show_id = show_id[:show_id.index("def show_refs_popup")]
    assert "id_popup_settings" in show_id
    # 件数は測定で減らさず設定最大を必ず入れる（高さ超過分は
    # スクロール）。途中経過の表示もしない（1回だけ）
    assert "limit=max_res" in show_id
    assert "id_popup_limit_candidates" not in show_id
    assert show_id.count("self._show_popup(") == 1
    assert "compact=True" in show_id
    assert "max_height=max_height" in show_id
    assert "text, width," in show_id
    assert "720" not in show_id
    # 他ポップアップへ最大高・コンパクト余白が残らないよう
    # _show_popup は表示のたびに両方を設定し直す
    show_popup = popupops[popupops.index("def _show_popup"):]
    show_popup = show_popup[:show_popup.index("def show_id_popup")]
    assert "effective_popup_max_height" in show_popup
    assert "widget.setMaximumHeight(16777215)" in show_popup
    assert 'skin.popup_stylesheet(compact=compact)' in show_popup

    dialog = (ROOT / "src/openjane/settings_dialog.py").read_text(
        encoding="utf-8")
    for name in ("id_popup_max_res_spin", "id_popup_width_spin",
                 "id_popup_max_height_spin"):
        assert dialog.count(name) >= 3
    assert "settings.id_popup_max_res" in dialog
    assert "settings.id_popup_width" in dialog
    assert "settings.id_popup_max_height" in dialog


def test_compact_css_applies_to_jane_skin_dt_dd(tmp_path):
    # Jane系スキン（色トークン無し・dt/dd）でもコンパクト
    # 余白が入る。入らないと dt/dd の既定余白で1レスが
    # 高くなり、最大7レスが高さ上限に収まらず減ってしまう
    folder = tmp_path / "jane"
    folder.mkdir()
    (folder / "Res.html").write_text(
        "<dt><PLAINNUMBER/> <MAILNAME/> <DATE/></dt>"
        "<dd><MESSAGE/></dd>", encoding="utf-8")
    (folder / "PopupRes.html").write_text(
        "<dt><PLAINNUMBER/> <MAILNAME/> <DATE/></dt>"
        "<dd><MESSAGE/></dd>", encoding="utf-8")
    skin = Skin(folder)
    assert "__OJ_" not in (skin.css or "")
    res = [_res(i) for i in range(1, 11)]
    out = id_popup_html(res, "abcd1234", RULES, skin=skin,
                        compact=True)
    assert "dt{margin:0" in out
    assert "dd{margin:0 0 3px 14px" in out
    assert "本文7" in out and "本文8" not in out
    # 通常ポップアップ（アンカー等）にはコンパクト余白を
    # 持ち込まない
    assert "dt{margin:0" not in skin.popup_wrap("x")
    # スキン無しフォールバックでも見出し・残り件数は小さい
    plain = id_popup_html(res, "abcd1234", RULES, compact=True)
    assert 'font-size:12px' in plain
    assert "…他 3 件" in plain


def test_fit_measurement_and_compact_font_wiring():
    popupops = (ROOT / "src/openjane/popupops.py").read_text(
        encoding="utf-8")
    # 高さ測定は表示HTMLを文書で直接組んで測る
    # （QLabel sizeHint の狭い幅基準で件数を減らさない）
    assert "measure_popup_text_height" in popupops
    popupsize = (ROOT / "src/openjane/popupsize.py").read_text(
        encoding="utf-8")
    assert "QTextDocument" in popupsize
    assert "text=text" in popupops
    # コンパクト表示は本文フォント上限13px
    assert "compact_popup_font_size(size)" in popupops
    # 被アンカー元も少しはみ出しただけで半分に減らさない
    assert "(20, 16, 13, 10, 8, 6, 5, 4, 3, 2, 1)" in popupops


def test_compact_popup_font_size_caps_at_13():
    from openjane.popupsize import compact_popup_font_size
    # スレ欄フォントが大きい環境でも13pxまで（7レスを収める）
    assert compact_popup_font_size(20) == 13
    assert compact_popup_font_size(15) == 13
    assert compact_popup_font_size(12) == 12
    assert compact_popup_font_size(0) == 13
    assert compact_popup_font_size(None) == 13
    assert compact_popup_font_size("x") == 13


def test_text_popup_is_browser_with_anchor_hover():
    # 文字ポップアップは QTextBrowser＋anchorAt 自前判定。
    # QLabel の sizeHint 高さで窓だけ大きくなり中身の下に
    # 空きが残る経路と、linkHovered で子段が開かない経路を
    # どちらも使わない（2026-12-22 実機スクショ）
    widget = (ROOT / "src/openjane/popup_widget.py").read_text(
        encoding="utf-8")
    assert "class HoverPopupBrowser(_PopupCallbacks, QTextBrowser)" \
        in widget
    assert "self.anchorAt(event.pos())" in widget
    assert "linkHovered = Signal(str)" in widget
    assert "setMinimumSize(0, 0)" in widget
    assert "QSizePolicy.Policy.Ignored" in widget
    # 選択中目印が残ってもホバーが死なない
    assert "not event.buttons() & Qt.MouseButton.LeftButton" \
        in widget
    ops = (ROOT / "src/openjane/popupops.py").read_text(
        encoding="utf-8")
    # 文字段と画像段は別々に再利用する
    assert 'pool.get((level, kind))' in ops
    assert "HoverPopupBrowser(self)" in ops
    # 窓の大きさは文書の実寸で決める
    assert "doc.idealWidth()" in ops
    assert "doc.setTextWidth" in ops
    # 子段表示で猶予タイマーを止め、近傍では閉じ判定を延ばす
    assert "timer.stop()" in ops
    assert "geo[0] - 96" in ops
