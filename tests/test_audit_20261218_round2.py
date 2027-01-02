"""2026-12-18 最終隣接修正バッチ後の自己監査の回帰テスト。

GUIなしで確認できる範囲: 純粋ロジックの実動作と、
対象解決・伏せ漏れ・保存経路の配線。
"""

import ast
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

ROOT = Path(__file__).resolve().parents[1] / "src" / "openjane"


def _src(name: str) -> str:
    text = (ROOT / name).read_text(encoding="utf-8")
    _extra = {'popupops.py': 'thumbnailops.py', 'contextmenus.py': 'logdeleteops.py', 'settings_dialog.py': 'settings_pages.py'}.get(name)
    return text + ((ROOT / _extra).read_text(encoding="utf-8") if _extra else "")


def test_gesture_target_resolution_remaining_actions():
    writeops = _src("writeops.py")
    ctx = _src("contextmenus.py")
    # 書き込みはジェスチャ元・右クリック元スレが宛先
    assert "def open_write_dialog(self, new_thread: bool, thread=None" \
        in writeops
    assert 'context.get("thread")' in writeops
    assert ctx.count("False, thread=thread") == 2
    assert "open_write_dialog(True, board=board)" in ctx
    # 投稿後の再取得・下書き保存も宛先スレ基準
    # 投稿後は宛先スレ基準で、開いているタブだけ裏で取り直す
    assert "_reload_after_post(\n                    board, None if new_thread else thread)" in writeops
    # お気に入りはスレ自身の板URL（一覧側の別板と混ぜない）
    threadops = _src("threadops.py")
    fav = threadops.split("def add_favorite")[1].split("def add_ng")[0]
    assert "thread.board_url" in fav
    assert "self.current_board.url,\n                                      self.current_thread" \
        not in fav
    # 分離・移動・分割・タブ巡回・検索次前はジェスチャ元基準
    windowops = _src("windowops.py")
    assert windowops.count('context.get("view")') >= 3
    assert "分離ウィンドウでは分割できません" in windowops
    assert "既に別ウィンドウで開いています" in windowops
    app = _src("app.py")
    cycle = app.split("def cycle_tab")[1].split("def _record")[0]
    assert "_group_of(view)" in cycle
    assert "分離ウィンドウではタブを切り替えられません" in cycle
    findops = _src("findops.py")
    find = findops.split("def find_in_thread")[1] \
        .split("def _highlight")[0]
    assert 'context.get("view")' in find
    assert "thread=target_thread" in find
    # 重複クローズの残し先・重複タブの開き先・返信ツリー解除
    assert "e[2] is gesture_view" in ctx
    assert "group = group or self.active_group" in ctx
    assert "このスレは返信ツリー表示中ではありません" in ctx


def test_media_extract_adjacent_round2():
    from openjane.model import Res
    from openjane.tree import ancestors_of, tree_rows
    # 抽出で親が欠けると描画上の親が繰り上がる。祖先計算も
    # 絞り込み後集合で行わないと折りたたみが展開されない
    res = [Res(3, "", "", "", "https://example.com/a.jpg"),
           Res(5, "", "", "", "テキスト"),
           Res(10, "", "", "", ">>5 >>3 https://example.com/b.jpg")]
    filtered = [res[0], res[2]]
    assert ancestors_of(filtered, 10) == [3]
    assert ancestors_of(res, 10) == [5]
    assert [row["res"].number
            for row in tree_rows(filtered, {3})] == [3]
    threadops = _src("threadops.py")
    reveal = threadops.split("def reveal_collapsed_res")[1] \
        .split("def render_current_thread")[0]
    assert "_visible_res_numbers" in reveal
    # 理由表示で抽出注記を消す（OFF後に古い件数が復活しない）
    assert 'view._filter_note = ""' in threadops
    # 検索抽出は ReplaceStr 適用後の本文で判定する
    assert "replacer.apply(r.body)" in threadops.split(
        "# 検索抽出（抽出／抽出＋ツリー）")[1]
    # サムネイル取得は折りたたみ表示行だけ
    assert "visible_res=thumb_res" in threadops
    # 件数注記はジェスチャ元ビュー自身のもの
    viewops = _src("viewops.py")
    toggle = viewops.split("def toggle_media(")[1] \
        .split("def toggle_media_action")[0]
    assert 'gesture_view = context.get("view")' in toggle
    # sssp:// 動画も表示・抽出・取得で揃う
    from openjane.render import has_image_or_video
    from openjane.video import video_urls
    assert has_image_or_video("sssp://example.com/movie.mp4")
    assert video_urls(
        "sssp://www.youtube.com/watch?v=abcdefghijk") == [
        "https://www.youtube.com/watch?v=abcdefghijk"]
    assert not has_image_or_video(
        "sssp://img.5ch.io/ico/4ou.gif")
    # 検索抽出解除で他条件が残れば「全レス表示」と言わない
    assert "other_filter" in _src("findops.py")


