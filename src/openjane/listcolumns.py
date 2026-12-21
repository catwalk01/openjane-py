"""スレ一覧カラム（増レス・最終取得・最終書込推定・！）の純粋ロジック。

subject.txt から取れるのはレス数だけなので、
- 増レス: 前回取得した subject とのレス数差分
- 最終書込（推定）: レス数が増えたことを検知した時刻。
  実際の最終書込時刻ではなく「その時刻までに書かれていた」
  上限の推定値。列名・ツールチップで推定と明記し、
  実測のように見せない。初回取得時は材料が無いので空欄。
- ！: 前回 subject に無かった新規スレ、または作成から
  指定時間以内のスレ
を板ごとに保持し、再起動後も残るよう listmeta.json に保存する。
最終取得は既読管理（readstate）の opened（最後に取得／閲覧した
実測時刻）を使うので、ここでは保持しない。
"""

from __future__ import annotations

import json
import math
import os
import time
from pathlib import Path

# 既存列のインデックス（タイトル=1 等）を壊さないよう新列は末尾へ足す
THREAD_COLUMNS = ["番号", "タイトル", "レス", "取得", "新着", "since",
                  "勢い", "板", "増レス", "最終取得",
                  "最終書込（推定）", "！"]
DEFAULT_COLUMN_WIDTHS = {0: 40, 1: 420, 2: 44, 3: 44, 4: 44,
                         5: 104, 6: 52, 7: 110, 8: 48, 9: 104,
                         10: 104, 11: 28}
TITLE_COLUMN = 1
TITLE_MIN_WIDTH = 60
TITLE_MAX_WIDTH = 2000
COL_MOMENTUM = 6
COL_DELTA = 8
COL_LAST_FETCH = 9
COL_LAST_WRITE_EST = 10
COL_NEW_MARK = 11

DEFAULT_NEW_MARK_HOURS = 24
# 勢い着色（閾値以上の勢いセルを赤く太字にする）
DEFAULT_MOMENTUM_THRESHOLD = 10000
MAX_MOMENTUM_THRESHOLD = 10000000
DEFAULT_MOMENTUM_COLOR = "#d32f2f"
_MAX_BOARDS = 200


def sanitize_momentum_threshold(value) -> int:
    """勢い着色の閾値を安全な整数へ寄せる（壊れた値は既定）。"""
    if isinstance(value, bool) \
            or not isinstance(value, (int, float)) \
            or (isinstance(value, float)
                and not math.isfinite(value)):
        return DEFAULT_MOMENTUM_THRESHOLD
    return max(0, min(MAX_MOMENTUM_THRESHOLD, int(value)))


def sanitize_momentum_color(value) -> str:
    """勢い着色の文字色を #rrggbb へ寄せる（壊れた値は既定の赤）。"""
    if isinstance(value, str):
        color = value.strip().lower()
        if len(color) == 7 and color[0] == "#" and all(
                c in "0123456789abcdef" for c in color[1:]):
            return color
    return DEFAULT_MOMENTUM_COLOR


def momentum_highlighted(value, enabled, threshold) -> bool:
    """勢い値が着色対象か（表示丸めでなく生の値で判定する）。

    勢いが分からない行（空欄・数値でない・NaN）は着色しない。
    閾値ちょうどは「以上」として着色する。
    """
    if enabled is not True:
        return False
    if isinstance(value, bool) \
            or not isinstance(value, (int, float)) \
            or (isinstance(value, float)
                and not math.isfinite(value)):
        return False
    # 勢い0は未取得・空欄行の比較値でもあるので、閾値0でも
    # 空欄セルを着色しない
    return value > 0 and \
        value >= sanitize_momentum_threshold(threshold)


def sanitize_new_mark_hours(value) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or (isinstance(value, float) and not math.isfinite(value)):
        return DEFAULT_NEW_MARK_HOURS
    return max(1, min(24 * 30, int(value)))


def sanitize_column_widths(value) -> dict:
    """{列名: 幅px} を安全な形へ寄せる（未知列・壊れた値は落とす）。"""
    if not isinstance(value, dict):
        return {}
    out = {}
    for name, width in value.items():
        if name not in THREAD_COLUMNS:
            continue
        if isinstance(width, bool) \
                or not isinstance(width, (int, float)) \
                or (isinstance(width, float)
                    and not math.isfinite(width)):
            continue
        if name == "タイトル":
            # タイトルはドラッグで固定した幅だけが保存される
            # （保存が無ければ残り幅いっぱいの自動幅）
            out[name] = max(TITLE_MIN_WIDTH,
                            min(TITLE_MAX_WIDTH, int(width)))
        else:
            out[name] = max(24, min(800, int(width)))
    return out


