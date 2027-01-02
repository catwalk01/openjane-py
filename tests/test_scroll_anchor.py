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
    ScrollAnchor, centered_scroll_value, is_at_bottom,
    pick_scroll_anchor, resolve_scroll_anchor,
    scrollbar_range_broken)


def _src(name):
    text = (SRC / name).read_text(encoding="utf-8")
    _extra = {'popupops.py': 'thumbnailops.py', 'contextmenus.py': 'logdeleteops.py', 'settings_dialog.py': 'settings_pages.py'}.get(name)
    return text + ((SRC / _extra).read_text(encoding="utf-8") if _extra else "")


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
    # 理由表示側にも同じ配線があるため、本文側（最後の出現）で見る
    capture = render.rindex("view.capture_scroll_anchor()")
    set_html = render.index("view.setHtml(html)")
    restore = render.rindex("view.restore_scroll_anchor(")
    assert capture < set_html < restore
    # ピクセル値をそのまま戻す旧方式は残っていない
    assert "bar.setValue(scroll_pos)" not in threadops


def test_thumbnail_insert_preserves_position():
    popupops = _src("popupops.py")
    # 1枚ごとでなく、溜めてまとめて当てる側で位置を保持する
    flush = popupops[popupops.index("def _flush_thumbnails"):]
    flush = flush[:flush.index("def _thumbnail_failure_pixmap")]
    capture = flush.index("view.capture_scroll_anchor()")
    add = flush.index("addResource(")
    restore = flush.index("view.restore_scroll_anchor(")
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
    assert 'result.status == 304 and _old' in check
    assert "render_thread_tab" not in check


def test_duplicate_anchor_and_fallback_offset_cap():
    # <NUMBER/> が複数回出るスキンでは最初の出現を基準にする
    positions = [(1, 0.0), (2, 100.0), (2, 180.0), (3, 300.0)]
    anchor = pick_scroll_anchor(positions, 150)
    assert (anchor.number, anchor.offset) == (2, 50)
    assert resolve_scroll_anchor(positions, anchor, 1000) == 150
    # 長いレスの途中（ずれ大）を見ていてそのレスが消えたら、
    # 次のレスを何件も飛び越えないようずれを表示間隔で抑える
    long_anchor = ScrollAnchor(3, 3000, 3280)
    assert resolve_scroll_anchor(
        [(1, 0.0), (2, 100.0), (4, 400.0), (5, 520.0)],
        long_anchor, 10000) == 520
    # 横スクロール位置も覚える（再描画で左端へ戻らない）
    side = pick_scroll_anchor([(1, 0.0), (2, 100.0)], 120, 240)
    assert side.h_pixel == 240
    assert pick_scroll_anchor([], 10, 30).h_pixel == 30


def test_intentional_jump_cancels_pending_restore():
    # 折りたたみ展開→ジャンプ、抽出中検索ジャンプのように
    # 再描画直後に意図的に動く経路で、保留中の当て直しが
    # 元の位置へ引き戻さない
    app = _src("app.py")
    jump = app[app.index("def jump_to_res"):]
    jump = jump[:jump.index("def open_favorites_board")]
    assert jump.index("cancel_pending_scroll_anchor") \
        < jump.index("scrollToAnchor")
    scroll = app[app.index("def scroll_res"):]
    scroll = scroll[:scroll.index("def jump_to_res")]
    assert "cancel_pending_scroll_anchor" in scroll
    # ログ検索ヒットも同じジャンプ経路を通る
    assert "self.jump_to_res(hit.res_number, view=view)" in app
    findops = _src("findops.py")
    find = findops[findops.index("def find_in_thread"):]
    assert find.index("cancel_pending_scroll_anchor") \
        < find.index("_center_find_cursor")
    dialogs = _src("dialogs.py")
    view = dialogs[dialogs.index("class ThreadView"):]
    # Home/End・ホイール・スクロールバー操作でも取り消す
    assert view.count("cancel_pending_scroll_anchor") >= 5
    assert "actionTriggered" in view


def test_empty_and_notice_render_keep_anchor():
    # 抽出0件・人気レス0件・DAT落ち理由表示を挟んでも位置を失わない
    threadops = _src("threadops.py")
    render = threadops[threadops.index("def render_thread_tab"):]
    assert "defer_if_no_anchor=not visible" in render
    assert "defer_if_no_anchor=True" in render  # 理由表示側
    dialogs = _src("dialogs.py")
    view = dialogs[dialogs.index("class ThreadView"):]
    capture = view[view.index("def capture_scroll_anchor"):]
    capture = capture[:capture.index("def restore_scroll_anchor")]
    # レスの無い文書では保留中のアンカーを引き継ぐ
    assert "_pending_scroll_anchor" in capture
    # 古いサムネイルが空文書へ届いても保留を消さない
    popupops = _src("popupops.py")
    assert "defer_if_no_anchor=True" in popupops


