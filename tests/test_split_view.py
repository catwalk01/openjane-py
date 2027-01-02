"""スレ分割（左右/上下/重ねて）の回帰テスト。

窓メニューの「重ねて／左右に並べて／上下に並べて」は以前
別ウィンドウが無いと理由表示だけで何も起きなかった。
タブ表示中は分割ビュー／分割解除として効くことを固定する。
2026-12-18 自己監査で見つけた隣接漏れ（空側・選択喪失・
triggered(bool) 混入・向き未保存）もここで固定する。
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "openjane"
sys.path.insert(0, str(ROOT / "src"))


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def test_arrange_windows_falls_back_to_split_in_tab_mode():
    body = _src("windowops.py")
    arrange = body[body.index("def arrange_windows"):]
    # 別ウィンドウが無ければタブの分割/重ね表示へ寄せる
    assert 'if mode == "cascade":' in arrange
    assert "self.unsplit_view()" in arrange
    assert "self.split_view(Qt.Orientation.Horizontal)" in arrange
    assert "self.split_view(Qt.Orientation.Vertical)" in arrange
    # メニュー/キー/ジェスチャは同じアクション経由
    menus = _src("menus.py")
    for name in ('"cascade"', '"tile_h"', '"tile_v"',
                 '"split_h"', '"split_v"', '"unsplit"'):
        assert name in menus


def test_split_shows_review_and_recovers_collapsed_side():
    body = _src("windowops.py")
    split = body[body.index("def split_view"):
                 body.index("def unsplit_view")]
    # 2ペインで一覧側表示中でもスレビューを出してから分割する
    assert 'self.show_pane_right_side("review")' in split
    # 片側が潰れたまま向きだけ変わる状態を均す
    assert "self._balance_splitter()" in split
    assert "min(sizes) < 80" in body
    # セッション復元（move_current=False）ではペインを動かさない
    assert "if move_current:" in split


def test_unsplit_and_context_menu_paths():
    body = _src("windowops.py")
    unsplit = body[body.index("def unsplit_view"):
                   body.index("def move_tab_other")]
    # 未分割で無言の無反応にしない
    assert "分割されていません" in unsplit
    assert 'self.show_pane_right_side("review")' in unsplit
    # スレタブ右クリックからも左右/上下/解除できる
    menus = _src("contextmenus.py")
    assert 'addMenu("分割表示")' in menus
    assert '"左右に分割"' in menus
    assert '"上下に分割"' in menus
    assert '"分割を解除（重ねて表示）"' in menus
    assert "move_view=True" in menus

def test_move_tab_other_not_broken_by_triggered_bool():
    # QAction.triggered(bool) に直接接続すると bool が view に
    # 入り、表示メニュー/ジェスチャ/キー経由の移動が壊れる
    menus = _src("menus.py")
    assert '"move_tab_other": lambda: self.move_tab_other()' in menus
    assert '"move_tab_other": self.move_tab_other' not in menus
    body = _src("windowops.py")
    move = body[body.index("def move_tab_other"):
                body.index("def reattach_all")]
    assert "isinstance(view, bool)" in move
    # 唯一のタブを移して空側を作らない
    assert "src_group.count() < 2" in move
    assert "空になるため移動できません" in move


def test_split_requires_two_tabs_and_unsplit_keeps_selection():
    body = _src("windowops.py")
    split = body[body.index("def split_view"):
                 body.index("def unsplit_view")]
    # タブ0〜1枚で空側だけの分割を作らない（ペイン切替前に止める）
    assert "self.thread_tabs.count() < 2" in split
    assert "分割するにはスレッドタブが2つ以上必要です" in split
    assert split.index("count() < 2") < split.index(
        'show_pane_right_side("review")')
    # 復元（move_current=False）は対象外のまま
    assert "if move_current:" in split
    unsplit = body[body.index("def unsplit_view"):
                   body.index("def move_tab_other")]
    # B側で読んでいたタブを選択したまま解除する
    assert "self.thread_tabs.setCurrentWidget(current)" in unsplit
    # 分離窓ジェスチャでメイン側の分割を勝手に解除しない
    assert "分離ウィンドウでは分割を解除できません" in unsplit
    # 内部畳み込みはペインを動かさず理由表示も出さない
    assert "_collapse" in unsplit


def test_empty_side_collapses_after_close_or_detach():
    body = _src("windowops.py")
    assert "def _schedule_split_collapse" in body
    assert "def _collapse_empty_split" in body
    # 一括クローズ途中で畳まないよう遅延判定する
    assert "QTimer.singleShot(0, self._collapse_empty_split)" in body
    # 空側が操作対象のまま残らない
    activate = body[body.index("def _activate_group"):
                    body.index("def _group_of")]
    assert "group.count() == 0" in activate
    # 閉じる/分離する全経路から予約する
    assert "_schedule_split_collapse" in _src("threadops.py")
    assert "_schedule_split_collapse" in _src("contextmenus.py")
    detach = body[body.index("def detach_tab"):
                  body.index("def reattach_view")]
    assert "_schedule_split_collapse" in detach
    # 復元でも空側を残さない
    assert "_collapse_empty_split" in _src("sessionops.py")


def test_arrange_with_detached_windows_notes_split_kept():
    body = _src("windowops.py")
    arrange = body[body.index("def arrange_windows"):]
    # 別ウィンドウ優先で分割が残ることを明示する
    assert "分割表示はそのままです" in arrange


def test_session_keeps_split_orientation_and_ratio(tmp_path):
    from openjane.session import Session
    session = Session(
        tabs=[{"board_url": "https://example.invalid/b/",
               "dat_name": "1", "title": "A", "group": 0},
              {"board_url": "https://example.invalid/b/",
               "dat_name": "2", "title": "B", "group": 1}],
        active_tabs=[0, 1], active_group=1,
        split_orientation="vertical", split_ratio=0.3)
    session.save(tmp_path / "session.dat")
    loaded = Session.load(tmp_path / "session.dat")
    assert loaded.split_orientation == "vertical"
    assert loaded.split_ratio == 0.3
    # 旧形式（キーなし）は左右・半々、壊れた値は寄せる
    path = tmp_path / "old.dat"
    path.write_text(json.dumps({"tabs": []}), encoding="utf-8")
    old = Session.load(path)
    assert old.split_orientation == "horizontal"
    assert old.split_ratio == 0.5
    path.write_text(json.dumps({
        "tabs": [], "split_orientation": "diagonal",
        "split_ratio": True}), encoding="utf-8")
    broken = Session.load(path)
    assert broken.split_orientation == "horizontal"
    assert broken.split_ratio == 0.5
    path.write_text(json.dumps({
        "tabs": [], "split_ratio": 5}), encoding="utf-8")
    assert Session.load(path).split_ratio == 0.98
    # 復元側が保存された向きを使う
    ops = _src("sessionops.py")
    assert 'session.split_orientation == "vertical"' in ops
    assert "split_ratio" in ops


def test_unsplit_not_broken_by_triggered_bool():
    # 真因（2026-12-18 実機）: unsplit_view がキーワード専用
    # 引数だけだったため、QAction.triggered(bool) から直接
    # 接続された表示メニュー・タブ右クリック・キー/ジェスチャ
    # 経由の解除が TypeError で無言に失敗していた
    body = _src("windowops.py")
    assert "def unsplit_view(self, _checked: bool = False, *," in body
    menus = _src("menus.py")
    assert '"unsplit": lambda: self.unsplit_view()' in menus
    assert '"unsplit": self.unsplit_view' not in menus
    context = _src("contextmenus.py")
    assert "lambda: self.unsplit_view())" in context
    assert '"分割を解除（重ねて表示）", self.unsplit_view)' \
        not in context


def test_split_drag_logic_and_settings(tmp_path):
    from openjane.config import Settings
    from openjane.splitdrag import (
        TAB_DRAG_MIME, edge_split_orientation,
        effective_split_ratio, insert_index_from_rects,
        sanitize_ratio_percent, sanitize_split_ratio)
    assert TAB_DRAG_MIME.startswith("application/x-openjane")
    # 端ドロップ判定: 右端=左右、下端=上下、中央=None、角は近い方
    assert edge_split_orientation(900, 300, 1000, 600) == "horizontal"
    assert edge_split_orientation(300, 550, 1000, 600) == "vertical"
    assert edge_split_orientation(300, 300, 1000, 600) is None
    assert edge_split_orientation(990, 590, 1000, 600) == "horizontal"
    assert edge_split_orientation(10, 10, 0, 0) is None
    # 挿入位置: 左半分は前、右半分は後ろ
    rects = [(0, 100), (100, 100), (200, 100)]
    assert insert_index_from_rects(rects, 10) == 0
    assert insert_index_from_rects(rects, 60) == 1
    assert insert_index_from_rects(rects, 999) == 3
    assert insert_index_from_rects([], 10) == 0
    # サニタイズ
    assert sanitize_ratio_percent("x") == 50
    assert sanitize_ratio_percent(5) == 20
    assert sanitize_ratio_percent(95) == 80
    assert sanitize_split_ratio(float("nan")) == 0.5
    assert sanitize_split_ratio(2) == 0.9
    # 設定の既定と往復・壊れた値
    settings = Settings()
    assert settings.split_tab_drag is True
    assert settings.split_drop_to_split is True
    assert settings.split_remember_ratio is True
    assert effective_split_ratio(settings) == 0.5
    settings.split_ratio = 0.3
    assert effective_split_ratio(settings) == 0.3
    settings.split_remember_ratio = False
    settings.split_default_ratio_percent = 70
    assert effective_split_ratio(settings) == 0.7
    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "split_tab_drag": "yes", "split_drop_to_split": False,
        "split_default_ratio_percent": 999,
        "split_ratio": "bad"}), encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.split_tab_drag is True  # 明示False以外はオン
    assert loaded.split_drop_to_split is False
    assert loaded.split_default_ratio_percent == 80
    assert loaded.split_ratio == 0.5


def test_tab_drag_wiring():
    body = _src("windowops.py")
    # 反対側へ移動・並べ替え・空側の畳み込み・端ドロップ分割
    assert "def move_tab_to_group" in body
    assert "def start_tab_drag" in body
    assert "def handle_tab_drop" in body
    assert "moveTab(src_index, target)" in body
    assert "insertTab(index, view, title)" in body
    assert "_collapse_empty_split()" in body
    assert "split_drop_to_split" in body
    # 比率の記憶と適用
    assert "def _capture_split_ratio" in body
    assert "def _apply_split_ratio" in body
    assert "self._apply_split_ratio()" in body
    # ドラッグ開始・ドロップ判定の配線
    inputops = _src("inputops.py")
    assert "_tab_drag_candidate" in inputops
    assert "def _tab_drag_event" in inputops
    assert "TAB_DRAG_MIME" in inputops
    assert "handle_tab_drop" in inputops
    # 板タブはドラッグ対象外（スレタブバーだけ候補にする）
    assert "thread_bars" in inputops
    # 多段ボタンからもドラッグできる
    tabbar = _src("tabbar.py")
    assert "on_tab_drag" in tabbar
    assert "on_tab_drag" in _src("viewops.py")
    # 設定画面に分割まわりの設定がある
    settings = _src("settings_dialog.py")
    for name in ("split_tab_drag_check",
                 "split_drop_to_split_check",
                 "split_remember_ratio_check",
                 "split_default_ratio"):
        assert name in settings


def test_split_drag_adjacent_audit_20261218_night(tmp_path):
    # triggered(bool) 同種: 更新メニュー「更新だけチェック」と
    # 検索ダイアログが bool を thread/query として受け取らない
    menus = _src("menus.py")
    assert 'lambda: self.check_new_only()' in menus
    assert '"更新だけチェック", self.check_new_only' not in menus
    assert '"search_dialog": lambda: self.open_search_dialog()' \
        in menus
    assert "isinstance(thread, bool)" in _src("threadops.py")
    assert "isinstance(query, str)" in _src("findops.py")
    # 多段ボタンのドラッグ候補は index でなくタブ実体で持つ
    # （押下後にタブが閉じる/ずれても別のタブを掴まない）。
    # 設定オフで開始できなかったらマウス移動を消費しない
    tabbar = _src("tabbar.py")
    assert "self.tabs.widget(self.buttons.index(obj))" in tabbar
    assert "self.tabs.indexOf(view)" in tabbar
    assert "return bool(self.on_tab_drag(index))" in tabbar
    body = _src("windowops.py")
    assert "def start_tab_drag(self, view, source) -> bool:" in body
    # 押下中に分割解除されて削除済みのドラッグ元を使わない
    assert "valid_sources" in body
    # 移動先はスレタブの2グループだけ・index の型違いは末尾
    assert "dst_group is None" in body
    assert "isinstance(index, bool)" in body
    # 同じ位置へのドロップでも対象タブを前面化する
    move = body[body.index("def move_tab_to_group"):
                body.index("def start_tab_drag")]
    noop = move[move.index("if target == src_index:"):]
    assert "dst_group.setCurrentWidget(view)" in noop
    # ジェスチャ元がA側現在タブ・操作対象がB側の分割解除でも
    # アドレスバー等を明示同期する
    unsplit = body[body.index("def unsplit_view"):
                   body.index("def move_tab_other")]
    assert "sync_current" in unsplit
    assert "self.on_thread_tab_changed(" in unsplit
    # 分割したまま終了しても比率を設定へ取り込む
    app = _src("app.py")
    close = app[app.index("def closeEvent"):]
    assert "_capture_split_ratio" in close
    assert close.index("_capture_split_ratio") < \
        close.index('self.settings.save(self.config_dir / "config.json")')
    # セッションの壊れた比率（NaN/Inf）と型違い添字
    from openjane.session import Session
    path = tmp_path / "session.dat"
    for raw, expected in (("NaN", 0.5), ("Infinity", 0.5),
                          ("-Infinity", 0.5), ("0.3", 0.3)):
        path.write_text(
            '{"tabs": [], "split_ratio": %s}' % raw,
            encoding="utf-8")
        assert Session.load(path).split_ratio == expected
    path.write_text(json.dumps({
        "tabs": [{"board_url": "https://example.invalid/b/",
                  "dat_name": "1", "title": "A", "group": 1.0}],
        "active_tabs": [0, 0], "active_group": 1.0}),
        encoding="utf-8")
    loaded = Session.load(path)
    assert loaded.tabs[0]["group"] == 0
    assert loaded.active_group == 0
