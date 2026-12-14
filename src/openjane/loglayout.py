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
import shutil
import time
from pathlib import Path

_INVALID = re.compile(r'[\\/:*?"<>|]')


def safe_name(name: str) -> str:
    return _INVALID.sub("_", name).strip() or "_"


def legacy_log_dir() -> Path | None:
    """旧既定（%APPDATA%\\OpenJane-Py\\Log）。Windows以外ではNone。"""
    appdata = os.environ.get("APPDATA", "").strip()
    if not appdata:
        return None
    return Path(appdata) / "OpenJane-Py" / "Log"


def migrate_legacy_log_dir(log_dir: str | Path,
                           legacy: str | Path | None = None) -> bool:
    """新しい既定ログ先が空なら、旧既定の中身を初回だけコピーする。

    既定を実行ファイル直下のLogへ変えたことで、設定・お気に入り・
    既読・Cookie・datが旧フォルダに取り残されないようにするため。
    元は消さない（コピー）。検索DBは絶対パスを持つので持ち込まず、
    新しい場所で作り直す。
    """
    dest = Path(log_dir)
    src = Path(legacy) if legacy is not None else legacy_log_dir()
    if src is None or not src.is_dir():
        return False
    try:
        if src.resolve() == dest.resolve():
            return False
        if dest.is_dir() and any(dest.iterdir()):
            return False
    except OSError:
        return False
    try:
        shutil.copytree(
            src, dest, dirs_exist_ok=True,
            ignore=shutil.ignore_patterns(
                "search.db", "search.db-wal", "search.db-shm"))
    except OSError:
        return False
    return True


def board_folder(log_dir: str | Path, category: str, board_name: str,
                 board_url: str = "") -> Path:
    cat = safe_name(category) if category else "外部板"
    name = safe_name(board_name) if board_name else safe_name(
        board_url.rstrip("/").rsplit("/", 1)[-1])
    return Path(log_dir) / "2ch" / cat / name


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

    def load_dat(self, key: str) -> bytes:
        path = self.dat_path(key)
        return path.read_bytes() if path.exists() else b""

    def dat_last_modified(self, key: str) -> str | None:
        lines = _read_lines(self.folder / f"{key}.idx")
        return lines[1] if len(lines) > 1 and lines[1] else None

    def save_dat(self, key: str, raw: bytes, title: str, res_count: int,
                 last_modified: str | None) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        self.dat_path(key).write_bytes(raw)
        now = int(time.time())
        _write_lines(self.folder / f"{key}.idx", [
            title, last_modified or "", str(res_count), "0", "",
            self.board_url.rstrip("/"), "0", "0", "", "",
            str(now), str(now), "0"])