def auto_title_width(viewport_width: int, other_widths) -> int:
    """自動幅時のタイトル列幅（表示中の他列を引いた残り）。

    ウィンドウが狭く残りが足りないときは最小幅を保ち、
    横スクロールで他列へ届くようにする。
    """
    others = sum(max(0, int(w or 0)) for w in other_widths)
    return max(TITLE_MIN_WIDTH, int(viewport_width or 0) - others)


def header_font_size(list_font_size) -> int:
    """見出し文字は一覧本体より少し小さくタイトにする。"""
    try:
        size = int(list_font_size or 13)
    except (TypeError, ValueError):
        size = 13
    return max(10, min(30, size - 2))


def title_display_width(viewport_width: int, other_widths,
                        title_auto: bool,
                        fixed_width: int | None = None) -> int:
    """表示するタイトル列幅。

    自動幅のときだけ残り幅いっぱいに広げる。ドラッグで固定した
    幅はそのまま表示する（下限として右端まで広げ直すと、
    狭めるドラッグが sectionResized のたびに即座に戻されて
    サイズ変更できなくなる）。固定で列合計が viewport に
    届かないとき右に余白が残るが、見出し全体の背景は
    QHeaderView 自体に当ててあるので色は揃う。"""
    if title_auto:
        return auto_title_width(viewport_width, other_widths)
    if fixed_width is None:
        return auto_title_width(viewport_width, other_widths)
    return clamp_dragged_width("タイトル", fixed_width)


def clamp_dragged_width(name: str, width: int) -> int:
    """ドラッグ中の表示幅を保存時の上下限へ寄せる。

    見出しの最小／最大は全列共通でしか設定できないため、
    タイトル最小60px・他列最大800pxという保存側の制限と
    表示がずれると、再起動した瞬間に幅が跳ねてしまう。
    """
    if name == "タイトル":
        return max(TITLE_MIN_WIDTH, min(TITLE_MAX_WIDTH, int(width)))
    return max(24, min(800, int(width)))


def column_widths_to_save(widths: dict, title_auto: bool) -> dict:
    """保存する列幅。既定と同じ他列は省き、タイトルは
    自動幅のとき保存しない（固定したときだけ残す）。"""
    out = {}
    for col, name in enumerate(THREAD_COLUMNS):
        width = widths.get(name)
        if isinstance(width, bool) \
                or not isinstance(width, (int, float)) \
                or (isinstance(width, float)
                    and not math.isfinite(width)):
            continue
        width = int(width)
        if name == "タイトル":
            if not title_auto and width >= 24:
                out[name] = max(TITLE_MIN_WIDTH,
                                min(TITLE_MAX_WIDTH, width))
        elif width >= 24 and width != DEFAULT_COLUMN_WIDTHS.get(col):
            out[name] = min(800, width)
    return out


def format_epoch(epoch) -> str:
    if not epoch:
        return ""
    try:
        return time.strftime("%y/%m/%d %H:%M",
                             time.localtime(int(epoch)))
    except (OverflowError, OSError, ValueError):
        return ""


def _sanitize_thread_meta(value) -> dict | None:
    if not isinstance(value, dict):
        return None
    count = value.get("count")
    if isinstance(count, bool) or not isinstance(count, int) \
            or count < 0:
        return None
    delta = value.get("delta")
    if isinstance(delta, bool) or not isinstance(delta, int):
        delta = None
    est = value.get("est")
    if isinstance(est, bool) or not isinstance(est, (int, float)) \
            or (isinstance(est, float) and not math.isfinite(est)) \
            or est < 0:
        est = 0
    return {"count": count, "delta": delta, "est": int(est),
            "new": value.get("new") is True}


def update_board_snapshot(prev: dict | None, entries, now: int) -> dict:
    """新しい subject から板のスナップショットを作る。

    entries は (dat_name, res_count) の列。prev が無い初回は
    差分の材料が無いので増レス・推定とも空（全件！にもしない）。
    """
    prev_threads = {}
    if isinstance(prev, dict) and isinstance(prev.get("threads"), dict):
        prev_threads = prev["threads"]
    baseline = not prev_threads
    threads = {}
    for dat_name, res_count in entries:
        count = max(0, int(res_count or 0))
        old = _sanitize_thread_meta(prev_threads.get(dat_name))
        if baseline or old is None:
            # 新規スレ（初回取得の全件は新規扱いしない）。
            # 最終書込は検知時刻までの推定として now を入れるが、
            # 初回は材料が無いので空欄のままにする
            threads[dat_name] = {
                "count": count,
                "delta": None,
                "est": 0 if baseline else now,
                "new": not baseline,
            }
            continue
        delta = count - old["count"]
        threads[dat_name] = {
            "count": count,
            "delta": delta,
            # 増えていたら検知時刻を推定上限として更新。
            # 増えていなければ前回の推定を保つ
            "est": now if delta > 0 else old["est"],
            "new": False,
        }
    return {"at": int(now), "threads": threads}


