"""外部コマンド・URL実行・検索エンジン。

- command.dat（Jane Doe / Xeno 互換の外部コマンド）:
  ``名前=コマンド`` 形式。名前の頭文字で表示場所が決まる
  （``*`` ツール→外部コマンドのみ、``/`` スレ欄右クリックのみ、
  ``+`` レス番クリックメニュー、``%`` スレ一覧右クリックのみ、
  無印はツール／スレ欄／スレ一覧）。``名前=`` の次の行から
  ``[tab]子項目=コマンド`` と書くとサブメニューになる。
  ``$LIST URL[tab]抽出正規表現`` はページからスレリンクを
  抽出して板として表示、``$VIEW URL`` はビューア表示、
  ``$CHOTTO URL`` はちょっと見ビューア（ポップアップ）。
  置換キーワードは $TEXT $LINK $URL $TITLE $NUMBER 等。
  旧形式 ``名前[tab]コマンド`` も読める。
- URLExec.dat 相当: URLパターン（正規表現）<TAB>コマンド
- SearchEngineList.ini 相当: 名前=URL（%s に検索語）
"""

from __future__ import annotations

import configparser
import hashlib
import html
import re
import shlex
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote, quote_from_bytes, urljoin, urlparse

# 表示場所
PLACE_TOOL = "tool"        # メニューバー（ツール→外部コマンド）
PLACE_THREAD = "thread"    # スレ欄右クリック
PLACE_RESNUM = "resnum"    # レス番クリックメニュー
PLACE_LIST = "list"        # スレ一覧右クリック

_PREFIX_PLACES = {
    "*": frozenset({PLACE_TOOL}),
    "/": frozenset({PLACE_THREAD}),
    "+": frozenset({PLACE_RESNUM}),
    "%": frozenset({PLACE_LIST}),
}
# 無印は通常表示箇所（レス番メニューは + 専用）
_DEFAULT_PLACES = frozenset({PLACE_TOOL, PLACE_THREAD, PLACE_LIST})


@dataclass
class ExternalCommand:
    name: str
    command: str = ""
    places: frozenset = _DEFAULT_PLACES
    children: list = field(default_factory=list)
    # $LIST の抽出正規表現（コマンドの後の [tab] 以降）
    pattern: str = ""

    @property
    def is_submenu(self) -> bool:
        return bool(self.children)

    @property
    def kind(self) -> str:
        """$LIST / $VIEW / $CHOTTO / 通常（空文字）。"""
        return split_command_kind(self.command)[0]

    def run(self, url: str = "", title: str = "") -> None:
        """旧API互換: $URL / $TITLE だけ置換して実行する。"""
        ctx = CommandContext(url=url, title=title)
        argv = command_argv(self.command, ctx)
        if not argv:
            return
        from .paths import default_app_dir
        subprocess.Popen(argv, shell=False, cwd=default_app_dir())


@dataclass
class CommandContext:
    """置換キーワードの材料。GUI側（commandops）が組み立てる。"""

    text: str = ""          # $TEXT 選択文字列
    link: str = ""          # $LINK カーソル位置のリンク
    url: str = ""           # $URL 開いているスレのURL
    title: str = ""         # $TITLE スレタイ
    number: str = ""        # $NUMBER レス番
    boardname: str = ""     # $BOARDNAME 板名
    burl: str = ""          # $BURL 板URL
    bbsname: str = ""       # $BBSNAME 板フォルダ名（板キー）
    host: str = ""          # $HOST ホスト名
    datname: str = ""       # $DATNAME スレッドキー
    input: str = ""         # $INPUT 入力ダイアログの文字列
    basepath: str = ""      # $BASEPATH exeのあるフォルダ
    logpath: str = ""       # $LOGPATH ログフォルダ
    localdat: str = ""      # $LOCALDAT ローカルのdat
    localidx: str = ""      # $LOCALIDX ローカルのidx
    # 置換には使わない実行時の参照（スレオブジェクト等）
    thread: object = field(default=None, repr=False)


def _encode(text: str, codec: str) -> str:
    return quote_from_bytes(
        text.encode(codec, errors="replace"), safe="")


# キーワード → 置換方法。長い名前から当てる（$BURLi のように
# キーワード直後に文字が続く書き方や、$TEXTIU が $TEXT に
# 食われないようにするため接頭辞一致で判定する）
_KEYWORDS = (
    "TEXTIX", "TEXTIU", "TEXTIE", "BOARDNAME", "LOCALDAT",
    "LOCALIDX", "BASEPATH", "INPUTE", "INPUTU", "INPUTX",
    "DATNAME", "BBSNAME", "LOGPATH", "NUMBER", "TEXTE",
    "TEXTX", "TEXTU", "INPUT", "TITLE", "TEXT", "LINK",
    "HOST", "BURL", "URL",
)


