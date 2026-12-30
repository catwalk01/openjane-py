"""既読管理 — スレッドごとの既読レス数と閲覧位置。

旧 OpenJane の idx ファイル（既読位置）に対応。JSON に保存する。
新着レスは既読数+1 以降として NewRes スキンで描画される。
閲覧位置（見ていたレス番号＋ずれ／末尾固定）は既読数とは別に
持ち、次にスレを開いたとき・起動時にその位置へ戻すために使う
（既読数は開いた時点で全レス分進むため、見ていた場所とは違う）。

手動「ここまで読んだ」しおり（bookmark）は既読数とは別に持つ。
描画では手動しおりが既読位置の自動しおりより優先され、
解除すると自動しおりに戻る。既読を進めても手動しおりは
消えない。「未読として閉じる」・ログ削除（clear_read）では
既読・閲覧位置と一緒に消える。

自分のレス（my_posts）と重要レス（marked）も同じエントリに
持つ（MYPOST/REPLY/MARK 判定用）。既読・閲覧位置・しおりの
更新では消えず、ログ削除（clear_read）で一緒に消える。
「未読として閉じる」では keep_marks=True で残す（未読に戻す
だけで自分のレス・重要レスの記録まで失わないため）。
"""

from __future__ import annotations

import json
import math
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
        if isinstance(v, bool) or not isinstance(v, (int, float)) \
                or not math.isfinite(v):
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


def sanitize_bookmark(value) -> int | None:
    """保存された手動しおり（レス番号）を安全な形へ寄せる。"""
    if isinstance(value, bool) or not isinstance(value, int) \
            or value < 1:
        return None
    return value


def effective_bookmark(manual: int | None, prev_read: int,
                       res_count: int) -> int | None:
    """描画で BookMark.html を挟むレス番号を決める。

    手動しおりがあればそれを優先する（最後のレスの後でも
    出す。レスが減ってしおりが範囲外なら最後のレスの後へ
    寄せ、保存値自体は変えない）。無ければ既読位置の
    自動しおり（新着があるときだけ既読の後に出る従来動作）。
    """
    if res_count <= 0:
        return None
    manual = sanitize_bookmark(manual)
    if manual is not None:
        return min(manual, res_count)
    if 0 < prev_read < res_count:
        return prev_read
    return None


