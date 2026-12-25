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

import re
import time
from pathlib import Path

_INVALID = re.compile(r'[\\/:*?"<>|]')


def safe_name(name: str) -> str:
    return _INVALID.sub("_", name).strip() or "_"


def board_folder(log_dir: str | Path, category: str, board_name: str,
                 board_url: str = "") -> Path:
    cat = safe_name(category) if category else "外部板"
    name = safe_name(board_name) if board_name else safe_name(
        board_url.rstrip("/").rsplit("/", 1)[-1])
    return Path(log_dir) / "2ch" / cat / name


def _folder_has_logs(folder: Path) -> bool:
    try:
        if (folder / "subject.txt").is_file():
            return True
        return any(folder.glob("[0-9]*.dat"))
    except OSError:
        return False


def find_board_folder(log_dir: str | Path, category: str,
                      board_name: str,
                      board_url: str = "") -> Path:
    """板のログフォルダを、指定フォルダ内の実配置から探す。

    既存Janeのログフォルダを指定した場合、カテゴリ名が
    現在の板一覧と違う・2chフォルダ自体を指定した・
    Janeのルート（Log/2ch を含む）を指定した、のいずれでも
    空フォルダを見て「ログが無い」にならないよう、指定
    フォルダの中だけを探す。見つからなければ正規の場所。
    """
    canonical = board_folder(log_dir, category, board_name, board_url)
    if _folder_has_logs(canonical):
        return canonical
    root = Path(log_dir)
    cat = safe_name(category) if category else "外部板"
    name = canonical.name
    candidates = [
        root / cat / name,                 # 2chフォルダ自体を指定
        root / "Log" / "2ch" / cat / name,  # Janeルートを指定
        root / "Logs" / "2ch" / cat / name,
    ]
    # カテゴリ名違い（板一覧更新でカテゴリが変わった等）
    for base in (root / "2ch", root, root / "Log" / "2ch",
                 root / "Logs" / "2ch"):
        try:
            candidates.extend(
                child / name for child in sorted(base.iterdir())
                if child.is_dir())
        except OSError:
            continue
    seen = set()
    for cand in candidates:
        key = str(cand)
        if key in seen or cand == canonical:
            continue
        seen.add(key)
        if _folder_has_logs(cand):
            return cand
    return canonical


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
