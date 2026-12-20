"""MenuConfig.ini — メニュー項目の表示／順序カスタマイズ。

書式（ログフォルダ直下 MenuConfig.ini）::

    ; セクション名はメニューの種類
    [main.thread]
    hidden = drafts_reply, memo_panel_toggle
    order = check_new, write

    [context.thread_view]
    hidden = コピー
    order = 新着チェック, レス

項目の指定は、アクション名（keyconf.ini と同じ名前）か、
表示ラベル（ニーモニック ``(&X)`` と末尾の ``…`` を除いた形。
``>>12 へレス`` のような数字入りは ``>>N へレス`` と書く）。

安全策:
- 壊れたファイル・未知のセクション／項目は無視して既定表示。
- hidden で全項目が消える指定は無視する（メニューが空に
  なって操作不能にならない）。
- order は部分指定可。書かれていない項目は元の順で後ろに残る。
"""

from __future__ import annotations

import configparser
import re
from dataclasses import dataclass, field
from pathlib import Path

# メニューの種類 → 設定画面での表示名
MENU_KINDS: dict[str, str] = {
    "main.board": "メインメニュー: 板覧",
    "main.list": "メインメニュー: スレ覧",
    "main.thread": "メインメニュー: スレ",
    "main.favorite": "メインメニュー: お気に入り",
    "main.search": "メインメニュー: 検索",
    "main.update": "メインメニュー: 更新",
    "main.view": "メインメニュー: 表示",
    "main.tool": "メインメニュー: ツール",
    "main.window": "メインメニュー: 窓",
    "main.help": "メインメニュー: ヘルプ",
    "context.board_tab": "右クリック: 板タブ",
    "context.thread_tab": "右クリック: スレタブ",
    "context.thread_list": "右クリック: スレ一覧",
    "context.thread_view": "右クリック: スレビュー",
    "context.popup": "右クリック: ヒント欄（ポップアップ）",
    "context.favorite": "右クリック: お気に入り一覧",
}

# 右クリックメニューの代表項目（設定画面の編集候補）。
# 実メニューに無い項目を指定しても無視されるだけなので、
# 条件で出たり出なかったりする項目も含めてよい。
# 逆にここに無い項目も MenuConfig.ini へラベルで直接書けば効く。
CONTEXT_CATALOG: dict[str, list[str]] = {
    "context.board_tab": [
        "このタブを閉じる", "タブをロック", "多段タブ",
        "タブサイズの設定", "複数のタブを閉じる", "新着を1つ開く",
        "お気に入りに追加", "スレッド新規作成", "板別スキン",
        "ブラウザで開く", "看板を表示", "コピー", "再読み込み",
    ],
    "context.thread_tab": [
        "このタブを閉じる", "タブをロック", "多段タブ",
        "タブサイズの設定", "未読として閉じる",
        "複数のタブを閉じる", "新しいタブで開く",
        "このタブを新しいウィンドウで開く", "分割表示",
        "お気に入りに追加", "新着チェック", "全タブの新着チェック",
        "更新だけチェック", "オートリロード",
        "レス", "ブラウザで開く", "コピー", "次スレ候補検索",
        "次スレ候補を開く", "前スレ候補検索", "前スレ候補を開く",
        "この板を開く", "このログ削除", "再読み込み",
    ],
    "context.thread_list": [
        "開く", "選択したスレを全部タブで開く", "新しいタブで開く",
        "新しいウィンドウで開く", "お気に入りに追加",
        "ブラウザで開く", "コピー", "次スレ候補検索",
        "次スレ候補を開く", "前スレ候補検索", "前スレ候補を開く",
        "このログ削除", "選択したN件のログ削除",
    ],
    # レス番号上・選択時の項目（>>N へレス〜NG追加）は
    # スレビューとヒント欄で共通経路（_ng_menu_items）。
    # 状態でラベルが変わる項目は、正規化後の代表形を載せる
    "context.thread_view": [
        ">>N へレス", ">>N の返信ツリー表示", "返信ツリー表示を解除",
        ">>N の後にしおり", "しおりを >>N の後へ移す",
        "しおりを解除", "しおり",
        ">>N を自分の書き込みにする",
        ">>N の自分の書き込み指定を解除", "自分の書き込みにする",
        ">>N をチェック", ">>N の重要レス指定を解除",
        "このレスをチェック",
        "NGネームに追加", "NGIDに追加", "NGワードに追加",
        "コピー", "レス", "新着チェック", "更新だけチェック",
        "オートリロード",
        "お気に入りに追加", "ブラウザで開く", "次スレ候補検索",
        "次スレ候補を開く", "前スレ候補検索", "前スレ候補を開く",
        "この板を開く", "このタブを閉じる",
    ],
    "context.popup": [
        ">>N へレス", ">>N の返信ツリー表示", "返信ツリー表示を解除",
        ">>N の後にしおり", "しおりを >>N の後へ移す",
        "しおりを解除", "しおり",
        ">>N を自分の書き込みにする",
        ">>N の自分の書き込み指定を解除", "自分の書き込みにする",
        ">>N をチェック", ">>N の重要レス指定を解除",
        "このレスをチェック",
        "NGネームに追加", "NGIDに追加", "NGワードに追加",
        "コピー", "本文をコピー", "すべて選択",
        "URLをコピー", "リンクを開く", "画像／動画を開く",
        "ポップアップを閉じる",
    ],
    "context.favorite": [
        "開く", "お気に入りから削除",
        "選択したN件をお気に入りから削除",
        "削除するお気に入りを選択してください",
        "お気に入り巡回（更新チェック）",
        "巡回をキャンセル", "新着のあるお気に入りを1件開く",
        "検索をクリア",
    ],
}