def _keyword_value(keyword: str, ctx: CommandContext) -> str:
    if keyword == "TEXT":
        return ctx.text
    if keyword in ("TEXTE",):
        # 無指定のURLエンコードは Jane 時代の既定で Shift_JIS
        return _encode(ctx.text, "shift_jis")
    if keyword in ("TEXTX", "TEXTIX", "TEXTIE"):
        return _encode(ctx.text, "euc_jp")
    if keyword in ("TEXTU", "TEXTIU"):
        return _encode(ctx.text, "utf-8")
    if keyword == "INPUT":
        return ctx.input
    if keyword == "INPUTE":
        return _encode(ctx.input, "shift_jis")
    if keyword == "INPUTU":
        return _encode(ctx.input, "utf-8")
    if keyword == "INPUTX":
        return _encode(ctx.input, "euc_jp")
    return {
        "LINK": ctx.link, "URL": ctx.url, "TITLE": ctx.title,
        "NUMBER": ctx.number, "BOARDNAME": ctx.boardname,
        "BURL": ctx.burl, "BBSNAME": ctx.bbsname,
        "HOST": ctx.host, "DATNAME": ctx.datname,
        "BASEPATH": ctx.basepath, "LOGPATH": ctx.logpath,
        "LOCALDAT": ctx.localdat, "LOCALIDX": ctx.localidx,
    }[keyword]


def substitute(template: str, ctx: CommandContext) -> str:
    """$キーワードを置換する。未知の $FOO はそのまま残す。"""
    out = []
    i = 0
    while i < len(template):
        if template[i] == "$":
            rest = template[i + 1:]
            for keyword in _KEYWORDS:
                if rest.startswith(keyword):
                    out.append(_keyword_value(keyword, ctx))
                    i += 1 + len(keyword)
                    break
            else:
                out.append("$")
                i += 1
        else:
            out.append(template[i])
            i += 1
    return "".join(out)


def needs_input(template: str) -> bool:
    return any(f"${kw}" in template
               for kw in ("INPUTE", "INPUTU", "INPUTX", "INPUT"))


_KIND_PREFIXES = (("$LIST", "list"), ("$CHOTTO", "chotto"),
                  ("$VIEW", "view"))


def split_command_kind(command: str) -> tuple[str, str]:
    """先頭の $LIST / $VIEW / $CHOTTO を剥がして (種別, 残り)。"""
    text = (command or "").lstrip()
    for prefix, kind in _KIND_PREFIXES:
        if text.startswith(prefix):
            rest = text[len(prefix):]
            # $LISTX のような別語は通常コマンドとして扱う
            if rest and not rest[0].isspace():
                continue
            return kind, rest.strip()
    return "", text


def is_url_command(template: str) -> bool:
    """置換前テンプレートがURL単体（外部ブラウザ行き）か。"""
    kind, rest = split_command_kind(template)
    if kind:
        return False
    return bool(re.match(r"https?://\S+$", rest.strip(),
                         re.IGNORECASE))


def command_argv(template: str, ctx: CommandContext) -> list[str]:
    """コマンドラインを引数列にする。

    先にトークン分割してから各トークン内で置換するので、
    選択文字列や入力に空白・引用符があっても引数が増えたり
    別のコマンドに化けたりしない（シェルは使わない）。
    """
    import os
    text = (template or "").strip()
    if not text:
        return []
    try:
        if os.name == "nt":
            tokens = shlex.split(text, posix=False)
            tokens = [t[1:-1] if len(t) >= 2 and t[0] == t[-1]
                      and t[0] in "\"'" else t for t in tokens]
        else:
            tokens = shlex.split(text)
    except ValueError:
        tokens = text.split()
    return [substitute(token, ctx) for token in tokens]


def decode_dat_text(raw: bytes) -> str:
    """command.dat 等の文字列化（UTF-8優先、駄目ならShift_JIS）。"""
    for codec in ("utf-8-sig", "cp932"):
        try:
            return raw.decode(codec)
        except UnicodeDecodeError:
            continue
    return raw.decode("cp932", errors="replace")


def _parse_command_line(line: str) -> tuple[str, str, str] | None:
    """1行を (名前, コマンド, $LIST抽出正規表現) に分ける。"""
    if "=" in line:
        name, _, rest = line.partition("=")
        command, sep, pattern = rest.partition("\t")
        return name.strip(), command.strip(), \
            pattern.strip() if sep else ""
    if "\t" in line:
        # 旧形式 名前[tab]コマンド（[tab]抽出正規表現）
        parts = line.split("\t")
        return parts[0].strip(), parts[1].strip(), \
            "\t".join(parts[2:]).strip()
    return None


