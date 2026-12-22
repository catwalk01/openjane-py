"""IDポップアップのコンパクト化・件数・自動縮小の回帰テスト。"""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.config import Settings  # noqa: E402
from openjane.model import Res  # noqa: E402
from openjane.popupsize import (  # noqa: E402
    choose_compact_font_size, choose_measured_popup_width,
    choose_popup_width, compact_font_candidates,
    effective_popup_max_height, id_popup_limit_candidates,
    id_popup_max_res, popup_height_target,
    popup_width_candidates, sanitize_id_popup_max_res)
from openjane.skin import Skin, id_popup_html  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RULES = [(2, "#ff7d7d"), (5, "#1565c0")]


def _res(number):
    return Res(number=number, name="名無し", mail="",
               date_id="2026 ID:abcd1234", body=f"本文{number}",
               title="")


def test_defaults_are_seven_res_without_size_settings():
    settings = Settings()
    assert settings.id_popup_max_res == 7
    # サイズ設定は持たない（自動縮小で収める）
    assert not hasattr(settings, "id_popup_width")
    assert not hasattr(settings, "id_popup_max_height")
    assert id_popup_max_res(settings) == 7
    # 旧設定（項目なし・旧サイズ項目あり）でも既定へ寄せ、
    # サイズ値は無害に無視する
    assert id_popup_max_res(SimpleNamespace()) == 7
    assert id_popup_max_res(None) == 7
    assert id_popup_max_res(SimpleNamespace(
        id_popup_max_res=9, id_popup_width=320,
        id_popup_max_height=240)) == 9


def test_sanitize_max_res_ranges_and_broken_values():
    assert sanitize_id_popup_max_res(0) == 1
    assert sanitize_id_popup_max_res(99) == 20
    assert sanitize_id_popup_max_res("7") == 7
    assert sanitize_id_popup_max_res(True) == 7
    assert sanitize_id_popup_max_res(float("nan")) == 7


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