def test_resize_restores_top_res():
    # 分割・分離・ペイン切替・窓リサイズで幅が変わっても
    # 見ていたレスがずれない（高さだけの変更では動かさない）
    dialogs = _src("dialogs.py")
    view = dialogs[dialogs.index("class ThreadView"):]
    resize = view[view.index("def resizeEvent"):]
    resize = resize[:resize.index("def hideEvent")]
    assert "oldSize().width()" in resize
    assert "_scroll_snapshot" in resize
    assert "def hideEvent" in view
    # 横スクロールも当て直す
    apply = view[view.index("def _apply_scroll_anchor"):]
    apply = apply[:apply.index("def _schedule_scroll_snapshot")]
    assert "horizontalScrollBar" in apply
    assert "h_pixel" in apply


def test_bottom_anchor_resolves_to_latest():
    # 最新レス固定は文書が伸びても（画像挿入・新着追加）末尾
    bottom = ScrollAnchor(None, 0, 0, bottom=True)
    assert resolve_scroll_anchor(
        [(1, 0.0), (2, 100.0)], bottom, 500) == 500
    assert resolve_scroll_anchor(
        [(1, 0.0), (2, 900.0)], bottom, 2000) == 2000
    assert resolve_scroll_anchor([], bottom, 0) == 0


def test_new_posts_scroll_to_latest_only_when_new():
    threadops = _src("threadops.py")
    check = threadops[threadops.index("def check_new_only"):]
    check = check[:check.index("def on_dat")]
    # 更新だけチェック／オートリロード／タブダブルクリックは
    # 全部 check_new_only 経由で、設定と取得前件数を渡す
    assert "follow_latest=self.settings.follow_latest_on_update" in check
    assert "prev_count=prev_count" in check
    # 新着なし（304）は再描画せず位置も動かさない
    assert 'result.status == 304 and _old' in check
    assert "render_thread_tab" not in check
    on_dat = threadops[threadops.index("def on_dat"):]
    on_dat = on_dat[:on_dat.index("def _fetch_kako")]
    # follow_latest の再描画は新着の有無によらず最新へ
    # （416→全取得等の新着なし再描画で1ページ分戻らないように）
    assert "scroll_to_latest=bool(follow_latest))" in on_dat
    assert on_dat.count("follow_latest=follow_latest") >= 3
    render = threadops[threadops.index("def render_thread_tab"):]
    assert "view.scroll_to_latest(" in render
    # 既定はオフ、更新メニューで切り替えられる
    config = _src("config.py")
    assert "follow_latest_on_update: bool = False" in config
    menus = _src("menus.py")
    assert "新着があったら最新レスへ移動" in menus
    assert "toggle_follow_latest" in _src("viewops.py")


def test_latest_pin_survives_growth_and_user_scroll_cancels():
    dialogs = _src("dialogs.py")
    view = dialogs[dialogs.index("class ThreadView"):]
    # 末尾固定と、範囲確定・文書拡大・画像挿入後の当て直し
    assert "def scroll_to_latest" in view
    assert "_pinned_latest" in view
    assert "rangeChanged" in view
    assert "documentSizeChanged" in view
    capture = view[view.index("def capture_scroll_anchor"):]
    capture = capture[:capture.index("def restore_scroll_anchor")]
    # 画像挿入時の capture/restore でも末尾固定を引き継ぐ
    assert "bottom=True" in capture
    cancel = view[view.index("def cancel_pending_scroll_anchor"):]
    cancel = cancel[:cancel.index("def scroll_to_latest")]
    # ユーザー自身のスクロール（ホイール・バー・キー）で解除
    assert "_pinned_latest = False" in cancel
    assert "actionTriggered" in view


def test_is_at_bottom():
    # 212番が最新で末尾にいる状態（上端は194番あたり）
    assert is_at_bottom(5000, 5000)
    assert is_at_bottom(4997, 5000)
    assert not is_at_bottom(4500, 5000)
    # 文書が画面に収まる場合は末尾扱いにしない
    assert not is_at_bottom(0, 0)


