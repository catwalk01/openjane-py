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

    def __init__(self, limit: int = 2000, byte_limit: int = 0,
                 value_size=None):
        self.limit = max(1, limit)
        # byte_limit>0 のときは件数に加えて概算バイト数でも
        # 頭打ちにする（大きなピクスマップを件数だけで保持
        # するとメモリが際限なく膨らむため）。value_size は
        # 値→概算バイト数。0 以下はバイト上限なし
        self.byte_limit = max(0, int(byte_limit or 0))
        self._value_size = value_size
        self._sizes: dict = {}
        self._total_bytes = 0
        self._items: dict = {}

    def _size_of(self, value) -> int:
        if not self.byte_limit or self._value_size is None:
            return 0
        try:
            return max(0, int(self._value_size(value)))
        except (TypeError, ValueError):
            return 0

    def _evict(self) -> None:
        while len(self._items) > self.limit or (
                self.byte_limit
                and self._total_bytes > self.byte_limit
                and len(self._items) > 1):
            key = next(iter(self._items))
            self._items.pop(key)
            self._total_bytes -= self._sizes.pop(key, 0)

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
        self._total_bytes -= self._sizes.pop(key, 0)
        self._items[key] = value
        size = self._size_of(value)
        self._sizes[key] = size
        self._total_bytes += size
        self._evict()

    def resize(self, limit: int, byte_limit=None) -> None:
        """容量を変更し、超えた分は古い順に捨てる。

        byte_limit を渡すとバイト上限も切り替える。バイト
        上限を新たに付けた場合は保持済みの分も数え直す
        （付けた直後から上限が効くように）。
        """
        self.limit = max(1, limit)
        if byte_limit is not None:
            self.byte_limit = max(0, int(byte_limit or 0))
            self._sizes = {
                key: self._size_of(value)
                for key, value in self._items.items()}
            self._total_bytes = sum(self._sizes.values())
        self._evict()

    def clear(self) -> None:
        self._items.clear()
        self._sizes.clear()
        self._total_bytes = 0

    def discard(self, key) -> bool:
        """1件だけ捨てる。捨てたら True。"""
        self._total_bytes -= self._sizes.pop(key, 0)
        return self._items.pop(key, None) is not None

    @property
    def total_bytes(self) -> int:
        return self._total_bytes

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


def thumbnail_flush_delay_ms(first_queued_at, now,
                             quiet_ms: int = 180,
                             max_wait_ms: int = 600) -> int:
    """サムネイル表示の溜め込み待ち時間。

    取得完了が少しずつ届く間は静まるまで待ち（quiet_ms）、
    ただし最初に溜めてから max_wait_ms を超えて表示を
    遅らせない。60ms固定だと、タブ復帰時に前後数画面分が
    少しずつ届くたび文書の再レイアウトが走り、スクロール
    入力がその合間に詰まる。
    """
    elapsed_ms = max(0.0, (now - first_queued_at) * 1000.0)
    return int(max(0.0, min(quiet_ms, max_wait_ms - elapsed_ms)))


def thumbnail_needs_scroll_restore(min_image_top, scroll,
                                   pinned_latest: bool = False,
                                   pending_anchor: bool = False,
                                   at_bottom: bool = False) -> bool:
    """サムネイル挿入後にスクロール位置を当て直す必要があるか。

    画面上端より下の画像が伸びても上端の内容は動かない
    ので、当て直し（文書全体のレイアウト確定＋アンカー
    走査）は省ける。末尾固定中・当て直し保留中・画像位置
    が分からない場合は従来通り当てる。末尾にいるが固定
    されていない場合も当てる（画面内の画像が伸びると
    最新レスが画面外へ押し出され、末尾から離れてしまう
    ため。capture 側が末尾アンカーとして覚える）。
    """
    if pinned_latest or pending_anchor or at_bottom \
            or min_image_top is None:
        return True
    return min_image_top < scroll


def anchor_positions_slice(positions, target=None, upto_y=None):
    """アンカー位置一覧から必要な分だけ切り取る。

    target が見つかったら、upto_y を超えたアンカーを
    1つ含めたら、そこで打ち切る（従来の走査打ち切りと
    同じ結果を、キャッシュ済み一覧から返す）。
    """
    result = []
    for number, y in positions:
        result.append((number, y))
        if number == target:
            break
        if upto_y is not None and y > upto_y:
            break
    return result
