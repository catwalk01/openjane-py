"""お気に入り巡回（更新チェック）の純粋ロジック。

Jane Style のお気に入りフォルダ「更新チェック」相当。お気に入り
スレ全体の新着有無を、dat を取らず板ごとの subject.txt の
レス数と既読数の比較だけで判定する。

状態は「最後に確認した総レス数・状態・確認時刻」だけを保存し、
新着数は表示のたびに総レス数−既読数で計算する。こうすると
巡回後にスレを開いて既読が進めば新着マークは自然に消え、
未読として閉じれば戻る（保存した新着数が古いまま残らない）。
"""

from __future__ import annotations

import json
import math
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

# 状態: ok=subjectにあり / gone=subjectに無い（DAT落ち等）/
# error=取得失敗（前回の総レス数は保持する）
STATUSES = ("ok", "gone", "error")


@dataclass
class FavPatrolEntry:
    total: int = 0          # 最後に確認した総レス数
    status: str = "ok"
    checked_at: int = 0     # 確認時刻（epoch秒）
    error: str = ""         # status=error のときの理由

    def unread(self, read_count: int) -> int:
        if self.status == "gone":
            return 0
        return max(0, self.total - max(0, read_count))


def fav_key(board_url: str, dat_name: str) -> tuple[str, str]:
    return (board_url, dat_name)


def thread_favorites(items) -> list:
    """巡回対象（スレお気に入り）を重複キーなしで返す。

    同じスレが重複登録されていても取得・判定は1回だけ。
    板お気に入り・dat無し・URL無しは対象外。
    """
    seen: set[tuple[str, str]] = set()
    targets = []
    for fav in items:
        if getattr(fav, "kind", "") != "thread":
            continue
        if not fav.board_url or not fav.dat_name:
            continue
        key = fav_key(fav.board_url, fav.dat_name)
        if key in seen:
            continue
        seen.add(key)
        targets.append(fav)
    return targets


def group_by_board(favs) -> dict[str, list]:
    """板URLごとにまとめる（subject取得を板で1回にするため）。"""
    groups: dict[str, list] = {}
    for fav in favs:
        groups.setdefault(fav.board_url, []).append(fav)
    return groups


def evaluate_board(favs, subject_entries, now: int | None = None
                   ) -> dict[tuple[str, str], FavPatrolEntry]:
    """1板分の subject 結果から各お気に入りの状態を作る。

    subject_entries は SubjectEntry の列（dat_name / res_count）。
    subject に無いスレは gone（DAT落ち・板から消えた）。
    """
    now = int(time.time()) if now is None else now
    counts = {e.dat_name: e.res_count for e in subject_entries}
    result = {}
    for fav in favs:
        key = fav_key(fav.board_url, fav.dat_name)
        if fav.dat_name in counts:
            result[key] = FavPatrolEntry(
                total=max(0, int(counts[fav.dat_name])),
                status="ok", checked_at=now)
        else:
            result[key] = FavPatrolEntry(
                total=0, status="gone", checked_at=now)
    return result


def error_entries(favs, reason: str, previous: dict,
                  now: int | None = None
                  ) -> dict[tuple[str, str], FavPatrolEntry]:
    """取得失敗した板の状態。前回の総レス数は消さない。

    失敗のたびに新着マークが消えると「新着が無くなった」と
    誤解するので、総レス数は前回値を保持し状態だけ error に
    する（新着数は前回確認時点のものとして表示される）。
    """
    now = int(time.time()) if now is None else now
    result = {}
    for fav in favs:
        key = fav_key(fav.board_url, fav.dat_name)
        prev = previous.get(key)
        result[key] = FavPatrolEntry(
            total=prev.total if prev is not None else 0,
            status="error", checked_at=now, error=str(reason))
    return result


def label_for(fav, entry: FavPatrolEntry | None,
              read_count: int, checking: bool = False) -> str:
    """お気に入り一覧の表示名。新着は ●新着N を頭に付ける。"""
    if fav.kind == "board":
        return fav.name
    base = f"★ {fav.name}"
    if checking:
        return f"⟳ {base}"
    if entry is None:
        return base
    unread = entry.unread(read_count)
    if unread > 0:
        return f"●新着{unread} {base}"
    if entry.status == "gone":
        return f"⚠一覧に無し {base}"
    if entry.status == "error":
        return f"⚠取得失敗 {base}"
    return base


