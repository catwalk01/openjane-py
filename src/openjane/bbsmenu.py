"""板一覧の保存形式 — bbsmenu.dat / bbsmenu.idx（Jane互換）。

配置: <Log>/2ch/bbsmenu.dat, <Log>/2ch/bbsmenu.idx
- bbsmenu.dat: menu.5ch.io/bbsmenu.html の生HTML（Shift_JIS）
- bbsmenu.idx: 1行目 "2ch"、2行目 Last-Modified（RFC1123）
  例:
      2ch
      Wed, 18 Mar 2026 09:00:00 GMT
更新時は idx の日時を If-Modified-Since に付けて取得し、
304 なら保存済み dat をそのまま使う。
"""

from __future__ import annotations

from pathlib import Path

from .dat import parse_bbsmenu
from .model import Board


class BbsMenuStore:
    def __init__(self, log_dir: str | Path):
        self.folder = Path(log_dir) / "2ch"
        self.dat_path = self.folder / "bbsmenu.dat"
        self.idx_path = self.folder / "bbsmenu.idx"

    def last_modified(self) -> str | None:
        """idx の2行目（Last-Modified）。なければ None。"""
        if not self.idx_path.exists():
            return None
        lines = self.idx_path.read_text(
            encoding="ascii", errors="replace").splitlines()
        for line in lines[1:]:
            if line.strip():
                return line.strip()
        return None

    def load_boards(self) -> list[Board]:
        if not self.dat_path.exists():
            return []
        return parse_bbsmenu(self.dat_path.read_bytes())

    def save(self, raw_html: bytes, last_modified: str | None) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        self.dat_path.write_bytes(raw_html)
        idx_text = "2ch\n"
        if last_modified:
            idx_text += f"{last_modified}\n"
        self.idx_path.write_text(idx_text, encoding="ascii")
