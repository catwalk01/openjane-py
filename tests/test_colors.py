"""色・フォント設定（Jane Style「色・フォント」相当）のテスト。

QtWidgets はこの VM で import できない（libEGL なし）ため、
colors.py の純粋ロジックと、配線の静的検査で確認する。
"""
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from openjane.colors import (  # noqa: E402
    AREAS, area_style, list_filter_match_colors, list_row_colors,
    list_selected_colors, list_text_color, qss_rules, row_background,
    sanitize_area_styles, thread_font_style_block, thread_table_qss,
    thread_view_background, thread_view_font, widget_qss)
from openjane.config import Settings  # noqa: E402

SRC = ROOT / "src" / "openjane"


def test_sanitize_keeps_valid_and_drops_broken():
    raw = {
        "tree": {"font_family": "MS PGothic", "font_size": 14,
                 "font_color": "#00FF00", "background": "#002020"},
        "list": {"font_size": "big", "font_color": "red;evil",
                 "background": "#12345"},
        "unknown_area": {"background": "#000000"},
        "hint": "not-a-dict",
    }
    out = sanitize_area_styles(raw)
    assert out["tree"]["font_family"] == "MS PGothic"
    assert out["tree"]["font_size"] == 14
    assert out["tree"]["font_color"] == "#00ff00"
    assert out["tree"]["background"] == "#002020"
    # 行色・グリッド線色はスレ一覧以外では未指定に寄る
    assert out["tree"]["row_odd_background"] == ""
    assert out["tree"]["gridline_color"] == ""
    # 壊れた項目だけ落ちて全項目未指定になった領域は残らない
    assert "list" not in out
    assert "unknown_area" not in out
    assert "hint" not in out
    assert sanitize_area_styles(None) == {}
    assert sanitize_area_styles([1, 2]) == {}


def test_thread_view_font_allowed_color_skin_priority():
    # スレビューは文字色だけスキン優先。フォント種類・サイズと
    # 背景色は設定が通る（Jane 仕様: 大きさは表示設定）
    out = sanitize_area_styles({"thread_view": {
        "font_family": "X", "font_size": 20,
        "font_color": "#ffffff", "background": "#002020"}})
    assert out["thread_view"]["background"] == "#002020"
    assert out["thread_view"]["font_color"] == ""
    assert out["thread_view"]["font_family"] == "X"
    assert out["thread_view"]["font_size"] == 20
    assert thread_view_background(out) == "#002020"
    assert thread_view_background({}) == ""


def test_thread_view_font_effective():
    # 領域指定があればそちら、無ければスレ欄フォントサイズ
    assert thread_view_font({}, 15) == ("", 15)
    styles = {"thread_view": {"font_family": "MS PGothic",
                              "font_size": 20}}
    assert thread_view_font(styles, 15) == ("MS PGothic", 20)
    # サイズだけ未指定なら表示設定のサイズ、種類は領域指定
    styles = {"thread_view": {"font_family": "MS PGothic"}}
    assert thread_view_font(styles, 18) == ("MS PGothic", 18)


def test_thread_font_style_block_targets_body_elements():
    # body 指定だけでは dt/dd/div の中身に効かないため、
    # 本文要素へ直接指定する（スキンCSSより後に差し込む前提）
    block = thread_font_style_block("MS PGothic", 20)
    assert "dt,dd" in block and "div" in block
    assert "font-size:20px" in block
    assert 'font-family:"MS PGothic"' in block
    # 名前行等の小さい文字は比率で追随する
    assert ".res-head{font-size:17px}" in block
    # 種類未指定なら font-family を出さない（スキンの種類を残す）
    assert "font-family" not in thread_font_style_block("", 15)
    # 注入対策: 引用符・区切りは除去される
    evil = thread_font_style_block('x";}body{color:red', 15)
    assert '";}' not in evil


def test_font_family_qss_injection_stripped():
    out = sanitize_area_styles(
        {"tree": {"font_family": 'x";} QWidget{color:red'}})
    family = out["tree"]["font_family"]
    assert '"' not in family and ";" not in family
    assert "{" not in family and "}" not in family


