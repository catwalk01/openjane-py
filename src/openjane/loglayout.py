"""ログフォルダ構成 — Jane互換。

Logs/2ch/<カテゴリ>/<板名>/
    subject.txt / subject.idb   スレッド一覧とその情報
    head.txt    / head.idb      板のヘッダ（ローカルルール）
    setting.txt / setting.idb   SETTING.TXT
    <key>.dat   / <key>.idx     スレッドdatとその情報

.idb / .idx は Shift_JIS・CRLF の行形式:
- subject.idb: 板名 / Last-Modified / (数値) / 空 / 0
- head.idb:    空 / Last-Modified
- setting.idb: SETTING.TXTのURL / Last-Modified
- <key>.idx:   スレタイ / Last-Modified / レス数 / 0 / 空 /
               板URL(末尾スラッシュなし) / 0 / 0 / 空 / 空 /
               (数値) / (unix時刻) / 0
"""

from __future__ import annotations

import os
import re
import time
import unicodedata
from pathlib import Path

from .postguard import normalize_board_url

_INVALID = re.compile(r'[\\/:*?"<>|]')


def safe_name(name: str) -> str:
    return _INVALID.sub("_", name).strip() or "_"


def board_folder(log_dir: str | Path, category: str, board_name: str,
                 board_url: str = "") -> Path:
    cat = safe_name(category) if category else "外部板"
    name = safe_name(board_name) if board_name else safe_name(
        board_url.rstrip("/").rsplit("/", 1)[-1])
    return Path(log_dir) / "2ch" / cat / name


def _folder_has_dat(folder: Path) -> bool:
    try:
        return any(folder.glob("[0-9]*.dat"))
    except OSError:
        return False


def _folder_has_logs(folder: Path) -> bool:
    try:
        if (folder / "subject.txt").is_file():
            return True
        return _folder_has_dat(folder)
    except OSError:
        return False


def _folder_board_url_mismatch(folder: Path,
                               board_url: str) -> bool:
    """idx に記録された板URLが別の板を指すフォルダか。

    同名板（カテゴリ・ホスト違い）のフォルダを実配置として
    拾うと、別板の過去ログ表示・再構成・削除になる。
    idx が無い／板URL行が空なら判定材料が無いので False
    （従来どおり候補にする）。
    """
    if not board_url:
        return False
    wanted = normalize_board_url(board_url)
    sampled = 0
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                if sampled >= 20:
                    break
                if not entry.name.endswith(".idx") \
                        or not entry.name[:-4].isdigit():
                    continue
                try:
                    if not entry.is_file():
                        continue
                    with open(entry.path, "rb") as fh:
                        raw = fh.read(65536)
                except OSError:
                    continue
                lines = raw.decode(
                    "cp932", errors="replace").splitlines()
                if len(lines) > 5 and lines[5].strip():
                    sampled += 1
                    if normalize_board_url(
                            lines[5].strip()) == wanted:
                        return False
    except OSError:
        return False
    return sampled > 0


def _normalized_folder_name(name: str) -> str:
    """板フォルダ名の表記ゆれ吸収用（全半角・空白・大小）。"""
    return "".join(
        unicodedata.normalize("NFKC", name).casefold().split())


