"""過去ログ表示（混在・過去ログタブ）の回帰テスト。"""

import json
from pathlib import Path

from openjane.config import Settings
from openjane.keyconf import DEFAULT_ACTIONS, DEFAULT_GESTURES
from openjane.model import Board
from openjane.pastlog import (folder_signature, is_past_board,
                              make_past_board, real_board_url,
                              scan_past_threads)

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"
BOARD_URL = "https://greta.5ch.io/poverty/"


def _write_dat(folder: Path, key: str, title: str, count: int,
               idx: bool = True):
    folder.mkdir(parents=True, exist_ok=True)
    lines = []
    for i in range(1, count + 1):
        lines.append(
            f"名無し<>sage<>2026/12/22(火) 00:00:0{i}.00 "
            f"ID:abc{i}<> 本文{i} <>{title if i == 1 else ''}")
    (folder / f"{key}.dat").write_bytes(
        ("\n".join(lines) + "\n").encode("cp932"))
    if idx:
        (folder / f"{key}.idx").write_bytes(
            "\r\n".join([title, "", str(count), "0", "",
                         BOARD_URL.rstrip("/"), "0", "0", "", "",
                         "0", "0", "0"]).encode("cp932"))


def test_scan_past_threads_excludes_current_and_sorts_new_first(
        tmp_path):
    _write_dat(tmp_path, "1700000000", "古い過去ログ", 3)
    _write_dat(tmp_path, "1800000000", "現行スレ", 5)
    _write_dat(tmp_path, "1750000000", "新しい過去ログ", 2,
               idx=False)
    _write_dat(tmp_path, "1900000000", "空ではないが現行", 1)
    (tmp_path / "subject.dat").write_bytes(b"x")
    (tmp_path / "1650000000.dat").write_bytes(b"")

    threads = scan_past_threads(
        tmp_path, BOARD_URL,
        current_keys={"1800000000", "1900000000"})
    assert [(t.dat_name, t.title, t.res_count) for t in threads] == [
        # idx無しはスレタイだけ先頭行から取り、レス数は
        # 数えない（dat本文を全部読まないため0＝空欄）
        ("1750000000", "新しい過去ログ", 0),
        ("1700000000", "古い過去ログ", 3)]
    assert all(t.past_log and t.dat_dropped for t in threads)
    assert all(t.board_url == BOARD_URL for t in threads)


def test_scan_past_threads_idx_broken_falls_back_to_dat(tmp_path):
    _write_dat(tmp_path, "1700000000", "dat側タイトル", 4)
    (tmp_path / "1700000000.idx").write_bytes(b"\xff\xfe broken")
    threads = scan_past_threads(tmp_path, BOARD_URL)
    assert len(threads) == 1
    assert threads[0].title == "dat側タイトル"
    # 壊れたidxでもdat本文は数えない
    assert threads[0].res_count == 0
    assert scan_past_threads(tmp_path / "missing", BOARD_URL) == []


def test_folder_signature_changes_with_dat(tmp_path):
    _write_dat(tmp_path, "1700000000", "題", 1)
    before = folder_signature(tmp_path)
    _write_dat(tmp_path, "1700000001", "題2", 1)
    assert folder_signature(tmp_path) != before


def test_past_board_identity():
    board = Board(name="ニュー速(嫌儲)", url=BOARD_URL,
                  category="実況")
    virtual = make_past_board(board)
    assert is_past_board(virtual)
    assert not is_past_board(board)
    assert virtual.name == "ニュー速(嫌儲)（過去ログ）"
    assert virtual.url != board.url
    assert real_board_url(virtual.url) == BOARD_URL
    assert real_board_url(BOARD_URL) == BOARD_URL
    # 二重に付けない
    assert make_past_board(
        Board(name=virtual.name, url=BOARD_URL)).name == virtual.name


def test_setting_default_off_and_roundtrip(tmp_path):
    assert Settings().show_past_logs_in_list is False
    path = tmp_path / "config.json"
    Settings(show_past_logs_in_list=True).save(path)
    assert Settings.load(path).show_past_logs_in_list is True
    path.write_text(json.dumps(
        {"show_past_logs_in_list": "yes"}), encoding="utf-8")
    assert Settings.load(path).show_past_logs_in_list is False