def parse_command_dat(
        text: str) -> tuple[list[ExternalCommand], list[str]]:
    """command.dat を解析する。壊れた行は理由を残してスキップ。"""
    commands: list[ExternalCommand] = []
    errors: list[str] = []
    parent: ExternalCommand | None = None
    for lineno, raw_line in enumerate(text.splitlines(), 1):
        line = raw_line.rstrip("\r")
        if not line.strip() or line.lstrip().startswith("//"):
            continue
        is_child = line.startswith("\t") or \
            line.startswith("[TAB]") or line.startswith("[tab]")
        body = line.lstrip("\t")
        if body.startswith(("[TAB]", "[tab]")):
            body = body[5:].lstrip("\t ")
        parsed = _parse_command_line(body)
        if parsed is None:
            errors.append(
                f"{lineno}行目: 名前=コマンド の形式ではありません")
            continue
        name, command, pattern = parsed
        places = None
        if name[:1] in _PREFIX_PLACES:
            places = _PREFIX_PLACES[name[0]]
            name = name[1:].strip()
        if not name:
            errors.append(f"{lineno}行目: コマンド名がありません")
            continue
        if pattern:
            try:
                re.compile(pattern)
            except re.error as e:
                errors.append(
                    f"{lineno}行目「{name}」: 抽出正規表現が"
                    f"不正です（{e}）")
        if is_child and parent is not None:
            if places is None:
                # 子項目に頭文字が無ければ親の表示場所を引き継ぐ
                places = parent.places
            parent.children.append(ExternalCommand(
                name=name, command=command, places=places,
                pattern=pattern))
            continue
        if is_child:
            errors.append(
                f"{lineno}行目「{name}」: 親項目が無いため"
                "通常項目として扱います")
        item = ExternalCommand(
            name=name, command=command,
            places=places if places is not None else _DEFAULT_PLACES,
            pattern=pattern)
        commands.append(item)
        parent = item
    for cmd in commands:
        if cmd.children and cmd.command.strip():
            errors.append(
                f"「{cmd.name}」: 子項目があるため親のコマンドは"
                "実行されません（サブメニューとして扱います）")
    return commands, errors


@dataclass
class ListEntry:
    """$LIST で抽出したスレ1件。"""

    board_url: str
    dat_name: str
    title: str = ""
    res_count: int = 0
    url: str = ""


def _entry_from_url(url: str, title: str,
                    res_count: int) -> ListEntry | None:
    from .urlinput import parse_url_input
    if not url.lower().startswith(("http://", "https://")):
        return None  # file:/ftp: 等の「板」を作らない
    target = parse_url_input(url)
    if target.kind == "itest":
        return None  # 実サーバー解決が要るURLは一覧抽出では拾わない
    if target.kind == "thread":
        return ListEntry(board_url=target.board_url,
                         dat_name=target.dat_name, title=title,
                         res_count=res_count, url=target.url)
    # read.cgi 形式でないスレURL（…/板/キー 等）も拾う
    parsed = urlparse(url)
    segments = [s for s in parsed.path.split("/") if s]
    if len(segments) >= 2 and segments[-1].isdigit() \
            and parsed.netloc:
        board_url = (f"{parsed.scheme}://{parsed.netloc}/"
                     + "/".join(segments[:-1]) + "/")
        return ListEntry(board_url=board_url,
                         dat_name=segments[-1], title=title,
                         res_count=res_count, url=url)
    return None


def _clean_title(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text or "")
    return html.unescape(text).strip()


def extract_list_entries(page_text: str, pattern: str,
                         base_url: str) -> list[ListEntry]:
    """$LIST の抽出。pattern があればその正規表現で、

    グループ1=スレURL、2=タイトル、3=レス数として抽出する。
    無ければ read.cgi 形式のリンクを既定で拾う。
    """
    entries: list[ListEntry] = []
    seen: set[tuple[str, str]] = set()

    def add(url: str, title: str, res_count: int) -> None:
        url = html.unescape((url or "").strip())
        if not url:
            return
        url = urljoin(base_url, url)
        entry = _entry_from_url(url, _clean_title(title), res_count)
        if entry is None:
            return
        key = (entry.board_url, entry.dat_name)
        if key in seen:
            return
        seen.add(key)
        entries.append(entry)

    if pattern:
        regex = re.compile(pattern)
        for match in regex.finditer(page_text):
            groups = match.groups()
            url = groups[0] if groups else match.group(0)
            title = groups[1] if len(groups) > 1 else ""
            count = 0
            if len(groups) > 2 and groups[2]:
                digits = re.sub(r"\D", "", str(groups[2]))
                count = int(digits) if digits else 0
            add(url, title or "", count)
        return entries
    link_re = re.compile(
        r"<a[^>]+href=[\"']([^\"']*read\.cgi/[^\"']+)[\"']"
        r"[^>]*>(.*?)</a>\s*(?:\((\d+)\))?",
        re.IGNORECASE | re.DOTALL)
    for match in link_re.finditer(page_text):
        add(match.group(1), match.group(2),
            int(match.group(3)) if match.group(3) else 0)
    return entries