def find_board_folder(log_dir: str | Path, category: str,
                      board_name: str,
                      board_url: str = "") -> Path:
    """板のログフォルダを、指定フォルダ内の実配置から探す。

    既存Janeのログフォルダを指定した場合、カテゴリ名が
    現在の板一覧と違う・2chフォルダ自体を指定した・
    Janeのルート（Logs/2ch や Log/2ch を含む）を指定した、
    のいずれでも空フォルダを見て「ログが無い」にならない
    よう、指定フォルダの中だけを探す。見つからなければ
    正規の場所。

    正規の場所に subject.txt だけある場合は実配置とみなさ
    ない。Janeルート指定のまま板を開くと正規の場所
    （<指定>/2ch/<カテゴリ>/<板名>）へ subject.txt が保存
    されてしまい、それを「ログあり」と判定すると Logs 側の
    dat を二度と探さなくなるため、dat のある候補を優先する。
    """
    canonical = board_folder(log_dir, category, board_name, board_url)
    if _folder_has_dat(canonical):
        return canonical
    root = Path(log_dir)
    cat = safe_name(category) if category else "外部板"
    name = canonical.name
    seen = {str(canonical)}
    subject_only = None

    def check(cand: Path) -> Path | None:
        nonlocal subject_only
        key = str(cand)
        if key in seen:
            return None
        seen.add(key)
        if _folder_board_url_mismatch(cand, board_url):
            return None
        if _folder_has_dat(cand):
            return cand
        if subject_only is None and _folder_has_logs(cand):
            subject_only = cand
        return None

    for cand in (
            root / cat / name,  # 2chフォルダ自体を指定
            root / "Log" / "2ch" / cat / name,  # Janeルートを指定
            root / "Logs" / "2ch" / cat / name):
        found = check(cand)
        if found is not None:
            return found
    # カテゴリ名違い（板一覧更新でカテゴリが変わった等）と
    # 板フォルダ名の表記ゆれ（全角括弧等）。キャッシュ等の
    # 無関係フォルダは中を辿らない（10GB級で重くしない）
    wanted = _normalized_folder_name(name)
    skip = {"vwcache", "susie", "sound", "config", "backups",
            "skin", "profiles"}
    for base in (root / "2ch", root / "Log" / "2ch",
                 root / "Logs" / "2ch", root):
        try:
            children = sorted(base.iterdir())
        except OSError:
            continue
        for child in children:
            if not child.is_dir() \
                    or child.name.casefold() in skip:
                continue
            found = check(child / name)
            if found is not None:
                return found
            if _normalized_folder_name(child.name) == wanted:
                # カテゴリ階層が無く板フォルダが直下にある形
                found = check(child)
                if found is not None:
                    return found
            try:
                grands = [grand for grand in child.iterdir()
                          if grand.is_dir()
                          and grand.name != name
                          and _normalized_folder_name(grand.name)
                          == wanted]
            except OSError:
                continue
            for grand in sorted(grands):
                found = check(grand)
                if found is not None:
                    return found
    # 板名が正式名に変わる前に、仮名（板キー）フォルダへ
    # 保存したdat。正式名フォルダにsubject.txtだけあると
    # ここへ来る。idxの板URLが合うものだけ拾う（同キー・
    # 別ホストの板を拾わないため、checkの不一致判定に任せる）
    key_name = safe_name(
        board_url.rstrip("/").rsplit("/", 1)[-1]) \
        if board_url else ""
    if key_name and _normalized_folder_name(key_name) != wanted:
        for base in (root / "2ch", root / "Log" / "2ch",
                     root / "Logs" / "2ch", root):
            found = check(base / key_name)
            if found is not None:
                return found
            try:
                children = sorted(base.iterdir())
            except OSError:
                continue
            for child in children:
                if not child.is_dir() \
                        or child.name.casefold() in skip:
                    continue
                found = check(child / key_name)
                if found is not None:
                    return found
    if _folder_has_logs(canonical):
        return canonical
    return subject_only or canonical


