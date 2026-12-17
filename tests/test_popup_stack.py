"""重ねポップアップ（Jane式）の段管理と配線検査。"""

from pathlib import Path

from openjane.popup_chain import (MAX_POPUP_DEPTH,
                                  deepest_level_at, levels_to_close,
                                  popup_chain_allows)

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
    # 段数・循環の判定を通す
    assert "popup_chain_allows(chain_keys, key, level)" in ops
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
    # 表示中の子段にもフォントを当てる
    viewops = _src("viewops.py")
    assert 'entry.get("kind") == "text"' in viewops