def test_config_roundtrip_and_old_size_values_ignored(tmp_path):
    path = tmp_path / "config.json"
    settings = Settings(id_popup_max_res=9)
    settings.save(path)
    loaded = Settings.load(path)
    assert loaded.id_popup_max_res == 9
    # 保存し直すと旧サイズ項目は書き出されない
    assert "id_popup_width" not in path.read_text(encoding="utf-8")
    assert "id_popup_max_height" not in path.read_text(
        encoding="utf-8")

    # 旧configにサイズが残っていても読み込みで落ちず無視される
    path.write_text(json.dumps({
        "id_popup_max_res": "たくさん",
        "id_popup_width": 99999,
        "id_popup_max_height": None,
    }), encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.id_popup_max_res == 7
    assert not hasattr(loaded, "id_popup_width")
    assert not hasattr(loaded, "id_popup_max_height")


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
    assert ".res.popup{padding:2px 5px 3px 5px;font-size:15px" in out
    assert ".res-body{font-size:15px;line-height:1.3" in out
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
    assert "id_popup_max_res" in show_id
    # 件数は測定で減らさず設定最大を必ず入れ、収まるよう
    # フォントを自動縮小する。途中経過の表示もしない（1回だけ）
    assert "limit=max_res" in show_id
    assert "id_popup_limit_candidates" not in show_id
    assert "compact_font_candidates" in show_id
    assert "choose_compact_font_size" in show_id
    assert "measure_popup_text_height" in show_id
    assert "compact_font_size=chosen_size" in show_id
    assert show_id.count("self._show_popup(") == 1
    assert "compact=True" in show_id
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
    assert dialog.count("id_popup_max_res_spin") >= 3
    assert "settings.id_popup_max_res" in dialog
    # サイズ設定は設定画面から外した
    assert "id_popup_width_spin" not in dialog
    assert "id_popup_max_height_spin" not in dialog
    assert "settings.id_popup_width" not in dialog
    assert "settings.id_popup_max_height" not in dialog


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
    assert 'font-size:14px' in plain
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
    # コンパクト表示は本文フォント上限15px
    assert "compact_font_candidates(size)" in popupops
    # 表示中フォント再適用で自動縮小が戻らない
    assert "_popup_compact_font_size" in popupops
    viewops = (ROOT / "src/openjane/viewops.py").read_text(
        encoding="utf-8")
    assert "_popup_compact_font_size" in viewops
    # 被アンカー元も少しはみ出しただけで半分に減らさない
    assert "(20, 16, 13, 10, 8, 6, 5, 4, 3, 2, 1)" in popupops


def test_compact_popup_font_size_caps_at_15():
    from openjane.popupsize import compact_popup_font_size
    # スレ欄フォントが大きい環境でも15pxまで（7レスを収める）
    assert compact_popup_font_size(20) == 15
    assert compact_popup_font_size(15) == 15
    assert compact_popup_font_size(14) == 14
    assert compact_popup_font_size(0) == 15
    assert compact_popup_font_size(None) == 15
    assert compact_popup_font_size("x") == 15
    # 小さく設定していても読みにくい下限11px未満にはしない
    assert compact_popup_font_size(10) == 11
    assert compact_popup_font_size(8) == 11


def test_auto_shrink_candidates_and_choice():
    # 開始サイズから下限11pxまで1px刻みで試す
    assert compact_font_candidates(17) == [15, 14, 13, 12, 11]
    assert compact_font_candidates(13) == [13, 12, 11]
    assert compact_font_candidates(11) == [11]
    # 最初に収まった（最も大きい）サイズで止める
    assert choose_compact_font_size(
        [(15, 700), (14, 600), (13, 500), (12, 450)], 520) == 13
    assert choose_compact_font_size([(15, 400)], 520) == 15
    # 下限でも収まらなければ最小サイズ（残りはスクロール）
    assert choose_compact_font_size(
        [(15, 900), (14, 850), (13, 800), (12, 750),
         (11, 700)], 520) == 11
    # 測定できないときは根拠なく縮めない
    assert choose_compact_font_size([(15, None)], 520) == 15
    assert choose_compact_font_size([], 520) is None


def test_compact_css_shrinks_font_and_line_height():
    skin = Skin(ROOT / "skins" / "default")
    res = [_res(i) for i in range(1, 11)]
    out = id_popup_html(res, "abcd1234", RULES, skin=skin,
                        compact=True, compact_font_size=11)
    assert ".res-body{font-size:11px;line-height:1.18" in out
    assert ".res-head{font-size:10px;line-height:1.13" in out
    assert "本文7" in out and "本文8" not in out
    # 下限未満を指定しても11pxで止まる
    out = id_popup_html(res, "abcd1234", RULES, skin=skin,
                        compact=True, compact_font_size=5)
    assert ".res-body{font-size:11px" in out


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


def test_anchor_popup_width_avoids_tall_narrow():
    # 短い行が多いレスは idealWidth が狭くなり、その幅だと
    # 再折り返しで縦長になる（2026-12-23 実機報告）。
    # 理想幅から最大幅まで段階候補を測る
    # 理想幅の1.4倍・2倍も候補（336まで飛んで無駄に広げない）
    # 最小幅320pxを下回る候補は出さない（極小幅の細長防止）
    assert popup_width_candidates(560, 200) == [
        320, 336, 420, 448, 504, 560]
    assert popup_width_candidates(560, 60)[0] == 320
    assert popup_width_candidates(240, 60) == [240]
    assert popup_width_candidates(560, 560) == [560]
    assert popup_width_candidates(560, 999) == [560]
    assert popup_width_candidates(560, 0) == [560]
    assert popup_width_candidates(560, None) == [560]
    # 高さ目標は最大幅時＋許容差。最大幅で上限に収まるなら
    # 上限を超える狭い幅は選ばない（スクロール化を防ぐ）
    assert popup_height_target(480, 900) == 576
    assert popup_height_target(500, 520) == 520
    # 最大幅でもスクロールする場合は許容を1割に絞る
    # （表示高が同じなのに見える量だけ減る細長窓を避ける）
    assert popup_height_target(700, 520) == 770
    assert popup_height_target(0, 520) is None
    # 縦長になる理想幅は避け、目標に収まる最も狭い幅を選ぶ
    assert choose_measured_popup_width(
        [(200, 900), (336, 620), (420, 540)],
        480, 900) == (420, 540)
    # 短い内容は理想幅のまま広げない
    assert choose_measured_popup_width(
        [(200, 100)], 90, 900) == (200, 100)
    # どれも目標に収まらなければ最大幅
    assert choose_measured_popup_width(
        [(200, 900), (560, 700)], 700, 520) == (560, 700)
    assert choose_measured_popup_width([], 480, 900) is None
    # ラベル段も画面高に収まる範囲の縦長を避ける
    assert choose_popup_width(560, 200, 900, 480, 1080) == 560
    assert choose_popup_width(560, 200, 900, 480, None) == 560
    assert choose_popup_width(560, 200, 100, 90, 1080) == 320


def test_fit_document_popup_widens_instead_of_tall_narrow():
    # _fit_popup_widget の文書段を実メソッドで実行する。
    # 枠・余白込みの理想幅202では高さ902、282では542、
    # 最大幅560では482の文書を模す（pad=枠2+余白6+border2）
    import ast
    source = (ROOT / "src/openjane/popupops.py").read_text(
        encoding="utf-8")
    tree = ast.parse(source)
    method = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
        and node.name == "_fit_popup_widget")
    namespace = {"__package__": "openjane"}
    exec(compile(ast.Module(body=[method], type_ignores=[]),
                 "popupops.py", "exec"), namespace)
    fit = namespace["_fit_popup_widget"]

    class _Doc:
        def __init__(self):
            self.width = None

        def documentMargin(self):  # noqa: N802
            return 3

        def setTextWidth(self, width):  # noqa: N802
            self.width = width

        def size(self):
            heights = {550: 472, 192: 892, 272: 532}
            height = heights.get(self.width, 472)
            return SimpleNamespace(height=lambda: height)

        def idealWidth(self):  # noqa: N802
            return 192

    class _Widget:
        def __init__(self):
            self.doc = _Doc()
            self.resized = None
            self.minimum = None

        def pixmap(self):
            return None

        def document(self):
            return self.doc

        def frameWidth(self):  # noqa: N802
            return 1

        def verticalScrollBar(self):  # noqa: N802
            return SimpleNamespace(
                sizeHint=lambda: SimpleNamespace(width=lambda: 16))

        def setMinimumSize(self, width, height):  # noqa: N802
            self.minimum = (width, height)

        def resize(self, width, height):
            self.resized = (width, height)

    # アンカー段: 理想幅202でも最小幅320を下回らず、
    # 縦長にならない幅で出す
    widget = _Widget()
    assert fit(widget, 560, 900) == 482
    assert widget.resized == (320, 482)
    assert widget.minimum == (320, 0)
    # ID段（prefer_cap_width）: 自動縮小の測定基準である
    # 最大幅のまま狭めない
    widget = _Widget()
    assert fit(widget, 560, 520, prefer_cap_width=True) == 482
    assert widget.resized == (560, 482)


