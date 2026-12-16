"""新着チェックでスレビューの表示位置が戻らないことの回帰テスト。

GUIはこのVMで起動できない（libEGLなし）ため、位置計算は
純粋ロジック（scroll_anchor）で、配線はソース検査で確認する。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"
sys.path.insert(0, str(ROOT / "src"))

from openjane.scroll_anchor import (  # noqa: E402
    ScrollAnchor, pick_scroll_anchor, resolve_scroll_anchor)


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def test_pick_anchor_is_top_visible_res():
    positions = [(1, 0.0), (2, 100.0), (3, 250.0), (4, 400.0)]
    anchor = pick_scroll_anchor(positions, 280)
    assert anchor.number == 3
    assert anchor.offset == 30
    # レス先頭ちょうど・先頭より上・末尾より下
    assert pick_scroll_anchor(positions, 250).number == 3
    top = pick_scroll_anchor(positions, 0)
    assert (top.number, top.offset) == (1, 0)
    assert pick_scroll_anchor(positions, 9999).number == 4
    # アンカーが無いスキンではピクセルだけ覚える
    empty = pick_scroll_anchor([], 123)
    assert empty.number is None and empty.pixel == 123


def test_resolve_anchor_survives_height_change():
    # 新着追加・画像挿入で上側の高さが増えても同じレスへ戻る
    before = [(1, 0.0), (2, 100.0), (3, 250.0)]
    anchor = pick_scroll_anchor(before, 280)
    after = [(1, 0.0), (2, 300.0), (3, 650.0), (4, 800.0)]
    assert resolve_scroll_anchor(after, anchor, 1000) == 680
    # 新着が無く高さが変わらなければ位置は動かない
    assert resolve_scroll_anchor(before, anchor, 1000) == 280
    # スクロール範囲内に収める
    assert resolve_scroll_anchor(after, anchor, 500) == 500
    assert resolve_scroll_anchor(after, ScrollAnchor(1, -10, 0),
                                  1000) == 0


def test_resolve_anchor_when_res_hidden():
    # 抽出・折りたたみ・NGで覚えたレスが消えたら次の番号を基準に
    anchor = ScrollAnchor(3, 30, 280)
    assert resolve_scroll_anchor(
        [(1, 0.0), (2, 100.0), (4, 400.0)], anchor, 1000) == 430
    # 次が無ければ前の番号
    assert resolve_scroll_anchor(
        [(1, 0.0), (2, 100.0)], anchor, 1000) == 130
    # アンカー自体が取れていない場合はピクセル値（範囲内）
    assert resolve_scroll_anchor(
        [], ScrollAnchor(None, 0, 123), 1000) == 123
    assert resolve_scroll_anchor(
        [], ScrollAnchor(None, 0, 123), 50) == 50


def test_render_preserves_position_by_res_anchor():
    threadops = _src("threadops.py")
    render = threadops[threadops.index("def render_thread_tab"):]
    capture = render.index("view.capture_scroll_anchor()")
    set_html = render.index("view.setHtml(html)")
    restore = render.index("view.restore_scroll_anchor(scroll_anchor)")
    assert capture < set_html < restore
    # ピクセル値をそのまま戻す旧方式は残っていない
    assert "bar.setValue(scroll_pos)" not in threadops


def test_thumbnail_insert_preserves_position():
    popupops = _src("popupops.py")
    show = popupops[popupops.index("def show(pixmap)"):]
    show = show[:show.index("if result.status != 200:")]
    capture = show.index("view.capture_scroll_anchor()")
    add = show.index("addResource(")
    restore = show.index("view.restore_scroll_anchor(anchor)")
    assert capture < add < restore


def test_restore_forces_layout_and_reapplies():
    dialogs = _src("dialogs.py")
    view = dialogs[dialogs.index("class ThreadView"):]
    # レイアウト確定前に戻すと最大値に切り詰められるため確定させる
    assert "documentLayout().documentSize()" in view
    assert "anchorNames()" in view
    # 表示直後・非表示タブ表示時にも当て直す
    assert "_apply_pending_scroll_anchor" in view
    assert "def showEvent" in view
    # 新着なし（304）は再描画しないので位置も動かない
    threadops = _src("threadops.py")
    check = threadops[threadops.index("def check_new_only"):]
    check = check[:check.index("def on_dat")]
    assert 'result.status == 304 and old' in check
    assert "render_thread_tab" not in check
