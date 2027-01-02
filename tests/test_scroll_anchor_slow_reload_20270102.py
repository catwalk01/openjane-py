"""リロードが遅いときに表示位置が2番付近へ戻る件の回帰テスト。

GUIはこのVMで起動できない（libEGLなし）ため、到達判定は
純粋ロジック（scroll_anchor）で、保留を消さない配線は
ソース検査で確認する。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"
sys.path.insert(0, str(ROOT / "src"))

from openjane.scroll_anchor import (  # noqa: E402
    ScrollAnchor, desired_scroll_anchor_value,
    resolve_scroll_anchor, scroll_anchor_reached)


def _dialogs():
    return (SRC / "dialogs.py").read_text(encoding="utf-8")


def test_desired_value_is_not_clamped_by_stale_range():
    positions = [(1, 0.0), (2, 100.0), (500, 50000.0)]
    anchor = ScrollAnchor(500, 20, 50020)
    # 範囲がまだ先頭付近までしか広がっていないと2番付近へ
    # 切り詰められるが、目標自体は500番の位置のまま
    assert desired_scroll_anchor_value(positions, anchor) == 50020
    assert resolve_scroll_anchor(positions, anchor, 120) == 120


def test_reached_only_when_range_catches_up():
    # 文書は高さ51000・画面800なので範囲は本来50200まで。
    # maximum=120（2番付近）では未達＝保留を消してはいけない
    assert not scroll_anchor_reached(50020, 120, 51000, 800)
    # 範囲が広がれば到達
    assert scroll_anchor_reached(50020, 50200, 51000, 800)
    # 目標が範囲内なら到達
    assert scroll_anchor_reached(100, 120, 51000, 800)


def test_clamp_at_document_end_is_final():
    # 末尾付近のレスは目標がmaximumより先でも、範囲が文書
    # 全体まで広がり切っていれば切り詰めが最終位置
    assert scroll_anchor_reached(50500, 50200, 51000, 800)
    # 文書が画面に収まる場合も最終位置
    assert scroll_anchor_reached(500, 0, 700, 800)
    # 末尾固定（desired=None）は常に対象外
    assert scroll_anchor_reached(None, 0, 51000, 800)


def test_pending_anchor_survives_slow_range_expansion():
    dialogs = _dialogs()
    view = dialogs[dialogs.index("class ThreadView"):]
    apply_pending = view[
        view.index("def _apply_pending_scroll_anchor"):]
    apply_pending = apply_pending[
        :apply_pending.index("def _apply_scroll_anchor")]
    # 最終タイマーでも届いていなければ保留を消さず再試行する
    assert "_pending_scroll_anchor_clamped" in apply_pending
    assert "attempt < 40" in apply_pending
    assert "_pending_scroll_anchor_settle_done = True" \
        in apply_pending
    # 範囲・文書の拡大でも当て直す
    for name in ("def _on_scroll_range_changed",
                 "def _on_document_size_changed",
                 "def resizeEvent"):
        block = view[view.index(name):]
        assert "_schedule_pending_scroll_anchor_apply" in block[
            :block.index("\n    def ", 10)], name
    # 当て直し自体が到達判定を返す
    apply_anchor = view[view.index("def _apply_scroll_anchor"):]
    apply_anchor = apply_anchor[
        :apply_anchor.index("def _schedule_viewport_changed")]
    assert "scroll_anchor_reached" in apply_anchor
    assert "desired_scroll_anchor_value" in apply_anchor


def test_deliberate_move_still_cancels_retry():
    # 再試行がユーザーの意図的スクロールを引き戻さないよう、
    # 世代照合と取り消し時の印クリアが残っている
    dialogs = _dialogs()
    view = dialogs[dialogs.index("class ThreadView"):]
    apply_pending = view[
        view.index("def _apply_pending_scroll_anchor"):]
    apply_pending = apply_pending[
        :apply_pending.index("def _apply_scroll_anchor")]
    assert "_scroll_restore_generation" in apply_pending
    cancel = view[view.index("def cancel_pending_scroll_anchor"):]
    cancel = cancel[:cancel.index("def note_find_centered")]
    assert "_pending_scroll_anchor_clamped = False" in cancel
    assert "_pending_scroll_anchor_settle_done = False" in cancel
