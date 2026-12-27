"""フリーズ対策リファクタリングのテスト。

QtWidgets はこの VM で import できない（libEGL なし）ため、
Qt非依存の部品（perfcache / skin / readstate / tabcolorops の
判定部分）は実物で、GUI 配線は静的検査で確認する。
"""
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from openjane.model import Board, Res, Thread  # noqa: E402
from openjane.perfcache import BoundedCache, split_render_targets  # noqa: E402
from openjane.readstate import ReadState  # noqa: E402
from openjane.skin import Skin  # noqa: E402
from openjane.tabcolorops import TabColorOpsMixin  # noqa: E402

SRC = ROOT / "src" / "openjane"


def _src(name: str) -> str:
    text = (SRC / name).read_text(encoding="utf-8")
    _extra = {'popupops.py': 'thumbnailops.py', 'contextmenus.py': 'logdeleteops.py', 'settings_dialog.py': 'settings_pages.py'}.get(name)
    return text + ((SRC / _extra).read_text(encoding="utf-8") if _extra else "")


def test_bounded_cache_evicts_oldest_and_refreshes_on_hit():
    cache = BoundedCache(2)
    cache.put("a", 1)
    cache.put("b", 2)
    assert cache.get("a") == 1  # ヒットで新しくなる
    cache.put("c", 3)
    assert "b" not in cache  # 一番古い b が捨てられる
    assert cache.get("a") == 1
    assert cache.get("missing") is None
    cache.put("a", 10)
    assert cache.get("a") == 10
    assert len(cache) == 2


def test_split_render_targets_defers_hidden_only():
    current = Thread(board_url="u", dat_name="1")
    visible = Thread(board_url="u", dat_name="2")
    hidden = Thread(board_url="u", dat_name="3")
    pairs = [
        (hidden, "v-hidden", False),
        (visible, "v-visible", True),
        (current, "v-current", False),  # 現在タブは隠れていても描く
        (visible, "v-dup", True),  # 同じスレの重複は1件だけ
    ]
    now, later = split_render_targets(pairs, current)
    assert [t.dat_name for t, _v in now] == ["2", "1"]
    assert [t.dat_name for t, _v in later] == ["3"]


def test_skinpath_uri_is_cached(tmp_path):
    (tmp_path / "Res.html").write_text(
        "<dt><NUMBER/> <NAME/></dt><dd><MESSAGE/></dd>"
        "<img src=\"<SKINPATH/>x.png\">", encoding="utf-8")
    skin = Skin(tmp_path)
    first = skin.skinpath_uri
    assert first.endswith("/")
    assert skin.skinpath_uri is first  # 解決し直さない
    thread = Thread(board_url="https://e.5ch.io/t/", dat_name="1",
                    title="t",
                    res_list=[Res(number=1, name="名無し", mail="", date_id="", body="本文")])
    html = skin.render_thread(thread, {1: "本文<br>改行"})
    assert f"{first}x.png" in html


def test_render_without_messagenobr_and_with_it(tmp_path):
    (tmp_path / "Res.html").write_text(
        "<dd><MESSAGENOBR/></dd>", encoding="utf-8")
    skin = Skin(tmp_path)
    thread = Thread(board_url="https://e.5ch.io/t/", dat_name="1",
                    title="t",
                    res_list=[Res(number=1, name="n", mail="", date_id="", body="a")])
    assert "a b" in skin.render_thread(thread, {1: "a<br>b"})


def test_readstate_version_bumps_on_mark_read():
    state = ReadState()
    assert state.version == 0
    state.mark_read("https://e.5ch.io/t/", "1", 10)
    assert state.version == 1
    assert state.read_count("https://e.5ch.io/t/", "1") == 10


class _FakeReadState:
    def __init__(self):
        self.version = 0
        self.calls = 0
        self.reads = {}

    def read_count(self, board_url, dat_name):
        self.calls += 1
        return self.reads.get((board_url, dat_name), 0)


def _tabcolor_host():
    host = object.__new__(TabColorOpsMixin)
    host.settings = SimpleNamespace(
        tab_colors={}, theme="light", auto_reload=False,
        popular_threshold=3)
    host.tabs = {}
    host._board_unread = {}
    host._board_thread_counts = {
        "https://e.5ch.io/t/": [(str(i), 100) for i in range(50)]}
    host._board_counts_version = 1
    host.current_board = None
    host.board_threads = []
    host.read_state = _FakeReadState()
    return host


