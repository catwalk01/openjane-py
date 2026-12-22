"""ウィンドウ配置の初期化と縦バーの設定（純粋ロジック）。

縦表示は既存の横バーを左右へ移す方式ではなく、左右専用の
縦バー（verticalbars.py）を新しく作る。横バーは上下だけに
置き、縦バー使用中は隠せる。旧 menubar_area / toolbar_area
（左右＝縦表示）は読み込み時に縦バー設定へ移行する。
"""

from __future__ import annotations

VERTICAL_BARS_SIDES: dict[str, str] = {
    "left": "左",
    "right": "右",
}

TOOLBAR_AREAS: dict[str, str] = {
    "top": "上",
    "left": "左",
    "right": "右",
    "bottom": "下",
}

DEFAULT_WINDOW_SIZE = (1400, 900)
DEFAULT_PANE_SIZES = [260, 420]

# 縦バーはメニュー列とアイコン列を横並びにし、アドレス／
# 検索欄は開閉式にする。閉じている間はこの幅まで細くし、
# どちらかを開いたときだけ入力欄の分だけ広げる
VERTICAL_BARS_COLLAPSED_WIDTH = 128
VERTICAL_BARS_EXPANDED_WIDTH = 236
VERTICAL_PANELS = ("address", "search")

# 縦アイコン列の末尾に常に出すスレ先頭／末尾移動。
# 横ツールバー構成（mtoolbar.txt）に無くても縦バーでは使える
VERTICAL_SCROLL_ACTIONS = (
    ("scroll_top", "⇧", "スレの一番上へ"),
    ("scroll_bottom", "⇩", "スレの一番下へ（最新レスへ）"),
)


def vertical_icon_action_names(names) -> list:
    """縦アイコン列のアクション名を返す。

    横ツールバーの構成を保ちつつ重複を取り除き、先頭／
    末尾移動（⇧／⇩）は mtoolbar.txt の指定位置によらず
    末尾へそろえて必ず出す。
    """
    scroll_names = {name for name, _glyph, _label
                    in VERTICAL_SCROLL_ACTIONS}
    result = []
    for name in names or []:
        if isinstance(name, str) and name \
                and name not in scroll_names \
                and name not in result:
            result.append(name)
    result.extend(name for name, _glyph, _label
                  in VERTICAL_SCROLL_ACTIONS)
    return result


def sanitize_toolbar_area(value: object) -> str:
    """旧配置名を寄せる。横バーは上下だけなので左右は上へ。"""
    return value if value in ("top", "bottom") else "top"


def sanitize_vertical_side(value: object) -> str:
    return value if isinstance(value, str) \
        and value in VERTICAL_BARS_SIDES else "left"


def migrate_vertical_bars(enabled, side, hide_horizontal,
                          menubar_area, toolbar_area):
    """旧「左右へ移すと縦表示」設定を縦バー設定へ移行する。

    戻り値は (enabled, side, hide_horizontal)。旧設定で
    どちらかが左右なら縦バーをオンにし、その側へ置いて
    横バーを隠す。新設定が明示されていればそちら優先。
    enabled が None（旧configに無い）のときだけ移行する。
    """
    legacy_side = None
    for area in (menubar_area, toolbar_area):
        if area in VERTICAL_BARS_SIDES:
            legacy_side = area
            break
    if enabled is True:
        return (True, sanitize_vertical_side(side),
                hide_horizontal is not False)
    if enabled is not None:
        # 明示された壊れた値（"yes"等）もオフとして扱い、
        # 旧左右配置で勝手にオンへ戻さない
        return (False, sanitize_vertical_side(side),
                hide_horizontal is not False)
    if legacy_side is not None:
        return (True, legacy_side, True)
    return (False, sanitize_vertical_side(side),
            hide_horizontal is not False)


def vertical_close_is_user_close(enabled, applying, applied,
                                 app_closing) -> bool:
    """縦バードックの closeEvent がユーザーの×閉じかどうか。

    ソフト終了時はメイン窓に続いてドックにも closeEvent が
    届くため、それを×閉じと誤判定すると表示オンの設定を
    オフで保存し直してしまい、次回起動で縦バーが消える。
    終了中・適用中・起動適用前はユーザー操作として扱わない。
    """
    return (enabled is True and not applying and bool(applied)
            and not app_closing)


def vertical_visibility_plan(enabled, hide_horizontal):
    """(縦バーを出すか, 横バーを出すか) の純粋判定。"""
    if enabled is True:
        return (True, hide_horizontal is False)
    return (False, True)


def vertical_panel_state(address_open, search_open,
                         panel=None, open_=None):
    """アドレス／検索欄の開閉状態を (address, search) で返す。

    panel と open_ を渡すとその欄だけ切り替えた状態を返す。
    壊れた値は閉じているものとして扱い、未知の欄名では
    現在の状態をそのまま返す（勝手に開かない）。
    """
    state = (address_open is True, search_open is True)
    if panel not in VERTICAL_PANELS or open_ is None:
        return state
    values = list(state)
    values[VERTICAL_PANELS.index(panel)] = open_ is True
    return tuple(values)


def vertical_bars_width(address_open, search_open,
                        icon_size=24) -> int:
    """開閉状態に応じた縦バーの標準幅。

    アイコン大（32px）ではアイコン列の分だけ広げ、列が
    切れないようにする。小さいアイコンでは細いまま。
    """
    try:
        extra = max(0, int(icon_size) - 24)
    except (TypeError, ValueError, OverflowError):
        extra = 0
    if vertical_panel_state(address_open, search_open) != (False, False):
        return VERTICAL_BARS_EXPANDED_WIDTH + extra
    return VERTICAL_BARS_COLLAPSED_WIDTH + extra


def reset_layout_settings(settings) -> None:
    """配置に関わる設定値だけを既定へ戻す（他の設定は触らない）。"""
    settings.pane_layout = "normal"
    settings.pane_right_side = "list"
    settings.pane_normal_sizes = list(DEFAULT_PANE_SIZES)
    settings.pane_columns3_widths = list(DEFAULT_PANE_SIZES)
    settings.split_ratio = 0.5
    settings.menubar_area = "top"
    settings.toolbar_area = "top"
    settings.vertical_bars_enabled = False
    settings.vertical_bars_side = "left"
    settings.vertical_hide_horizontal = True
    settings.vertical_address_open = False
    settings.vertical_search_open = False
    settings.board_list_edge_hover = True
    settings.board_list_pinned = False
    settings.memo_panel_height = 260
    settings.memo_panel_list_width = 260
    settings.image_viewer_geometry = []
    settings.video_viewer_geometry = []
    settings.video_viewer_in_window = False
    settings.image_viewer_always_on_top = False
    settings.video_viewer_always_on_top = False
