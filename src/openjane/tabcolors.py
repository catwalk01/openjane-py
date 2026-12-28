"""タブ色設定（Jane Xeno「タブ色」相当）。

タブの状態ごとに色を付ける。設定は config.json の tab_colors:
    {"mode": "auto"|"custom",        # おまかせ / カスタム
     "display": "style"|"mark",      # 文字色(Style型) / マーク(View型)
     "active":   {状態キー: "#rrggbb", ...},   # アクティブタブ
     "inactive": {状態キー: "#rrggbb", ...}}   # 非アクティブタブ

おまかせではテーマ既定の色（スクリーンショットの配色を
ライト/ダーク/黒板で読みやすくしたもの）、カスタムでは指定色を使う。
文字色(Style型)はタブ文字色そのものを状態色にし、
マーク(View型)は文字色を既定のままにして色付き●マークを付ける。

Qt の QTabBar はタブごとの背景色を持てない（setTabTextColor と
setTabIcon のみ）ため、Xeno の「背景色」は文字色／マーク色として
反映する。多段タブのボタンも同じ見た目に揃える。
"""

from __future__ import annotations

import re

# (キー, 表示名) スクリーンショットの並び順
TAB_STATES = [
    ("default", "デフォルト"),
    ("loading", "読み込み中"),
    ("log_broken", "ログ破損"),
    ("write_ng", "書き込み不可"),
    ("unfetched", "未取得あり"),
    ("new", "新着あり"),
    ("important", "重要レスあり"),
    ("auto_reload", "オートリロード中"),
]
TAB_STATE_KEYS = [key for key, _label in TAB_STATES]
TAB_STATE_LABELS = dict(TAB_STATES)

_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

# テーマ既定（おまかせ）の色。デフォルトはテーマのタブ文字色
# （theme.py の旧 QTabBar::tab color と同じ値）。
_THEME_DEFAULTS = {
    "light": {
        "active": {
            "default": "#1c1e21", "loading": "#d48806",
            "log_broken": "#c62828", "write_ng": "#808080",
            "unfetched": "#00838f", "new": "#1565c0",
            "important": "#c2189b", "auto_reload": "#0097a7",
        },
        "inactive": {
            "default": "#5a6068", "loading": "#d48806",
            "log_broken": "#c62828", "write_ng": "#9e9e9e",
            "unfetched": "#00838f", "new": "#1565c0",
            "important": "#c2189b", "auto_reload": "#0097a7",
        },
    },
    "dark": {
        "active": {
            "default": "#ffffff", "loading": "#ffb74d",
            "log_broken": "#ef5350", "write_ng": "#9e9e9e",
            "unfetched": "#4dd0e1", "new": "#64b5f6",
            "important": "#f062c0", "auto_reload": "#4dd0e1",
        },
        "inactive": {
            "default": "#9aa1ab", "loading": "#ffb74d",
            "log_broken": "#ef5350", "write_ng": "#757575",
            "unfetched": "#4dd0e1", "new": "#64b5f6",
            "important": "#f062c0", "auto_reload": "#4dd0e1",
        },
    },
    "blackboard": {
        "active": {
            "default": "#f5f2e2", "loading": "#f2d492",
            "log_broken": "#ffa198", "write_ng": "#9db3a4",
            "unfetched": "#9fd8d2", "new": "#a8c8e8",
            "important": "#f2b8c6", "auto_reload": "#9fd8d2",
        },
        "inactive": {
            # 多段タブのホバー地（#355847）でもコントラスト比
            # 4.5以上になる明るさ（旧 #b7c2ae は約4.3で埋もれた）
            "default": "#c0cdb6", "loading": "#f2d492",
            "log_broken": "#ffa198", "write_ng": "#7d9184",
            "unfetched": "#9fd8d2", "new": "#a8c8e8",
            "important": "#f2b8c6", "auto_reload": "#9fd8d2",
        },
    },
}


def theme_tab_defaults(theme: str = "light") -> dict:
    """テーマ既定のタブ色（active/inactive × 状態）。複製を返す。"""
    base = _THEME_DEFAULTS.get(theme, _THEME_DEFAULTS["light"])
    return {side: dict(colors) for side, colors in base.items()}


def default_tab_colors() -> dict:
    """設定の既定値（おまかせ・文字色・色はライト既定）。"""
    colors = theme_tab_defaults("light")
    return {"mode": "auto", "display": "style",
            "active": colors["active"], "inactive": colors["inactive"]}


def sanitize_tab_colors(raw) -> dict:
    """手編集等で壊れた tab_colors を安全な形へ寄せる。

    未知のキー・状態は落とし、色は #rrggbb のみ通す。
    欠けた状態はライト既定で補う（カスタムでも全状態そろう）。
    """
    out = default_tab_colors()
    if not isinstance(raw, dict):
        return out
    if raw.get("mode") in ("auto", "custom"):
        out["mode"] = raw["mode"]
    if raw.get("display") in ("style", "mark"):
        out["display"] = raw["display"]
    for side in ("active", "inactive"):
        entry = raw.get(side)
        if not isinstance(entry, dict):
            continue
        for key in TAB_STATE_KEYS:
            value = entry.get(key)
            if isinstance(value, str) and _COLOR_RE.match(value.strip()):
                out[side][key] = value.strip().lower()
    return out


def resolve_tab_color(tab_colors: dict, theme: str, active: bool,
                      state: str) -> str:
    """状態色を決める。おまかせはテーマ既定、カスタムは指定色。"""
    side = "active" if active else "inactive"
    if (tab_colors or {}).get("mode") == "custom":
        color = ((tab_colors.get(side) or {}).get(state) or "")
        if _COLOR_RE.match(color):
            return color.lower()
    return theme_tab_defaults(theme)[side].get(
        state, theme_tab_defaults(theme)[side]["default"])


def default_text_color(theme: str, active: bool) -> str:
    """マーク(View型)で使う既定のタブ文字色。"""
    return theme_tab_defaults(theme)[
        "active" if active else "inactive"]["default"]


def thread_tab_state(*, loading: bool = False, log_broken: bool = False,
                     write_ng: bool = False, unfetched: bool = False,
                     unread: int = 0, important: bool = False,
                     auto_reload: bool = False) -> str:
    """スレタブの状態を1つに決める（優先順位順）。

    読み込み中が最優先。次に異常系（ログ破損・書き込み不可）、
    重要レス、新着、未取得、オートリロード中。
    重要レスは新着（未読）の部分集合でより具体的なので、
    新着より優先する（逆だと実経路では重要レスに到達できない。
    判定側は未読があるときだけ重要レスを計算するため）。
    オートリロード中は常時点灯しうるので最も弱くする。
    """
    if loading:
        return "loading"
    if log_broken:
        return "log_broken"
    if write_ng:
        return "write_ng"
    if important:
        return "important"
    if unread > 0:
        return "new"
    if unfetched:
        return "unfetched"
    if auto_reload:
        return "auto_reload"
    return "default"


def board_tab_state(*, loading: bool = False, has_unread: bool = False,
                    auto_reload: bool = False) -> str:
    """板タブの状態（判定できる範囲: 読み込み中・新着・オートリロード）。"""
    if loading:
        return "loading"
    if has_unread:
        return "new"
    if auto_reload:
        return "auto_reload"
    return "default"