def merge_split_board_logs(log_dir, category, board_name,
                           board_url, folder) -> int:
    """割れた板フォルダのdat/idxを正式フォルダへ寄せる。

    板名が分かる前に仮名（板キー）フォルダへ保存したdatと、
    正式名フォルダのdatが両方あると、一覧は片方しか見ず
    取得済み過去ログが出ない。idxの板URLが一致する分だけ、
    正式フォルダに無いdat/idxを移す（既にある分は触らない）。
    移した件数を返す。
    """
    folder = Path(folder)
    key_name = safe_name(
        board_url.rstrip("/").rsplit("/", 1)[-1]) \
        if board_url else ""
    if not key_name or not board_name \
            or _normalized_folder_name(key_name) == \
            _normalized_folder_name(board_name):
        return 0
    root = Path(log_dir)
    moved = 0
    seen = {str(folder)}
    for base in (root / "2ch", root / "Log" / "2ch",
                 root / "Logs" / "2ch", root):
        candidates = [base / key_name]
        try:
            candidates += [child / key_name
                           for child in sorted(base.iterdir())
                           if child.is_dir()]
        except OSError:
            pass
        for src in candidates:
            if str(src) in seen or not src.is_dir():
                continue
            seen.add(str(src))
            if _folder_board_url_mismatch(src, board_url):
                continue
            # idxで板URLを確認できたフォルダだけ統合する
            if not _folder_idx_url_matches(src, board_url):
                continue
            # dat/idxは対で移す。フォルダ単位の一致だけでは、
            # 同キー別ホストのdatが混ざったフォルダで別板の
            # ログまで統合してしまうため、移す分はそのidxの
            # 板URLで1件ずつ確認する（正式側に既にある分は
            # 開かずに飛ばす。19万件級の重複で固まらない）。
            # datだけ／idxだけの分は板を確認できない・対が
            # 欠けるので移さない。正式側に片方だけある場合も
            # 対を割らないよう触らない
            try:
                entries = list(src.iterdir())
            except OSError:
                continue
            names = {entry.name for entry in entries}
            for entry in entries:
                if not entry.name.endswith(".dat") \
                        or not entry.name[:-4].isdigit():
                    continue
                key = entry.name[:-4]
                if f"{key}.idx" not in names:
                    continue
                dest_dat = folder / entry.name
                dest_idx = folder / f"{key}.idx"
                if dest_dat.exists() or dest_idx.exists():
                    continue
                if not _idx_url_matches(src / f"{key}.idx",
                                        board_url):
                    continue
                try:
                    folder.mkdir(parents=True, exist_ok=True)
                    os.replace(entry, dest_dat)
                    try:
                        os.replace(src / f"{key}.idx", dest_idx)
                    except OSError:
                        # 対を割ったまま残さない（戻せなければ
                        # datだけ正式側に残るが、次回は片方
                        # 存在で触らないため二重にはならない）
                        os.replace(dest_dat, entry)
                        raise
                except OSError:
                    continue
                moved += 1
    return moved


def _idx_url_matches(idx_path: Path, board_url: str) -> bool:
    """そのidxの板URL行がこの板と一致するか。"""
    wanted = normalize_board_url(board_url)
    if not wanted:
        return False
    try:
        with open(idx_path, "rb") as fh:
            raw = fh.read(65536)
    except OSError:
        return False
    lines = raw.decode("cp932", errors="replace").splitlines()
    return len(lines) > 5 and normalize_board_url(
        lines[5].strip()) == wanted


def split_key_folders(log_dir, board_url: str,
                      dat_key: str) -> list[Path]:
    """仮名（板キー）フォルダのうち、そのdatのidx板URLが
    この板と一致するもの。

    ログ削除で正式フォルダだけ消すと、仮名側に残った複製が
    次回起動時の統合で復活する。削除対象に含めるための列挙。
    同キー別ホストのフォルダはidxで弾く（無関係な板のdatを
    消さない）。idxが無い分は統合でも移らないので対象外。
    """
    key_name = safe_name(
        board_url.rstrip("/").rsplit("/", 1)[-1]) \
        if board_url else ""
    if not key_name or not str(dat_key).isdigit():
        return []
    root = Path(log_dir)
    found = []
    seen = set()
    for base in (root / "2ch", root / "Log" / "2ch",
                 root / "Logs" / "2ch", root):
        candidates = [base / key_name]
        try:
            candidates += [child / key_name
                           for child in sorted(base.iterdir())
                           if child.is_dir()]
        except OSError:
            pass
        for cand in candidates:
            if str(cand) in seen or not cand.is_dir():
                continue
            seen.add(str(cand))
            if _idx_url_matches(
                    cand / f"{dat_key}.idx", board_url):
                found.append(cand)
    return found


