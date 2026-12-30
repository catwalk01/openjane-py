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
    # dat取得成功（304含む）の時刻。subject/巡回スナップ
    # ショットがそれより古い場合は、取得結果の方が新しい
    # 材料として一括クローズ判定で優先する（あぼーんで
    # レス数が減った後、古い既知総数で残り続けないため）
    fetched_at: float = field(default=0.0, repr=False,
                              compare=False)
    # 連鎖NG集合のキャッシュ（threadops._is_ng_res が控える）。
    # slots なので宣言が無いと代入で AttributeError になり、
    # ホバー経路の例外が Qt に飲まれてポップアップが
    # 一切出なくなる（2026-12-27 実機報告）
    _ng_numbers_cache: object = field(
        default=None, repr=False, compare=False)

    @property
    def dat_url(self) -> str:
        return f"{self.board_url}dat/{self.dat_name}.dat"

    @property
    def thread_url(self) -> str:
        # https://server/board/test/read.cgi/board/key/
        base = self.board_url.rstrip("/")
        server, _, board = base.rpartition("/")
        return f"{server}/test/read.cgi/{board}/{self.dat_name}/"

    def _board_host(self) -> str:
        from urllib.parse import urlparse
        return (urlparse(self.board_url).hostname or "").lower()

    def kako_urls(self) -> list[str]:
        """DAT落ち時の過去ログdat候補（試す順）。

        5ch・bbspink は 板/oyster/頭4桁/キー.dat を先に試す。
        5ch の板サーバー上の旧 kako 倉庫はもう置かれていない
        ため試さず、最後に kako.5ch.io の閲覧ページ
        （kako_html_url）へ進む。bbspink と2ch互換板は
        旧 kako 倉庫（10桁: kako/頭4桁/頭5桁/、9桁:
        kako/頭3桁/、.dat.gz→.dat）も試す。
        置き場の決まりが分からない桁数のキーは試さない。
        """
        key = self.dat_name
        if not key.isdigit():
            return []
        host = self._board_host()
        is_5ch = host == "5ch.io" or host.endswith(".5ch.io") \
            or host == "5ch.net" or host.endswith(".5ch.net")
        is_pink = host == "bbspink.com" \
            or host.endswith(".bbspink.com")
        urls: list[str] = []
        if (is_5ch or is_pink) and len(key) >= 4:
            urls.append(
                f"{self.board_url}oyster/{key[:4]}/{key}.dat")
        if is_5ch:
            return urls
        if len(key) == 10:
            base = f"{self.board_url}kako/{key[:4]}/{key[:5]}/{key}"
        elif len(key) == 9:
            base = f"{self.board_url}kako/{key[:3]}/{key}"
        else:
            return urls
        urls += [f"{base}.dat.gz", f"{base}.dat"]
        return urls

    def kako_html_url(self) -> str:
        """kako.5ch.io の過去ログ閲覧ページURL（5ch板のみ）。

        dat がどこにも無い古いスレでも、このページはスレを
        丸ごと出している。5ch板でなければ空文字。
        """
        host = self._board_host()
        if not (host == "5ch.io" or host.endswith(".5ch.io")
                or host == "5ch.net" or host.endswith(".5ch.net")):
            return ""
        if not self.dat_name.isdigit():
            return ""
        board = self.board_url.rstrip("/").rsplit("/", 1)[-1]
        if not board:
            return ""
        return (f"https://kako.5ch.io/test/read.cgi/"
                f"{board}/{self.dat_name}/")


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
    from .postguard import normalize_board_url
    wanted = normalize_board_url(incoming.url)
    same = [b for b in candidates
            if b is not None
            and not b.url.endswith("#past-log")
            and normalize_board_url(b.url) == wanted]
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
