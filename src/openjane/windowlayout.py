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
# メイン窓として復元してよい最小の大きさ。これより小さい
# 保存値は壊れたものとして寄せる（小さい窓自体は許す）
MAIN_WINDOW_MIN_SIZE = (320, 240)


def clamp_main_window_geometry(geometry, screens) -> list:
    """保存したメイン窓 [x, y, w, h] を画面内へ寄せて返す。

    screens は各画面の利用可能領域 [x, y, w, h] の列。
    保存時とモニタ構成が変わっていても、窓が画面外へ
    出たまま戻れなくならないよう、最も重なる画面（重なり
    が無ければ先頭の画面）の中へ大きさ・位置を収める。
    壊れた値・画面が取れない場合は []（既定サイズで開く）。
    """
    if not isinstance(geometry, (list, tuple)) \
            or len(geometry) != 4:
        return []
    values = []
    for value in geometry:
        if isinstance(value, bool) \
                or not isinstance(value, (int, float)) \
                or value != value or value in (float("inf"),
                                               float("-inf")):
            return []
        values.append(int(value))
    x, y, width, height = values
    usable = []
    for screen in screens or []:
        if isinstance(screen, (list, tuple)) and len(screen) == 4 \
                and all(isinstance(v, (int, float))
                        and not isinstance(v, bool) for v in screen) \
                and screen[2] > 0 and screen[3] > 0:
            usable.append([int(v) for v in screen])
    if not usable:
        return []

    def overlap(screen):
        ox = max(0, min(x + width, screen[0] + screen[2])
                 - max(x, screen[0]))
        oy = max(0, min(y + height, screen[1] + screen[3])
                 - max(y, screen[1]))
        return ox * oy

    screen = max(usable, key=overlap)
    sx, sy, sw, sh = screen
    width = max(min(MAIN_WINDOW_MIN_SIZE[0], sw), min(width, sw))
    height = max(min(MAIN_WINDOW_MIN_SIZE[1], sh), min(height, sh))
    x = max(sx, min(x, sx + sw - width))
    y = max(sy, min(y, sy + sh - height))
    return [x, y, width, height]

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


def vertical_dock_rescue_plan(enabled, floating, tabified,
                              visible, startup,
                              side_changed=False) -> str:
    """縦バードックをどう出し直すかの純粋判定。

    小さいウィンドウで保存した window_state.txt を復元すると、
    縦バーが分離ドックとしてウィンドウ外へ一瞬出たり、板一覧
    とタブ化して裏へ回ったりし得る。起動時は分離・タブ化の
    どちらでも設定の側へ結合し直す。起動後（設定保存等）は
    意図的に分離／タブ化した状態を勝手に戻さない。ただし
    左右を変えたときの分離と、タブの裏へ回って見えなくなった
    状態は出し直す（設定オンなのに操作手段が無い状態を防ぐ）。
    """
    if enabled is not True:
        return "hide"
    if floating and (startup or side_changed):
        return "redock"
    if tabified and (startup or not visible):
        return "redock"
    return "show"


# 中央（スレビュー）の最小幅（app.py の lower.setMinimumWidth）。
# 縦バーを出したままウィンドウをこれ以下へ縮めると、縦バーが
# 潰れて消えたように見えるため、メイン窓の最小幅へ含める
CENTRAL_MIN_WIDTH = 240


def vertical_main_minimum_width(enabled, address_open,
                                search_open, icon_size=24) -> int:
    """縦バー表示中にメイン窓へ要求する最小幅。

    縦バー幅＋中央最小幅＋境界の余白。オフなら 0（要求なし）。
    板一覧は左端ホバーで隠せるため含めない。
    """
    if enabled is not True:
        return 0
    return (vertical_bars_width(address_open, search_open,
                                icon_size)
            + CENTRAL_MIN_WIDTH + 24)


def vertical_main_minimum_transition(current, applied, required):
    """メイン窓の最小幅の遷移を (新しい最小幅, 覚える要求値) で返す。

    自分が当てた最小幅（current == applied）だけを上げ下げし、
    他の理由で付いた大きい最小幅は消さない。アドレス／検索欄を
    閉じて要求が小さくなったときも下げる（下げないと、開いた
    ときの広い最小幅のまま窓を細くできなくなる）。
    """
    def _num(value):
        return value if isinstance(value, int) \
            and not isinstance(value, bool) and value > 0 else 0
    current, applied, required = \
        _num(current), _num(applied), _num(required)
    if required:
        if current < required or current == applied:
            return required, required
        return current, required
    if applied and current == applied:
        return 0, 0
    return current, 0


def vertical_visibility_plan(enabled, hide_horizontal):
    """(縦バーを出すか, 横バーを出すか) の純粋判定。"""
    if enabled is True:
        return (True, hide_horizontal is False)
    return (False, True)


# 横バー個別の表示希望。縦バーで一括非表示にしている間も
# この希望は変えず、併用／縦オフへ戻したときに個別状態を
# 復元する（設定保存のたびに全部表示へ戻さないため）
HORIZONTAL_BARS = ("menubar", "toolbar", "address", "list_search")


def sanitize_horizontal_bars_visible(value):
    """横バー個別表示を {名前: bool} へ寄せる。

    None（旧configに無い）は未指定として残し、起動時に
    window_state.txt の復元結果から取り込む。辞書なら
    既知の名前だけを残し、欠けた／壊れた項目は表示扱い。
    """
    if value is None:
        return None
    if not isinstance(value, dict):
        return None
    return {
        name: value.get(name) is not False
        for name in HORIZONTAL_BARS
    }


def horizontal_bars_visible_state(value):
    """未指定を全表示として、完全な個別表示状態を返す。"""
    state = sanitize_horizontal_bars_visible(value)
    if state is None:
        return {name: True for name in HORIZONTAL_BARS}
    return state


def horizontal_bars_effective_state(value, enabled,
                                    hide_horizontal):
    """縦バーの一括非表示を重ねた実際の表示状態を返す。"""
    if vertical_visibility_plan(enabled, hide_horizontal) == \
            (True, False):
        return {name: False for name in HORIZONTAL_BARS}
    return horizontal_bars_visible_state(value)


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
    settings.pane_board_visible = None
    settings.pane_list_visible = None
    settings.thread_list_dock_title_visible = True
    settings.board_tabs_auto_hide = False
    settings.main_window_geometry = []
    settings.main_window_maximized = False
    settings.pane_normal_sizes = list(DEFAULT_PANE_SIZES)
    settings.pane_columns3_widths = list(DEFAULT_PANE_SIZES)
    settings.split_ratio = 0.5
    settings.menubar_area = "top"
    settings.toolbar_area = "top"
    settings.vertical_bars_enabled = False
    settings.vertical_bars_side = "left"
    settings.vertical_hide_horizontal = True
    settings.horizontal_bars_visible = {
        name: True for name in HORIZONTAL_BARS}
    settings.vertical_address_open = False
    settings.vertical_search_open = False
    settings.board_list_edge_hover = True
    settings.board_list_pinned = False
    settings.memo_panel_height = 260
    settings.memo_panel_list_width = 260
    settings.image_viewer_geometry = []
    settings.video_viewer_geometry = []
    settings.video_viewer_in_window = False
    settings.viewer_default_kind = "last"
    settings.image_viewer_always_on_top = False
    settings.video_viewer_always_on_top = False
    settings.memo_window_geometry = []
    settings.memo_window_always_on_top = False
