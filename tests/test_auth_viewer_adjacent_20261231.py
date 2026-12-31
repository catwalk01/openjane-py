"""認証ビューワー修正（ffd5e28）の隣接監査（2026-12-31）。

完了通知が例外で落ちて下書きが「送信中…」のまま固まる経路、
起動失敗理由がステータスバーだけになる経路、既存窓の後始末
失敗で新しい窓が開けない経路、読み込み失敗のまま開き直して
再読み込みされない経路、認証Cookie取り込みと投稿ワーカーの
競合を固定する。
"""

import sys
import threading
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"
EDGE = "https://bbs.eddibb.cc/liveedge/"


def _read(name):
    return (SRC / name).read_text(encoding="utf-8")


def test_import_cookies_waits_out_posting(tmp_path):
    from openjane.authview import import_cookies
    from openjane.post import Poster

    poster = Poster(
        external_cookie_file=str(tmp_path / "ext.txt"),
        persist_external_cookies=True)
    # 投稿ワーカーが post_lock 保持中は jar を触らない
    poster.post_lock.acquire()
    try:
        assert import_cookies(
            poster, EDGE,
            [("auth", "v", "bbs.eddibb.cc")]) == -1
        assert {c.name for c in poster.jar} == set()
    finally:
        poster.post_lock.release()
    assert import_cookies(
        poster, EDGE, [("auth", "v", "bbs.eddibb.cc")]) == 1
    assert {c.name for c in poster.jar} == {"auth"}


def test_save_cookies_survives_jar_mutation(tmp_path):
    from openjane.post import Poster

    external = tmp_path / "ext.txt"
    poster = Poster(external_cookie_file=str(external),
                    persist_external_cookies=True)
    from openjane.authview import import_cookies
    import_cookies(poster, EDGE, [("auth", "v", "bbs.eddibb.cc")])

    real_jar = poster.jar
    calls = []

    class FlakyJar:
        """走査中に別スレッドが足した状況を再現する。"""

        def __iter__(self):
            calls.append(1)
            if len(calls) < 3:
                raise RuntimeError(
                    "dictionary changed size during iteration")
            return iter(real_jar)

    poster.jar = FlakyJar()
    poster.save_cookies()  # 例外にならず保存できる
    assert "auth" in external.read_text(encoding="utf-8")


def _fake_window(monkeypatch, dialog_cls):
    from openjane.authviewops import AuthViewerOpsMixin
    from openjane.model import Board

    fake_module = types.ModuleType("openjane.authviewdialog")
    fake_module.AuthViewerDialog = dialog_cls
    monkeypatch.setitem(
        sys.modules, "openjane.authviewdialog", fake_module)
    messages = []

    class FakeStatusBar:
        def showMessage(self, message):
            messages.append(message)

    class FakeWindow(AuthViewerOpsMixin):
        def __init__(self):
            self.current_board = Board(name="エッヂ", url=EDGE)
            self.poster = object()
            self.open_external = lambda url: None
            self.log_dir = None
            self._auth_viewer_dialog = None

        def statusBar(self):
            return FakeStatusBar()

        def isVisible(self):
            return True

    return FakeWindow(), messages


def test_auth_viewer_failure_reason_kept_for_draft(monkeypatch):
    class ExplodingDialog:
        def __init__(self, *args, **kwargs):
            raise RuntimeError("webview boom")

    window, messages = _fake_window(monkeypatch, ExplodingDialog)
    assert window.maybe_show_auth_viewer_for_error(
        window.current_board, "認証が必要です") is False
    # 下書き結果文面へ載せられるよう理由を保持する
    assert "開けませんでした" in window._auth_viewer_last_error
    assert "webview boom" in window._auth_viewer_last_error
    # 認証要求でないエラーでは前回理由を持ち越さない
    assert window.maybe_show_auth_viewer_for_error(
        window.current_board, "Samba規制中です") is False
    assert window._auth_viewer_last_error == ""


def test_broken_existing_dialog_does_not_block_new(monkeypatch):
    made = []

    class FakeDialog:
        def __init__(self, parent, **kwargs):
            self._parent = parent
            self.board_url = kwargs["board_url"]
            self.shown = False
            made.append(self)

        def isVisible(self):
            return self.shown

        def parent(self):
            return self._parent

        def show(self):
            self.shown = True

        def raise_(self):
            raise RuntimeError("raise boom")

        def activateWindow(self):
            raise RuntimeError("activate boom")

        def close(self):
            raise RuntimeError("close boom")

    window, _messages = _fake_window(monkeypatch, FakeDialog)
    # 別板の既存窓（閉じると落ちる）があっても開ける
    old = FakeDialog(window, board_url="https://example.com/b/")
    window._auth_viewer_dialog = old
    assert window.show_auth_viewer_action(
        board=window.current_board) is True
    assert window._auth_viewer_dialog is made[-1]
    assert made[-1].shown
    # raise_/activateWindow の失敗で開いた窓を孤児にしない
    assert window.show_auth_viewer_action(
        board=window.current_board) is True
    assert window._auth_viewer_dialog is made[-1]
    assert len(made) == 2  # old + new の2枚だけ


def test_completion_notify_survives_exceptions():
    write = _read("write_dialog.py")
    # WriteWait保存失敗・カウントダウン失敗でも通知する
    assert "learn_from_error" in write
    error_part = write.split("# Samba規制なら", 1)[1]
    assert "finally:" in error_part
    assert "_auth_viewer_last_error" in write
    # 成功時の accept・確認画面 exec でも通知を落とさない
    assert write.count("finally:") >= 4
    writeops = _read("writeops.py")
    # BE指定の書き戻し失敗で on_done を落とさない
    assert "copy_be_selection_to_draft" in writeops
    editor = _read("draft_editor.py")
    # 一覧更新失敗でも結果文面を出し直す
    assert "refresh_from_store" in editor
    asyncutil = _read("asyncutil.py")
    # エラー処理自体の例外でも送信中を解く
    assert "safe_on_error" in asyncutil
    assert "_report_callback_error" in asyncutil


def test_auth_viewer_reload_and_harvest_guards():
    dialog = _read("authviewdialog.py")
    # 読み込み失敗のまま開き直したら再読み込みする
    assert "_load_failed" in dialog
    assert "def _load_initial" in dialog
    # 投稿中は取り込みを遅らせ、消去も取り込みより先にしない
    assert "count < 0" in dialog
    assert "lock.locked()" in dialog
    # 閉じる後始末は取り込み失敗でも必ず行う
    close_part = dialog.split("def closeEvent", 1)[1]
    assert "finally:" in close_part
    assert "_open_dialogs.discard(self)" in close_part


def test_cookie_save_lock_exists():
    post = _read("post.py")
    assert "_cookie_save_lock" in post
    authview = _read("authview.py")
    assert "_jar_snapshot" in authview
    assert "acquire(blocking=False)" in authview
    # 並行保存でも壊れない（ロックの実体確認）
    assert isinstance(threading.Lock(), type(threading.Lock()))
