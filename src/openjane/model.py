"""データモデル — 板・スレッド・レス。

旧 OpenJane の TBoard / TThreadItem / レスに対応する。
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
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


@dataclass(slots=True)
class Thread:
    """スレッド。datName はスレッドキー（作成時刻のUNIX時間）。"""

    board_url: str  # 例: https://hayabusa9.5ch.io/news4vip/
    dat_name: str  # 例: "1700000000"
    title: str = ""
    res_count: int = 0
    res_list: list[Res] = field(default_factory=list)
    last_modified: str | None = None  # If-Modified-Since 用
    dat_size: int = 0  # 取得済みバイト数（差分取得用）
    notice: str = ""  # レスが無い理由（DAT落ち・取得失敗等）。再描画でも消えないよう保持
    dat_dropped: bool = False  # DAT落ち・過去ログ（書き込み不可。タブ色用）
    log_broken: bool = False  # 取得失敗・空dat（ログ破損。タブ色用）
    past_log: bool = False  # 一覧表示用の過去ログ行（dat落ち・ローカルdat）

    @property
    def dat_url(self) -> str:
        return f"{self.board_url}dat/{self.dat_name}.dat"

    @property
    def thread_url(self) -> str:
        # https://server/board/test/read.cgi/board/key/
        base = self.board_url.rstrip("/")
        server, _, board = base.rpartition("/")
        return f"{server}/test/read.cgi/{board}/{self.dat_name}/"

    def kako_urls(self) -> list[str]:
        """過去ログ倉庫のURL候補（仕様メモ準拠）。

        スレキー10桁: /板/kako/上位4桁/上位5桁/スレキー.dat.gz
        スレキー9桁:  /板/kako/上位3桁/スレキー.dat.gz
        .dat.gz がなければ .dat も試す。
        """
        key = self.dat_name
        if len(key) >= 10:
            base = f"{self.board_url}kako/{key[:4]}/{key[:5]}/{key}"
        elif len(key) == 9:
            base = f"{self.board_url}kako/{key[:3]}/{key}"
        else:
            return []
        return [f"{base}.dat.gz", f"{base}.dat"]


@dataclass(slots=True)
class Board:
    name: str
    url: str  # 末尾スラッシュ付き。例: https://hayabusa9.5ch.io/news4vip/
    category: str = ""

    @property
    def subject_url(self) -> str:
        return f"{self.url}subject.txt"


def resolve_board(incoming: Board, candidates) -> Board:
    """同じURLの既知の板（カテゴリ・正式名付き）を優先して返す。

    お気に入り・アドレスバー・ドロップ・スタートアップからは
    カテゴリ無し／名前がURLや板キーのままの Board が来る。
    それで登録済みの板を上書きすると、ログフォルダ
    （カテゴリ/板名）が外部板側へずれてローカルログと
    subjectキャッシュを見失う。カテゴリ付きの候補があれば
    そちらを正とし、名前だけが仮のもの（空・URL・板キー）でも
    既知の板名を保つ。外部板のようにカテゴリを明示した
    incoming はそのまま使う。
    """
    same = [b for b in candidates
            if b is not None and b.url == incoming.url]
    if not incoming.category:
        for board in same:
            if board.category:
                return board
    key = incoming.url.rstrip("/").rsplit("/", 1)[-1]
    if incoming.name in ("", incoming.url, key):
        for board in same:
            if board.name and board.name not in (board.url, key):
                return board
    return incoming


@dataclass
class SubjectEntry:
    """subject.txt の1行。"""

    dat_name: str
    title: str
    res_count: int