def test_bottom_capture_and_repin_wiring():
    dialogs = _src("dialogs.py")
    # 末尾にいたら上端レスでなく bottom として覚える
    assert "is_at_bottom(scroll, bar.maximum())" in dialogs
    # カーソル末尾＋複数回タイマーで当て直す
    assert "MoveOperation.End" in dialogs
    assert "ensureCursorVisible" in dialogs
    assert "(0, 50, 150, 400)" in dialogs
    # follow_latest の再描画は新着の有無によらず最新へ
    threadops = _src("threadops.py")
    assert "scroll_to_latest=bool(follow_latest))" in threadops


def test_all_check_new_entry_points_follow_latest():
    # 右クリックの新着チェック・再読み込み・全タブの新着チェックも
    # メニュー/Ctrl+R と同じく follow_latest 設定に従う
    # （ここだけ load_thread 既定の False で上端レス基準に戻らない）
    contextmenus = _src("contextmenus.py")
    assert contextmenus.count(
        "follow_latest=self.settings") >= 3
    assert "follow_latest_on_update" in contextmenus
    check_all = contextmenus[
        contextmenus.index("def check_all_tabs_new"):]
    assert "follow_latest" in check_all
    # 過去ログ再取得も on_dat と同じく件数によらず最新へ
    threadops = _src("threadops.py")
    kako = threadops[threadops.index("def on_kako"):]
    kako = kako[:kako.index("def _rerender_same_thread_tabs")]
    assert "scroll_to_latest=bool(follow_latest)" in kako
    assert "res_count > prev_count" not in kako


def test_manual_scroll_to_bottom_repins():
    # ホイール・スクロールバー・キーで自分で末尾まで行ったら
    # 末尾固定に戻る（画像読み込みで最新からずれない）
    dialogs = _src("dialogs.py")
    view = dialogs[dialogs.index("class ThreadView"):]
    snapshot = view[view.index("def _update_scroll_snapshot"):]
    snapshot = snapshot[:snapshot.index("def resizeEvent")]
    assert "_pinned_latest = bool(anchor.bottom)" in snapshot
    note = view[view.index("def note_scroll_position"):]
    note = note[:note.index("def keyPressEvent")]
    assert "_pinned_latest = bool(anchor.bottom)" in note


def test_scrollbar_range_broken_detection():
    # 文書が画面より高いのに最大値0＝バー消失・ホイール無効
    assert scrollbar_range_broken(5000, 800, 0, False)
    assert scrollbar_range_broken(5000, 800, 0, True)
    # 範囲があってもバーが隠れていれば壊れている
    assert scrollbar_range_broken(5000, 800, 4200, False)
    # 正常: 範囲がありバーが見えている
    assert not scrollbar_range_broken(5000, 800, 4200, True)
    # 文書が画面に収まるならバーが無くて正しい
    assert not scrollbar_range_broken(700, 800, 0, False)
    assert not scrollbar_range_broken(801, 800, 0, False)
    # 表示前（ビューポート寸法未確定）は判定しない
    assert not scrollbar_range_broken(5000, 0, 0, False)


def test_scrollbar_self_heal_wiring():
    # たまに右のスクロールバーが消えてホイールが効かなくなる
    # 報告への自己修復: ポリシー明示＋表示/リサイズ/文書確定/
    # ホイールでの矛盾検出と範囲再計算
    dialogs = _src("dialogs.py")
    view = dialogs[dialogs.index("class ThreadView"):]
    assert "setVerticalScrollBarPolicy" in view
    assert "ScrollBarAsNeeded" in view
    assert "def _ensure_scrollable" in view
    heal = view[view.index("def _ensure_scrollable"):]
    heal = heal[:heal.index("def _on_scroll_range_changed")]
    assert "scrollbar_range_broken" in heal
    assert "documentSizeChanged.emit" in heal
    # 正常時は文書サイズを測らない（ホイールごとの全レイアウト回避）
    assert "bar.maximum() > 0 and bar.isVisible()" in heal
    # 再帰防止
    assert "_healing_scroll_range" in heal
    # きっかけ: 表示・リサイズ・文書サイズ確定・ホイール
    show = view[view.index("def showEvent"):]
    assert "_ensure_scrollable" in show[:show.index("def wheelEvent")]
    resize = view[view.index("def resizeEvent"):]
    assert "_ensure_scrollable" in resize[:resize.index("def hideEvent")]
    wheel = view[view.index("def wheelEvent"):]
    wheel = wheel[:wheel.index("def contextMenuEvent")]
    # このホイール自体が効くよう、スクロール前に直す
    assert wheel.index("_ensure_scrollable") \
        < wheel.index("super().wheelEvent")
    doc_changed = view[view.index("def _on_document_size_changed"):]
    assert "_ensure_scrollable" in doc_changed[
        :doc_changed.index("def _repin_latest")]