def test_actions_assignable_unassigned():
    for name in ("past_logs_toggle", "past_log_list_new_tab"):
        assert DEFAULT_ACTIONS[name][0] == ""
        assert DEFAULT_ACTIONS[name][1]
        assert name not in DEFAULT_GESTURES.values()
    menus = (SRC / "menus.py").read_text(encoding="utf-8")
    assert '"past_logs_toggle": lambda:' in menus
    assert '"past_log_list_new_tab": lambda:' in menus
    assert 'list_menu.addAction(a["past_log_list_new_tab"])' in menus
    assert "self.past_logs_action.setCheckable(True)" in menus


def test_mixed_display_keeps_current_materials_clean():
    boardops = (SRC / "boardops.py").read_text(encoding="utf-8")
    show = boardops[boardops.index("def _show_subject"):]
    show = show[:show.index("def _thread_list_scroll")]
    # 現行キー判定はNG除去前、board_threads は現行だけ
    assert show.index("current_keys =") < show.index(
        "is_ng_thread")
    assert "self.board_threads = threads" in show
    assert "display_threads = threads + past_immediate" in show
    # 過去ログ走査は同期実行しない（起動・板切替で固まらない）
    assert "_past_log_signature" not in show
    assert "_request_past_threads" in show
    # 指紋に切替と表示中の過去ログが入る
    assert "show_past" in show
    # 過去ログは新着上位・太字の材料にしない
    assert "fetched_unread = not past and" in boardops
    # 過去ログも通常行（印・灰色斜体なし）
    assert "［過去］" not in boardops
    assert "past_fg" not in boardops
    assert "past_row" not in boardops


def test_past_tab_and_context_entries():
    boardops = (SRC / "boardops.py").read_text(encoding="utf-8")
    assert "if is_past_board(board):" in boardops
    assert "self._show_past_log_list(board)" in boardops
    menus = (SRC / "contextmenus.py").read_text(encoding="utf-8")
    assert menus.count("過去ログ一覧を新しいタブで開く") >= 2
    assert "スレ一覧に過去ログも表示する" in menus
    pastlog = (SRC / "pastlog.py").read_text(encoding="utf-8")
    assert "過去ログはありません" in pastlog
    assert "self.board_threads = []" in pastlog
    # 設定画面にも同じ切替がある
    settings = (SRC / "settings_dialog.py").read_text(
        encoding="utf-8")
    assert "show_past_logs_check" in settings
    assert "settings.show_past_logs_in_list" in settings


def test_past_log_off_hint_only_for_custom_log_dir():
    """Logs指定＋表示オフ（既定）で案内が出ること。

    指定しただけでは過去ログが一覧に出ないため、理由と
    オンにする場所を出す。表示オン／既定フォルダでは無言。
    """
    from types import SimpleNamespace

    from openjane.pastlog import PastLogOpsMixin, past_log_off_hint
    hint = past_log_off_hint("F:/SOFT/Jane Xeno/Logs", False)
    assert "過去ログは表示オフ" in hint
    assert "スレ一覧に過去ログも表示する" in hint
    assert past_log_off_hint("F:/SOFT/Jane Xeno/Logs", True) == ""
    assert past_log_off_hint("", False) == ""
    assert past_log_off_hint("  ", False) == ""

    class _Window(PastLogOpsMixin):
        pass

    window = _Window()
    window.settings = SimpleNamespace(
        log_dir_path="F:/SOFT/Jane Xeno/Logs",
        show_past_logs_in_list=False)
    assert window._past_log_off_hint_once() == hint
    # セッション中1回だけ（板を開くたび出さない）
    assert window._past_log_off_hint_once() == ""
    window.settings.show_past_logs_in_list = True
    window._past_log_off_hint_shown = False
    assert window._past_log_off_hint_once() == ""