def test_popup_never_extremely_narrow_tall():
    # 2026-12-23 実機スクショ: アンカー子段が約60px幅で
    # 1文字ずつ折り返し、画面いっぱいの高さになった。
    # 理想幅が極小でも最小幅320pxを下回らない
    from openjane.popupsize import text_popup_min_width
    assert text_popup_min_width(560) == 320
    assert text_popup_min_width(720) == 320
    assert text_popup_min_width(240) == 240
    assert text_popup_min_width(None) == 320
    # 最大幅時の測定が膨らんで目標が緩んでも、スクロール
    # する狭い幅より低くなる広い幅を選ぶ
    assert choose_measured_popup_width(
        [(320, 2000), (560, 482)], 2000, 900) == (560, 482)
    # 広げても低くならない AA 等は狭い幅のまま
    assert choose_measured_popup_width(
        [(320, 1200), (560, 1250)], 1250, 520) == (320, 1200)

    # _fit_popup_widget 実メソッドでも、理想幅が極小で
    # 狭い幅の高さが膨らむ文書は最大幅へ広げる
    import ast
    source = (ROOT / "src/openjane/popupops.py").read_text(
        encoding="utf-8")
    tree = ast.parse(source)
    method = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
        and node.name == "_fit_popup_widget")
    namespace = {"__package__": "openjane"}
    exec(compile(ast.Module(body=[method], type_ignores=[]),
                 "popupops.py", "exec"), namespace)
    fit = namespace["_fit_popup_widget"]

    class _Doc:
        def __init__(self):
            self.width = None

        def documentMargin(self):  # noqa: N802
            return 3

        def setTextWidth(self, width):  # noqa: N802
            self.width = width

        def size(self):
            # 310px幅（最小幅320-pad）では画面超えの高さ、
            # 最大幅では通常の高さになる文書
            height = 472 if self.width >= 550 else 2000
            return SimpleNamespace(height=lambda: height)

        def idealWidth(self):  # noqa: N802
            return 52

    class _Widget:
        def __init__(self):
            self.doc = _Doc()
            self.resized = None
            self.minimum = None

        def pixmap(self):
            return None

        def document(self):
            return self.doc

        def frameWidth(self):  # noqa: N802
            return 1

        def verticalScrollBar(self):  # noqa: N802
            return SimpleNamespace(
                sizeHint=lambda: SimpleNamespace(width=lambda: 16))

        def setMinimumSize(self, width, height):  # noqa: N802
            self.minimum = (width, height)

        def resize(self, width, height):
            self.resized = (width, height)

    widget = _Widget()
    assert fit(widget, 560, 900) == 482
    assert widget.resized == (560, 482)
    assert widget.minimum == (320, 0)
    # 測定は表示文書ではなく新しい文書で行う配線
    ops = (ROOT / "src/openjane/popupops.py").read_text(
        encoding="utf-8")
    assert "measure_doc = fresh" in ops
    assert "doc.setTextWidth(max(1, width - pad))" in ops


