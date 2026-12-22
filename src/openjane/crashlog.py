"""crash.log への安全な例外記録。

Qt の仮想関数オーバーライドで RecursionError が起きると、
例外チェーンが「Error calling Python override of ...」の
入れ子で何百段にもなる。通常の traceback 整形はチェーンを
再帰的に辿るため整形自体が再帰上限に当たり、見出しの
時刻だけが大量に残る（2026-12-22 実機報告）。ここでは
チェーンを辿らず（chain=False）フレーム数にも上限を付け、
整形・書き込みの失敗で呼び出し側へ例外を漏らさない。
書き込み中の再入（整形失敗→excepthook→再度書き込み）も
スレッドローカルな目印で止める。
"""

from __future__ import annotations

import sys
import threading
import traceback
from datetime import datetime
from pathlib import Path

_local = threading.local()
_MAX_MESSAGE = 1000


def safe_format_exception(exc_type, exc, tb=None,
                          limit: int = 30) -> str:
    """例外チェーンを辿らずに整形する。失敗しても文字列を返す。"""
    try:
        if exc is not None:
            text = "".join(traceback.format_exception(
                exc, tb=tb, limit=limit, chain=False))
        elif exc_type is not None:
            text = f"{getattr(exc_type, '__name__', exc_type)}\n"
        else:
            text = "(例外情報なし)\n"
    except Exception:  # noqa: BLE001 - 整形失敗で落とさない
        try:
            message = str(exc)[:_MAX_MESSAGE]
        except Exception:  # noqa: BLE001
            message = "(メッセージ取得失敗)"
        name = getattr(exc_type, "__name__", None) \
            or type(exc).__name__
        text = f"{name}: {message}\n"
    if len(text) > 20000:
        text = text[:20000] + "…（長いため省略）\n"
    return text


def append_crash_log(log_dir, exc_type, exc, tb=None) -> bool:
    """crash.log へ見出し付きで1回分を追記する。

    見出しと本文を1回の write で書く（途中で失敗して
    空の見出しだけ残らないように）。再入・失敗時は False。
    """
    if log_dir is None or getattr(_local, "writing", False):
        return False
    _local.writing = True
    try:
        folder = Path(log_dir)
        folder.mkdir(parents=True, exist_ok=True)
        body = safe_format_exception(exc_type, exc, tb)
        with open(folder / "crash.log", "a",
                  encoding="utf-8") as f:
            f.write(f"\n=== {datetime.now().isoformat()} ===\n"
                    + body)
        return True
    except Exception:  # noqa: BLE001 - 記録失敗で落とさない
        return False
    finally:
        _local.writing = False


def append_step_log(log_dir, message) -> bool:
    """進行メモ（load_thread 等）を crash.log へ1行追記する。

    従来は呼び出し側が直接 open していたため、Log フォルダが
    無い・書けないだけでスレを開く／描画する処理自体が
    例外で止まっていた（open_tab 成功後の記録失敗では
    「開けませんでした」と誤表示して取得も止まった）。
    例外記録と同じく、失敗・再入では False で落とさない。
    """
    if log_dir is None or getattr(_local, "writing", False):
        return False
    _local.writing = True
    try:
        folder = Path(log_dir)
        folder.mkdir(parents=True, exist_ok=True)
        text = str(message)[:_MAX_MESSAGE].replace("\n", " ")
        with open(folder / "crash.log", "a",
                  encoding="utf-8") as f:
            f.write(f"[{datetime.now().isoformat()}] {text}\n")
        return True
    except Exception:  # noqa: BLE001 - 記録失敗で落とさない
        return False
    finally:
        _local.writing = False


def append_current_exception(log_dir) -> bool:
    """except ブロック内で現在の例外を crash.log へ残す。"""
    exc_type, exc, tb = sys.exc_info()
    if exc is None:
        return False
    return append_crash_log(log_dir, exc_type, exc, tb)