def test_board_unread_scan_skipped_when_material_unchanged():
    host = _tabcolor_host()
    host._sync_board_unread()
    first_calls = host.read_state.calls
    assert first_calls > 0
    # 材料が同じなら全スレ走査をやり直さない（1秒タイマー対策）
    host._sync_board_unread()
    host._sync_board_unread()
    assert host.read_state.calls == first_calls
    # 既読が進んだら再計算する
    host.read_state.version += 1
    host.read_state.reads[("https://e.5ch.io/t/", "0")] = 50
    host._sync_board_unread()
    assert host.read_state.calls > first_calls
    assert host._board_unread["https://e.5ch.io/t/"] is True
    # subject スナップショットが更新されたら再計算する
    calls = host.read_state.calls
    host._board_counts_version += 1
    host._sync_board_unread()
    assert host.read_state.calls > calls


def test_thread_for_view_uses_binding():
    host = _tabcolor_host()
    thread = Thread(board_url="https://e.5ch.io/t/", dat_name="1")
    view = SimpleNamespace(_thread_ref=thread)
    host.tabs = {("https://e.5ch.io/t/", "1"): (thread, view)}
    assert host._thread_for_view(view) is thread
    # 閉じたタブの束縛は使わない
    host.tabs = {}
    assert host._thread_for_view(view) is None
    # 未束縛でも探して束縛する
    view2 = SimpleNamespace()
    host.tabs = {("https://e.5ch.io/t/", "1"): (thread, view2)}
    assert host._thread_for_view(view2) is thread
    assert view2._thread_ref is thread


def test_sanitized_tab_colors_cached_until_settings_change():
    host = _tabcolor_host()
    first = host._sanitized_tab_colors()
    assert host._sanitized_tab_colors() is first
    host.settings.tab_colors = {"mode": "custom", "display": "mark"}
    changed = host._sanitized_tab_colors()
    assert changed is not first
    assert changed["mode"] == "custom"
    # その場で書き換えても拾う
    host.settings.tab_colors["mode"] = "auto"
    assert host._sanitized_tab_colors()["mode"] == "auto"


def test_gui_wiring_defers_hidden_and_batches_thumbnails():
    viewops = _src("viewops.py")
    rerender = viewops[viewops.index("def _rerender_all_tabs"):]
    rerender = rerender[:rerender.index("def set_always_on_top")]
    assert "split_render_targets" in rerender
    assert "_font_rerender_pending = True" in rerender
    # 保留はタブ切替で消費される（既存経路）
    threadops = _src("threadops.py")
    assert "_font_rerender_pending" in threadops
    assert "_body_html_cached" in threadops
    # スキン反映も同じ後回し経路（全タブ即時描画をしない）
    app = _src("app.py")
    reload_skin = app[app.index("def reload_skin"):]
    reload_skin = reload_skin[:reload_skin.index("def apply_column")]
    assert "self._rerender_all_tabs()" in reload_skin
    assert "self.render_thread_tab(thread)" not in reload_skin
    # サムネイルは溜めてまとめて当てる＋デコード済みキャッシュ
    popupops = _src("popupops.py")
    assert "def _queue_thumbnail" in popupops
    assert "def _flush_thumbnails" in popupops
    assert "_thumbnail_pixmap_cache" in popupops
    on_thumb = popupops[popupops.index("def _on_thumbnail"):]
    assert "markContentsDirty" not in on_thumb
    # subject の二重詰め直し回避と一覧の再描画停止
    boardops = _src("boardops.py")
    assert "_shown_subject_fingerprint" in boardops
    assert "setUpdatesEnabled(False)" in boardops
    assert "setUpdatesEnabled(True)" in boardops
    # タブ色は変わったときだけ触る
    tabcolorops = _src("tabcolorops.py")
    assert "_applied_tab_appearances" in tabcolorops
    assert "_board_unread_signature" in tabcolorops


def test_board_model_unchanged():
    # 既存モデルの形を変えていないことの確認
    board = Board(name="板", url="https://e.5ch.io/t/")
    assert board.subject_url.endswith("subject.txt")