def test_past_log_off_guidance_wiring():
    boardops = (SRC / "boardops.py").read_text(encoding="utf-8")
    # 表示オフ案内は最終メッセージへ毎回添える
    assert boardops.count("_past_status_note") >= 3
    assert boardops.count("_ensure_past_logs") >= 3
    settings = (SRC / "settings_dialog.py").read_text(
        encoding="utf-8")
    assert "既存Janeの Logs を指定しても" in settings
    app = (SRC / "app.py").read_text(encoding="utf-8")
    assert "_log_dir_note(prev_log)" in app
    pastlog = (SRC / "pastlog.py").read_text(encoding="utf-8")
    assert "ログフォルダの変更は再起動後に反映されます" in pastlog


def test_past_scan_fires_without_subject_cache(tmp_path):
    """subjectキャッシュ無し＋304等でも走査が発火すること。

    従来は _show_subject が呼ばれない経路（304・取得失敗・
    キャッシュ無し）で過去ログ走査自体が走らず、ステータス
    にも何も出なかった。
    """
    from types import SimpleNamespace

    from openjane.pastlog import PastLogOpsMixin

    board = Board(name="ニュー速(嫌儲)", url=BOARD_URL,
                  category="実況")
    shown = []
    messages = []

    class _Window(PastLogOpsMixin):
        def board_log(self, url):
            return SimpleNamespace(
                folder=tmp_path, load_subject=lambda: b"")

        def _show_subject(self, board, raw, display=None):
            shown.append((board.url, raw, display))
            # 走査中を模す
            self._past_scanning = {str(tmp_path): []}

        def statusBar(self):
            return SimpleNamespace(
                showMessage=messages.append)

    window = _Window()
    window.settings = SimpleNamespace(
        log_dir_path="F:/SOFT/Jane Xeno/Logs",
        show_past_logs_in_list=True)
    window.current_board = board
    window._thread_list_source = BOARD_URL
    note = window._ensure_past_logs(board)
    assert shown == [(BOARD_URL, b"", True)]
    assert "過去ログを読み込み中" in note

    # 別のリスト表示中は上書きせず理由を返す
    window._thread_list_source = ""
    shown.clear()
    note = window._ensure_past_logs(board)
    assert shown == []
    assert "別のリストを表示中" in note

    # 表示オフ＋カスタム指定では毎回理由が出る（1回だけに
    # しない。上書きされた後も最終メッセージで分かる）
    window.settings.show_past_logs_in_list = False
    assert "過去ログは表示オフ" in window._past_status_note(board)
    assert "過去ログは表示オフ" in window._past_status_note(board)


def test_toggle_on_forces_board_list_redisplay(tmp_path):
    """お気に入り表示中にオンにしても走査が発火すること。"""
    from types import SimpleNamespace

    from openjane.pastlog import PastLogOpsMixin

    board = Board(name="ニュー速(嫌儲)", url=BOARD_URL,
                  category="実況")
    shown = []
    messages = []

    class _Window(PastLogOpsMixin):
        def board_log(self, url):
            return SimpleNamespace(
                folder=tmp_path,
                load_subject=lambda: b"1700000000.dat<>x (1)\n")

        def _show_subject(self, board, raw, display=None):
            shown.append((board.url, display))
            self._past_scanning = {str(tmp_path): []}

        def statusBar(self):
            return SimpleNamespace(
                showMessage=messages.append)

    window = _Window()
    window.settings = SimpleNamespace(
        log_dir_path="F:/SOFT/Jane Xeno/Logs",
        show_past_logs_in_list=False,
        save=lambda path: None)
    window.config_dir = tmp_path
    window.current_board = board
    window._thread_list_source = ""  # お気に入り表示中
    window.set_show_past_logs(True)
    assert shown == [(BOARD_URL, True)]
    assert "過去ログを読み込み中" in messages[-1]


def test_past_status_not_overwritten_wiring():
    boardops = (SRC / "boardops.py").read_text(encoding="utf-8")
    # 板タブで同一板へ戻ったとき別リスト表示中なら出し直す
    assert "_thread_list_source" in boardops[
        boardops.index("def on_board_tab_changed"):
        boardops.index("def reload_thread_list")]
    # 走査完了が別リスト表示中でも無言で捨てない
    assert "板タブの一覧で表示します" in boardops
    app = (SRC / "app.py").read_text(encoding="utf-8")
    assert "_append_past_note(" in app


