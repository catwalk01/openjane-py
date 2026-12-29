"""起動時復元の遅延ロードのテスト。

GUIはこのVMで起動できない（libEGLなし）ため、即時/遅延の
判定は純粋ロジックで、配線はソース検査で確認する。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"
sys.path.insert(0, str(ROOT / "src"))

from openjane.lazytabs import (  # noqa: E402
    eager_tab_indices, lazy_tab_indices)


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def _tabs(*groups):
    return [{"group": g} for g in groups]


def test_only_active_tab_is_eager_without_split():
    tabs = _tabs(0, 0, 0, 0)
    assert eager_tab_indices(tabs, [2]) == {2}
    assert lazy_tab_indices(tabs, [2]) == {0, 1, 3}


def test_split_both_visible_tabs_are_eager():
    tabs = _tabs(0, 0, 1, 1, 0)
    assert eager_tab_indices(tabs, [4, 2]) == {4, 2}
    assert lazy_tab_indices(tabs, [4, 2]) == {0, 1, 3}


def test_detached_restores_as_main_tab():
    # 分離中(-1)はメイン側へ入る。選択中なら即時、でなければ遅延
    tabs = _tabs(0, -1, -1)
    assert eager_tab_indices(tabs, [1]) == {1}
    assert eager_tab_indices(tabs, [0]) == {0}
    assert lazy_tab_indices(tabs, [0]) == {1, 2}


def test_broken_active_falls_back_to_first_visible():
    tabs = _tabs(0, 0, 1, 1)
    # 選択中が範囲外・グループ食い違いなら先頭（画面に出る分）
    assert eager_tab_indices(tabs, [99, 0]) == {0, 2}
    assert eager_tab_indices(tabs, []) == {0, 2}
    assert eager_tab_indices([], [0]) == set()
    assert eager_tab_indices(None, None) == set()


def test_restore_creates_frames_and_loads_eager_only():
    src = _src("sessionops.py")
    assert "eager_tab_indices(session.tabs" in src
    assert "view._lazy_pending = True" in src
    # 遅延分は本文を触らず、即時分だけ load_thread する
    assert "for index in sorted(eager):" in src
    assert "loaded_keys" in src
    # 復元中のタブ色・保存予約の二乗コストを止める
    assert "_restoring_session" in _src("tabcolorops.py")
    assert "_restoring_session" in src.split(
        "def _schedule_session_save")[1].split("def ")[0]


def test_lazy_tab_loads_on_display_paths():
    threadops = _src("threadops.py")
    assert "def _ensure_lazy_tab_loaded" in threadops
    # タブ切替（分割両側）・既存タブへの移動・明示描画
    assert "_ensure_visible_lazy_tabs" in threadops
    assert threadops.count("_ensure_lazy_tab_loaded(view)") >= 3
    # 分離ウィンドウ・ペイン再表示
    assert "_ensure_lazy_tab_loaded" in _src("contextmenus.py")
    assert "_ensure_lazy_tab_loaded" in _src("windowops.py")
    # 重複タブの遅延生成は本文スナップショットを持たない
    context = _src("contextmenus.py")
    assert "lazy: bool = False" in context
    assert "res_list=[] if lazy" in context
    # 重複同期は遅延タブを描かない
    assert "_lazy_pending" in _src("sessionops.py").split(
        "def _sync_duplicate_thread_tabs")[1].split("def ")[0]


def test_startup_background_queue():
    app = _src("app.py")
    # 板一覧取得・バックアップ存在確認は起動完了後へ
    assert "QTimer.singleShot(0, self._fetch_bbsmenu)" in app
    assert "QTimer.singleShot(0, self._init_config_backup)" in app
    # スタートアップお気に入りも最後のスレだけ即時
    boardops = _src("boardops.py")
    assert "thread_favs[-1]" in boardops
    assert "_lazy_pending = True" in boardops


def test_lazy_tabs_show_no_unloaded_label():
    # 未読込タブを開くときに文言が目に入るのが邪魔なので、
    # 本文欄へ理由文を書かない（取得中はステータスバー側）
    for name in ("boardops.py", "contextmenus.py", "sessionops.py"):
        src = _src(name)
        assert "未読込のタブです" not in src
        assert "このタブを表示すると読み込みます" not in src
        # 遅延の印自体は残す（表示時に読み込むため）
        assert "_lazy_pending = True" in src
    # 既に内容のあるタブは遅延扱いに戻さない
    session = _src("sessionops.py")
    assert "thread.res_list or thread.notice" in session
    # 読み込み中はステータスバーで知らせる既存経路を使う
    assert "を 取得中" not in _src("threadops.py")
    assert "を取得中…" in _src("threadops.py")
