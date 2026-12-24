"""command.dat 編集用の文書モデル（GUIなし）。

手編集ファイル互換を守るため、行単位で保持する:
- コメント・空行・壊れた行はそのまま残す（理由は errors に出す）
- 未編集の項目は元の行のまま書き戻す（旧形式 ``名前[tab]コマンド``
  や ``[TAB]`` 表記、空白の付け方も壊さない）
- 編集・追加した項目だけ正規形 ``頭文字+名前=コマンド[tab]抽出式``
  （子項目は行頭タブ）で書く
- 文字コードは元のまま（UTF-8 / BOM付きUTF-8 / Shift_JIS）。
  Shift_JIS で書けない文字が入ったら UTF-8 に切り替える
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .commands import _PREFIX_PLACES, _parse_command_line

# 表示場所の選択肢（頭文字, 表示名）。無印は通常表示箇所
PLACE_CHOICES = (
    ("", "通常（ツール／スレ欄／スレ一覧）"),
    ("*", "ツールのみ（*）"),
    ("/", "スレ欄のみ（/）"),
    ("+", "レス番メニュー（+）"),
    ("%", "スレ一覧のみ（%）"),
)
PLACE_LABELS = dict(PLACE_CHOICES)
# 子項目だけ選べる「親と同じ」（頭文字なし＝親の表示場所を継ぐ）
INHERIT_PLACE_LABEL = "親と同じ"

# キーワード補助（挿入文字列, 説明）
KEYWORD_CHOICES = (
    ("$TEXT", "選択文字列"),
    ("$TEXTE", "選択文字列（Shift_JISでURLエンコード）"),
    ("$TEXTU", "選択文字列（UTF-8でURLエンコード）"),
    ("$TEXTX", "選択文字列（EUCでURLエンコード）"),
    ("$LINK", "カーソル位置のリンク"),
    ("$URL", "スレURL"),
    ("$TITLE", "スレタイ"),
    ("$NUMBER", "レス番"),
    ("$BOARDNAME", "板名"),
    ("$BURL", "板URL"),
    ("$BBSNAME", "板フォルダ名"),
    ("$HOST", "ホスト名"),
    ("$DATNAME", "スレキー"),
    ("$INPUT", "入力ダイアログ"),
    ("$INPUTU", "入力ダイアログ（UTF-8でURLエンコード）"),
    ("$BASEPATH", "exeのフォルダ"),
    ("$LOGPATH", "ログフォルダ"),
    ("$LOCALDAT", "ローカルのdat"),
    ("$LOCALIDX", "ローカルのidx"),
    ("$LIST ", "先頭指定: ページからスレ抽出して板表示"),
    ("$VIEW ", "先頭指定: ビューアで表示"),
    ("$CHOTTO ", "先頭指定: ちょっと見ポップアップ"),
)


@dataclass
class EditNode:
    """1行分。kind='raw' はそのまま残す行、'item' はコマンド項目。"""

    kind: str
    raw: str = ""
    name: str = ""
    command: str = ""
    pattern: str = ""
    # 頭文字。子項目で None は「親と同じ」（頭文字なし）
    prefix: str | None = ""
    is_child: bool = False
    modified: bool = False
    lineno: int = 0

    @property
    def is_item(self) -> bool:
        return self.kind == "item"

    def render(self) -> str:
        if not self.is_item or not self.modified:
            return self.raw
        line = ("\t" if self.is_child else "") \
            + (self.prefix or "") + self.name + "=" + self.command
        if self.pattern:
            line += "\t" + self.pattern
        return line

    def place_label(self) -> str:
        if self.prefix is None:
            return INHERIT_PLACE_LABEL
        return PLACE_LABELS.get(self.prefix, self.prefix)


def _detect_encoding(raw: bytes) -> tuple[str, str]:
    """(文字列, 文字コード名)。decode_dat_text と同じ優先順位。"""
    if raw.startswith(b"\xef\xbb\xbf"):
        try:
            return raw.decode("utf-8-sig"), "utf-8-sig"
        except UnicodeDecodeError:
            # 壊れたバイトは置換文字へ潰さず、書き戻しで
            # 元のバイト列へ戻せる形で保持する
            return (raw.decode("utf-8-sig",
                               errors="surrogateescape"),
                    "utf-8-sig")
    try:
        return raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return (raw.decode("cp932", errors="surrogateescape"),
                "cp932")


@dataclass
class CommandDocument:
    nodes: list[EditNode] = field(default_factory=list)
    # 壊れた行・注意（行番号付き）。保存を止めるものではない
    errors: list[str] = field(default_factory=list)
    encoding: str = "utf-8"
    existed: bool = False
    newline: str = "\n"
    final_newline: bool = True
    # 元からあった「コマンド空・子なし」項目（区切り等の手編集を
    # 無関係な編集の保存で止めないため id で覚える）
    _preexisting_empty: set = field(
        default_factory=set, repr=False, compare=False)

    @classmethod
    def from_bytes(cls, raw: bytes | None) -> "CommandDocument":
        if raw is None:
            return cls(existed=False)
        text, encoding = _detect_encoding(raw)
        doc = cls.parse(text)
        doc.encoding = encoding
        doc.newline = "\r\n" if "\r\n" in text else "\n"
        doc.existed = True
        return doc

    @classmethod
    def parse(cls, text: str) -> "CommandDocument":
        """commands.parse_command_dat と同じ判定で、行を保持して読む。"""
        doc = cls()
        doc.final_newline = text.endswith(("\n", "\r"))
        parent: EditNode | None = None
        for lineno, raw_line in enumerate(text.splitlines(), 1):
            line = raw_line.rstrip("\r")
            if not line.strip() or line.lstrip().startswith("//"):
                doc.nodes.append(EditNode(
                    "raw", raw=line, lineno=lineno))
                continue
            is_child = line.startswith("\t") or \
                line.startswith("[TAB]") or line.startswith("[tab]")
            body = line.lstrip("\t")
            if body.startswith(("[TAB]", "[tab]")):
                body = body[5:].lstrip("\t ")
            parsed = _parse_command_line(body)
            if parsed is None:
                doc.errors.append(
                    f"{lineno}行目: 名前=コマンド の形式ではありません")
                doc.nodes.append(EditNode(
                    "raw", raw=line, lineno=lineno))
                continue
            name, command, pattern = parsed
            prefix: str | None = "" if not is_child else None
            if name[:1] in _PREFIX_PLACES:
                prefix = name[0]
                name = name[1:].strip()
            if not name:
                doc.errors.append(
                    f"{lineno}行目: コマンド名がありません")
                doc.nodes.append(EditNode(
                    "raw", raw=line, lineno=lineno))
                continue
            if pattern:
                try:
                    re.compile(pattern)
                except re.error as e:
                    doc.errors.append(
                        f"{lineno}行目「{name}」: 抽出正規表現が"
                        f"不正です（{e}）")
            if is_child and parent is None:
                doc.errors.append(
                    f"{lineno}行目「{name}」: 親項目が無いため"
                    "通常項目として扱います")
                # 実効的には通常項目。編集したらタブなしで書く
                is_child = False
                if prefix is None:
                    prefix = ""
            node = EditNode(
                "item", raw=line, name=name, command=command,
                pattern=pattern, prefix=prefix,
                is_child=is_child, lineno=lineno)
            doc.nodes.append(node)
            if not is_child:
                parent = node
        for node in doc.items():
            if not node.command.strip() \
                    and not doc.children_of(node):
                doc._preexisting_empty.add(id(node))
            if not node.is_child and node.command.strip() \
                    and doc.children_of(node):
                doc.errors.append(
                    f"「{node.name}」: 子項目があるため親の"
                    "コマンドは実行されません"
                    "（サブメニューとして扱います）")
        return doc

    # --- 参照 -------------------------------------------------------
    def items(self) -> list[EditNode]:
        return [n for n in self.nodes if n.is_item]

    def children_of(self, parent: EditNode) -> list[EditNode]:
        """親の子項目（次の通常項目までの子項目。raw行は飛ばす）。"""
        children = []
        seen = False
        for node in self.nodes:
            if node is parent:
                seen = True
                continue
            if not seen or not node.is_item:
                continue
            if not node.is_child:
                break
            children.append(node)
        return children

    def parent_of(self, child: EditNode) -> EditNode | None:
        parent = None
        for node in self.nodes:
            if node is child:
                return parent if child.is_child else None
            if node.is_item and not node.is_child:
                parent = node
        return None

    def _block_span(self, parent: EditNode) -> tuple[int, int]:
        """親ブロック（直前のコメント行〜最後の子項目）の範囲。"""
        start = self.nodes.index(parent)
        # 直上に密着したコメント行はその項目の説明として一緒に動かす
        while start > 0:
            prev = self.nodes[start - 1]
            if prev.kind == "raw" \
                    and prev.raw.lstrip().startswith("//"):
                start -= 1
            else:
                break
        end = self.nodes.index(parent)
        for child in self.children_of(parent):
            end = max(end, self.nodes.index(child))
        return start, end

    # --- 編集 -------------------------------------------------------
    def add_item(self, after: EditNode | None = None) -> EditNode:
        """通常項目を追加する。after のブロックの後、無ければ末尾。"""
        self.final_newline = True
        node = EditNode("item", name="新しいコマンド",
                        command="", prefix="", modified=True)
        if after is not None:
            anchor = after if not after.is_child \
                else self.parent_of(after) or after
            _start, end = self._block_span(anchor) \
                if not anchor.is_child else \
                (0, self.nodes.index(anchor))
            self.nodes.insert(end + 1, node)
        else:
            self.nodes.append(node)
        return node

    def add_child(self, parent: EditNode) -> EditNode:
        """子項目を追加する（親の最後の子の後）。"""
        anchor = parent if not parent.is_child \
            else self.parent_of(parent)
        if anchor is None:
            return self.add_item(parent)
        self.final_newline = True
        node = EditNode("item", name="新しい子項目", command="",
                        prefix=None, is_child=True, modified=True)
        _start, end = self._block_span(anchor)
        self.nodes.insert(end + 1, node)
        return node

    def remove(self, node: EditNode) -> list[EditNode]:
        """項目を消す。親なら子項目も一緒に消し、消した分を返す。"""
        removed = [node]
        if not node.is_child:
            removed += self.children_of(node)
        for target in removed:
            self.nodes.remove(target)
        return removed

    def move(self, node: EditNode, delta: int) -> bool:
        """上下へ動かす。親はブロックごと、子は兄弟の中で入れ替える。"""
        if delta == 0:
            return False
        step = 1 if delta > 0 else -1
        for _ in range(abs(delta)):
            if not self._move_one(node, step):
                return False
        return True

    def _move_one(self, node: EditNode, step: int) -> bool:
        if node.is_child:
            parent = self.parent_of(node)
            if parent is None:
                return False
            siblings = self.children_of(parent)
            index = siblings.index(node)
            target = index + step
            if not 0 <= target < len(siblings):
                return False
            other = siblings[target]
            i, j = self.nodes.index(node), self.nodes.index(other)
            self.nodes[i], self.nodes[j] = other, node
            return True
        parents = [n for n in self.items() if not n.is_child]
        index = parents.index(node)
        target = index + step
        if not 0 <= target < len(parents):
            return False
        other = parents[target]
        start_a, end_a = self._block_span(node)
        start_b, end_b = self._block_span(other)
        if start_a > start_b:
            start_a, end_a, start_b, end_b = \
                start_b, end_b, start_a, end_a
        block_a = self.nodes[start_a:end_a + 1]
        middle = self.nodes[end_a + 1:start_b]
        block_b = self.nodes[start_b:end_b + 1]
        self.nodes[start_a:end_b + 1] = block_b + middle + block_a
        return True

    # --- 検証・書き出し ---------------------------------------------
    def validate(self) -> list[str]:
        """保存を止めるべき問題（編集した項目と構造だけ見る。

        既存の壊れた行・不正な抽出式は errors 側で知らせるだけで、
        無関係な編集の保存まで止めない）。
        """
        problems = []
        for node in self.items():
            if node.is_child and self.parent_of(node) is None:
                problems.append(
                    f"「{node.name}」: 親項目がありません")
            if not node.command.strip() \
                    and not self.children_of(node) \
                    and id(node) not in self._preexisting_empty:
                # 追加したまま未入力・子を全部消して親だけ残った
                # 等。メニューに出ても実行できない項目を保存しない
                problems.append(
                    f"「{node.name.strip() or '(名前なし)'}」: "
                    "コマンドが未入力です（サブメニューにする"
                    "場合は子項目を追加してください）")
            if not node.modified:
                continue
            name = node.name.strip()
            if not name:
                problems.append("コマンド名が空の項目があります")
            elif "=" in name or "\t" in name or "\n" in name:
                problems.append(
                    f"「{name}」: 名前に = やタブは使えません")
            elif name.startswith("//"):
                problems.append(
                    f"「{name}」: // で始まる名前はコメント行に"
                    "なってしまうため使えません")
            elif name[:5].lower() == "[tab]":
                problems.append(
                    f"「{name}」: [TAB] で始まる名前は子項目の"
                    "印と重なるため使えません")
            elif name[:1] in _PREFIX_PLACES:
                problems.append(
                    f"「{name}」: 名前の頭文字は表示場所で"
                    "選んでください")
            if "\t" in node.command or "\n" in node.command:
                problems.append(
                    f"「{name}」: コマンドにタブや改行は"
                    "使えません（抽出正規表現は別欄です）")
            if "\t" in node.pattern or "\n" in node.pattern:
                problems.append(
                    f"「{name}」: 抽出正規表現にタブや改行は"
                    "使えません")
            elif node.pattern:
                try:
                    re.compile(node.pattern)
                except re.error as e:
                    problems.append(
                        f"「{name}」: 抽出正規表現が不正です（{e}）")
        return problems

    def serialize(self) -> str:
        # 末尾の空行・最終改行の有無も元のまま残す
        # （無関係な編集でファイル末尾を書き換えない）
        lines = [node.render() for node in self.nodes]
        text = self.newline.join(lines)
        if lines and self.final_newline:
            text += self.newline
        return text

    def to_bytes(self) -> bytes:
        text = self.serialize()
        if self.encoding == "cp932":
            try:
                return text.encode(
                    "cp932", errors="surrogateescape")
            except UnicodeEncodeError:
                # Shift_JIS で書けない文字が入ったら UTF-8 へ
                # （壊れた元のバイトはそのまま残す）
                return text.encode(
                    "utf-8", errors="surrogateescape")
        return text.encode(
            self.encoding, errors="surrogateescape")
