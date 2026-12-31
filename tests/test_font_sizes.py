"""文字サイズ設定まわりの回帰テスト（Qt 不要の静的チェック）。

- ThreadView.__init__ の初期化（右クリック/ジェスチャ/ホバー/
  anchorClicked 接続）が wheelEvent の中に入り込んでいないこと
  （2026-12-14: Ctrl+ホイール追加時に混入し、スクロールするまで
  リンクが効かず、スクロール後は配線が初期値に戻っていた）
- テーマ QSS の * に font-size を書かないこと
  （各ウィジェットの setFont を上書きして文字サイズ設定が効かない）
- 起動時の apply_font_sizes が restore_session に紐付いていないこと
"""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "src" / "openjane"


def _method_source(file: str, cls: str, name: str) -> str:
    text = (ROOT / file).read_text(encoding="utf-8")
    tree = ast.parse(text)
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == cls:
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name == name:
                    return ast.get_source_segment(text, item) or ""
    raise AssertionError(f"{cls}.{name} not found in {file}")


def test_threadview_init_not_inside_wheel_event():
    init = _method_source("dialogs.py", "ThreadView", "__init__")
    wheel = _method_source("dialogs.py", "ThreadView", "wheelEvent")
    for marker in ("anchorClicked.connect", "self._gesture_points",
                   "self._digit_buffer", "self.on_context_menu",
                   "self.on_gesture", "self.on_hover"):
        assert marker in init, marker
        assert marker not in wheel, marker
    assert "on_font_size" in wheel


def test_theme_qss_has_no_universal_font_size():
    text = (ROOT / "theme.py").read_text(encoding="utf-8")
    assert "font-size" not in text
    # font-family も QSS に書くと setFont（板一覧・スレ一覧等の
    # 文字サイズ/種類設定）が上書きされて効かなくなる。
    # 既定の種類はアプリフォントで与える
    assert "font-family" not in text.split('"""', 2)[-1]


def test_font_application_wiring():
    viewops = (ROOT / "viewops.py").read_text(encoding="utf-8")
    # アプリフォントで既定の種類・サイズを与える
    assert "setFamilies" in viewops
    # アイテムビューは viewport へもフォントを当てる
    assert "viewport().setFont" in viewops
    colors = (ROOT / "colors.py").read_text(encoding="utf-8")
    assert "def set_widget_font" in colors
    # viewport・コンボ入力欄/一覧へも当てる
    assert '"viewport", "lineEdit", "view"' in colors
    # スレビューは注入CSS＋文書既定フォントの両方で当てる
    threadops = (ROOT / "threadops.py").read_text(encoding="utf-8")
    assert "thread_font_style_block" in threadops
    assert "view.set_thread_font" in threadops
    # 既定15pxでも注入する（!=15 のときだけ、に戻さない）
    assert "font_size != 15" not in threadops
    dialogs = (ROOT / "dialogs.py").read_text(encoding="utf-8")
    assert "def set_thread_font" in dialogs
    assert "setDefaultFont" in dialogs


def test_apply_font_sizes_not_gated_by_restore_session():
    init = _method_source("app.py", "MainWindow", "__init__")
    assert "self.apply_font_sizes()" in init
    assert "if self.settings.restore_session:\n            self.apply_font_sizes()" not in init


# --- 隣接経路の自己点検（2026-12-16）で見つけた漏れの回帰テスト ---

import sys as _sys
from pathlib import Path as _Path

_sys.path.insert(0, str(_Path(__file__).resolve().parent.parent / "src"))


