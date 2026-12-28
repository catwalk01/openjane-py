"""下書き — スレ立て/レスの下書きリスト（自動保存）。"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass
class Draft:
    kind: str = "reply"          # "thread"（スレ立て）/ "reply"（レス）/ "memo"（宛先なしメモ）
    subject: str = ""
    name: str = ""
    mail: str = ""
    # 下書き欄に見えている名前・メールがそのまま指定
    # （空欄なら名無し・メールなし）。書き込み画面で
    # 固定・前回値・履歴へ委ねて埋め直すことはしない
    name_set: bool = True
    mail_set: bool = True
    # 書き込み画面を閉じて下書き化したときのBE・固定チェックの
    # 意図（None=未指定で開くときの既定に委ねる）。保存しないと
    # BEを外した下書きが開き直しでBEオンに戻ってしまう
    be_on: bool | None = None
    # 下書きで選んだBEアカウント（メアドと同名行の順番だけ。
    # パスワードは持たない）。認証情報の保存ポリシーに合わせ
    # drafts.json へは書かずセッション中だけ保持する
    # （DraftStore が保存時に落とす）。再起動後は前回選択へ戻る
    be_mail: str = ""
    be_occurrence: int = 0
    # このセッションでBE指定を自分で付け直したか。自動
    # チェックアウト済みの下書きでも、メモ欄で付け直したら
    # その意図を尊重して直接投稿を止めない。これも保存しない
    be_affirmed: bool = False
    board_fixed: bool | None = None
    global_fixed: bool | None = None
    message: str = ""
    board_url: str = ""
    board_name: str = ""
    dat_name: str = ""
    thread_title: str = ""
    updated: float = field(default_factory=time.time)

    def __post_init__(self) -> None:
        # 壊れた drafts.json（数値・null 等）で画面が落ちないよう寄せる
        from .write_identity import (normalize_mail, normalize_name,
                                     truthy_flag)
        for field_name in ("kind", "subject", "message", "board_url",
                           "board_name", "dat_name", "thread_title"):
            value = getattr(self, field_name)
            setattr(self, field_name,
                    value if isinstance(value, str) else "")
        if self.kind not in ("thread", "reply", "memo"):
            self.kind = "reply"
        self.name = normalize_name(self.name)
        self.mail = normalize_mail(self.mail)
        # フラグの無い／False の旧形式でも、下書きに保存された
        # 名前・メール（空欄含む）を指定済みとして扱う。
        # 空欄の下書きを開いたときに前回値等が復活しないように
        self.name_set = True
        self.mail_set = True
        self.be_mail = self.be_mail.strip() \
            if isinstance(self.be_mail, str) else ""
        if isinstance(self.be_occurrence, bool) or not isinstance(
                self.be_occurrence, int) or self.be_occurrence < 0:
            self.be_occurrence = 0
        self.be_affirmed = truthy_flag(self.be_affirmed)
        for field_name in ("be_on", "board_fixed", "global_fixed"):
            value = getattr(self, field_name)
            setattr(self, field_name,
                    None if value is None else truthy_flag(value))
        if not isinstance(self.updated, (int, float)) \
                or isinstance(self.updated, bool):
            self.updated = time.time()

    @property
    def target_label(self) -> str:
        """宛先表示。板名だけでなくURLも必ず出す。

        板名だけだと、外部板を見ながら作ったはずの下書きが
        5chの板宛てになっていても気づけない。宛先が未指定・
        壊れている場合もそのまま表示して、勝手に直さない。
        """
        if self.kind == "memo":
            return "メモ欄（宛先なし・投稿しません）"
        board = self.board_name.strip()
        url = self.board_url.strip()
        if board and url:
            board_text = f"{board}（{url}）"
        elif url:
            board_text = url
        elif board:
            board_text = f"{board}（URL未指定）"
        else:
            board_text = "（板未指定）"
        if self.kind == "thread":
            return f"宛先: {board_text}（スレ立て）"
        thread = self.thread_title.strip() or self.dat_name.strip()
        if thread:
            return f"宛先: {board_text} / {thread}"
        return (f"宛先: {board_text} / （スレ未指定。"
                "表示中のスレがこの板のときだけ投稿できます）")

    @property
    def label(self) -> str:
        if self.kind == "memo":
            body = self.message.replace("\n", " ").strip()[:40]
            return body or "(空のメモ)"
        head = self.subject or self.thread_title or "(無題)"
        body = self.message.replace("\n", " ")[:30]
        return f"[{self.board_name}] {head} {body}".strip()


class DraftStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.drafts: list[Draft] = []
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except ValueError:
                data = []
            # 壊れた1件や未知キーで全下書きを失わないよう、件ごとに読む
            fields = set(Draft.__dataclass_fields__)
            for entry in data if isinstance(data, list) else []:
                if not isinstance(entry, dict):
                    continue
                # BEアカウント選択はセッション中だけの保持。
                # 手編集等で drafts.json に入っていても読まない
                # （バックアップ経由でメアドが複製されないように）
                entry = {k: v for k, v in entry.items()
                         if k in fields and k not in (
                             "be_mail", "be_occurrence",
                             "be_affirmed")}
                try:
                    self.drafts.append(Draft(**entry))
                except TypeError:
                    continue

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # 自動保存の途中で落ちても既存の下書きが壊れないよう置換で書く
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        rows = []
        for draft in self.drafts:
            row = asdict(draft)
            # BEアカウント選択・付け直し意図はセッション中だけ。
            # drafts.json（＝設定バックアップにも入る）へ
            # メアドを残さない
            for key in ("be_mail", "be_occurrence", "be_affirmed"):
                row.pop(key, None)
            rows.append(row)
        tmp.write_text(
            json.dumps(rows, ensure_ascii=False, indent=1),
            encoding="utf-8")
        tmp.replace(self.path)

    def add(self, draft: Draft) -> Draft:
        self.drafts.insert(0, draft)
        self.save()
        return draft

    def update(self, draft: Draft) -> None:
        draft.updated = time.time()
        self.save()

    def remove(self, draft: Draft) -> None:
        if draft in self.drafts:
            self.drafts.remove(draft)
            self.save()

    def of_kind(self, kind: str) -> list[Draft]:
        return [d for d in self.drafts if d.kind == kind]
