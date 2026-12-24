"""描画まわりの小さなキャッシュ／後回し判定（Qt非依存）。

タブ切替・リロードで一瞬固まる主因は、非表示タブまで含めた
全タブ再描画（1000レスで1タブ約100ms級）と、同じ本文HTML・
サムネイルの作り直しだった。ここに置く部品で、見えている
タブだけ描き、同じ入力は作り直さないようにする。
"""

from __future__ import annotations


class BoundedCache:
    """上限付きの単純キャッシュ（古い順に捨てる）。

    本文HTML（文字列キー）やデコード済みサムネイル（URLキー）の
    ように、同じ入力で同じ結果になるものの作り直しを避ける。
    値は呼び出し側が不変として扱うこと（共有される）。
    """

    def __init__(self, limit: int = 2000):
        self.limit = max(1, limit)
        self._items: dict = {}

    def get(self, key, default=None):
        # ヒットしたら新しさだけ更新する（よく使うものを残す）
        try:
            value = self._items.pop(key)
        except KeyError:
            return default
        self._items[key] = value
        return value

    def put(self, key, value) -> None:
        self._items.pop(key, None)
        self._items[key] = value
        while len(self._items) > self.limit:
            self._items.pop(next(iter(self._items)))

    def resize(self, limit: int) -> None:
        """容量を変更し、超えた分は古い順に捨てる。"""
        self.limit = max(1, limit)
        while len(self._items) > self.limit:
            self._items.pop(next(iter(self._items)))

    def clear(self) -> None:
        self._items.clear()

    def discard(self, key) -> bool:
        """1件だけ捨てる。捨てたら True。"""
        return self._items.pop(key, None) is not None

    def __len__(self) -> int:
        return len(self._items)

    def __contains__(self, key) -> bool:
        return key in self._items


def split_render_targets(pairs, current=None):
    """全タブ再描画の対象を「今描く」と「表示時に後回し」に分ける。

    pairs: (thread, view, visible) の列。重複スレ（重複タブで
    同じ Thread を共有する等）は最初の1件だけ残す。表示中
    （分割の両側・分離ウィンドウ含む）と現在のスレは今描き、
    非表示タブは表示されたときに描くよう後回しにする。
    戻り値 (now, later) はどちらも (thread, view) の列で、
    入力順を保つ。
    """
    now: list = []
    later: list = []
    seen: set[int] = set()
    for thread, view, visible in pairs:
        if id(thread) in seen:
            continue
        seen.add(id(thread))
        if visible or thread is current:
            now.append((thread, view))
        else:
            later.append((thread, view))
    return now, later