_MNEMONIC = re.compile(r"\(&[A-Za-z0-9]\)")
_DYNAMIC = re.compile(r"「[^」]*」|（[^）]*）$")
_NUMBER = re.compile(r"\d+")


def normalize_label(text: str) -> str:
    """メニュー項目ラベルを照合用の形へ寄せる。

    ニーモニック・末尾の …／...・引用付きの動的部分
    （NGネームに追加「名前」等）を落とし、数字は N に寄せる
    （>>12 へレス → >>N へレス、選択した3件を… → 選択したN件を…）。
    """
    label = _MNEMONIC.sub("", str(text or "")).strip()
    label = label.replace("&&", "&")
    label = re.sub(r"(\.\.\.|…)+$", "", label).strip()
    # 末尾の括弧書きは動的（理由・件数等）なことが多い。
    # ただし「お気に入り巡回（更新チェック）」のように
    # 項目名自体の一部もあるので、落とした形と元の形の
    # 両方で照合できるよう呼び出し側で候補を作る
    label = _NUMBER.sub("N", label)
    return label


def _strip_trailing_paren(label: str) -> str:
    """末尾の（…）を入れ子対応で落とす。

    「NGIDに追加（IDなし（ID:???））」のような入れ子でも
    通常形「NGIDに追加」まで戻れるようにする。
    """
    label = label.strip()
    if not label.endswith("）"):
        return label
    depth = 0
    for i in range(len(label) - 1, -1, -1):
        if label[i] == "）":
            depth += 1
        elif label[i] == "（":
            depth -= 1
            if depth == 0:
                return label[:i].strip()
    return label


def label_candidates(text: str) -> list[str]:
    """照合候補（正規化形＋動的部分を落とした形）。"""
    base = normalize_label(text)
    out = [base]
    stripped = _DYNAMIC.sub("", base).strip()
    stripped = _strip_trailing_paren(stripped)
    stripped = re.sub(r"(\.\.\.|…)+$", "", stripped).strip()
    if stripped and stripped != base:
        out.append(stripped)
    # 「NGネームに追加「名前」」のように引用が途中にある形
    no_quote = re.sub(r"「[^」]*」", "", base).strip()
    no_quote = _strip_trailing_paren(no_quote)
    no_quote = re.sub(r"(\.\.\.|…)+$", "", no_quote).strip()
    if no_quote and no_quote not in out:
        out.append(no_quote)
    return out


def wanted_variants(entry: str) -> list[str]:
    """hidden/order の指定1件が当たりうる照合形。

    カタログ・手編集の指定は「新着を1つ開く」のように
    数字入りの実ラベルで書かれるが、項目側の照合IDは
    正規化で「新着をNつ開く」になる。指定側も同じ正規化を
    通した形を候補に含めないと、設定画面で隠しても
    並べ替えても効かない。アクション名はそのまま残す。
    """
    out = [entry]
    for cand in label_candidates(entry):
        if cand not in out:
            out.append(cand)
    return out


@dataclass
class MenuConfig:
    hidden: dict[str, list[str]] = field(default_factory=dict)
    order: dict[str, list[str]] = field(default_factory=dict)

    @classmethod
    def load(cls, path: str | Path) -> "MenuConfig":
        p = Path(path)
        if not p.exists():
            return cls()
        # ラベルに % があっても補間エラーで全体を落とさない
        parser = configparser.ConfigParser(interpolation=None)
        parser.optionxform = str
        try:
            # BOM付きで保存されても黙って既定に戻らない
            parser.read(p, encoding="utf-8-sig")
        except (configparser.Error, UnicodeDecodeError, OSError):
            return cls()
        # [DEFAULT] に書かれた指定が全セクションへ漏れないように
        defaults = getattr(parser, "_defaults", None)
        if isinstance(defaults, dict):
            defaults.clear()
        hidden: dict[str, list[str]] = {}
        order: dict[str, list[str]] = {}
        for section in parser.sections():
            if section not in MENU_KINDS:
                continue
            for key, target in (("hidden", hidden), ("order", order)):
                if parser.has_option(section, key):
                    items = _split_items(parser.get(section, key))
                    if items:
                        target[section] = items
        return cls(hidden=hidden, order=order)

    def save(self, path: str | Path) -> None:
        lines = [
            "; MenuConfig.ini — メニュー項目の表示／順序",
            "; hidden = 隠す項目（アクション名かラベル、カンマ区切り）",
            "; order  = 先頭へ持ってくる項目の順（部分指定可）",
            "; 全項目を隠す指定は無視されます（メニューを空にしない）",
            "",
        ]
        for kind in MENU_KINDS:
            hidden = self.hidden.get(kind) or []
            order = self.order.get(kind) or []
            if not hidden and not order:
                continue
            lines.append(f"[{kind}]")
            if hidden:
                lines.append("hidden = " + ", ".join(hidden))
            if order:
                lines.append("order = " + ", ".join(order))
            lines.append("")
        Path(path).write_text("\n".join(lines), encoding="utf-8")

    def is_empty(self) -> bool:
        return not any(self.hidden.values()) \
            and not any(self.order.values())