def _extract_popup_method(name, namespace=None):
    import ast
    source = (ROOT / "src/openjane/popupops.py").read_text(
        encoding="utf-8")
    tree = ast.parse(source)
    method = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == name)
    namespace = namespace if namespace is not None else {
        "__package__": "openjane"}
    exec(compile(ast.Module(body=[method], type_ignores=[]),
                 "popupops.py", "exec"), namespace)
    return namespace[name]


def test_fit_image_popup_shrinks_to_small_screen_and_restores():
    # 画像ラベル段: 小さい画面では元画像から上限内へ縮め、
    # 大きい画面の収め直しでは元サイズへ戻す（切れない・
    # はみ出さない・縮んだまま固定されない）
    fake_qt = SimpleNamespace(
        AspectRatioMode=SimpleNamespace(KeepAspectRatio=1),
        TransformationMode=SimpleNamespace(SmoothTransformation=1))
    fit = _extract_popup_method(
        "_fit_popup_widget",
        {"__package__": "openjane", "Qt": fake_qt})

    class _Pixmap:
        def __init__(self, width, height):
            self._width, self._height = width, height

        def isNull(self):  # noqa: N802
            return False

        def width(self):
            return self._width

        def height(self):
            return self._height

        def scaled(self, width, height, *_args):
            ratio = min(width / self._width,
                        height / self._height)
            return _Pixmap(int(self._width * ratio),
                           int(self._height * ratio))

    class _Widget:
        def __init__(self):
            self.base = _Pixmap(480, 360)
            self._popup_pixmap_base = self.base
            self.current = self.base
            self.resized = None

        def pixmap(self):
            return self.current

        def setPixmap(self, pixmap):  # noqa: N802
            self.current = pixmap

        def setMinimumSize(self, _w, _h):  # noqa: N802
            pass

        def resize(self, width, height):
            self.resized = (width, height)

    widget = _Widget()
    # 画面320x240: padding+border14を引いた内側へ縮める
    assert fit(widget, 320, 240) == 240
    assert widget.resized == (315, 240)
    # 大きい画面では元の480x360へ戻る
    assert fit(widget, 560, 1080) == 374
    assert widget.resized == (494, 374)


def test_refit_uses_intended_cap_and_widget_screen():
    # 収め直し: 小さい画面表示時の maximumWidth/Height
    # クランプ値が残っても、意図した上限とポップアップ自身の
    # 画面で測り直す（別モニタへ飛ばない・狭いまま固定しない）
    refit = _extract_popup_method("_refit_popup_widget")

    class _Avail:
        def width(self):
            return 1920

        def height(self):
            return 1080

        def x(self):
            return 1920

        def y(self):
            return 0

    class _Widget:
        _popup_cap_width = 720
        _popup_cap_height = None
        _popup_prefer_cap_width = False

        def __init__(self):
            self.max_w = None
            self.max_h = None
            self.moved = None

        def isVisible(self):  # noqa: N802
            return True

        def maximumWidth(self):  # noqa: N802
            return 320

        def maximumHeight(self):  # noqa: N802
            return 240

        def setMaximumWidth(self, width):  # noqa: N802
            self.max_w = width

        def setMaximumHeight(self, height):  # noqa: N802
            self.max_h = height

        def width(self):
            return 320

        def height(self):
            return 240

        def x(self):
            return 2000

        def y(self):
            return 100

        def text(self):
            return "x"

        def move(self, x, y):
            self.moved = (x, y)

    class _Host:
        def __init__(self):
            self.seen = None

        def _popup_avail_for(self, _widget):
            return _Avail()

        def _popup_avail(self):
            raise AssertionError("カーソル画面基準に戻っている")

        def _fit_popup_widget(self, _widget, cap, height_limit,
                              text=None, prefer_cap_width=False):
            self.seen = (cap, height_limit)
            return 100

    host = _Host()
    widget = _Widget()
    refit(host, widget)
    assert host.seen == (720, 1080)
    assert widget.max_w == 720 and widget.max_h == 1080
    assert widget.moved == (2000, 100)


def test_popup_cap_and_inset_wiring():
    ops = (ROOT / "src/openjane/popupops.py").read_text(
        encoding="utf-8")
    # 表示のたびに意図した上限・prefer・元画像を戻す
    assert "widget._popup_cap_width = max(1, int(max_width))" in ops
    assert "widget._popup_cap_height = max_height" in ops
    assert "widget._popup_cap_width = 560" in ops
    assert ops.count("widget._popup_pixmap_base = None") >= 3
    assert "widget._popup_pixmap_base = scaled" in ops
    # ラベル測定は padding+border の inset=14、文書は border込み
    assert "inset=14" in ops
    assert "pad = frame + 2 * margin + 2" in ops
    # 読み込み中も adjustSize 任せにしない
    assert 'text="読み込み中…")' in ops