def is_new_mark(meta: dict | None, created: int, now: int,
                hours: int) -> bool:
    """！マークを付けるか（新規スレ／作成から指定時間以内）。"""
    if meta and meta.get("new"):
        return True
    if created and 0 <= now - created <= sanitize_new_mark_hours(
            hours) * 3600:
        return True
    return False


class ListMetaStore:
    """板ごとの subject スナップショット（listmeta.json）。"""

    def __init__(self, boards: dict | None = None):
        self.boards: dict[str, dict] = boards or {}

    def meta(self, board_url: str, dat_name: str) -> dict | None:
        board = self.boards.get(board_url)
        if not isinstance(board, dict):
            return None
        threads = board.get("threads")
        if not isinstance(threads, dict):
            return None
        return _sanitize_thread_meta(threads.get(dat_name))

    def update(self, board_url: str, entries, now: int) -> bool:
        """新しく取得した subject で差分を更新する。変わったら True。

        同じ内容の再取得（304 相当を 200 で受けた等）で増レスが
        0 に潰れないよう、レス数が前回と完全一致したら何もしない。
        """
        entries = [(str(dat), int(count or 0))
                   for dat, count in entries]
        if not board_url or not entries:
            return False
        prev = self.boards.get(board_url)
        if isinstance(prev, dict) \
                and isinstance(prev.get("threads"), dict):
            prev_counts = {
                dat: meta.get("count")
                for dat, meta in prev["threads"].items()
                if isinstance(meta, dict)}
            if prev_counts == dict(entries):
                return False
        self.boards[board_url] = update_board_snapshot(
            prev, entries, now)
        # 板が増え続けないよう古い板から落とす
        while len(self.boards) > _MAX_BOARDS:
            oldest = min(self.boards,
                         key=lambda url: self.boards[url].get("at", 0)
                         if isinstance(self.boards[url], dict) else 0)
            del self.boards[oldest]
        return True

    def save(self, path: str | Path) -> None:
        p = Path(path)
        tmp = Path(f"{p}.tmp")
        tmp.write_text(json.dumps(self.boards, ensure_ascii=False),
                       encoding="utf-8")
        os.replace(tmp, p)

    @classmethod
    def load(cls, path: str | Path) -> "ListMetaStore":
        p = Path(path)
        if not p.exists():
            return cls()
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError, OSError):
            return cls()
        if not isinstance(data, dict):
            return cls()
        boards = {}
        for url, board in data.items():
            if not isinstance(url, str) or not isinstance(board, dict):
                continue
            threads = {}
            raw_threads = board.get("threads")
            if isinstance(raw_threads, dict):
                for dat, meta in raw_threads.items():
                    clean = _sanitize_thread_meta(meta)
                    if isinstance(dat, str) and clean is not None:
                        threads[dat] = clean
            at = board.get("at")
            if isinstance(at, bool) \
                    or not isinstance(at, (int, float)) \
                    or (isinstance(at, float)
                        and not math.isfinite(at)):
                at = 0
            boards[url] = {"at": int(at), "threads": threads}
        return cls(boards)


class SubjectFetchGuard:
    """subject 取得の世代管理（板更新・巡回・次スレ検索で共通）。

    後から始めた取得が先に反映された後で、古い取得結果が
    後着して増レス・キャッシュ・未読を巻き戻さないようにする。
    """

    def __init__(self) -> None:
        self._seq = 0
        self._applied: dict[str, int] = {}
        self._floor = 0  # これ以下の世代は無効（ログ一括削除用）

    def begin(self) -> int:
        self._seq += 1
        return self._seq

    def invalidate_all(self) -> None:
        """取得中の subject を全部無効にする（datログ一括削除）。

        削除前に始めた取得が完了して subject・増レス・巡回
        状態を書き戻さないようにする。以後の取得は通常通り。
        """
        self._floor = self._seq
        self._applied.clear()

    def is_stale(self, seq: int | None) -> bool:
        """無効化された世代か（反映前に捨てる判定用）。"""
        return seq is not None and seq <= self._floor

    def apply_fresh(self, board_url: str,
                    seq: int | None) -> bool:
        """fresh な subject を反映してよければ True（記録もする）。

        seq が None（世代管理を通っていない経路）は常に反映。
        既に新しい世代が反映済みなら古い結果として捨てる。
        """
        if seq is None:
            return True
        if seq <= self._floor:
            return False
        if seq < self._applied.get(board_url, 0):
            return False
        self._applied[board_url] = seq
        return True