def _folder_idx_url_matches(folder: Path, board_url: str) -> bool:
    """idxの板URL行がこの板と一致するものがあるか。"""
    wanted = normalize_board_url(board_url)
    if not wanted:
        return False
    # 板URL行が空のidxばかりの巨大フォルダで全件開いて
    # GUIを塞がないよう、開く件数に上限を付ける（通常は
    # 先頭のidxで一致する。見つからなければ統合しない側へ）
    opened = 0
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                if opened >= 200:
                    break
                if not entry.name.endswith(".idx") \
                        or not entry.name[:-4].isdigit():
                    continue
                opened += 1
                if _idx_url_matches(Path(entry.path), board_url):
                    return True
    except OSError:
        return False
    return False


def _write_lines(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(("\r\n".join(lines) + "\r\n").encode(
        "cp932", errors="replace"))


def _read_lines(path: Path) -> list[str]:
    if not path.exists():
        return []
    return path.read_bytes().decode("cp932", errors="replace").splitlines()


class BoardLog:
    """1つの板のログフォルダ。"""

    def __init__(self, folder: str | Path, board_name: str = "",
                 board_url: str = ""):
        self.folder = Path(folder)
        self.board_name = board_name
        self.board_url = board_url

    # subject.txt / subject.idb
    def load_subject(self) -> bytes:
        path = self.folder / "subject.txt"
        return path.read_bytes() if path.exists() else b""

    def subject_last_modified(self) -> str | None:
        lines = _read_lines(self.folder / "subject.idb")
        return lines[1] if len(lines) > 1 and lines[1] else None

    def save_subject(self, raw: bytes, last_modified: str | None) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / "subject.txt").write_bytes(raw)
        _write_lines(self.folder / "subject.idb",
                     [self.board_name, last_modified or "",
                      str(int(time.time())), "", "0"])

    # head.txt / setting.txt（+ .idb）
    def save_head(self, raw: bytes, last_modified: str | None) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / "head.txt").write_bytes(raw)
        _write_lines(self.folder / "head.idb", ["", last_modified or ""])

    def save_setting(self, raw: bytes, last_modified: str | None) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / "setting.txt").write_bytes(raw)
        _write_lines(self.folder / "setting.idb",
                     [f"{self.board_url}SETTING.TXT", last_modified or ""])

    def head_last_modified(self) -> str | None:
        lines = _read_lines(self.folder / "head.idb")
        return lines[1] if len(lines) > 1 and lines[1] else None

    def setting_last_modified(self) -> str | None:
        lines = _read_lines(self.folder / "setting.idb")
        return lines[1] if len(lines) > 1 and lines[1] else None

    # <key>.dat / <key>.idx
    def dat_path(self, key: str) -> Path:
        return self.folder / f"{key}.dat"

    def idx_path(self, key: str) -> Path:
        return self.folder / f"{key}.idx"

    def load_dat(self, key: str) -> bytes:
        path = self.dat_path(key)
        return path.read_bytes() if path.exists() else b""

    def dat_last_modified(self, key: str) -> str | None:
        lines = _read_lines(self.idx_path(key))
        return lines[1] if len(lines) > 1 and lines[1] else None

    def save_dat(self, key: str, raw: bytes, title: str, res_count: int,
                 last_modified: str | None) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        self.dat_path(key).write_bytes(raw)
        now = int(time.time())
        _write_lines(self.idx_path(key), [
            title, last_modified or "", str(res_count), "0", "",
            self.board_url.rstrip("/"), "0", "0", "", "",
            str(now), str(now), "0"])
