"""MenuConfig.ini — メニュー項目の表示／順序／文字カスタマイズ。

書式（configフォルダ直下 MenuConfig.ini）::

    ; セクション名はメニューの種類
    [main.thread]
    hidden = drafts_reply, memo_panel_toggle
    order = check_new, write
    label.check_new = 更新チェック(&U)

    [context.thread_view]
    hidden = コピー
    order = 新着チェック, レス
    label.>>N へレス = 返信 {n}

表示文字（label.<項目> = 文字）:
- 空文字は既定に戻す扱い。改行・タブは空白に寄せる
  （タブでショートカット表示を偽装できない）。
- ``&`` はそのまま表示される（``&&`` に逃がす）。
  アクセスキーは末尾の ``(&X)`` 形式だけ有効で、
  同じメニュー内で重複したら後の項目の分は落とす。
- 数字入りの項目（``>>12 へレス`` 等）は ``{n}`` で
  数字を、引用入り（NG追加「名前」等）は ``{q}`` で
  引用部分を入れられる。書かなければ末尾に補うので
  対象が分からなくならない。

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
        "タブ固定幅・サイズの設定", "複数のタブを閉じる", "新着を1つ開く",
        "お気に入りに追加", "スレッド新規作成", "板別スキン",
        "過去ログ一覧を新しいタブで開く", "ボードを再構成",
        "板をブラウザで開く", "外部板認証（ちょっと見ビューワー）",
        "看板を表示", "コピー", "再読み込み",
    ],
    "context.thread_tab": [
        "このタブを閉じる", "タブをロック", "多段タブ",
        "タブ固定幅・サイズの設定", "未読として閉じる",
        "複数のタブを閉じる", "新しいタブで開く",
        "このタブを新しいウィンドウで開く", "分割表示",
        "お気に入りに追加", "新着チェック", "全タブの新着チェック",
        "更新だけチェック", "オートリロード",
        "レス", "スレッドをブラウザで開く", "コピー", "次スレ候補検索",
        "次スレ候補を開く", "前スレ候補検索", "前スレ候補を開く",
        "前スレをたどって過去ログを取得", "過去ログ取得を停止",
        "この板を開く", "このログ削除", "再読み込み",
    ],
    "context.thread_list": [
        "開く", "選択したスレを全部タブで開く", "新しいタブで開く",
        "新しいウィンドウで開く", "お気に入りに追加",
        "スレッドをブラウザで開く", "コピー", "次スレ候補検索",
        "次スレ候補を開く", "前スレ候補検索", "前スレ候補を開く",
        "前スレをたどって過去ログを取得", "過去ログ取得を停止",
        "過去ログ一覧を新しいタブで開く",
        "スレ一覧に過去ログも表示する", "ボードを再構成",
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
        ">>N このレスを全部選択",
        "コピー", "スレ全体を全部選択",
        "選択したURLをすべて開く",
        "選択したURLをブラウザで開く",
        "選択した画像を見開きで開く",
        "選択した画像を開く",
        "選択した画像のキャッシュを削除",
        "この画像のキャッシュを削除",
        "URLをNGに追加（画像）", "モザイクを解除",
        "モザイクを掛ける",
        "レス", "新着チェック", "更新だけチェック",
        "オートリロード",
        "お気に入りに追加", "リンクをブラウザで開く",
        "リンクURLをコピー", "スレッドをブラウザで開く",
        "BEプロフィールURLをコピー",
        "BEプロフィールをブラウザで開く",
        "次スレ候補検索",
        "次スレ候補を開く", "前スレ候補検索", "前スレ候補を開く",
        "前スレをたどって過去ログを取得", "過去ログ取得を停止",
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
        ">>N このレスを全部選択", "このレスを全部選択",
        "コピー", "本文をコピー", "すべて選択",
        "選択したURLをすべて開く",
        "選択したURLをブラウザで開く",
        "選択した画像を見開きで開く", "選択した画像を開く",
        "選択した画像のキャッシュを削除",
        "この画像のキャッシュを削除",
        "URLをNGに追加（画像）", "モザイクを解除",
        "モザイクを掛ける",
        "URLをコピー", "リンクを開く", "リンクをブラウザで開く",
        "BEプロフィールURLをコピー",
        "BEプロフィールをブラウザで開く",
        "画像／動画を開く",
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

# 旧名称 → 新名称。同じ旧名でもメニューの種類で対象が
# 違うもの（「ブラウザで開く」は板タブでは板、スレ系では
# スレッド）は種類ごとに寄せる。種類なしの照合では
# どちらにも寄せない（誤って別対象に当たらない）
LEGACY_LABEL_ALIASES: dict[str, dict[str, str]] = {
    "context.board_tab": {"ブラウザで開く": "板をブラウザで開く"},
    "context.thread_tab": {
        "ブラウザで開く": "スレッドをブラウザで開く"},
    "context.thread_list": {
        "ブラウザで開く": "スレッドをブラウザで開く"},
    "context.thread_view": {
        "ブラウザで開く": "スレッドをブラウザで開く"},
}

_MNEMONIC = re.compile(r"\(&[A-Za-z0-9]\)")
_DYNAMIC = re.compile(r"「[^」]*」|（[^）]*）$")
_NUMBER = re.compile(r"\d+")


def normalize_label(text: str, kind: str | None = None) -> str:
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
    # 旧名称で保存された MenuConfig.ini の指定も新しい
    # 項目名へ当たるようにする（改名で隠す／並べ替え／
    # 表示文字のカスタマイズが外れない）
    if label == "タブサイズの設定":
        label = "タブ固定幅・サイズの設定"
    if kind:
        label = LEGACY_LABEL_ALIASES.get(kind, {}).get(label, label)
    return label


def plain_label(text: str) -> str:
    """表示文字の素の形（(&X) を落とし && を & に戻す）。"""
    label = _MNEMONIC.sub("", str(text or ""))
    return label.replace("&&", "&").strip()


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


def label_candidates(text: str,
                     kind: str | None = None) -> list[str]:
    """照合候補（正規化形＋動的部分を落とした形）。"""
    base = normalize_label(text, kind)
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


def wanted_variants(entry: str,
                    kind: str | None = None) -> list[str]:
    """hidden/order の指定1件が当たりうる照合形。

    カタログ・手編集の指定は「新着を1つ開く」のように
    数字入りの実ラベルで書かれるが、項目側の照合IDは
    正規化で「新着をNつ開く」になる。指定側も同じ正規化を
    通した形を候補に含めないと、設定画面で隠しても
    並べ替えても効かない。アクション名はそのまま残す。
    """
    out = [entry]
    for cand in label_candidates(entry, kind):
        if cand not in out:
            out.append(cand)
    return out


_MNEMONIC_SUFFIX = re.compile(r"\(&([A-Za-z0-9])\)\s*$")
_MAX_LABEL = 80


def sanitize_custom_label(text) -> str:
    """編集された表示文字を保存形へ寄せる（空なら既定に戻す）。

    改行・タブ等の空白は1つの空白へ、長さは上限で切る。
    アクセスキーだけ（``(&X)`` のみ）は空扱い。
    """
    label = re.sub(r"\s+", " ", str(text or "")).strip()
    label = label[:_MAX_LABEL].strip()
    if not _MNEMONIC_SUFFIX.sub("", label).strip():
        return ""
    return label


def custom_label_mnemonic(text: str) -> str | None:
    """末尾 (&X) のアクセスキー（無ければ None）。"""
    m = _MNEMONIC_SUFFIX.search(str(text or ""))
    return m.group(1).upper() if m else None


def display_custom_label(text: str, original: str = "",
                         matched_key: str = "") -> str:
    """保存形を表示用（QAction.setText 用）へ変換する。

    ``{n}``=元の数字、``{q}``=元の引用部分。書かれていない
    動的部分は末尾に補う。``&`` は末尾 ``(&X)`` 以外
    ``&&`` に逃がしてそのまま表示する。
    """
    label = sanitize_custom_label(text)
    if not label:
        return ""
    mnemonic = ""
    m = _MNEMONIC_SUFFIX.search(label)
    if m:
        mnemonic = f"(&{m.group(1).upper()})"
        label = label[:m.start()].rstrip()
    original = str(original or "")
    numbers = _NUMBER.findall(original)
    quoted = re.findall(r"「[^」]*」", original)
    if "{n}" in label:
        label = label.replace("{n}", numbers[0] if numbers else "")
    if "{q}" in label:
        label = label.replace("{q}", quoted[0] if quoted else "")
    label = re.sub(r"\s+", " ", label).strip()
    suffix = []
    if numbers and "{n}" not in text and "N" in str(matched_key):
        num = numbers[0]
        if f">>{num}" in original:
            suffix.append(f">>{num}")
        elif f"{num}件" in original:
            suffix.append(f"{num}件")
        else:
            suffix.append(num)
    if quoted and "{q}" not in text:
        suffix.append(quoted[0])
    # 無効理由などの末尾括弧（NGIDに追加（IDなし）等）も
    # 改名で消さない。ただしアクション名で当たった項目
    # （お気に入り巡回（更新チェック）等）は括弧が項目名
    # 自体の一部なので補わない。ラベル由来のキーで、
    # キーに括弧が含まれていないときだけ動的部分とみなす
    base = _strip_trailing_paren(original)
    if base != original:
        paren = original[len(base):].strip()
        key = str(matched_key or "")
        if paren and key and key in original \
                and paren not in key and paren not in text:
            suffix.append(paren)
    if suffix:
        label = f"{label}（{' '.join(suffix)}）"
    return label.replace("&", "&&") + mnemonic


def find_custom_label(config: "MenuConfig", kind: str,
                      ids: list) -> tuple[str, str] | None:
    """ids（アクション名＋ラベル候補）に当たる表示文字指定。

    完全一致（アクション名・正規化ラベルそのもの）を
    別名一致（動的部分を落とした形）より優先する。
    """
    labels = (config.labels.get(kind) or {}) if config else {}
    if not labels or not ids:
        return None
    for key, text in labels.items():
        if key in ids:
            return key, text
    id_set = set(ids)
    for key, text in labels.items():
        if id_set.intersection(wanted_variants(key, kind)):
            return key, text
    return None


@dataclass
class MenuConfig:
    hidden: dict[str, list[str]] = field(default_factory=dict)
    order: dict[str, list[str]] = field(default_factory=dict)
    # kind -> {項目ID（アクション名かラベル）: 表示文字}
    labels: dict[str, dict[str, str]] = field(default_factory=dict)

    @classmethod
    def load(cls, path: str | Path) -> "MenuConfig":
        p = Path(path)
        if not p.exists():
            return cls()
        # ラベルに % があっても補間エラーで全体を落とさない
        # strict=False: 同じ項目の重複指定は後勝ちで全体を落とさない。
        # delimiters は = のみ（項目名に : があっても割れない）
        parser = configparser.ConfigParser(
            interpolation=None, strict=False, delimiters=("=",))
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
        labels: dict[str, dict[str, str]] = {}
        for section in parser.sections():
            if section not in MENU_KINDS:
                continue
            for key, target in (("hidden", hidden), ("order", order)):
                if parser.has_option(section, key):
                    items = _split_items(parser.get(section, key))
                    if items:
                        target[section] = items
            for option in parser.options(section):
                if not option.startswith("label."):
                    continue
                item = option[len("label."):].strip()
                text = sanitize_custom_label(
                    parser.get(section, option))
                if item and text:
                    labels.setdefault(section, {})[item] = text
        return cls(hidden=hidden, order=order, labels=labels)

    def save(self, path: str | Path) -> None:
        lines = [
            "; MenuConfig.ini — メニュー項目の表示／順序／文字",
            "; hidden = 隠す項目（アクション名かラベル、カンマ区切り）",
            "; order  = 先頭へ持ってくる項目の順（部分指定可）",
            "; label.<項目> = 表示文字（空で既定。末尾 (&X) が"
            "アクセスキー、{n}=数字、{q}=引用部分）",
            "; 全項目を隠す指定は無視されます（メニューを空にしない）",
            "",
        ]
        for kind in MENU_KINDS:
            hidden = self.hidden.get(kind) or []
            order = self.order.get(kind) or []
            labels = self.labels.get(kind) or {}
            if not hidden and not order and not labels:
                continue
            lines.append(f"[{kind}]")
            if hidden:
                lines.append("hidden = " + ", ".join(hidden))
            if order:
                lines.append("order = " + ", ".join(order))
            for item, text in labels.items():
                text = sanitize_custom_label(text)
                if item and text:
                    lines.append(f"label.{item} = {text}")
            lines.append("")
        # 書き込み途中のクラッシュで手編集分まで切り詰め
        # られないよう、一時ファイルへ書いてから置き換える
        # （config.json 等の保存と同方式）
        import os
        p = Path(path)
        tmp = Path(f"{p}.tmp")
        tmp.write_text("\n".join(lines), encoding="utf-8")
        os.replace(tmp, p)

    def is_empty(self) -> bool:
        return not any(self.hidden.values()) \
            and not any(self.order.values()) \
            and not any(self.labels.values())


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
              for variant in wanted_variants(entry, kind)}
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
            for variant in wanted_variants(wanted, kind):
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

    edit_state は kind -> [[id, label, hidden, default_index,
    custom_label]]（custom_label は省略可。空／既定と同じなら
    表示文字の指定なし）。
    MenuConfig.ini 手編集分（カタログに無い項目の指定）は
    保存で消さない。カタログ項目に当たる指定（ラベル別名
    含む）は画面側の状態が正なので引き継がない。
    「既定に戻す」した種類（reset_kinds）も引き継がない。
    """
    hidden: dict[str, list[str]] = {}
    order: dict[str, list[str]] = {}
    labels: dict[str, dict[str, str]] = {}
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
        for entry in entries:
            custom = sanitize_custom_label(
                entry[4] if len(entry) > 4 else "")
            # 既定と同じ文字は指定なし（既定に戻す）
            if custom and custom != sanitize_custom_label(entry[1]):
                labels.setdefault(kind, {})[entry[0]] = custom
        if original is None or kind in reset:
            continue
        known = set(ids)
        for entry in entries:
            known.update(label_candidates(entry[1], kind))
        for entry in (original.hidden.get(kind) or []):
            if known.isdisjoint(wanted_variants(entry, kind)):
                hidden.setdefault(kind, [])
                if entry not in hidden[kind]:
                    hidden[kind].append(entry)
        kept_order = [
            entry for entry in (original.order.get(kind) or [])
            if known.isdisjoint(wanted_variants(entry, kind))]
        if kept_order:
            if kind in order:
                order[kind] = order[kind] + [
                    e for e in kept_order if e not in order[kind]]
            elif ids == default_ids:
                # 画面では並べ替えていないので手編集の
                # 順序指定（カタログ外分）をそのまま残す
                order[kind] = kept_order
        for item, text in (original.labels.get(kind)
                           or {}).items():
            if known.isdisjoint(wanted_variants(item, kind)):
                labels.setdefault(kind, {}).setdefault(
                    item, sanitize_custom_label(text))
    # 空文字になった手編集分は落とす
    labels = {kind: {i: t for i, t in items.items() if t}
              for kind, items in labels.items()}
    labels = {k: v for k, v in labels.items() if v}
    return MenuConfig(hidden=hidden, order=order, labels=labels)
