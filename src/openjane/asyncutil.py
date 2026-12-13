"""非同期実行 — コールバックは必ずGUIスレッドで実行する。"""

from __future__ import annotations

from PySide6.QtCore import QObject, QThread, Signal, Slot


def _fail_reason(result) -> str:
    """取得失敗の表示用理由。接続失敗（status=0）は理由文を出す。"""
    return getattr(result, "error", "") or str(result.status)


class Worker(QObject):
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn())
        except Exception as e:  # noqa: BLE001 — UIに知らせて固まらせない
            # console=False の exe では stderr が見えないため、
            # 例外を握り潰さず failed で画面側へ渡す
            self.failed.emit(f"{type(e).__name__}: {e}")


class _CallbackReceiver(QObject):
    """ワーカースレッドからの結果をGUIスレッドで受け取る。

    Signal を素の関数に connect すると、その関数は emit した
    ワーカースレッドで直接実行される。コールバックは setHtml や
    ステータスバー更新などGUI操作を行うため、ワーカースレッドで
    実行されると Python 例外を残さずネイティブクラッシュする
    （スレを開くと crash.log に何も残らず落ちていた原因）。
    GUIスレッドに属する QObject のスロット経由にすることで、
    Qt がキュー経由でGUIスレッドへ配送する。
    """

    def __init__(self, parent: QObject, on_done, on_failed, on_finished):
        super().__init__(parent)
        self._on_done = on_done
        self._on_failed = on_failed
        self._on_finished = on_finished

    @Slot(object)
    def done(self, result) -> None:
        self._on_done(result)

    @Slot(str)
    def failed(self, message: str) -> None:
        self._on_failed(message)

    @Slot()
    def finished(self) -> None:
        self._on_finished()


def run_async(parent: QObject, fn, callback, on_error=None) -> None:
    thread = QThread(parent)
    worker = Worker(fn)
    # worker/thread の参照を保持しないとGCで消え、結果が返ってこない
    jobs = getattr(parent, "_async_jobs", None)
    if jobs is None:
        jobs = parent._async_jobs = []
    worker.moveToThread(thread)
    thread.started.connect(worker.run)

    def safe_callback(result):
        try:
            callback(result)
        except Exception as e:  # noqa: BLE001 — GUIスレッドで落とさない
            import traceback
            log_dir = getattr(parent, "log_dir", None)
            if log_dir is not None:
                with open(log_dir / "crash.log", "a",
                          encoding="utf-8") as f:
                    f.write(traceback.format_exc() + "\n")
            status_bar = getattr(parent, "statusBar", None)
            if callable(status_bar):
                status_bar().showMessage(
                    f"エラー: {type(e).__name__}: {e}")

    if on_error is None:
        def on_error(message: str) -> None:
            status_bar = getattr(parent, "statusBar", None)
            if callable(status_bar):
                status_bar().showMessage(f"エラー: {message}")
            elif hasattr(parent, "status_label"):
                parent.status_label.setText(f"エラー: {message}")
                if hasattr(parent, "post_button"):
                    parent.post_button.setEnabled(True)

    def cleanup() -> None:
        if job in jobs:
            jobs.remove(job)
        receiver.deleteLater()

    receiver = _CallbackReceiver(parent, safe_callback, on_error, cleanup)
    job = (thread, worker, receiver)
    jobs.append(job)
    thread.finished.connect(receiver.finished)
    worker.done.connect(receiver.done)
    worker.done.connect(thread.quit)
    worker.failed.connect(receiver.failed)
    worker.failed.connect(thread.quit)
    thread.start()