def _split_items(value: str) -> list[str]:
    items: list[str] = []
    for part in str(value or "").replace("、", ",").split(","):
        item = part.strip()
        if item and item not in items:
            items.append(item)
    return items


def arrange(items: list, kind: str, config: MenuConfig,
            id_of) -> list:
    """items を config に従って並べ替え／間引いた新しいリストを返す。

    id_of(item) は照合候補のリスト（アクション名＋ラベル候補）。
    セパレータは id_of が None を返すものとして扱い、
    位置は元の並びのまま、最後に連続・端のセパレータを掃除する。
    全項目が隠れる場合は hidden を無視する。
    """
    hidden = {variant
              for entry in (config.hidden.get(kind) or [])
              for variant in wanted_variants(entry)}
    order = list(config.order.get(kind) or [])
    if not hidden and not order:
        return list(items)

    def matches(item, wanted: set) -> bool:
        ids = id_of(item)
        return bool(ids) and any(i in wanted for i in ids)

    visible = [it for it in items if not matches(it, hidden)]
    if not any(id_of(it) for it in visible):
        # 全滅する指定は無視（壊れた設定でメニューが消えない）
        visible = list(items)
    if order:
        rank = {}
        for pos, wanted in enumerate(order):
            for variant in wanted_variants(wanted):
                rank.setdefault(variant, pos)

        def key(pair):
            index, item = pair
            ids = id_of(item) or []
            hits = [rank[i] for i in ids if i in rank]
            # order に書かれた項目を先頭へ（書かれた順）、
            # 残りは元の順。セパレータは残り側の元の位置に付く
            if hits:
                return (0, min(hits), index)
            return (1, 0, index)

        visible = [it for _i, it in
                   sorted(enumerate(visible), key=key)]
    return _clean_separators(visible, id_of)


def _clean_separators(items: list, id_of) -> list:
    out: list = []
    for item in items:
        if id_of(item) is None:
            if not out or id_of(out[-1]) is None:
                continue
        out.append(item)
    while out and id_of(out[-1]) is None:
        out.pop()
    return out


def merge_catalog_result(original: MenuConfig | None,
                         edit_state: dict,
                         reset_kinds=()) -> MenuConfig:
    """設定画面の編集結果と手編集分を合成した MenuConfig。

    edit_state は kind -> [[id, label, hidden, default_index]]。
    MenuConfig.ini 手編集分（カタログに無い項目の指定）は
    保存で消さない。カタログ項目に当たる指定（ラベル別名
    含む）は画面側の状態が正なので引き継がない。
    「既定に戻す」した種類（reset_kinds）も引き継がない。
    """
    hidden: dict[str, list[str]] = {}
    order: dict[str, list[str]] = {}
    reset = set(reset_kinds or ())
    for kind, entries in (edit_state or {}).items():
        hid = [e[0] for e in entries if e[2]]
        if hid and len(hid) < len(entries):
            hidden[kind] = hid
        ids = [e[0] for e in entries]
        default_ids = [e[0] for e in sorted(
            entries, key=lambda e: e[3])]
        if ids != default_ids:
            order[kind] = ids
        if original is None or kind in reset:
            continue
        known = set(ids)
        for _item_id, label, _h, _d in entries:
            known.update(label_candidates(label))
        for entry in (original.hidden.get(kind) or []):
            if known.isdisjoint(wanted_variants(entry)):
                hidden.setdefault(kind, [])
                if entry not in hidden[kind]:
                    hidden[kind].append(entry)
        kept_order = [
            entry for entry in (original.order.get(kind) or [])
            if known.isdisjoint(wanted_variants(entry))]
        if kept_order:
            if kind in order:
                order[kind] = order[kind] + [
                    e for e in kept_order if e not in order[kind]]
            elif ids == default_ids:
                # 画面では並べ替えていないので手編集の
                # 順序指定（カタログ外分）をそのまま残す
                order[kind] = kept_order
    return MenuConfig(hidden=hidden, order=order)