def test_config_font_sizes_sanitized(tmp_path):
    # 手編集で 0・巨大値・文字列になっても起動時に落ちない範囲へ
    from openjane.config import Settings
    path = tmp_path / "config.json"
    path.write_text(
        '{"font_size": 0, "font_size_board": 9999,'
        ' "font_size_list": "big", "font_size_board_tab": -3,'
        ' "font_size_thread_tab": true}', encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.font_size == 8
    assert loaded.font_size_board == 32
    assert loaded.font_size_list == 13
    assert loaded.font_size_board_tab == 8
    assert loaded.font_size_thread_tab == 13


def test_thread_view_font_broken_values():
    from openjane.colors import (sanitize_area_styles,
                                 thread_font_style_block,
                                 thread_view_font)
    # 基準サイズが文字列等でも落ちず既定へ寄る
    assert thread_view_font({}, "big") == ("", 15)
    assert thread_view_font({}, None) == ("", 15)
    assert "font-size:15px" in thread_font_style_block("", "big")
    # フォント名の改行は QSS を壊すので除去される
    out = sanitize_area_styles(
        {"tree": {"font_family": "MS\nPGothic\r"}})
    assert out["tree"]["font_family"] == "MSPGothic"
    assert "\n" not in thread_font_style_block("A\nB", 15)


def test_strip_skin_font_attrs():
    from openjane.colors import strip_skin_font_attrs
    html = '<font face="MS PGothic" size=2 color="#ff0000">x</font>'
    # 設定フォント優先: face/size だけ外れ color は残る
    assert strip_skin_font_attrs(
        html, strip_family=True, strip_size=True) == \
        '<font color="#ff0000">x</font>'
    # 種類未指定ならスキンの face は残す
    assert 'face="MS PGothic"' in strip_skin_font_attrs(
        html, strip_family=False, strip_size=True)
    assert strip_skin_font_attrs(
        html, strip_family=False, strip_size=False) == html


def test_ctrl_wheel_bound_to_source_thread():
    # 分離・分割の非アクティブ側で操作しても操作元が再描画される
    for file in ("threadops.py", "contextmenus.py"):
        text = (ROOT / file).read_text(encoding="utf-8")
        assert "change_thread_font(delta, thread=t)" in text, file
        assert "view.on_font_size = self.change_thread_font" \
            not in text, file
    viewops = (ROOT / "viewops.py").read_text(encoding="utf-8")
    # 実効サイズから増減（領域60pxから表示設定値へ跳ばない）
    assert "effective + delta" in viewops
    # 表示中は即再描画、非表示は切替時再描画の印
    assert "_font_rerender_pending" in viewops
    threadops = (ROOT / "threadops.py").read_text(encoding="utf-8")
    assert "_font_rerender_pending" in threadops


def test_tab_bar_qss_merges_tab_size_and_area():
    viewops = (ROOT / "viewops.py").read_text(encoding="utf-8")
    assert "def _tab_bar_qss" in viewops
    # apply_tab_size と apply_area_styles の両方が合成QSSを使う
    assert viewops.count("_tab_bar_qss(") >= 4
    # 分割ビュー生成直後に領域フォントを当て直す
    windowops = (ROOT / "windowops.py").read_text(encoding="utf-8")
    split = windowops[windowops.index("def split_view"):]
    split = split[:split.index("def unsplit_view")]
    assert "self.apply_area_styles()" in split


def test_popup_and_search_dialog_font_wiring():
    popupops = ((ROOT / "popupops.py").read_text(encoding="utf-8") + (ROOT / "thumbnailops.py").read_text(encoding="utf-8"))
    assert "strip_skin_font_attrs" in popupops
    # ログ検索ダイアログにも抽出領域を当てる
    search = (ROOT / "search_dialog.py").read_text(encoding="utf-8")
    assert '"extract"' in search
    assert '"QTextBrowser"' in search
    viewops = (ROOT / "viewops.py").read_text(encoding="utf-8")
    # 画像プレビュー文字と過去ログ検索欄も管理対象
    assert '"image_popup"' in viewops
    assert '"search_edit"' in viewops


def test_notice_tabs_rerendered_on_settings():
    # 理由表示（notice のみ）タブが全タブ再描画から漏れない。
    # app.py（スキン反映）は _rerender_all_tabs 経由で同じ対象判定
    viewops = (ROOT / "viewops.py").read_text(encoding="utf-8")
    assert "thread.res_list or thread.notice" in viewops
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    reload_skin = app[app.index("def reload_skin"):]
    assert "self._rerender_all_tabs()" in reload_skin


def test_settings_spin_syncs_mirrored_area_size():
    text = ((ROOT / "settings_dialog.py").read_text(encoding="utf-8") + (ROOT / "settings_pages.py").read_text(encoding="utf-8"))
    assert "_initial_font_sizes" in text
    assert 'entry.get("font_size") == initial' in text


def test_board_tab_height_follows_effective_font():
    # 起動時は apply_font_sizes の後に apply_tab_size が走る。
    # 固定40pxへ戻すと板タブ文字32pxが見切れる。色・フォント
    # 設定「その他」で大きくした場合も実効サイズに追随する
    from openjane.colors import board_tab_container_height
    assert board_tab_container_height(0, 32, 0) == 52
    assert board_tab_container_height(0, 13, 32) == 52
    assert board_tab_container_height(0, 13, 0) == 40
    # タブ高さの明示指定が正（文字サイズで上書きしない）
    assert board_tab_container_height(24, 32, 32) == 32
    assert board_tab_container_height("big", "big", None) == 40
    viewops = (ROOT / "viewops.py").read_text(encoding="utf-8")
    # apply_tab_size と apply_font_sizes の両方が共通計算を使う
    assert viewops.count("self._board_tabs_height()") >= 2
    assert "height + 8 if height else 40" not in viewops
    # since列幅は領域フォント適用後にも当て直す
    area = viewops[viewops.index("def apply_area_styles"):]
    assert "_widen_since_column()" in area


def test_font_pending_rendered_on_detach_and_pane_show():
    # 非表示タブを右クリックから分離、2ペインでスレビュー
    # 再表示、のどちらもタブ切替が起きず旧サイズが残っていた
    viewops = (ROOT / "viewops.py").read_text(encoding="utf-8")
    assert "def _render_font_pending" in viewops
    helper = viewops[viewops.index("def _render_font_pending"):]
    helper = helper[:helper.index("def apply_theme")]
    assert "_font_rerender_pending" in helper
    assert "view.isVisible()" in helper
    for file in ("contextmenus.py", "windowops.py"):
        text = (ROOT / file).read_text(encoding="utf-8")
        assert "_render_font_pending(thread, view)" in text, file
    windowops = (ROOT / "windowops.py").read_text(encoding="utf-8")
    # 分離とペイン再表示の2経路
    assert windowops.count("_render_font_pending(thread, view)") >= 2


def test_font_reapplied_after_qss_and_startup():
    # 「保存直後は効くのに再起動すると数字はそのままなのに
    # 反映されない」対策: QSS適用・初回表示polish・復元後生成
    # の各経路でフォントを当て直す配線があること
    colors = (ROOT / "colors.py").read_text(encoding="utf-8")
    # 領域QSS・スレ一覧QSSの後で適用前フォント基準に当て直す
    assert "_font_after_qss" in colors
    assert colors.count("_set_font_recursive(") >= 3
    viewops = (ROOT / "viewops.py").read_text(encoding="utf-8")
    # タブバーはQSSの後で実効フォント（領域＞表示サイズ）
    assert "def _apply_tab_bar_font" in viewops
    assert viewops.count("_apply_tab_bar_font(") >= 4
    assert "style[\"font_size\"] or spin" in viewops
    # 起動後（復元完了・表示直後）の当て直し
    assert "def reapply_fonts_after_startup" in viewops
    init = _method_source("app.py", "MainWindow", "__init__")
    assert init.index("_restore_session()") < \
        init.index("reapply_fonts_after_startup()")
    assert "QTimer.singleShot(0, self.reapply_fonts_after_startup)" \
        in init
    # 多段ボタンは生成時・状態色QSS後・refresh時にバーの
    # フォントへ揃える（後から作られたボタンが既定で残らない）
    tabbar = (ROOT / "tabbar.py").read_text(encoding="utf-8")
    assert tabbar.count("button.setFont(self.font())") >= 3
    # スレビューは背景色QSSの後にフォントを当て直す
    dialogs = (ROOT / "dialogs.py").read_text(encoding="utf-8")
    assert "_reapply_thread_font" in dialogs
    assert "_thread_font_size" in dialogs


def test_font_qss_order_adjacent_surfaces():
    # 起動時当て直しの隣接点検（2026-12-18）: 後から生成・表示
    # される面でも「setFont の後に setStyleSheet」だと polish で
    # 既定へ戻る経路が残るため、順序を QSS→フォントに揃える
    # レス/IDポップアップ（表示のたびに QSS を当て直す）
    popup = _method_source("popupops.py", "PopupOpsMixin",
                           "_show_popup")
    assert popup.rindex("widget.setStyleSheet(") < \
        popup.index("widget.setFont(font)")
    # フォント確定後に大きさを測る（測定が先だと切れる。
    # 測定は最大幅基準の _fit_popup_widget）
    assert popup.index("widget.setFont(font)") < \
        popup.index("self._fit_popup_widget(")
    # ログ検索結果はスレビュー形式（文字色だけ受ける）。
    # 描画は _render_results に寄せ、開き直し時の色当て直し
    # でも同じ経路で描き直す
    search = _method_source("search_dialog.py", "SearchDialog",
                            "_show_hits")
    assert "_render_results" in search
    render = _method_source("search_dialog.py", "SearchDialog",
                            "_render_results")
    assert "render_hits_html" in render
    assert "foreground=foreground" in render
    # 設定画面のスレ一覧行プレビュー（縦線・見出し色 QSS の後段）
    settings = ((ROOT / "settings_dialog.py").read_text(encoding="utf-8") + (ROOT / "settings_pages.py").read_text(encoding="utf-8"))
    preview = settings[settings.index("def refresh_row_preview"):]
    preview = preview[:preview.index("def show(field")]
    assert preview.index("effective_font = _QFont(") < \
        preview.index("preview_table.setStyleSheet(")
    # 見出しは apply_header_style 内で QSS→小さいフォントの順
    assert preview.index("apply_header_style(") < \
        preview.index("preview_table.setFont(effective_font)")
    assert "preview_table.viewport().setFont(effective_font)" \
        in preview
    # 表示中ポップアップへの領域適用は _show_popup と同じ解決
    # （ヒント未指定分はスレビューの実効フォント。アプリ既定へ
    # 戻すとテーマ切替・設定保存で表示中だけ小さくなる）
    area = _method_source("viewops.py", "ViewOpsMixin",
                          "apply_area_styles")
    assert "popup_family, popup_size = thread_view_font(" in area
    assert 'popup_family = hint["font_family"]' in area
    assert 'popup_size = hint["font_size"]' in area
    assert "set_widget_font(popup, popup_family, popup_size)" \
        in area
    # 画像プレビュー文字（読み込み中・失敗文）も文字段と同じ
    # 実効フォントで、再適用後は大きさを収め直す
    assert "set_widget_font(image_popup, popup_family, popup_size)" \
        in area
    assert "_refit_popup_widget" in area


def test_thread_view_strips_skin_font_for_settings():
    # 設定フォント指定時、スキンの <font face> が通常レスだけに
    # 残って新着レスと食い違わないよう描画時に外す配線
    threadops = (ROOT / "threadops.py").read_text(encoding="utf-8")
    assert "strip_skin_font_attrs(" in threadops
    assert "strip_family=bool(family), strip_size=True" in threadops