def tooltip_for(fav, entry: FavPatrolEntry | None,
                read_count: int) -> str:
    if fav.kind == "board":
        return f"{fav.name}\n{fav.board_url}"
    lines = [fav.name, f"{fav.board_url}dat/{fav.dat_name}.dat"]
    if entry is None:
        lines.append("巡回未確認（お気に入り巡回で新着を確認できます）")
        return "\n".join(lines)
    if entry.checked_at:
        stamp = time.strftime("%Y/%m/%d %H:%M",
                              time.localtime(entry.checked_at))
        lines.append(f"最終確認: {stamp}")
    if entry.status == "gone":
        lines.append("板の一覧にありません（DAT落ちの可能性）")
    elif entry.status == "error":
        lines.append(f"取得失敗: {entry.error or '理由不明'}")
        if entry.total:
            lines.append(
                f"前回確認: {entry.total}レス"
                f"（新着{entry.unread(read_count)}）")
    else:
        lines.append(f"{entry.total}レス"
                     f"（既読{max(0, read_count)}・"
                     f"新着{entry.unread(read_count)}）")
    return "\n".join(lines)


def summarize(favs, entries: dict, read_counts: dict) -> dict:
    """巡回結果の集計。read_counts は key→既読数。"""
    new_threads = new_res = gone = errors = 0
    for fav in favs:
        key = fav_key(fav.board_url, fav.dat_name)
        entry = entries.get(key)
        if entry is None:
            continue
        unread = entry.unread(read_counts.get(key, 0))
        if unread > 0:
            new_threads += 1
            new_res += unread
        if entry.status == "gone":
            gone += 1
        elif entry.status == "error":
            errors += 1
    return {"threads": len(favs), "new_threads": new_threads,
            "new_res": new_res, "gone": gone, "errors": errors}


def next_new_favorite(favs, entries: dict, read_counts: dict,
                      after_key: tuple[str, str] | None = None):
    """新着のあるお気に入りを順に返す（after_key の次から循環）。

    開いた直後のスレは既読が進んで新着0になるので、通常は
    先頭から探すだけで次々開ける。既読が進まない場合
    （取得失敗で開いた等）でも同じスレを繰り返さないよう、
    直前に開いたキーの次から探して循環する。
    """
    ordered = list(favs)
    if after_key is not None:
        keys = [fav_key(f.board_url, f.dat_name) for f in ordered]
        if after_key in keys:
            index = keys.index(after_key)
            ordered = ordered[index + 1:] + ordered[:index + 1]
    for fav in ordered:
        key = fav_key(fav.board_url, fav.dat_name)
        entry = entries.get(key)
        if entry is not None and entry.unread(
                read_counts.get(key, 0)) > 0:
            return fav
    return None


@dataclass
class FavPatrolStore:
    """巡回状態の保存（favpatrol.json）。再起動後もマークが残る。"""

    entries: dict[tuple[str, str], FavPatrolEntry] = field(
        default_factory=dict)

    def prune(self, favs) -> bool:
        """お気に入りに無いキーを落とす。変わったら True。

        削除したお気に入りの新着状態が残ると、同じスレを
        再登録したときに古い新着マークが復活してしまう。
        """
        keep = {fav_key(f.board_url, f.dat_name) for f in favs}
        stale = [k for k in self.entries if k not in keep]
        for key in stale:
            del self.entries[key]
        return bool(stale)

    def save(self, path: str | Path) -> None:
        data = {f"{url}|{dat}": {
                    "total": e.total, "status": e.status,
                    "checked_at": e.checked_at, "error": e.error}
                for (url, dat), e in self.entries.items()}
        p = Path(path)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        os.replace(tmp, p)

    @classmethod
    def load(cls, path: str | Path) -> "FavPatrolStore":
        p = Path(path)
        if not p.exists():
            return cls()
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError, OSError):
            return cls()
        if not isinstance(data, dict):
            return cls()
        entries: dict[tuple[str, str], FavPatrolEntry] = {}
        for key, value in data.items():
            if not isinstance(key, str) or "|" not in key \
                    or not isinstance(value, dict):
                continue
            url, dat = key.rsplit("|", 1)
            if not url or not dat:
                continue

            def _int(name):
                v = value.get(name, 0)
                if isinstance(v, bool) \
                        or not isinstance(v, (int, float)) \
                        or not math.isfinite(v) or v < 0:
                    return 0
                return int(v)

            status = value.get("status", "ok")
            if status not in STATUSES:
                status = "ok"
            error = value.get("error", "")
            entries[(url, dat)] = FavPatrolEntry(
                total=_int("total"), status=status,
                checked_at=_int("checked_at"),
                error=error if isinstance(error, str) else "")
        return cls(entries=entries)