@dataclass
class URLExecRule:
    pattern: str
    command: str

    def match(self, url: str) -> bool:
        try:
            return re.search(self.pattern, url) is not None
        except re.error:
            return False


@dataclass
class CommandSet:
    commands: list[ExternalCommand] = field(default_factory=list)
    url_exec: list[URLExecRule] = field(default_factory=list)
    search_engines: dict[str, str] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    version: str = ""

    def commands_for(self, place) -> list[ExternalCommand]:
        """指定の表示場所に出す項目（子項目は場所で絞る）。

        place は1つでも複数（タプル）でもよい。レス番上では
        スレ欄（/・無印）とレス番（+）を1つのメニューに
        まとめるため複数指定を使う。
        """
        places = {place} if isinstance(place, str) else set(place)
        result = []
        for cmd in self.commands:
            if cmd.children:
                children = [c for c in cmd.children
                            if c.places & places]
                # 親は容器。子の表示場所が合えば出す
                # （親と子の頭文字が違う書き方も受ける）
                if children:
                    result.append(ExternalCommand(
                        name=cmd.name, command=cmd.command,
                        places=cmd.places, children=children,
                        pattern=cmd.pattern))
            elif cmd.places & places:
                result.append(cmd)
        return result

    def run_url_exec(self, url: str) -> bool:
        """URLExec に当たれば外部コマンドを実行して True。"""
        for rule in self.url_exec:
            if rule.match(url):
                ctx = CommandContext(url=url, link=url)
                argv = command_argv(rule.command, ctx)
                if not argv:
                    return False
                from .paths import default_app_dir
                subprocess.Popen(argv, shell=False,
                                 cwd=default_app_dir())
                return True
        return False

    def search_url(self, engine: str, query: str) -> str | None:
        template = self.search_engines.get(engine)
        if not template:
            return None
        return template.replace("%s", quote(query))

    @classmethod
    def load(cls, folder: str | Path) -> "CommandSet":
        folder = Path(folder)
        result = cls()
        digest = hashlib.sha1()
        def read_file(name: str) -> bytes | None:
            try:
                raw = (folder / name).read_bytes()
            except FileNotFoundError:
                return None
            except OSError as e:
                result.errors.append(
                    f"{name} を読めませんでした: {e}")
                return None
            digest.update(raw)
            return raw

        raw = read_file("command.dat")
        if raw is not None:
            result.commands, errors = parse_command_dat(
                decode_dat_text(raw))
            result.errors.extend(errors)
        raw = read_file("URLExec.dat")
        if raw is not None:
            for line_no, line in enumerate(
                    decode_dat_text(raw).splitlines(), 1):
                if not line.strip() or line.startswith("//"):
                    continue
                pattern, sep, command = line.partition("\t")
                if not sep:
                    result.errors.append(
                        f"URLExec.dat {line_no}行目: "
                        "パターン[tab]コマンド の形式では"
                        "ありません")
                    continue
                try:
                    re.compile(pattern)
                except re.error as e:
                    result.errors.append(
                        f"URLExec.dat {line_no}行目: "
                        f"正規表現が不正です（{e}）")
                    continue
                result.url_exec.append(
                    URLExecRule(pattern, command))
        raw = read_file("SearchEngineList.ini")
        if raw is not None:
            # %s を含むURLを補間しない
            parser = configparser.RawConfigParser()
            parser.optionxform = str  # エンジン名の大小を保つ
            try:
                # Shift_JIS の ini も読めるよう文字列化してから
                parser.read_string(decode_dat_text(raw))
                for section in parser.sections():
                    for name, url in parser.items(section):
                        result.search_engines[name] = url
            except configparser.Error as e:
                result.errors.append(
                    f"SearchEngineList.ini を読めません"
                    f"でした: {e}")
        if not result.search_engines:
            result.search_engines = {
                "Google": "https://www.google.com/search?q=%s",
                "5ch検索": "https://find.5ch.io/search?q=%s",
            }
        result.version = digest.hexdigest()
        return result
