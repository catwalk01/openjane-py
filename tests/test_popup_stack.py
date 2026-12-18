"""重ねポップアップ（Jane式）の段管理と配線検査。"""

from pathlib import Path

from openjane.popup_chain import (MAX_POPUP_DEPTH,
                                  deepest_level_at,
                                  internal_res_number,
                                  is_image_popup_url, levels_to_close,
                                  popup_ancestor_allows,
                                  popup_chain_allows,
                                  popup_key_identity)

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"


def _src(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8")


def test_depth_limit_and_cycle_prevention():
    assert MAX_POPUP_DEPTH == 5
    # 1段目から子を重ねていける
    assert popup_chain_allows([], "a", 0)
    assert popup_chain_allows(["a"], "b", 1)
    assert popup_chain_allows(["a", "b"], "c", 2)
    # 祖先と同じ対象は循環なので開かない（ID→同じID等）
    assert not popup_chain_allows(["a", "b"], "a", 2)
    assert not popup_chain_allows(["a"], "a", 1)
    # 同じ段に同じものが開いていれば作り直さない
    assert not popup_chain_allows(["a", "b"], "b", 1)
    # 段数上限
    assert not popup_chain_allows(
        ["a", "b", "c", "d", "e"], "f", MAX_POPUP_DEPTH)
    # 親を差し替える場合は祖先だけ見る
    assert popup_chain_allows(["a", "b", "c"], "b", 1) is False
    assert popup_chain_allows(["a", "b", "c"], "x", 1)


def test_close_levels_follow_cursor():
    geos = [(0, 0, 300, 200), (100, 50, 300, 200),
            (200, 100, 300, 200)]
    # 子の中に居れば何も閉じない
    assert deepest_level_at(geos, (250, 150)) == 2
    assert levels_to_close(geos, (250, 150)) == 3
    # 親へ戻れば子だけ閉じる
    assert levels_to_close(geos, (50, 50)) == 1
    assert levels_to_close(geos, (150, 75)) == 2
    # どこにも無ければ全段閉じる
    assert levels_to_close(geos, (900, 900)) == 0
    # 非表示段は数えない
    assert levels_to_close([geos[0], None, geos[2]],
                           (250, 150)) == 3


def test_popup_widget_is_hoverable():
    widget = _src("popup_widget.py")
    # ToolTip窓はマウスを受け取れないので Tool+フレームレス
    assert "Qt.WindowType.Tool" in widget
    assert "FramelessWindowHint" in widget
    assert "WA_ShowWithoutActivating" in widget
    assert "setMouseTracking(True)" in widget
    assert "LinksAccessibleByMouse" in widget
    assert "def enterEvent" in widget
    assert "def leaveEvent" in widget
    app = _src("app.py")
    assert "self.popup = HoverPopupLabel(self)" in app
    assert "self.image_popup = HoverPopupLabel(self)" in app


def test_popupops_stack_wiring():
    ops = _src("popupops.py")
    # ポップアップ内のリンクホバーで子段を開く
    assert "widget.linkHovered.connect" in ops
    assert "widget.linkActivated.connect" in ops
    assert "def _popup_link_hovered" in ops
    assert "self._hover_link(thread, url_text, level + 1)" in ops
    # 段数・循環の判定を通す（レス数・表記違いを正規化）
    assert "popup_ancestor_allows(chain_keys, key, level)" in ops
    assert "level >= MAX_POPUP_DEPTH" in ops
    # 閉じる判定は猶予＋カーソル位置（途中で閉じない）
    assert "POPUP_CLOSE_GRACE_MS" in ops
    assert "levels_to_close(geometries" in ops
    # NGは子段でも伏せる（同じ描画経路を使う）
    assert ops.count("あぼーん") >= 3
    assert "is_ng=self.ng_filter.matches" in ops
    # 画像・動画も段対応（YouTubeはサムネイル、再生しない）
    assert "def show_image_popup(self, url: str, level: int = 0" in ops
    assert "youtube_thumbnail_url(video_id)" in ops
    assert "click_url=url_text" in ops
    # クリック既存挙動: ジャンプ/画像/動画/外部/URLExec
    assert 'self.on_res_key(f"jump:{number}"' in ops
    assert "self.open_image_viewer(url_text)" in ops
    assert "self.open_video_player(url_text)" in ops
    assert "self.commands.run_url_exec(url_text)" in ops
    assert "self.open_external(url_text)" in ops
    # NG登録時は全段閉じる
    menus = _src("contextmenus.py")
    assert '"close_popups"' in menus
    # 表示中の全段（画像段含む）にもフォントを当て収め直す
    viewops = _src("viewops.py")
    assert "_refit_popup_widget" in viewops
    assert "set_widget_font(entry[\"widget\"]" in viewops


def test_cycle_identity_ignores_res_count_and_notation():
    # スレ更新でレス数が変わっても同じIDを重ね直せない
    parent = (1, "id:abcd1234", 100)
    assert not popup_ancestor_allows(
        [parent], (1, "id:abcd1234", 101), 1)
    # 数字キー表示とアンカー表示は同じ対象
    assert popup_key_identity((1, "reskey:42", 100)) == \
        popup_key_identity((1, "#res42", 101))
    assert not popup_ancestor_allows(
        [(1, "reskey:42", 100)], (1, "#res42", 100), 1)
    # 同じ段の差し替え（更新後の作り直し）は止めない
    assert popup_ancestor_allows(
        [(1, "id:abcd1234", 100)], (1, "id:abcd1234", 101), 0)
    # 別スレの同じIDは循環ではない
    assert popup_ancestor_allows(
        [parent], (2, "id:abcd1234", 100), 1)


def test_internal_res_and_image_url_detection():
    assert internal_res_number("#res42") == 42
    # 外部URLの断片をスレ内アンカーと誤認しない
    assert internal_res_number(
        "https://example.com/page#res42") is None
    assert internal_res_number("#research") is None
    assert internal_res_number("mailto:a@example.com") is None
    exts = (".jpg", ".png")
    assert is_image_popup_url("https://x/a.jpg?size=1#frag", exts)
    assert is_image_popup_url("https://x/a.JPG", exts)
    assert not is_image_popup_url("https://x/page?f=a.jpg", exts)


def test_popup_adjacent_wiring():
    ops = _src("popupops.py")
    # ReplaceStr を本表示と揃える（伏せた語・URLを漏らさない）
    assert "def _popup_body_html" in ops
    assert "embed_images=False" in ops
    assert "body_html_of=self._popup_body_html" in ops
    # タブ切替・閉じる・再描画・ダイアログで残留しない
    threadops = _src("threadops.py")
    assert "_close_popups_for_thread" in threadops
    assert threadops.count('"close_popups"') >= 2
    app = _src("app.py")
    assert app.count("self.close_popups()") >= 2
    windowops = _src("windowops.py")
    assert "_close_popups_for_layout" in windowops
    # 閉じたタブへのジャンプは別スレへフォールバックしない
    assert "対象スレのタブが閉じているため" in ops
    # 最大段・循環クリックは理由を出す
    assert "同じ対象のポップアップは重ねられません" in ops
    # ポップアップ内右クリックでNGメニュー、Escで閉じる
    widget = _src("popup_widget.py")
    assert "def contextMenuEvent" in widget
    assert "def _popup_context_menu" in ops
    dialogs = _src("dialogs.py")
    assert "Key_Escape" in dialogs
    assert "view.on_escape = self.close_popups" in threadops
    # 画像の世代照合・失敗表示
    assert '"generation": generation' in ops
    assert "def _on_popup_image_error" in ops
