"""非同期実行 — コールバックは必ずGUIスレッドで実行する。"""

from __future__ import annotations

import threading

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

    def __init__(self, parent: QObject, on_done, on_failed,
                 on_finished, on_progress=None):
        super().__init__(parent)
        self._on_done = on_done
        self._on_failed = on_failed
        self._on_finished = on_finished
        self._on_progress = on_progress

    @Slot(object)
    def done(self, result) -> None:
        self._on_done(result)

    @Slot(str)
    def failed(self, message: str) -> None:
        self._on_failed(message)

    @Slot(object)
    def progress(self, value) -> None:
        if self._on_progress is None:
            return
        try:
            self._on_progress(value)
        except Exception:  # noqa: BLE001 - 進捗表示で本体を止めない
            # 進捗は表示だけ。完了・失敗のコールバックは
            # 別途保護されており、ここで例外を上げると
            # GUIスレッドのスロット例外になってしまう。
            # 繰り返し呼ばれるため報告もしない（報告自体が
            # 進捗間隔で積み重なる）
            pass

    @Slot()
    def finished(self) -> None:
        self._on_finished()


def _report_callback_error(parent, exc) -> None:
    """コールバック例外の理由表示。表示自体で落ちない。"""
    try:
        from .crashlog import append_current_exception
        append_current_exception(
            getattr(parent, "log_dir", None))
    except Exception:  # noqa: BLE001
        pass
    # 送信中フラグは表示より先に解く（表示で落ちても
    # 「送信中…」を残さない）
    if hasattr(parent, "_posting"):
        parent._posting = False
    if hasattr(parent, "post_button"):
        try:
            parent.post_button.setEnabled(True)
        except Exception:  # noqa: BLE001
            pass
    status_bar = getattr(parent, "statusBar", None)
    if callable(status_bar):
        try:
            status_bar().showMessage(
                f"エラー: {type(exc).__name__}: {exc}")
            return
        except Exception:  # noqa: BLE001
            pass
    if hasattr(parent, "status_label"):
        # 書き込み画面等、ステータスバーが無い親でも
        # 理由を出し、送信中表示を残さない
        try:
            parent.status_label.setText(
                f"エラー: {type(exc).__name__}: {exc}")
        except Exception:  # noqa: BLE001
            pass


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
            _report_callback_error(parent, e)

    if on_error is None:
        def on_error(message: str) -> None:
            status_bar = getattr(parent, "statusBar", None)
            if callable(status_bar):
                status_bar().showMessage(f"エラー: {message}")
            elif hasattr(parent, "status_label"):
                parent.status_label.setText(f"エラー: {message}")
                if hasattr(parent, "post_button"):
                    parent.post_button.setEnabled(True)

    _on_error = on_error

    def safe_on_error(message: str) -> None:
        # エラー処理自体が落ちても送信中表示を残さない
        try:
            _on_error(message)
        except Exception as e:  # noqa: BLE001
            _report_callback_error(parent, e)

    def cleanup() -> None:
        if job in jobs:
            jobs.remove(job)
        receiver.deleteLater()

    receiver = _CallbackReceiver(parent, safe_callback,
                                 safe_on_error, cleanup)
    job = (thread, worker, receiver)
    jobs.append(job)
    thread.finished.connect(receiver.finished)
    worker.done.connect(receiver.done)
    worker.done.connect(thread.quit)
    worker.failed.connect(receiver.failed)
    worker.failed.connect(thread.quit)
    thread.start()




class _ProgressWorker(QObject):
    """進捗通知とキャンセル付きワーカー。

    fn(progress, is_cancelled) をワーカースレッドで実行する。
    progress(value) はGUIスレッドへキュー配送される。
    is_cancelled() はキャンセル要求済みかを返す。
    """

    progress = Signal(object)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, cancel_event):
        super().__init__()
        self.fn = fn
        self._cancel_event = cancel_event

    def run(self):
        try:
            result = self.fn(self.progress.emit,
                             self._cancel_event.is_set)
            self.done.emit(result)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(f"{type(e).__name__}: {e}")


def run_async_cancellable(parent: QObject, fn, callback,
                          on_error=None, on_progress=None):
    """進捗・キャンセル付きで fn を実行し、キャンセル用
    threading.Event を返す（set() で要求）。

    コールバック・進捗・エラーはすべてGUIスレッドで呼ばれる。
    数GBのファイルコピー等、GUIを塞いではいけない長時間処理用。
    """
    cancel_event = threading.Event()
    thread = QThread(parent)
    worker = _ProgressWorker(fn, cancel_event)
    jobs = getattr(parent, "_async_jobs", None)
    if jobs is None:
        jobs = parent._async_jobs = []
    worker.moveToThread(thread)
    thread.started.connect(worker.run)

    def safe_callback(result):
        try:
            callback(result)
        except Exception as e:  # noqa: BLE001
            _report_callback_error(parent, e)

    if on_error is None:
        def on_error(message: str) -> None:
            status_bar = getattr(parent, "statusBar", None)
            if callable(status_bar):
                status_bar().showMessage(f"エラー: {message}")

    _on_error = on_error

    def safe_on_error(message: str) -> None:
        try:
            _on_error(message)
        except Exception as e:  # noqa: BLE001
            _report_callback_error(parent, e)

    def cleanup() -> None:
        if job in jobs:
            jobs.remove(job)
        receiver.deleteLater()

    receiver = _CallbackReceiver(parent, safe_callback,
                                 safe_on_error,
                                 cleanup, on_progress)
    job = (thread, worker, receiver)
    jobs.append(job)
    thread.finished.connect(receiver.finished)
    worker.progress.connect(receiver.progress)
    worker.done.connect(receiver.done)
    worker.done.connect(thread.quit)
    worker.failed.connect(receiver.failed)
    worker.failed.connect(thread.quit)
    thread.start()
    return cancel_event
