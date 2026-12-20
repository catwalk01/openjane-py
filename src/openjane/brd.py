"""jane2ch.brd — Jane Style の板一覧ファイル形式。

config フォルダに保存する（旧配置は実行ファイル直下）。Shift_JIS・タブ区切り。
    0,938                          ← 1行目: 0,板数
    外部板\t0C                     ← カテゴリ行: 名前\tフラグ
    \tkenmo.org\tpoverty\t嫌儲.org  ← 板行: 空\tホスト\t板キー\t板名
    ヘッドライン\t0
    \theadline.5ch.io\tbbynamazu\t地震速報
フラグ: 0=通常、1=展開状態、C付き=ユーザー追加カテゴリ（更新で消えない）
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlparse

from .model import Board


def boards_to_brd(boards: list[Board],
                  custom_categories: set[str] | None = None) -> bytes:
    custom = custom_categories or set()
    lines = [f"0,{len(boards)}"]
    current = None
    for board in boards:
        if board.category != current:
            current = board.category
            flag = "0C" if current in custom else "0"
            lines.append(f"{current}\t{flag}")
        parsed = urlparse(board.url)
        host = parsed.netloc
        key = parsed.path.strip("/")
        lines.append(f"\t{host}\t{key}\t{board.name}")
    return ("\r\n".join(lines) + "\r\n").encode("cp932", errors="replace")


def brd_to_boards(raw: bytes) -> tuple[list[Board], set[str]]:
    """(板リスト, カスタムカテゴリ集合) を返す。"""
    text = raw.decode("cp932", errors="replace")
    boards: list[Board] = []
    custom: set[str] = set()
    category = ""
    for line in text.splitlines():
        if not line:
            continue
        if line.startswith("\t"):
            parts = line.split("\t")
            if len(parts) >= 4 and parts[1] and parts[2]:
                boards.append(Board(
                    name=parts[3],
                    url=f"https://{parts[1]}/{parts[2]}/",
                    category=category))
        elif "\t" in line:
            name, _, flag = line.partition("\t")
            category = name
            if "C" in flag:
                custom.add(name)
        # 1行目 "0,938" は読み飛ばす
    return boards, custom


class BrdStore:
    """jane2ch.brd の読み書き（config フォルダ直下）。"""

    def __init__(self, app_dir: str | Path):
        self.path = Path(app_dir) / "jane2ch.brd"

    def load(self) -> tuple[list[Board], set[str]]:
        if not self.path.exists():
            return [], set()
        try:
            return brd_to_boards(self.path.read_bytes())
        except OSError:
            return [], set()

    def save(self, boards: list[Board],
             custom_categories: set[str] | None = None) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # 書き込み途中で落ちても板一覧を壊さない
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_bytes(boards_to_brd(boards, custom_categories))
        tmp.replace(self.path)
