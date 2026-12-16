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
    # 空のまま板別固定（名無し・メールなし）も表せるよう指定済みかを持つ。
    # 旧形式（名前だけ等）は False のままで、空の項目は下位から補う
    identity_set: bool = False


def board_key(board_url: str) -> str:
    return urlparse(board_url).path.strip("/").split("/")[-1]


class BoardCustomize:
    def __init__(self, customs: dict[str, BoardCustom] | None = None):
        self.customs = customs or {}
        # 読込に失敗したファイルは、保存で上書きする前に
        # バックアップを取る（他板の固定・スキンを無言で消さない）
        self.load_failed = False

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
            failed = cls()
            failed.load_failed = True
            return failed
        # [DEFAULT] があると全板へ名前・メールが継承されて
        # 次の保存で全セクションへ焼き込まれるので落とす
        if parser.defaults():
            parser._defaults.clear()
        from .write_identity import normalize_mail, normalize_name
        customs: dict[str, BoardCustom] = {}
        for section in parser.sections():
            customs[section] = BoardCustom(
                name=normalize_name(
                    parser.get(section, "name", fallback="")),
                mail=normalize_mail(
                    parser.get(section, "mail", fallback="")),
                skin=parser.get(section, "skin", fallback=""),
                identity_set=parser.get(
                    section, "identity_set", fallback="").strip()
                in ("1", "true", "True"))
        return cls(customs)

    def set_skin(self, board_url: str, skin: str) -> None:
        key = board_key(board_url)
        custom = self.customs.get(key, BoardCustom())
        custom.skin = skin
        self.customs[key] = custom

    def set_identity(self, board_url: str, name: str, mail: str,
                     identity_set: bool = False) -> None:
        """板別固定ハンドルを設定する（skinは残す）。

        identity_set=False で空を渡すと固定解除。空のまま固定
        したい場合は identity_set=True で渡す。
        """
        from .write_identity import normalize_mail, normalize_name
        key = board_key(board_url)
        custom = self.customs.get(key, BoardCustom())
        custom.name = normalize_name(name)
        custom.mail = normalize_mail(mail)
        custom.identity_set = bool(identity_set)
        self.customs[key] = custom

    def save(self, path: str | Path) -> None:
        p = Path(path)
        if self.load_failed and p.exists():
            # 壊れた元ファイルを残してから上書きする
            backup = p.with_suffix(p.suffix + ".bak")
            if not backup.exists():
                backup.write_bytes(p.read_bytes())
            self.load_failed = False
        parser = configparser.ConfigParser(interpolation=None)
        for key, custom in self.customs.items():
            if not key:
                # 空キーで [] / [DEFAULT] を含む壊れた
                # ファイルを作らない
                continue
            parser[key] = {"name": custom.name, "mail": custom.mail,
                           "skin": custom.skin,
                           "identity_set": "1" if custom.identity_set
                           else "0"}
        with Path(path).open("w", encoding="utf-8") as f:
            parser.write(f)