def test_scan_past_threads_reports_progress(tmp_path):
    """走査中も件数が進捗として出る（無言で固まって見えない）。"""
    for i in range(2001):
        _write_dat(tmp_path, str(1700000000 + i), f"題{i}", 1)
    progress = []
    threads = scan_past_threads(
        tmp_path, BOARD_URL, progress=progress.append)
    assert len(threads) == 2001
    assert progress == [2000]
    # dat本文を数える経路が戻っていないこと
    pastlog = (SRC / "pastlog.py").read_text(encoding="utf-8")
    assert "_dat_title_count" not in pastlog
    assert "過去ログを読み込み中… " in pastlog


def test_rebuild_board_index_creates_and_repairs_idx(tmp_path):
    """ボードを再構成: idx無し／壊れたidxをdat先頭行から作る。"""
    from openjane.pastlog import rebuild_board_index
    _write_dat(tmp_path, "1700000000", "idx無しスレ", 3,
               idx=False)
    _write_dat(tmp_path, "1750000000", "壊れたidxスレ", 2)
    (tmp_path / "1750000000.idx").write_bytes(b"\xff\xfe broken")
    _write_dat(tmp_path, "1800000000", "正常スレ", 5)
    (tmp_path / "1650000000.dat").write_bytes(b"")  # 空datは対象外
    (tmp_path / "subject.dat").write_bytes(b"x")
    before = (tmp_path / "1800000000.idx").read_bytes()

    progress = []
    result = rebuild_board_index(
        tmp_path, BOARD_URL,
        progress=lambda d, t: progress.append((d, t)))
    assert result["total"] == 3
    assert result["created"] == 1
    assert result["repaired"] == 1
    assert result["kept"] == 1
    assert not result["cancelled"]
    assert progress[-1] == (3, 3)
    # 正常なidxは触らない
    assert (tmp_path / "1800000000.idx").read_bytes() == before
    # 再構成後は過去ログとしてスレタイ付きで出る
    threads = scan_past_threads(tmp_path, BOARD_URL)
    assert [(t.dat_name, t.title) for t in threads] == [
        ("1800000000", "正常スレ"),
        ("1750000000", "壊れたidxスレ"),
        ("1700000000", "idx無しスレ")]
    # レス数は正常idx分だけ（本文は数えない）
    assert [t.res_count for t in threads] == [5, 0, 0]
    # 2回目は全部そのまま（レス数0でも書き直さない）
    again = rebuild_board_index(tmp_path, BOARD_URL)
    assert again["kept"] == 3
    assert again["created"] == again["repaired"] == 0
    assert scan_past_threads(tmp_path, BOARD_URL)[1].title == \
        "壊れたidxスレ"


def test_rebuild_board_index_cancel_and_missing(tmp_path):
    from openjane.pastlog import rebuild_board_index
    for i in range(5):
        _write_dat(tmp_path, str(1700000000 + i), f"題{i}",
                   1, idx=False)
    result = rebuild_board_index(
        tmp_path, BOARD_URL, is_cancelled=lambda: True)
    assert result["cancelled"] is True
    assert result["created"] == 0
    missing = rebuild_board_index(tmp_path / "missing", BOARD_URL)
    assert missing["total"] == 0


def test_board_rebuild_entries():
    assert DEFAULT_ACTIONS["board_rebuild"][0] == ""
    assert "ボードを再構成" in DEFAULT_ACTIONS["board_rebuild"][1]
    assert "board_rebuild" not in DEFAULT_GESTURES.values()
    menus = (SRC / "menus.py").read_text(encoding="utf-8")
    assert '"board_rebuild": lambda:' in menus
    assert 'board_menu.addAction(a["board_rebuild"])' in menus
    assert 'list_menu.addAction(a["board_rebuild"])' in menus
    context = (SRC / "contextmenus.py").read_text(encoding="utf-8")
    assert context.count('"ボードを再構成"') >= 2
    pastlog = (SRC / "pastlog.py").read_text(encoding="utf-8")
    # ワーカー実行＋進捗＋キャンセル、完了後に過去ログ表示オン
    assert "run_async_cancellable" in pastlog
    assert "QProgressDialog" in pastlog
    assert "set_show_past_logs(True)" in pastlog
    assert "_invalidate_past_cache(real.url)" in pastlog
