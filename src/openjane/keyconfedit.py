"""keyconf.ini 編集用の文書モデル（GUIなし）。

手編集ファイル互換を守るため、行単位で保持する:
- コメント・空行・未知のセクション／アクション・壊れた行は
  そのまま残す（理由は errors に出す）
- 未編集の項目は元の行のまま書き戻す
- 編集した項目だけ ``名前 = キー`` の正規形で書く
- 文字コードは元のまま（UTF-8 / BOM付きUTF-8 / Shift_JIS）。
  Shift_JIS で書けない文字が入ったら UTF-8 に切り替える
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .commandedit import _detect_encoding
from .keyconf import DEFAULT_ACTIONS

_MODIFIERS = {
    "ctrl": "Ctrl", "control": "Ctrl",
    "alt": "Alt", "option": "Alt",
    "shift": "Shift",
    "meta": "Meta", "win": "Meta", "cmd": "Meta",
    "command": "Meta",
}
_MODIFIER_ORDER = ("Ctrl", "Alt", "Shift", "Meta")
_NAMED_KEYS = {
    "esc": "Esc", "escape": "Esc",
    "tab": "Tab", "backtab": "Backtab",
    "backspace": "Backspace", "return": "Return",
    "enter": "Enter", "insert": "Insert", "ins": "Insert",
    "delete": "Delete", "del": "Delete",
    "home": "Home", "end": "End",
    "pgup": "PgUp", "pageup": "PgUp",
    "pgdown": "PgDown", "pagedown": "PgDown",
    "left": "Left", "right": "Right", "up": "Up", "down": "Down",
    "space": "Space", "minus": "-", "plus": "+",
    "comma": ",", "period": ".", "slash": "/",
    "backslash": "\\", "semicolon": ";", "apostrophe": "'",
    "bracketleft": "[", "bracketright": "]",
    "grave": "`", "equal": "=",
    "capslock": "CapsLock", "numlock": "NumLock",
    "scrolllock": "ScrollLock", "print": "Print",
    "pause": "Pause", "menu": "Menu",
}
_SECTION_RE = re.compile(r"^\s*\[([^\]]+)\]\s*(?:[;#].*)?$")
_ENTRY_RE = re.compile(r"^(\s*)([^=:\s][^=:]*?)\s*[=:]\s*(.*?)\s*$")


def _split_key(key: str) -> list[str]:
    """``Ctrl++``（Ctrl+プラスキー）も壊さず + で割る。"""
    text = key.strip()
    if text.endswith("++"):
        return [part.strip() for part in text[:-2].split("+")] + ["+"]
    return [part.strip() for part in text.split("+")]


def normalize_key(key: str) -> str:
    """比較・保存用の正規形。空は空のまま。"""
    if not key or not key.strip():
        return ""
    parts = _split_key(key)
    modifiers: list[str] = []
    rest: list[str] = []
    for part in parts:
        modifier = _MODIFIERS.get(part.lower())
        if modifier is not None and not rest:
            if modifier not in modifiers:
                modifiers.append(modifier)
        else:
            rest.append(part)
    modifiers.sort(key=_MODIFIER_ORDER.index)
    normalized_rest = []
    for part in rest:
        lowered = part.lower()
        if lowered in _NAMED_KEYS:
            normalized_rest.append(_NAMED_KEYS[lowered])
        elif re.fullmatch(r"f\d{1,2}", lowered):
            normalized_rest.append(lowered.upper())
        elif len(part) == 1:
            normalized_rest.append(part.upper())
        else:
            normalized_rest.append(part)
    return "+".join(modifiers + normalized_rest)


def validate_key(key: str) -> str:
    """問題があれば理由、無ければ空文字。空（未割り当て）は可。"""
    if not key or not key.strip():
        return ""
    if any(ch in key for ch in "\r\n\t,"):
        return "キーに改行・タブ・カンマは使えません"
    parts = _split_key(key)
    if any(not part for part in parts):
        return "キーの形式が不正です（例: Ctrl+Shift+T）"
    seen_modifiers: set[str] = set()
    for part in parts[:-1]:
        modifier = _MODIFIERS.get(part.lower())
        if modifier is None:
            return (f"「{part}」は修飾キーではありません"
                    "（Ctrl / Alt / Shift / Meta）")
        if modifier in seen_modifiers:
            return f"修飾キー {modifier} が重複しています"
        seen_modifiers.add(modifier)
    last = parts[-1]
    if last.lower() in _MODIFIERS:
        return "修飾キーだけでは割り当てられません"
    lowered = last.lower()
    if lowered in _NAMED_KEYS or len(last) == 1:
        return ""
    if re.fullmatch(r"f([1-9]|[12]\d|3[0-5])", lowered):
        return ""
    return f"キー名「{last}」が分かりません"


def key_conflicts(keys: dict[str, str]) -> dict[str, list[str]]:
    """正規化したキー → 同じキーを使うアクション名一覧（2件以上）。"""
    groups: dict[str, list[str]] = {}
    for name in DEFAULT_ACTIONS:
        normalized = normalize_key(keys.get(name, ""))
        if normalized and not validate_key(normalized):
            groups.setdefault(normalized, []).append(name)
    return {key: names for key, names in groups.items()
            if len(names) > 1}


@dataclass
class _Line:
    raw: str
    section: str = ""
    name: str = ""
    value: str = ""
    modified: bool = False
    removed: bool = False

    @property
    def is_entry(self) -> bool:
        return bool(self.name)

    def render(self) -> str:
        if self.modified and self.is_entry:
            return f"{self.name} = {self.value}".rstrip()
        return self.raw


@dataclass
class KeyConfDocument:
    lines: list[_Line] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    encoding: str = "utf-8"
    existed: bool = False
    newline: str = "\n"
    final_newline: bool = True
    _edited: set = field(default_factory=set, repr=False,
                         compare=False)

    @classmethod
    def from_bytes(cls, raw: bytes | None) -> "KeyConfDocument":
        if raw is None:
            return cls(existed=False)
        text, encoding = _detect_encoding(raw)
        doc = cls.parse(text)
        doc.encoding = encoding
        doc.newline = "\r\n" if "\r\n" in text else "\n"
        doc.existed = True
        return doc

    @classmethod
    def parse(cls, text: str) -> "KeyConfDocument":
        doc = cls()
        doc.final_newline = text.endswith(("\n", "\r"))
        section = ""
        seen: dict[tuple[str, str], int] = {}
        for lineno, raw_line in enumerate(text.splitlines(), 1):
            line = raw_line.rstrip("\r")
            stripped = line.strip()
            match = _SECTION_RE.match(line)
            if match:
                section = match.group(1).strip()
                doc.lines.append(_Line(line, section=section))
                continue
            if not stripped or stripped.startswith(
                    (";", "#", "//")):
                doc.lines.append(_Line(line, section=section))
                continue
            entry = _ENTRY_RE.match(line)
            if entry is None:
                if section in ("Key", "Caption"):
                    doc.errors.append(
                        f"{lineno}行目: 名前 = 値 の形式では"
                        "ありません（そのまま残します）")
                doc.lines.append(_Line(line, section=section))
                continue
            name = entry.group(2).strip()
            value = entry.group(3).strip()
            doc.lines.append(_Line(
                line, section=section, name=name, value=value))
            if section in ("Key", "Caption"):
                if name not in DEFAULT_ACTIONS:
                    doc.errors.append(
                        f"{lineno}行目: 未知のアクション"
                        f"「{name}」はそのまま残します")
                key = (section, name)
                if key in seen:
                    doc.errors.append(
                        f"{lineno}行目: [{section}] {name} が"
                        f"{seen[key]}行目と重複しています"
                        "（後の行が効きます）")
                seen[key] = lineno
                if section == "Key" and name in DEFAULT_ACTIONS:
                    problem = validate_key(value)
                    if problem:
                        doc.errors.append(
                            f"{lineno}行目 [{name}]: {problem}")
            elif not section:
                doc.errors.append(
                    f"{lineno}行目: セクションの外にあるため"
                    "効きません（そのまま残します）")
        return doc

    # --- 実効値 -----------------------------------------------------
    def keys(self) -> dict[str, str]:
        keys = {name: key for name, (key, _c)
                in DEFAULT_ACTIONS.items()}
        for line in self.lines:
            if line.removed or line.section != "Key":
                continue
            if line.name in keys:
                keys[line.name] = line.value
        return keys

    def captions(self) -> dict[str, str]:
        captions = {name: cap for name, (_k, cap)
                    in DEFAULT_ACTIONS.items()}
        for line in self.lines:
            if line.removed or line.section != "Caption":
                continue
            if line.name in captions and line.value:
                captions[line.name] = line.value
        return captions

    def conflicts(self) -> dict[str, list[str]]:
        return key_conflicts(self.keys())

    def validate(self) -> list[str]:
        """保存を止める問題（編集した項目だけ。既存の壊れた行や
        競合は errors／表示のみで、無関係な保存を止めない）。"""
        problems = []
        keys = self.keys()
        captions = self.captions()
        for name in DEFAULT_ACTIONS:
            if name not in self._edited:
                continue
            problem = validate_key(keys.get(name, ""))
            if problem:
                problems.append(
                    f"「{captions[name]}」: {problem}")
        return problems

    # --- 編集 -------------------------------------------------------
    def _key_lines(self, name: str) -> list[_Line]:
        return [line for line in self.lines
                if not line.removed and line.section == "Key"
                and line.name == name]

    def _insert_key_line(self, name: str, value: str) -> None:
        new_line = _Line("", section="Key", name=name,
                         value=value, modified=True)
        # [Key] セクションの末尾（次のセクションの直前）へ入れる。
        # 末尾の空行・コメントはセクション側に残す
        section_start = None
        insert_at = None
        for index, line in enumerate(self.lines):
            if _SECTION_RE.match(line.raw) \
                    and line.section == "Key":
                section_start = index
                insert_at = index + 1
            elif section_start is not None \
                    and _SECTION_RE.match(line.raw):
                break
            elif section_start is not None and line.is_entry:
                insert_at = index + 1
        if insert_at is None:
            # [Key] が無ければ先頭へ（[Caption] より前）
            self.lines[0:0] = [
                _Line("[Key]", section="Key"), new_line]
            if len(self.lines) > 2:
                self.lines.insert(2, _Line("", section="Key"))
        else:
            self.lines.insert(insert_at, new_line)
        self.final_newline = True

    def set_key(self, name: str, key: str) -> None:
        """割り当てを変える（空＝未割り当てとして明示的に書く）。"""
        if name not in DEFAULT_ACTIONS:
            raise KeyError(name)
        value = normalize_key(key) if not validate_key(key) \
            else key.strip()
        if self.keys().get(name, "") == value \
                and normalize_key(self.keys().get(name, "")) \
                == value:
            return
        self._edited.add(name)
        existing = self._key_lines(name)
        if existing:
            # 重複行がある場合は全部同じ値にして、後の行だけ
            # 効く食い違いを残さない
            for line in existing:
                line.value = value
                line.modified = True
        else:
            self._insert_key_line(name, value)

    def reset_key(self, name: str) -> None:
        self.set_key(name, DEFAULT_ACTIONS[name][0])

    def reset_all(self) -> None:
        """既定に戻す。[Key] の既知項目を消して既定を効かせる
        （コメント・未知項目・[Caption] は残す）。"""
        for line in self.lines:
            if line.section == "Key" \
                    and line.name in DEFAULT_ACTIONS \
                    and not line.removed:
                line.removed = True
                self._edited.add(line.name)

    def apply_keys(self, keys: dict[str, str],
                   captions: dict[str, str] | None = None) -> None:
        """現在の割り当て一式を反映する（keyconf.ini更新用）。

        値が同じ行は触らず、違う行だけ書き換え、無い項目だけ
        追加するので、コメントや未知項目は残る。
        """
        for name in DEFAULT_ACTIONS:
            if name in keys:
                self.set_key(name, keys[name])
        if captions:
            for name in DEFAULT_ACTIONS:
                caption = captions.get(name, "")
                if not caption \
                        or self.captions().get(name) == caption:
                    continue
                existing = [
                    line for line in self.lines
                    if not line.removed
                    and line.section == "Caption"
                    and line.name == name]
                self._edited.add(name)
                if existing:
                    for line in existing:
                        line.value = caption
                        line.modified = True
                else:
                    self._insert_caption_line(name, caption)

    def _insert_caption_line(self, name: str, value: str) -> None:
        new_line = _Line("", section="Caption", name=name,
                         value=value, modified=True)
        section_start = None
        insert_at = None
        for index, line in enumerate(self.lines):
            if _SECTION_RE.match(line.raw) \
                    and line.section == "Caption":
                section_start = index
                insert_at = index + 1
            elif section_start is not None \
                    and _SECTION_RE.match(line.raw):
                break
            elif section_start is not None and line.is_entry:
                insert_at = index + 1
        if insert_at is None:
            if self.lines and self.lines[-1].raw.strip():
                self.lines.append(_Line(""))
            self.lines.append(_Line("[Caption]", section="Caption"))
            self.lines.append(new_line)
        else:
            self.lines.insert(insert_at, new_line)
        self.final_newline = True

    # --- 書き出し ---------------------------------------------------
    def serialize(self) -> str:
        lines = [line.render() for line in self.lines
                 if not line.removed]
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
                return text.encode(
                    "utf-8", errors="surrogateescape")
        return text.encode(
            self.encoding, errors="surrogateescape")