def test_scroll_speed_adjacent_round2():
    # 横スクロールバー上も倍率経路（縦へ化けさせない）
    scrollspeed = _src("scrollspeed.py")
    assert "def apply_wheel_scroll_horizontal" in scrollspeed
    for name in ("dialogs.py", "inputops.py"):
        assert "apply_wheel_scroll_horizontal" in _src(name), name
    assert "horizontalScrollBar().installEventFilter" in _src("app.py")
    assert "horizontalScrollBar().installEventFilter" \
        in _src("dialogs.py")
    # 一覧の端数は中身・タブ切替で捨てる
    assert "self.thread_table._wheel_scroll_remainder = 0.0" \
        in _src("boardops.py")
    assert "self.fav_tree._wheel_scroll_remainder = 0.0" \
        in _src("viewops.py")
    # 倍率スピンは変更通知で dirty 判定（.x5 丸め食い違い回避）
    settings = _src("settings_dialog.py")
    assert "_wheel_scroll_multiplier_dirty" in settings
    assert "valueChanged.connect" in settings
    assert "textEdited.connect" in settings
    assert "round(initial, 1)" not in settings


def test_masked_ng_add_does_not_leak():
    ctx = _src("contextmenus.py")
    body = ctx.split("def _add_ng_rule")[1].split("def _add_ng_name")[0]
    assert "masked: bool = False" in body
    assert 'shown = "（あぼーん中）" if masked' in body
    assert "このパターン（あぼーん中）" in body
    # あぼーん中メニューからは masked=True で渡す
    assert ctx.count("masked=True") == 3


def test_broken_config_numbers_do_not_crash(tmp_path):
    from openjane.config import Settings, sanitize_int
    assert sanitize_int(float("nan"), 15, 8, 40) == 15
    assert sanitize_int(float("inf"), 30, 5, 86400) == 30
    assert sanitize_int(10 ** 400, 0, 0, 400) == 400
    assert sanitize_int(True, 15, 8, 40) == 15
    path = tmp_path / "config.json"
    path.write_text(
        '{"font_size": NaN, "font_size_board": Infinity,'
        ' "auto_reload_interval": NaN,'
        ' "write_wait_adjust": Infinity,'
        ' "be_checkout_minutes": NaN, "tab_width": 1e400,'
        ' "be_last_used": NaN,'
        ' "image_viewer_geometry": [0, 0, Infinity, 700],'
        ' "video_viewer_geometry": [0, 0, 900, NaN]}',
        encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.font_size == 15
    assert loaded.font_size_board == 13
    assert loaded.auto_reload_interval == 30
    assert loaded.write_wait_adjust == 0
    assert loaded.be_checkout_minutes == 0
    assert loaded.tab_width == 0  # 1e400=Infinity は既定へ
    assert loaded.be_last_used == 0.0
    assert loaded.image_viewer_geometry == []
    assert loaded.video_viewer_geometry == []
    # clamp_geometry も Infinity/NaN/bool で落ちない
    tree = ast.parse(_src("image_viewer.py"))
    nodes = [n for n in tree.body
             if isinstance(n, ast.FunctionDef)
             and n.name == "clamp_geometry"]
    namespace: dict = {}
    exec(compile(ast.Module(body=nodes, type_ignores=[]),
                 "clamp_geometry", "exec"), namespace)
    clamp = namespace["clamp_geometry"]
    screens = [(0, 0, 1280, 720)]
    assert clamp([0, 0, float("inf"), 700], screens) is None
    assert clamp([0, 0, 900, float("nan")], screens) is None
    assert clamp([True, 0, 900, 700], screens) is None
    assert clamp([0, 0, 900, 700], screens) == (0, 0, 900, 700)
    json.dumps({"ok": True})  # json import の利用確認


def test_dialog_wheel_and_enter_guards():
    util = _src("dialogutil.py")
    assert "def guard_wheel_focus" in util
    assert "QDateEdit" in util
    # 設定画面以外（検索・外部板・NG・NG管理・下書き・
    # 書き込み・ジェスチャ）にも配線されている
    # 下書き編集はメモ欄と共通の draft_editor.py へ移した
    # ログ検索は search_dialog.py へ分割済み
    assert _src("dialogs.py").count("guard_wheel_focus(self)") == 3
    assert "guard_wheel_focus(self)" in _src("search_dialog.py")
    assert "guard_wheel_focus(self)" in _src("draft_editor.py")
    assert "guard_wheel_focus(self)" in _src("write_dialog.py")
    assert "guard_wheel_focus(self)" in _src("gesture_dialog.py")
    assert "StrongFocus" in _src("video_player.py")
    # 書き込み・ジェスチャのEnter誤発火防止
    write = _src("write_dialog.py")
    assert "self.aa_button, self.post_button" in write
    assert write.count("setAutoDefault(False)") >= 2
    gesture = _src("gesture_dialog.py")
    assert "self.add_button, del_button" in gesture
    assert "currentCellChanged.connect" in gesture
    # 設定ツリーは矢印キーでもページが切り替わる
    settings = _src("settings_dialog.py")
    assert "currentItemChanged.connect" in settings


def test_viewer_geometry_not_eroded_and_popup_rehover():
    for name in ("image_viewer.py", "video_player.py"):
        src = _src(name)
        assert "_saved_geometry_values" in src, name
        assert "_shown_geometry_values" in src, name
        assert "minimum=(200, 150)" in src, name
    for name in ("popupops.py", "videoops.py"):
        assert "_saved_geometry_values" in _src(name), name
    # 同一リンク再ホバーで子段と古いホバー対象を掃除する
    popupops = _src("popupops.py")
    assert popupops.count("_close_popups_from(level + 1)") >= 3
    assert popupops.count('_popup_hover_url = ""') >= 3
