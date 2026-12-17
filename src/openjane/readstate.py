"""既読管理 — スレッドごとの既読レス数と閲覧位置。

旧 OpenJane の idx ファイル（既読位置）に対応。JSON に保存する。
新着レスは既読数+1 以降として NewRes スキンで描画される。
閲覧位置（見ていたレス番号＋ずれ／末尾固定）は既読数とは別に
持ち、次にスレを開いたとき・起動時にその位置へ戻すために使う
（既読数は開いた時点で全レス分進むため、見ていた場所とは違う）。
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path


def sanitize_position(value) -> dict | None:
    """保存された閲覧位置を安全な形へ寄せる。壊れていれば None。

    number は 1 以上のレス番号（スキンに番号アンカーが無い場合は
    None で pixel だけを使う）。offset はレス先頭からのずれpx、
    bottom は最新レス（末尾）にいたことを表す。
    """
    if not isinstance(value, dict):
        return None
    number = value.get("number")
    if isinstance(number, bool) or not isinstance(number, int) \
            or number < 1:
        number = None
    bottom = value.get("bottom") is True
    def _num(key, default=0):
        v = value.get(key, default)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return default
        return v
    offset = max(-100000, min(100000, int(round(_num("offset")))))
    pixel = max(0, min(100_000_000, int(_num("pixel"))))
    h_pixel = max(0, min(100_000_000, int(_num("h_pixel"))))
    if number is None and not bottom and pixel == 0:
        # 先頭（位置情報なし）と区別が付かないので持たない
        return None
    return {"number": number, "offset": offset, "pixel": pixel,
            "h_pixel": h_pixel, "bottom": bottom}


def clamp_position(position: dict | None,
                   res_count: int) -> tuple[dict | None, str]:
    """閲覧位置を現在のレス数に合わせて安全な位置へ寄せる。

    戻り値は (位置, 理由)。レスが減っている（あぼーん・ログ
    作り直し等）場合は最後のレスへ寄せ、その旨を理由で返す。
    レスが無い（DAT落ち・取得失敗）場合は位置を当てず保留する
    ため、そのまま返して理由だけ付ける。
    """
    if position is None:
        return None, ""
    if res_count <= 0:
        return position, "レスが取得できていないため閲覧位置は保留"
    number = position.get("number")
    if number is not None and number > res_count:
        clamped = dict(position, number=res_count, offset=0,
                       bottom=False)
        return clamped, (
            f"前回の閲覧位置（{number}番）が現在のレス数"
            f"（{res_count}）を超えるため最後のレスへ移動")
    return position, ""


@dataclass
class ReadState:
    # key: "board_url|dat_name" →
    # {"read": 既読数, "opened": 最終閲覧時刻,
    #  "pos": 閲覧位置（sanitize_position 形式、無ければ省略）}
    entries: dict[str, dict] = field(default_factory=dict)
    # 既読が変わるたびに増える版数。タブ色の板新着判定のように
    # 「材料が変わっていなければ再計算しない」側が使う
    version: int = field(default=0, repr=False, compare=False)

    @staticmethod
    def _key(board_url: str, dat_name: str) -> str:
        return f"{board_url}|{dat_name}"

    def read_count(self, board_url: str, dat_name: str) -> int:
        entry = self.entries.get(self._key(board_url, dat_name))
        return entry["read"] if entry else 0

    def unread(self, board_url: str, dat_name: str, total: int) -> int:
        return max(0, total - self.read_count(board_url, dat_name))

    def mark_read(self, board_url: str, dat_name: str, count: int) -> None:
        key = self._key(board_url, dat_name)
        prev = self.entries.get(key, {"read": 0})
        entry = {"read": max(prev["read"], count),
                 "opened": int(time.time())}
        # 既読を進めても閲覧位置は消さない（開いた直後の
        # mark_read で前回の位置が失われると復元できない）
        if prev.get("pos") is not None:
            entry["pos"] = prev["pos"]
        self.entries[key] = entry
        self.version += 1

    def position(self, board_url: str,
                 dat_name: str) -> dict | None:
        entry = self.entries.get(self._key(board_url, dat_name))
        if not entry:
            return None
        return sanitize_position(entry.get("pos"))

    def set_position(self, board_url: str, dat_name: str,
                     number, offset=0, pixel=0, h_pixel=0,
                     bottom=False) -> bool:
        """閲覧位置を記録する。変わったら True（保存要否の判定用）。

        既読数は変えない。まだ既読が無いスレでも位置だけ持てる
        （開いてすぐ閉じた場合など）。
        """
        if not board_url or not dat_name:
            return False
        pos = sanitize_position({
            "number": number, "offset": offset, "pixel": pixel,
            "h_pixel": h_pixel, "bottom": bottom})
        key = self._key(board_url, dat_name)
        entry = self.entries.get(key)
        if entry is None:
            if pos is None:
                return False
            self.entries[key] = {"read": 0,
                                 "opened": int(time.time()),
                                 "pos": pos}
            return True
        if entry.get("pos") == pos:
            return False
        if pos is None:
            entry.pop("pos", None)
        else:
            entry["pos"] = pos
        return True

    def clear_read(self, board_url: str, dat_name: str) -> None:
        """既読を消す（「未読として閉じる」用）。

        mark_read は巻き戻らない仕様なので、消去は専用経路で
        行う。版数も進めて、省略判定側が古い材料で止まらない
        ようにする。閲覧位置も一緒に消す（未読として開き直した
        ときに途中へ飛ばず先頭から読めるように）。
        """
        self.entries.pop(self._key(board_url, dat_name), None)
        self.version += 1

    def save(self, path: str | Path) -> None:
        # 取得完了・スクロール停止のたびに書くので世代バック
        # アップは回さないが、書き込み途中のクラッシュで
        # 既読・閲覧位置が全部消えないよう原子的に置き換える
        p = Path(path)
        tmp = Path(f"{p}.tmp")
        tmp.write_text(
            json.dumps(self.entries, ensure_ascii=False, indent=2),
            encoding="utf-8")
        os.replace(tmp, p)

    @classmethod
    def load(cls, path: str | Path) -> "ReadState":
        p = Path(path)
        if not p.exists():
            return cls()
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError, OSError):
            return cls()
        if not isinstance(data, dict):
            return cls()
        entries: dict[str, dict] = {}
        for key, value in data.items():
            if not isinstance(key, str) or not isinstance(value, dict):
                continue
            read = value.get("read", 0)
            if isinstance(read, bool) \
                    or not isinstance(read, (int, float)) or read < 0:
                read = 0
            opened = value.get("opened", 0)
            if isinstance(opened, bool) \
                    or not isinstance(opened, (int, float)):
                opened = 0
            entry = {"read": int(read), "opened": int(opened)}
            pos = sanitize_position(value.get("pos"))
            if pos is not None:
                entry["pos"] = pos
            entries[key] = entry
        return cls(entries=entries)