@dataclass
class ReadState:
    # key: "board_url|dat_name" →
    # {"read": 既読数, "opened": 最終閲覧時刻,
    #  "pos": 閲覧位置（sanitize_position 形式、無ければ省略）,
    #  "bookmark": 手動しおりのレス番号（無ければ省略）,
    #  "my_posts": 自分のレス番号一覧（無ければ省略）,
    #  "marked": 重要レス番号一覧（無ければ省略）}
    entries: dict[str, dict] = field(default_factory=dict)
    # 既読が変わるたびに増える版数。タブ色の板新着判定のように
    # 「材料が変わっていなければ再計算しない」側が使う
    version: int = field(default=0, repr=False, compare=False)

    @staticmethod
    def _key(board_url: str, dat_name: str) -> str:
        # 板URL表記ゆれ（http/https・www・末尾スラッシュ・
        # ホスト大小）と .dat 有無で保存キーが割れると、同じ
        # スレを開き直したときに既読・閲覧位置が引けず先頭へ
        # 戻る。正規化キーで統一する（旧キーは load で寄せる）
        from .logdeleteconfirm import thread_identity
        url, dat = thread_identity(board_url, dat_name)
        return f"{url}|{dat}"

    def read_count(self, board_url: str, dat_name: str) -> int:
        entry = self.entries.get(self._key(board_url, dat_name))
        return entry["read"] if entry else 0

    def opened_at(self, board_url: str, dat_name: str) -> int:
        """最後に取得／閲覧した時刻（epoch秒）。無ければ 0。"""
        entry = self.entries.get(self._key(board_url, dat_name))
        if not entry:
            return 0
        opened = entry.get("opened", 0)
        if isinstance(opened, bool) \
                or not isinstance(opened, (int, float)) \
                or not math.isfinite(opened):
            return 0
        return max(0, int(opened))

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
        # 手動しおりも既読を進めただけでは消さない
        bookmark = sanitize_bookmark(prev.get("bookmark"))
        if bookmark is not None:
            entry["bookmark"] = bookmark
        # 自分・重要レスの記録も既読を進めただけでは消さない
        from .resmarks import sanitize_numbers
        for field_name in ("my_posts", "marked"):
            numbers = sanitize_numbers(prev.get(field_name))
            if numbers:
                entry[field_name] = numbers
        self.entries[key] = entry
        self.version += 1

    def position(self, board_url: str,
                 dat_name: str) -> dict | None:
        entry = self.entries.get(self._key(board_url, dat_name))
        if not entry:
            return None
        return sanitize_position(entry.get("pos"))

    def bookmark(self, board_url: str,
                 dat_name: str) -> int | None:
        """手動しおりのレス番号。無ければ None。"""
        entry = self.entries.get(self._key(board_url, dat_name))
        if not entry:
            return None
        return sanitize_bookmark(entry.get("bookmark"))

    def set_bookmark(self, board_url: str, dat_name: str,
                     number) -> bool:
        """手動しおりを設定／解除（number=None）する。

        変わったら True（保存要否の判定用）。既読数・閲覧位置
        は変えない。まだ既読が無いスレでもしおりだけ持てる。
        解除して他に何も無いエントリは残さない。
        """
        if not board_url or not dat_name:
            return False
        bookmark = sanitize_bookmark(number)
        key = self._key(board_url, dat_name)
        entry = self.entries.get(key)
        if entry is None:
            if bookmark is None:
                return False
            self.entries[key] = {"read": 0,
                                 "opened": int(time.time()),
                                 "bookmark": bookmark}
            return True
        if sanitize_bookmark(entry.get("bookmark")) == bookmark:
            return False
        if bookmark is None:
            entry.pop("bookmark", None)
            if not entry.get("read") and entry.get("pos") is None \
                    and not entry.get("my_posts") \
                    and not entry.get("marked"):
                # しおりだけのエントリだったら丸ごと消す
                # （未読一覧等に幽霊エントリを残さない）
                self.entries.pop(key, None)
        else:
            entry["bookmark"] = bookmark
        return True

    def my_posts(self, board_url: str, dat_name: str) -> list[int]:
        """自分のレス番号一覧。無ければ空。"""
        from .resmarks import sanitize_numbers
        entry = self.entries.get(self._key(board_url, dat_name))
        return sanitize_numbers(entry.get("my_posts")) if entry else []

    def marked(self, board_url: str, dat_name: str) -> list[int]:
        """重要（チェック）レス番号一覧。無ければ空。"""
        from .resmarks import sanitize_numbers
        entry = self.entries.get(self._key(board_url, dat_name))
        return sanitize_numbers(entry.get("marked")) if entry else []

    def _set_mark(self, board_url: str, dat_name: str,
                  field_name: str, number, on: bool) -> bool:
        """my_posts / marked へ番号を足す／外す。変わったら True。"""
        from .resmarks import sanitize_numbers
        if not board_url or not dat_name:
            return False
        if isinstance(number, bool) or not isinstance(number, int) \
                or number < 1:
            return False
        key = self._key(board_url, dat_name)
        entry = self.entries.get(key)
        current = sanitize_numbers(
            entry.get(field_name)) if entry else []
        if on == (number in current):
            return False
        updated = sanitize_numbers(
            current + [number] if on
            else [n for n in current if n != number])
        if entry is None:
            entry = {"read": 0, "opened": int(time.time())}
            self.entries[key] = entry
        if updated:
            entry[field_name] = updated
        else:
            entry.pop(field_name, None)
            if not entry.get("read") and entry.get("pos") is None \
                    and entry.get("bookmark") is None \
                    and not entry.get("my_posts") \
                    and not entry.get("marked"):
                # 記録だけのエントリだったら丸ごと消す
                self.entries.pop(key, None)
        return True

    def set_my_post(self, board_url: str, dat_name: str,
                    number, on: bool = True) -> bool:
        """自分のレスとして記録／解除する。変わったら True。"""
        return self._set_mark(board_url, dat_name, "my_posts",
                              number, on)

    def set_marked(self, board_url: str, dat_name: str,
                   number, on: bool = True) -> bool:
        """重要レスとして記録／解除する。変わったら True。"""
        return self._set_mark(board_url, dat_name, "marked",
                              number, on)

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

    def clear_read(self, board_url: str, dat_name: str,
                   keep_marks: bool = False) -> None:
        """既読を消す（「未読として閉じる」・ログ削除用）。

        mark_read は巻き戻らない仕様なので、消去は専用経路で
        行う。版数も進めて、省略判定側が古い材料で止まらない
        ようにする。閲覧位置も一緒に消す（未読として開き直した
        ときに途中へ飛ばず先頭から読めるように）。手動しおりも
        エントリごと消える。keep_marks=True（「未読として
        閉じる」）では自分のレス・重要レスの記録だけ残す。
        ログ削除では残さない。
        """
        # 板URL表記・.dat有無のゆれで別キーに残った同じスレの
        # 既読・位置・しおりも一緒に消す（残すと開き直した
        # ときに消したはずの位置へ飛ぶ／既読が復活する）
        from .logdeleteconfirm import thread_identity
        target = thread_identity(board_url, dat_name)
        # 全エントリに thread_identity（URL解析）を掛けると
        # 既読5万件で1件消すのに約0.6秒かかる（実測）。
        # キーは「板URL|dat名」で機械的に書かれるため、
        # dat名の末尾一致で候補を絞ってから同一性判定する。
        # 空白ゆれ等の手書きキーは対象外になるが、アプリが
        # 書くキーに空白は入らない
        suffixes = ("|" + target[1], "|" + target[1] + ".dat")
        popped = []
        for entry_key in list(self.entries):
            if not entry_key.endswith(suffixes):
                continue
            url, sep, dat = entry_key.rpartition("|")
            if sep and thread_identity(url, dat) == target:
                popped.append(self.entries.pop(entry_key))
        if keep_marks and popped:
            from .resmarks import sanitize_numbers
            kept = {}
            for name in ("my_posts", "marked"):
                numbers: list[int] = []
                for entry in popped:
                    numbers.extend(
                        sanitize_numbers(entry.get(name)))
                numbers = sanitize_numbers(numbers)
                if numbers:
                    kept[name] = numbers
            if kept:
                self.entries[self._key(board_url, dat_name)] = {
                    "read": 0, "opened": int(time.time()), **kept}
        self.version += 1

    def clear_read_many(self, pairs) -> None:
        """複数スレの既読を1回の走査で消す（一括ログ削除用）。

        clear_read を件数分呼ぶと全エントリ走査が件数分に
        なる（既読5万件×200件で約2.4秒、実測）。表記ゆれの
        扱いは clear_read と同じ。
        """
        from .logdeleteconfirm import thread_identity
        targets = {thread_identity(url, dat) for url, dat in pairs}
        if not targets:
            return
        target_dats = {dat for _url, dat in targets}
        target_dats |= {dat + ".dat" for dat in target_dats}
        for entry_key in list(self.entries):
            url, sep, dat = entry_key.rpartition("|")
            if not sep or dat not in target_dats:
                continue
            if thread_identity(url, dat) in targets:
                self.entries.pop(entry_key, None)
        self.version += 1

    def save(self, path: str | Path) -> None:
        # 取得完了・スクロール停止のたびに書くので世代バック
        # アップは回さないが、書き込み途中のクラッシュで
        # 既読・閲覧位置が全部消えないよう原子的に置き換える
        p = Path(path)
        tmp = Path(f"{p}.tmp")
        # インデント付きだと既読5万件で保存1回約0.44秒・
        # 約5MBになる（実測。コンパクトで約0.09秒・約4MB）。
        # 取得完了・スクロール停止のたびに書くファイルなので
        # コンパクトに書く。読み込みは従来形式も読める
        tmp.write_text(
            json.dumps(self.entries, ensure_ascii=False,
                       separators=(",", ":")),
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
                    or not isinstance(read, (int, float)) \
                    or not math.isfinite(read) or read < 0:
                read = 0
            opened = value.get("opened", 0)
            if isinstance(opened, bool) \
                    or not isinstance(opened, (int, float)) \
                    or not math.isfinite(opened):
                opened = 0
            entry = {"read": int(read), "opened": int(opened)}
            pos = sanitize_position(value.get("pos"))
            if pos is not None:
                entry["pos"] = pos
            bookmark = sanitize_bookmark(value.get("bookmark"))
            if bookmark is not None:
                entry["bookmark"] = bookmark
            from .resmarks import sanitize_numbers
            for field_name in ("my_posts", "marked"):
                numbers = sanitize_numbers(value.get(field_name))
                if numbers:
                    entry[field_name] = numbers
            # 旧形式キー（生の板URL|.dat付き等）を正規化キーへ
            # 寄せる。表記ゆれで割れていた同じスレは統合する
            # （既読は大きい方、位置は新しく開いた方、しおりは
            # 既存優先、自分・重要は和集合）
            url, sep, dat = key.rpartition("|")
            norm_key = cls._key(url, dat) if sep else key
            prev = entries.get(norm_key)
            if prev is None:
                entries[norm_key] = entry
            else:
                newer = entry if entry["opened"] >= prev["opened"] \
                    else prev
                merged = {
                    "read": max(prev["read"], entry["read"]),
                    "opened": max(prev["opened"], entry["opened"])}
                pos = newer.get("pos") or prev.get("pos") \
                    or entry.get("pos")
                if pos is not None:
                    merged["pos"] = pos
                bookmark = prev.get("bookmark")
                if bookmark is None:
                    bookmark = entry.get("bookmark")
                if bookmark is not None:
                    merged["bookmark"] = bookmark
                from .resmarks import sanitize_numbers
                for field_name in ("my_posts", "marked"):
                    numbers = sanitize_numbers(
                        list(prev.get(field_name) or [])
                        + list(entry.get(field_name) or []))
                    if numbers:
                        merged[field_name] = numbers
                entries[norm_key] = merged
        return cls(entries=entries)