def test_qss_rules_only_specified():
    assert qss_rules(area_style({}, "tree")) == []
    assert widget_qss("QTreeWidget", area_style({}, "tree")) == ""
    style = area_style({"list": {"background": "#002020",
                                 "font_color": "#00ff00"}}, "list")
    qss = widget_qss("QTableWidget", style, ("QTableWidget::item",))
    assert "QTableWidget, QTableWidget::item{" in qss
    assert "background-color:#002020" in qss
    assert "color:#00ff00" in qss
    assert "font-size" not in qss  # 未指定は既存文字サイズのまま


def test_settings_roundtrip(tmp_path):
    settings = Settings()
    settings.area_styles = {
        "tree": {"font_family": "MS PGothic", "font_size": 14,
                 "font_color": "#00ff00", "background": "#002020"}}
    path = tmp_path / "config.json"
    settings.save(path)
    loaded = Settings.load(path)
    assert loaded.area_styles["tree"]["background"] == "#002020"
    # 既存の文字サイズ設定は壊れない
    assert loaded.font_size_board == settings.font_size_board
    assert loaded.font_size == settings.font_size


def test_settings_load_sanitizes_broken(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        '{"area_styles": {"tree": {"background": "evil"},'
        ' "list": {"font_size": 999}}}', encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.area_styles == {}


def _source(file: str) -> str:
    text = (SRC / file).read_text(encoding="utf-8")
    _extra = {'popupops.py': 'thumbnailops.py', 'contextmenus.py': 'logdeleteops.py', 'settings_dialog.py': 'settings_pages.py'}.get(file)
    return text + ((SRC / _extra).read_text(encoding="utf-8") if _extra else "")


def test_settings_page_wiring():
    text = _source("settings_dialog.py")
    assert '"色・フォント"' in text
    assert "QFontDialog.getFont" in text
    assert "QColorDialog.getColor" in text
    assert "既定に戻す" in text
    assert "すべて" in text
    assert "プレビュー" in text
    # apply_to で保存される
    assert "settings.area_styles = sanitize_area_styles" in text
    # tabInserted/tabRemoved へ connect していない
    assert "tabInserted.connect" not in text
    assert "tabRemoved.connect" not in text


def test_apply_wiring():
    app = _source("app.py")
    # 起動時と設定保存時の両方で即反映
    assert app.count("self.apply_area_styles()") >= 2
    # スレビュー背景上書きとヒント優先
    assert "thread_view_background" in _source("threadops.py")
    viewops = _source("viewops.py")
    assert "def apply_area_styles" in viewops
    # 既存文字サイズを基準にしてから上書きする
    method = viewops[viewops.index("def apply_area_styles"):]
    assert method.index("self.apply_font_sizes()") < \
        method.index('"tree"')
    # 書き込み欄はダイアログ生成時、メモ欄は共通編集
    # ウィジェット生成時と設定保存時に当てる
    assert '"write"' in _source("write_dialog.py")
    assert '"memo"' in _source("draft_editor.py")


def test_areas_cover_required():
    keys = [key for key, _label, _preview in AREAS]
    for required in ("tree", "list", "extract", "thread_view",
                     "thread_title", "write", "memo", "hint", "other"):
        assert required in keys
    # colors.py は QtWidgets に依存しない（純粋ロジック）
    tree = ast.parse(_source("colors.py"))
    imports = [n.names[0].name for n in ast.walk(tree)
               if isinstance(n, ast.Import)]
    assert not any("PySide6" in name for name in imports)


def test_list_row_and_gridline_sanitize():
    out = sanitize_area_styles({
        "list": {"row_odd_background": "#FFFFFF",
                 "row_even_background": "#E8F0FE",
                 "gridline_color": "#999999"},
        "tree": {"row_even_background": "#000000",
                 "gridline_color": "#000000",
                 "background": "#002020"},
        "hint": {"gridline_color": "evil;}"},
    })
    assert out["list"]["row_odd_background"] == "#ffffff"
    assert out["list"]["row_even_background"] == "#e8f0fe"
    assert out["list"]["gridline_color"] == "#999999"
    # スレ一覧以外へは持ち込まない
    assert out["tree"]["row_even_background"] == ""
    assert out["tree"]["gridline_color"] == ""
    assert "hint" not in out  # 壊れた色は落ちて未指定に戻る


def test_row_background_visible_parity():
    style = area_style({"list": {
        "row_odd_background": "#ffffff",
        "row_even_background": "#e8f0fe"}}, "list")
    # 表示順 1・3・5行目が奇数行、2・4行目が偶数行
    assert [row_background(style, i) for i in range(5)] == [
        "#ffffff", "#e8f0fe", "#ffffff", "#e8f0fe", "#ffffff"]
    # 奇数行未指定なら従来の背景色が奇数行になる
    legacy = area_style({"list": {"background": "#002020"}}, "list")
    assert list_row_colors(legacy) == ("#002020", "", "")
    # 全て未指定なら空（テーマの偶奇色分けに任せる）
    assert row_background(area_style({}, "list"), 0) == ""
    assert row_background(area_style({}, "list"), 1) == ""


def test_thread_table_qss():
    # 未指定なら空（テーマ任せで現行の見た目を保つ）
    assert thread_table_qss(area_style({}, "list")) == ""
    style = area_style({"list": {
        "row_odd_background": "#ffffff",
        "row_even_background": "#e8f0fe",
        "gridline_color": "#999999",
        "font_color": "#111111",
        "font_family": "MS PGothic",
        "font_size": 16}}, "list")
    qss = thread_table_qss(style, "light")
    assert "background-color:#ffffff" in qss
    assert "alternate-background-color:#e8f0fe" in qss
    assert "gridline-color:#999999" in qss
    # ::item に背景・文字色・フォントを入れない（偶奇・選択に加え
    # 勢い着色等のセル前景と太字を潰さない）。通常文字色は
    # パレット、フォントは setFont 側で当てる
    assert "QTableWidget::item{" not in qss
    assert "color:#111111" not in qss
    assert "font-family" not in qss
    assert list_text_color(style, "light") == "#111111"
    # 文字色・フォントだけの指定では QSS は空でも、パレット／
    # setFont 側で効く（apply_thread_table_style）
    font_only = area_style({"list": {"font_color": "#222222",
                                     "font_size": 16}}, "list")
    assert thread_table_qss(font_only, "light") == ""
    assert list_text_color(font_only, "dark") == "#222222"
    # 未指定・壊れた文字色はテーマ既定（前回の指定色を残さない）
    assert list_text_color(area_style({}, "list"), "light") == "#1c1e21"
    assert list_text_color(area_style({}, "list"), "dark") == "#e6e8eb"
    assert list_text_color({"font_color": "red"}, "light") == "#1c1e21"
    colors_src = _source("colors.py")
    assert "QPalette.ColorRole.Text" in colors_src
    assert "list_text_color(style, theme)" in colors_src
    # 選択行はテーマ色で明示（ライト/ダークで切り替わる）
    assert "QTableWidget::item:selected," in qss
    assert "background:#e3ebfd" in qss
    assert "background:#2c3a57" in thread_table_qss(style, "dark")


def test_list_row_colors_roundtrip(tmp_path):
    settings = Settings()
    settings.area_styles = {"list": {
        "row_odd_background": "#ffffff",
        "row_even_background": "#e8f0fe",
        "gridline_color": "#999999"}}
    path = tmp_path / "config.json"
    settings.save(path)
    loaded = Settings.load(path)
    assert loaded.area_styles["list"]["row_even_background"] == "#e8f0fe"
    assert loaded.area_styles["list"]["gridline_color"] == "#999999"


def test_thread_table_row_color_wiring():
    settings = _source("settings_dialog.py")
    assert "奇数行の背景色" in settings
    assert "偶数行の背景色" in settings
    assert "縦線（グリッド線）の色" in settings
    assert "行色・縦線・選択・絞り込みを既定に戻す" in settings
    boardops = _source("boardops.py")
    assert "def _refresh_thread_row_colors" in boardops
    # 絞り込み・再読み込みの後に表示順で当て直す
    assert boardops.count("_refresh_thread_row_colors") >= 3
    # 隠れた行はモデル行として存在せず、偶奇は表示行番号基準
    threadlist = _source("threadlist.py")
    assert "index.row() % 2" in threadlist
    app = _source("app.py")
    assert "self.thread_table.setShowGrid(True)" in app
    # Sキーソート後も当て直す
    inputops = _source("inputops.py")
    skey = inputops[inputops.index("sortItems(1, order)"):]
    assert "_refresh_thread_row_colors" in skey[:200]
    viewops = _source("viewops.py")
    assert "apply_thread_table_style" in viewops
    # テーマ既定のグリッド線は透明でない（縦線が消えない）
    theme = _source("theme.py")
    assert "gridline-color: transparent" not in theme
    assert theme.count("gridline-color:") == 2


def test_row_color_refresh_keeps_filter_highlight():
    boardops = _source("boardops.py")
    body = boardops[boardops.index("def _refresh_thread_row_colors"):]
    body = body[:body.index("def _filter_thread_list")]
    # query省略時は絞り込み欄の現在値を使う。テーマ切替・設定保存・
    # Sキーから呼んでも一致ハイライトだけ消えない
    assert "query: str | None = None" in body
    assert "search.currentText()" in body
    # 行色材料は仮想化モデルへ渡し、表示行だけ描画時に作る
    assert "thread_model.set_row_style(" in body
    assert "viewport().update()" in body
    threadlist = _source("threadlist.py")
    # ハイライトは設定色（未指定はテーマ既定）
    assert "list_filter_match_colors" in threadlist
    assert "QBrush(QColor(filter_bg))" in threadlist
    assert "QBrush(QColor(filter_fg))" in threadlist
    # 新着列のアクセント色・勢い着色以外は前景を返さず
    # テーマ／設定色へ
    assert "record.fetched_unread and col == 4" in threadlist
    assert "return self._unread_fg" in threadlist
    assert "col == COL_MOMENTUM and self._momentum_hot(record)" \
        in threadlist


def test_list_selected_and_filter_colors_sanitize():
    out = sanitize_area_styles({
        "list": {"selected_background": "#112233",
                 "selected_color": "#FFFFFF",
                 "filter_match_background": "#FFE58A",
                 "filter_match_color": "evil"},
        "tree": {"selected_background": "#000000",
                 "filter_match_color": "#000000",
                 "background": "#002020"},
    })
    assert out["list"]["selected_background"] == "#112233"
    assert out["list"]["selected_color"] == "#ffffff"
    assert out["list"]["filter_match_background"] == "#ffe58a"
    # 壊れた色は未指定（テーマ既定）へ
    assert out["list"]["filter_match_color"] == ""
    # スレ一覧以外へは持ち込まない
    assert out["tree"]["selected_background"] == ""
    assert out["tree"]["filter_match_color"] == ""


def test_list_selected_and_filter_color_resolution():
    empty = area_style({}, "list")
    # 未指定はテーマ既定（ダークでも読める組）
    assert list_selected_colors(empty, "light") == ("#e3ebfd", "#1c1e21")
    assert list_selected_colors(empty, "dark") == ("#2c3a57", "#ffffff")
    assert list_filter_match_colors(empty, "light") == \
        ("#ffe58a", "#1c1e21")
    assert list_filter_match_colors(empty, "dark") == \
        ("#ffe58a", "#1c1e21")
    # 背景だけ指定したら読める文字色を自動で選ぶ
    dark_bg = area_style({"list": {"selected_background": "#123456",
                                   "filter_match_background": "#123456"}},
                         "list")
    assert list_selected_colors(dark_bg, "light") == ("#123456", "#ffffff")
    assert list_filter_match_colors(dark_bg, "light") == \
        ("#123456", "#ffffff")
    light_bg = area_style(
        {"list": {"selected_background": "#eeeeee"}}, "list")
    assert list_selected_colors(light_bg, "dark") == \
        ("#eeeeee", "#1c1e21")
    # 文字だけ指定したら背景はテーマ既定
    fg_only = area_style({"list": {"selected_color": "#ff0000",
                                   "filter_match_color": "#00aa00"}},
                         "list")
    assert list_selected_colors(fg_only, "dark") == ("#2c3a57", "#ff0000")
    assert list_filter_match_colors(fg_only, "dark") == \
        ("#ffe58a", "#00aa00")


def test_thread_table_qss_selected_custom():
    # 選択色だけ指定しても QSS が出て、非フォーカスでも同じ色
    style = area_style({"list": {"selected_background": "#123456",
                                 "selected_color": "#ffffff"}}, "list")
    qss = thread_table_qss(style, "light")
    assert "selection-background-color:#123456" in qss
    assert "selection-color:#ffffff" in qss
    assert "QTableWidget::item:selected," in qss
    assert "QTableWidget::item:selected:!active," in qss
    assert "QTableWidget::item:selected:disabled," in qss
    assert "QTableView::item:selected:disabled{" in qss
    assert "background:#123456;color:#ffffff" in qss
    # 絞り込み一致色だけの指定では選択 QSS は出さない
    # （一致色はセル背景側で当てる。テーマ既定の選択色のまま）
    filter_only = area_style(
        {"list": {"filter_match_background": "#00ff00"}}, "list")
    assert thread_table_qss(filter_only, "light") == ""
    # 行色指定時は選択色（テーマ既定）も明示される
    row_style = area_style(
        {"list": {"row_even_background": "#e8f0fe"}}, "list")
    qss = thread_table_qss(row_style, "dark")
    assert "QTableWidget::item:selected:!active," in qss
    assert "background:#2c3a57;color:#ffffff" in qss


def test_selected_filter_colors_roundtrip_and_wiring(tmp_path):
    settings = Settings()
    settings.area_styles = {"list": {
        "selected_background": "#123456", "selected_color": "#ffffff",
        "filter_match_background": "#00ff00",
        "filter_match_color": "#111111"}}
    path = tmp_path / "config.json"
    settings.save(path)
    loaded = Settings.load(path)
    assert loaded.area_styles["list"]["selected_background"] == "#123456"
    assert loaded.area_styles["list"]["filter_match_color"] == "#111111"
    # 設定画面に4項目とプレビュー・既定に戻すがある
    dialog = _source("settings_dialog.py")
    for label in ("選択行の背景色", "選択行の文字色",
                  "絞り込み一致の背景色", "絞り込み一致の文字色"):
        assert label in dialog
    assert "preview_table.selectRow(3)" in dialog
    assert "apply_thread_table_style(" in dialog
    # 選択色はパレット（Active/Inactive）でも当てて非フォーカス
    # でも見えるようにし、未指定へ戻したらテーマ既定を当て直す
    colors = _source("colors.py")
    assert "QPalette.ColorGroup.Inactive" in colors
    assert "QPalette.ColorRole.Highlight" in colors
    assert "HighlightedText" in colors


def test_item_view_qss_keeps_selection_visible():
    # 板一覧・お気に入り・検索結果・下書き一覧で領域背景を
    # ::item へ当てても、選択ハイライトが潰れないよう
    # テーマ既定の選択色を後ろへ足す
    style = area_style({"tree": {"background": "#002020",
                                 "font_color": "#00ff00"}}, "tree")
    qss = widget_qss("QTreeWidget", style, ("QTreeWidget::item",),
                     theme="dark")
    assert "QTreeWidget::item:selected" in qss
    assert "background:#2c3a57;color:#ffffff" in qss
    assert qss.index("::item:selected") > qss.index("background-color:#002020")
    qss = widget_qss("QListWidget", style, ("QListWidget::item",),
                     theme="light")
    assert "background:#e3ebfd;color:#1c1e21" in qss
    # ::item を使わない領域・フォントだけの指定では足さない
    assert "::item:selected" not in widget_qss(
        "QPlainTextEdit", style)
    font_only = area_style({"tree": {"font_size": 14}}, "tree")
    assert "::item:selected" not in widget_qss(
        "QTreeWidget", font_only, ("QTreeWidget::item",))
    # 適用側は現在のテーマを渡す（テーマ切替で選択色も追随）
    viewops = _source("viewops.py")
    assert "theme=self.settings.theme" in viewops
    # 下書き一覧（共通編集）と検索結果の両方にテーマを渡す
    # （検索ダイアログは開き直し時に当て直すため保持した
    # 現在テーマを渡す）
    dialogs = (_source("dialogs.py") + _source("draft_editor.py")
               + _source("search_dialog.py"))
    assert dialogs.count('theme=getattr(settings, "theme", "light")') >= 1
    assert "theme=self._extract_theme" in _source("search_dialog.py")


def test_settings_preview_follows_selected_theme():
    dialog = _source("settings_dialog.py")
    # テーマを画面で変えたら選択・絞り込み一致・タブ色の
    # プレビューも新しいテーマ既定で見せる（保存後に変わらない）
    assert "def _selected_theme" in dialog
    assert "theme_combo.currentIndexChanged.connect" in dialog
    assert "table_theme_defaults(self._selected_theme())" in dialog
    assert "preview_table, style, self._selected_theme())" in dialog
    assert "_refresh_tab_color_preview" in dialog
    # プレビュー表は編集不可
    assert "preview_table.setEditTriggers" in dialog
    assert "NoEditTriggers" in dialog
    # 無効状態でも選択色が残るようパレットは Disabled も当てる
    assert "QPalette.ColorGroup.Disabled" in _source("colors.py")


def test_unread_sync_refreshes_row_colors_without_unread_first():
    # 新着上位オフでも、既読が進んだ行の太字・アクセント色・
    # 絞り込み一致色は当て直す（読み終わった行が太字で残らない）
    boardops = _source("boardops.py")
    body = boardops[boardops.index("def _sync_thread_list_row"):]
    body = body[:body.index("def _fill_thread_table")]
    off_branch = body[body.index(
        'if not getattr(self.settings, "unread_first", False):'):]
    assert "_refresh_thread_row_colors()" in off_branch[:400]


def test_resolved_row_background_and_auto_foreground():
    from openjane.colors import (list_filter_match_colors,
                                 list_selected_colors,
                                 resolved_row_background)
    # 片方だけ指定でも未指定パリティはテーマ既定で確定し、
    # 表示順の縞が物理行基準の alternate に崩されない
    even_only = area_style(
        {"list": {"row_even_background": "#eeeeee"}}, "list")
    assert resolved_row_background(even_only, 0, "light") == "#ffffff"
    assert resolved_row_background(even_only, 1, "light") == "#eeeeee"
    assert resolved_row_background(even_only, 2, "dark") == "#1f2126"
    assert resolved_row_background({}, 1, "dark") == "#23262c"
    threadlist = _source("threadlist.py")
    assert "resolved_row_background(" in threadlist
    assert "setAlternatingRowColors(False)" in _source("colors.py")
    # 背景だけ指定時の中間色はコントラスト比で暗色を選ぶ
    style = area_style(
        {"list": {"selected_background": "#999999",
                  "filter_match_background": "#4caf50"}}, "list")
    assert list_selected_colors(style, "light") == \
        ("#999999", "#1c1e21")
    assert list_filter_match_colors(style, "light") == \
        ("#4caf50", "#1c1e21")
    dark = area_style(
        {"list": {"selected_background": "#123456"}}, "list")
    assert list_selected_colors(dark, "light")[1] == "#ffffff"


def test_preview_labels_selection_and_dialog_initial():
    dialog = _source("settings_dialog.py")
    # ラベルと表示順パリティが一致し、選択は4行目に固定
    assert 'preview_labels = ["奇数行", "偶数行", "絞り込み一致", "選択行"]' \
        in dialog
    assert "if r == 2 and c == 1:" in dialog
    assert "_keep_preview_selection" in dialog
    assert "itemSelectionChanged.connect" in dialog
    # 色ダイアログ初期値は実効色（開いてそのままOKで変わらない）
    assert "list_selected_colors(style, theme)[1]" in dialog
    assert "list_filter_match_colors(style, theme)[1]" in dialog
    # テーマ変更で領域プレビューも再描画、プレビュー表の
    # フォント残留・見出し・グリッド線も選択中テーマへ追随
    assert "_refresh_area_previews" in dialog
    assert "preview_table.setFont(self.font())" in dialog
    assert "apply_header_style" in dialog
    # ログ検索結果（スレビュー形式）へ抽出領域の文字色を当てる
    dialogs = _source("search_dialog.py")
    assert "_extract_font_color" in dialogs
    assert "color:#1c1e21" in _source("searchhits.py")
