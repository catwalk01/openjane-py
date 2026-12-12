"""データモデル — 板・スレッド・レス。

旧 OpenJane の TBoard / TThreadItem / レスに対応する。
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Res:
    """1つのレス。dat の1行に対応する。"""

    number: int  # 1始まり
    name: str
    mail: str
    date_id: str  # 例: "2026/12/13(日) 00:31:40.12 ID:abcd1234"
    body: str  # <br> を含む生テキスト（dat そのまま）
    title: str = ""  # 1レス目のみ

    @property
    def is_sage(self) -> bool:
        return "sage" in self.mail.lower()


@dataclass
class Thread:
    """スレッド。datName はスレッドキー（作成時刻のUNIX時間）。"""

    board_url: str  # 例: https://hayabusa9.5ch.net/news4vip/
    dat_name: str  # 例: "1700000000"
    title: str = ""
    res_count: int = 0
    res_list: list[Res] = field(default_factory=list)
    last_modified: str | None = None  # If-Modified-Since 用
    dat_size: int = 0  # 取得済みバイト数（差分取得用）

    @property
    def dat_url(self) -> str:
        return f"{self.board_url}dat/{self.dat_name}.dat"

    @property
    def thread_url(self) -> str:
        # https://server/board/test/read.cgi/board/key/
        base = self.board_url.rstrip("/")
        server, _, board = base.rpartition("/")
        return f"{server}/test/read.cgi/{board}/{self.dat_name}/"


@dataclass
class Board:
    name: str
    url: str  # 末尾スラッシュ付き。例: https://hayabusa9.5ch.net/news4vip/
    category: str = ""

    @property
    def subject_url(self) -> str:
        return f"{self.url}subject.txt"


@dataclass
class SubjectEntry:
    """subject.txt の1行。"""

    dat_name: str
    title: str
    res_count: int
