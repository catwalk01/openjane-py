"""スレ一覧カラム（増レス・最終取得・最終書込推定・！）の回帰テスト。"""
from pathlib import Path

from openjane.config import Settings
from openjane.listcolumns import (
    THREAD_COLUMNS, ListMetaStore, format_epoch, is_new_mark,
    sanitize_column_widths, sanitize_new_mark_hours,
    update_board_snapshot)
from openjane.readstate import ReadState

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"
BOARD = "https://example.5ch.io/test/"


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def test_columns_appended_without_moving_existing():
    # 既存列のインデックス（タイトル=1等）を壊さないよう末尾追加
    assert THREAD_COLUMNS[:8] == ["番号", "タイトル", "レス", "取得",
                                  "新着", "since", "勢い", "板"]
    assert THREAD_COLUMNS[8:] == ["増レス", "最終取得",
                                  "最終書込（推定）", "！"]


def test_baseline_has_no_delta_or_estimate_or_mark():
    # 初回取得は材料が無いので増レス・推定とも空、全件！にもしない
    snap = update_board_snapshot(None, [("100", 5), ("200", 3)], 1000)
    for meta in snap["threads"].values():
        assert meta["delta"] is None
        assert meta["est"] == 0
        assert meta["new"] is False


def test_delta_and_estimate_from_previous_subject():
    store = ListMetaStore()
    assert store.update(BOARD, [("100", 5), ("200", 3)], 1000)
    assert store.update(BOARD, [("100", 8), ("200", 3),
                                ("300", 1)], 2000)
    grown = store.meta(BOARD, "100")
    assert grown["delta"] == 3
    assert grown["est"] == 2000  # 増加を検知した時刻（推定上限）
    same = store.meta(BOARD, "200")
    assert same["delta"] == 0
    assert same["est"] == 0  # 増えていないので推定は作らない
    new = store.meta(BOARD, "300")
    assert new["delta"] is None
    assert new["new"] is True
    # 次回も増えなければ前回の推定を保つ
    assert store.update(BOARD, [("100", 8), ("200", 4),
                                ("300", 1)], 3000)
    assert store.meta(BOARD, "100")["est"] == 2000
    assert store.meta(BOARD, "100")["delta"] == 0
    assert store.meta(BOARD, "200")["est"] == 3000
    # 一覧から消えたスレは残らない
    assert store.update(BOARD, [("100", 9)], 4000)
    assert store.meta(BOARD, "200") is None


def test_same_subject_does_not_crush_delta():
    store = ListMetaStore()
    store.update(BOARD, [("100", 5)], 1000)
    store.update(BOARD, [("100", 8)], 2000)
    # 同じ内容の再取得では増レスを0に潰さない
    assert store.update(BOARD, [("100", 8)], 3000) is False
    assert store.meta(BOARD, "100")["delta"] == 3
    assert store.update(BOARD, [], 3000) is False
    assert store.update("", [("100", 9)], 3000) is False


def test_store_roundtrip_and_sanitize(tmp_path):
    store = ListMetaStore()
    store.update(BOARD, [("100", 5)], 1000)
    store.update(BOARD, [("100", 8), ("200", 1)], 2000)
    path = tmp_path / "listmeta.json"
    store.save(path)
    loaded = ListMetaStore.load(path)
    assert loaded.meta(BOARD, "100")["delta"] == 3
    assert loaded.meta(BOARD, "200")["new"] is True
    # 壊れたファイル・値で落ちない
    path.write_text('{"x": {"at": "bad", "threads": '
                    '{"1": {"count": -1}, "2": {"count": 3,'
                    ' "delta": "x", "est": null, "new": 1}}}}',
                    encoding="utf-8")
    loaded = ListMetaStore.load(path)
    assert loaded.meta("x", "1") is None
    meta = loaded.meta("x", "2")
    assert meta["delta"] is None and meta["est"] == 0
    assert meta["new"] is False
    path.write_text("not json", encoding="utf-8")
    assert ListMetaStore.load(path).boards == {}


def test_new_mark_by_newness_and_age():
    now = 1_700_000_000
    assert is_new_mark({"new": True}, 0, now, 24)
    assert is_new_mark(None, now - 3600, now, 24)
    assert not is_new_mark(None, now - 25 * 3600, now, 24)
    assert is_new_mark(None, now - 25 * 3600, now, 48)
    assert not is_new_mark(None, 0, now, 24)
    assert not is_new_mark({"new": False}, now + 3600, now, 1)


def test_sanitize_widths_and_hours_and_format():
    assert sanitize_column_widths(
        {"増レス": 80, "タイトル": 300, "未知": 10,
         "板": "x", "レス": 99999, "取得": 1}) == {
        "増レス": 80, "タイトル": 300, "レス": 800, "取得": 24}
    assert sanitize_column_widths(None) == {}
    assert sanitize_new_mark_hours(0) == 1
    assert sanitize_new_mark_hours("x") == 24
    assert sanitize_new_mark_hours(float("nan")) == 24
    assert format_epoch(0) == ""
    assert len(format_epoch(1_700_000_000)) == 14


def test_config_roundtrip(tmp_path):
    settings = Settings()
    settings.thread_column_widths = {"増レス": 90}
    settings.new_thread_mark_hours = 48
    path = tmp_path / "config.json"
    settings.save(path)
    loaded = Settings.load(path)
    assert loaded.thread_column_widths == {"増レス": 90}
    assert loaded.new_thread_mark_hours == 48
    path.write_text('{"thread_column_widths": {"増レス": "x"},'
                    ' "new_thread_mark_hours": null}',
                    encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.thread_column_widths == {}
    assert loaded.new_thread_mark_hours == 24


def test_opened_at_for_last_fetch():
    state = ReadState()
    assert state.opened_at(BOARD, "100") == 0
    state.mark_read(BOARD, "100", 5)
    assert state.opened_at(BOARD, "100") > 0


def test_wiring_fresh_only_and_estimate_labelled():
    boardops = _src("boardops.py")
    # 差分更新は新しく取得した subject のときだけ
    assert "def _show_subject(self, board: Board, raw: bytes,\n" \
        "                      fresh: bool = False," in boardops
    assert "if fresh and entries:" in boardops
    assert "_show_subject(board, result.body, fresh=True)" in boardops
    for name in ("favpatrolops.py", "nextthreadops.py"):
        assert "_show_subject(board, result.body, fresh=True)" \
            in _src(name)
    # キャッシュ表示・NG反映では更新しない
    assert "_show_subject(board, cached, display=True)" in boardops
    assert "_show_subject(board, raw)" in boardops
    # 推定であることを列名・ツールチップで明記
    assert "推定値です" in boardops
    assert "推定値です" in _src("app.py")
    # 列幅保持と表示/非表示・！時間設定の配線
    app = _src("app.py")
    assert "self._setup_thread_columns(header)" in app
    columnops = _src("columnops.py")
    assert "header.sectionResized.connect(" in columnops
    assert "def _save_column_widths" in columnops
    dialog = _src("settings_dialog.py")
    assert "COLUMNS = THREAD_COLUMNS" in dialog
    assert "new_thread_mark_hours" in dialog
    # ソート比較値を新列にも持たせる
    assert "-1 if delta is None else delta" in boardops
    assert "last_fetch, est, 1 if new_mark else 0" in boardops
