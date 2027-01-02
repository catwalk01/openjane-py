"""認証ビューワー不動・下書き送信中固まりの回帰（2026-12-31）。

下書き欄から認証が必要な外部板へ直接投稿すると、認証
ビューワーが前面に出ず、下書き欄が「送信中…」のまま固まり、
理由もステータスバーに出なかった。起動例外が書き込み完了
処理を巻き込んで下書き側への完了通知を落とす経路と、
表示前の setUrl で認証ページが白紙になる経路（推定）を固定。
結果文面はコピー可能にする。
"""

import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"


def _read(name):
    return (SRC / name).read_text(encoding="utf-8")


def test_auth_viewer_failure_returns_false_with_reason(monkeypatch):
    from openjane.authviewops import AuthViewerOpsMixin
    from openjane.model import Board

    fake_dialog_module = types.ModuleType(
        "openjane.authviewdialog")

    class ExplodingDialog:
        def __init__(self, *args, **kwargs):
            raise RuntimeError("webview boom")

    fake_dialog_module.AuthViewerDialog = ExplodingDialog
    monkeypatch.setitem(
        sys.modules, "openjane.authviewdialog",
        fake_dialog_module)

    messages = []

    class FakeStatusBar:
        def showMessage(self, message):
            messages.append(message)

    class FakeWindow(AuthViewerOpsMixin):
        def __init__(self):
            self.current_board = Board(
                name="エッヂ", url="https://bbs.eddibb.cc/liveedge/")
            self.poster = object()
            self.open_external = lambda url: None
            self.log_dir = None
            self._auth_viewer_dialog = None

        def statusBar(self):
            return FakeStatusBar()

        def isVisible(self):
            return True

    window = FakeWindow()
    # 起動例外を投げ返さず False＋理由（呼び出し側の完了
    # 通知を落とさない）
    assert window.maybe_show_auth_viewer_for_error(
        window.current_board, "認証が必要です") is False
    assert messages and "開けませんでした" in messages[-1]
    assert "bbs.eddibb.cc" in messages[-1]
    # 認証要求でないエラーでは開かない
    assert window.maybe_show_auth_viewer_for_error(
        window.current_board, "Samba規制中です") is False


def test_write_dialog_notifies_draft_even_if_auth_viewer_fails():
    write = _read("write_dialog.py")
    # 認証ビューワー起動は例外を握り、案内を結果文面へ含める
    assert "except Exception as exc:" in write
    assert "認証ビューワーを開けませんでした" in write
    assert "認証ビューワーを開きました" in write
    # 親は常にメインウィンドウ（非モーダル書き込み画面を
    # 閉じても認証窓が一緒に破棄されない）
    assert "parent=self.window" in write
    # 完了通知は認証ビューワー処理の後でも必ず届く位置にある
    assert write.index("auth_note") < write.index(
        "self._notify_direct(\n                    False, "
        "f\"エラー: {result.message}\"")


def test_auth_viewer_defers_initial_load_until_shown():
    dialog = _read("authviewdialog.py")
    # 表示前に setUrl しない（白紙化の推定原因）
    init_part = dialog.split("def _fallback")[0]
    assert "self.open_url(initial)" not in init_part
    assert "_initial_loaded" in dialog
    assert "about:blank" in dialog
    # 理由表示は選択可能（コピーできる）
    assert "TextSelectableByMouse" in dialog


def test_draft_result_is_copyable():
    editor = _read("draft_editor.py")
    assert "結果をコピー" in editor
    assert "TextSelectableByMouse" in editor
    assert "def _copy_status" in editor
    assert "def _set_status" in editor
    # 完了通知は1回だけ（例外経路と競合しても二重に解けない）
    assert "done_once" in editor
    writeops = _read("writeops.py")
    assert "done_once" in writeops


def test_async_callback_failure_shows_reason_on_write_dialog():
    asyncutil = _read("asyncutil.py")
    # ステータスバーの無い親（書き込み画面）でも理由を出し
    # 送信中フラグを残さない
    assert 'hasattr(parent, "status_label")' in asyncutil
    assert "parent._posting = False" in asyncutil
