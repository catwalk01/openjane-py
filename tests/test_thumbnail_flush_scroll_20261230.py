"""タブ復帰時にスクロールが詰まる件の回帰テスト。

サムネイルが少しずつ届くたび、文書全体の markContentsDirty
＋スクロール位置の当て直し（文書全体のレイアウト確定）が
走っていた。溜め込みを静まるまで延ばし、画像のある場所
だけ再レイアウトし、画面上端より下の画像では当て直しを
省く。GUIはlibEGLなしで起動できないため、純粋ロジックと
配線のソース検査で確認する。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from openjane.perfcache import (  # noqa: E402
    thumbnail_flush_delay_ms, thumbnail_needs_scroll_restore)


def test_flush_waits_for_quiet_but_caps_total_wait():
    # 届き始めは静まるまで待つ
    assert thumbnail_flush_delay_ms(100.0, 100.0) == 180
    assert thumbnail_flush_delay_ms(100.0, 100.3) == 180
    # 最初から600msを超えて遅らせない
    assert thumbnail_flush_delay_ms(100.0, 100.5) == 100
    assert thumbnail_flush_delay_ms(100.0, 101.0) == 0


def test_restore_skipped_only_below_viewport_top():
    assert not thumbnail_needs_scroll_restore(500.0, 400)
    assert not thumbnail_needs_scroll_restore(400.0, 400)
    assert thumbnail_needs_scroll_restore(399.0, 400)
    # 位置不明・末尾固定・当て直し保留中は従来通り当てる
    assert thumbnail_needs_scroll_restore(None, 400)
    assert thumbnail_needs_scroll_restore(
        500.0, 400, pinned_latest=True)
    assert thumbnail_needs_scroll_restore(
        500.0, 400, pending_anchor=True)


def test_flush_marks_only_image_positions():
    src = (ROOT / "src/openjane/thumbnailops.py").read_text(
        encoding="utf-8")
    flush = src[src.index("def _flush_thumbnails"):]
    flush = flush[:flush.index("def _blank_thumbnail_pixmap")]
    assert "markContentsDirty(pos, 1)" in flush
    assert "thumbnail_needs_scroll_restore" in flush
    assert "settle_delays=(0, 50, 150, 400)" in flush
    # 位置が分からない分だけ文書全体へ戻す
    assert "if positions is None:" in flush


def test_image_position_cache_cleared_on_set_html():
    src = (ROOT / "src/openjane/dialogs.py").read_text(
        encoding="utf-8")
    set_html = src[src.index("def setHtml"):]
    set_html = set_html[:set_html.index("def _reapply_thread_font")]
    assert "_image_fragment_positions = None" in set_html
