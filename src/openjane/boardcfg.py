"""板別カスタム設定・板別スキン — brdcustomize.ini / BoardToSkin.ini 相当。

brdcustomize.ini:
    [news4vip]
    name=名無し
    mail=sage
    skin=dark
セクション名は板キー。skin は skins/ 配下のフォルダ名。
"""

from __future__ import annotations

import configparser
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse


@dataclass
class BoardCustom:
    name: str = ""
    mail: str = ""
    skin: str = ""


def board_key(board_url: str) -> str:
    return urlparse(board_url).path.strip("/").split("/")[-1]


class BoardCustomize:
    def __init__(self, customs: dict[str, BoardCustom] | None = None):
        self.customs = customs or {}

    def for_board(self, board_url: str) -> BoardCustom:
        return self.customs.get(board_key(board_url), BoardCustom())

    @classmethod
    def load(cls, path: str | Path) -> "BoardCustomize":
        p = Path(path)
        if not p.exists():
            return cls()
        # 名前に % が入っても壊れないよう補間を切る。
        # Jane由来ファイルは Shift_JIS のことがあるので両方試す
        parser = configparser.ConfigParser(interpolation=None)
        for encoding in ("utf-8", "cp932"):
            try:
                parser.read(p, encoding=encoding)
                break
            except (configparser.Error, UnicodeDecodeError):
                parser = configparser.ConfigParser(interpolation=None)
        else:
            return cls()
        customs: dict[str, BoardCustom] = {}
        for section in parser.sections():
            customs[section] = BoardCustom(
                name=parser.get(section, "name", fallback=""),
                mail=parser.get(section, "mail", fallback=""),
                skin=parser.get(section, "skin", fallback=""))
        return cls(customs)

    def set_skin(self, board_url: str, skin: str) -> None:
        key = board_key(board_url)
        custom = self.customs.get(key, BoardCustom())
        custom.skin = skin
        self.customs[key] = custom

    def set_identity(self, board_url: str, name: str, mail: str) -> None:
        """板別固定ハンドルを設定する（空なら固定解除、skinは残す）。"""
        key = board_key(board_url)
        custom = self.customs.get(key, BoardCustom())
        custom.name = name
        custom.mail = mail
        self.customs[key] = custom

    def save(self, path: str | Path) -> None:
        parser = configparser.ConfigParser(interpolation=None)
        for key, custom in self.customs.items():
            parser[key] = {"name": custom.name, "mail": custom.mail,
                           "skin": custom.skin}
        with Path(path).open("w", encoding="utf-8") as f:
            parser.write(f)