def test_follow_latest_setting_in_settings_dialog():
    # 設定→閲覧→スレ表示でも切り替えられる（更新メニューと
    # 同じ follow_latest_on_update、既定オフ）。設定画面で
    # 変えたら更新メニューのチェックも同期する
    dialog = _src("settings_dialog.py")
    assert "リロード・新着チェックで最新レスへ移動する" in dialog
    assert "self.follow_latest_check" in dialog
    assert "settings.follow_latest_on_update" in dialog
    assert '"閲覧", "スレ表示"' in dialog
    app = _src("app.py")
    assert "follow_latest_action" in app
    assert '"follow_latest_action"' in app
    assert "action.setChecked(checked)" in app
    # オフでも新着件数はステータスバーに出る
    threadops = _src("threadops.py")
    assert 'f"新着 {new_count} 件"' in threadops
    # 投稿後の再取得も同じ設定に従う
    writeops = _src("writeops.py")
    assert writeops.count("follow_latest_on_update") >= 1


def test_centered_scroll_value_centers_find_match():
    # 次へ: ensureCursorVisible 後は一致が下端（top=580, 高さ20,
    # 画面600）→ 中央（top=290）になるよう 290 進める
    assert centered_scroll_value(1000, 580, 20, 600, 0, 5000) == 1290
    # 前へ: 一致が上端（top=0）→ 中央になるよう 290 戻す
    assert centered_scroll_value(1000, 0, 20, 600, 0, 5000) == 710
    # 既に中央なら動かない
    assert centered_scroll_value(1000, 290, 20, 600, 0, 5000) == 1000
    # 文書の先頭・末尾付近では範囲内に収める（可能な範囲で中央）
    assert centered_scroll_value(0, 0, 20, 600, 0, 5000) == 0
    assert centered_scroll_value(5000, 580, 20, 600, 0, 5000) == 5000
    # 一致自体が画面より高い場合は上端合わせ（先頭を見切れさせない）
    assert centered_scroll_value(1000, 580, 800, 600, 0, 5000) == 1580
    # 画面寸法が未確定（非表示等）では現在値を範囲内に収めるだけ
    assert centered_scroll_value(1000, 0, 20, 0, 0, 5000) == 1000
    assert centered_scroll_value(9999, 0, 20, 0, 0, 5000) == 5000


def test_find_next_prev_centers_match_on_all_entries():
    # Enter/Shift+Enter・次へ前へボタン・F3/Shift+F3・縦検索バーは
    # すべて find_in_thread 経由で、中央寄せを通る
    findops = _src("findops.py")
    find = findops[findops.index("def find_in_thread"):]
    find = find[:find.index("def _find_zero_hint")]
    assert "_center_find_cursor(view)" in find
    assert "view.ensureCursorVisible()" not in find
    helper = findops[findops.index("def _center_find_cursor"):]
    helper = helper[:helper.index("def find_in_thread")]
    # 横位置・レイアウト確定のため先に表示範囲へ入れ、縦だけ寄せる
    assert helper.index("ensureCursorVisible") \
        < helper.index("centered_scroll_value")
    for name in ("app.py", "inputops.py", "menus.py",
                 "verticalbars.py"):
        assert "find_in_thread" in _src(name), name


def test_follow_latest_default_off_and_saved_value_respected(tmp_path):
    # 新規・未設定・壊れた値はオフ。保存済みの明示的な
    # True/False は既定変更後もそのまま尊重する。
    import json

    from openjane.config import Settings

    assert Settings().follow_latest_on_update is False
    assert Settings.load(
        tmp_path / "missing.json").follow_latest_on_update is False
    for value, expected in ((None, False), (True, True),
                            (False, False), ("true", False),
                            (1, False)):
        path = tmp_path / "config.json"
        data = {} if value is None else {
            "follow_latest_on_update": value}
        path.write_text(json.dumps(data), encoding="utf-8")
        assert Settings.load(path).follow_latest_on_update is expected
    # 設定画面・メニュー同期も未設定/壊れた値をオン扱いしない
    dialog = _src("settings_dialog.py")
    assert 'getattr(settings, "follow_latest_on_update", False)' \
        in dialog
    assert "self.settings.follow_latest_on_update is True" \
        in _src("app.py")
    assert "follow_latest_on_update is True" in _src("menus.py")
