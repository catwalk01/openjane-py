"""メニューアイコン（描画）と MenuConfig の適用。

アイコンは画像ファイルを持たず QPainter で描く簡易図形。
テーマ（ライト／ダーク）で線色を変える。絵文字は使わない。
"""

from __future__ import annotations

from .menuconfig import (MenuConfig, arrange, custom_label_mnemonic,
                         display_custom_label, find_custom_label,
                         label_candidates)

# アクション名 → アイコン種別
_ACTION_ICONS: dict[str, str] = {
    "close_tab": "close", "close_board_tab": "close",
    "close_tab_unread": "close", "close_other_tabs": "close",
    "close_right_tabs": "close", "close_duplicate_tabs": "close",
    "close_write_ng_tabs": "close", "close_no_new_tabs": "close",
    "restore_closed_tab": "undo",
    "restore_closed_board_tab": "undo",
    "check_new": "refresh", "reload": "refresh",
    "check_new_only": "refresh", "check_all_tabs_new": "refresh",
    "list_reload": "refresh", "board_reload": "refresh",
    "favorites_check": "refresh",
    "favorites_check_cancel": "stop",
    "write": "pencil", "new_thread": "new",
    "drafts_reply": "pencil", "drafts_thread": "new",
    "drafts_memo": "pencil",
    "memo_panel_toggle": "pencil", "proofread_toggle": "check",
    "favorite": "star", "favorites_board": "star",
    "open_next_new_favorite": "star", "open_one_new": "star",
    "ng_add": "block", "ng_manage": "block",
    "ng_add_word_selection": "block", "ng_add_id_selection": "block",
    "ng_add_name_selection": "block", "ng_add_be_selection": "block",
    "settings": "gear", "keyconf_update": "gear",
    "gesture_edit": "gear", "menu_customize": "gear",
    "menu_icons_toggle": "image",
    "search_dialog": "search", "search_focus": "search",
    "title_search": "search", "title_search_ff5ch": "search",
    "title_search_eddi": "search",
    "find_bar": "search", "list_search_bar": "search",
    "find_next": "search", "find_prev": "search",
    "find_extract": "filter", "find_extract_tree": "filter",
    "popular_toggle": "filter", "media_toggle": "image",
    "link_toggle": "link",
    "external": "external", "open_thread_browser": "external",
    "board_info": "info", "about": "info",
    "quit": "exit",
    "copy_thread_title": "copy", "copy_thread_url": "copy",
    "delete_log": "trash", "clean_all_logs": "trash",
    "log_list": "folder", "past_log_list_new_tab": "folder",
    "past_logs_toggle": "folder", "board_rebuild": "refresh",
    "jump_url": "link",
    "next_thread_search": "search", "prev_thread_search": "search",
    "past_fetch": "folder", "past_fetch_stop": "stop",
    "open_next_thread": "next", "open_prev_thread": "prev",
    "next_tab": "next", "prev_tab": "prev",
    "next_res": "down", "prev_res": "up",
    "scroll_top": "up", "scroll_bottom": "down",
    "detach_tab": "window", "split_h": "split", "split_v": "split",
    "unsplit": "window", "move_tab_other": "next",
    "toggle_viewer": "image",
    "switch_media_viewer": "refresh",
    "show_image_viewer": "image",
    "show_video_viewer": "image",
    "show_cache_viewer": "image",
    "show_video_favorites": "pin",
    "show_auth_viewer": "external",
    "toggle_video_favorite": "pin",
    "auto_reload_toggle": "refresh",
    "follow_latest_toggle": "down",
    "theme_light": "sun", "theme_dark": "moon",
    "theme_blackboard": "moon", "theme_toggle": "sun",
    "always_on_top_toggle": "pin",
    "toggle_board_pin": "pin",
    "toggle_board_edge_hover": "window",
    "toggle_tab_lock": "lock",
    "font_bigger": "plus", "font_smaller": "minus",
    "open_thread_new_tab": "new", "open_selected_threads": "new",
    "open_thread_board": "folder",
    "save_session_now": "save",
    "config_backup_now": "save", "config_backup_restore": "folder",
    "open_selected_urls": "link",
    "open_selected_urls_browser": "external",
    "open_selected_images_spread": "image",
    "delete_selected_image_cache": "close",
    "select_all_thread": "copy",
    "close_image_viewer": "close", "close_video_player": "close",
    "toggle_video_window": "window",
    "toggle_video_repeat": "refresh",
    "toggle_video_volume_normalize": "check",
    "video_ab_set_a": "pin", "video_ab_set_b": "pin",
    "video_ab_repeat_toggle": "refresh",
    "video_ab_clear": "close", "video_gif_export": "image",
    "video_stop": "stop",
}

# ラベルの部分一致 → アイコン種別（右クリック等の ad-hoc 項目用）。
# 上から順に当てるので具体的なものを先に置く
_LABEL_ICONS: list[tuple[str, str]] = [
    # 具体的なものを汎用（レス・開く・お気に入り等）より先に。
    # 後ろに置くと「前スレ候補を開く」が開く→next になったり
    # 「チェック（重要レス）」がレス→pencil になったりする
    ("キャンセル", "stop"), ("停止", "stop"),
    ("前スレ", "prev"), ("次スレ", "next"),
    ("チェック（重要", "star"), ("重要レス", "star"),
    ("自分の書き込み", "check"), ("しおり", "pin"),
    ("リンクを含む", "link"),
    ("NG", "block"), ("あぼーん", "block"),
    ("コピー", "copy"), ("すべて選択", "copy"),
    ("全部選択", "copy"),
    ("削除", "trash"), ("閉じる", "close"),
    ("ロック", "lock"),
    ("巡回", "refresh"), ("お気に入り", "star"),
    ("再読み込み", "refresh"),
    ("新着チェック", "refresh"), ("更新", "refresh"),
    ("ブラウザで開く", "external"), ("リンクを開く", "external"),
    ("検索", "search"), ("抽出", "filter"),
    ("レス", "pencil"), ("書き込", "pencil"),
    ("新規", "new"), ("新しい", "new"),
    ("設定", "gear"), ("編集", "gear"),
    ("スキン", "image"), ("画像", "image"), ("動画", "image"),
    ("看板", "info"), ("情報", "info"),
    ("分割", "split"), ("ウィンドウ", "window"),
    ("開く", "next"),
    ("解除", "undo"), ("戻す", "undo"),
]

_icon_cache: dict[tuple[str, bool], object] = {}

# ツールバーアイコンサイズ（px）。中=24 が従来の既定。
# 小=16 は画面領域を広く使いたい人向けで、余白も詰める
TOOLBAR_ICON_SIZES = (16, 24, 32)
DEFAULT_TOOLBAR_ICON_SIZE = 24


def sanitize_toolbar_icon_size(value) -> int:
    """壊れた手編集値は既定へ、近い値は選択肢へ寄せる。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or value != value or abs(value) == float("inf"):
        return DEFAULT_TOOLBAR_ICON_SIZE
    return min(TOOLBAR_ICON_SIZES,
               key=lambda size: abs(size - value))


def toolbar_stylesheet(size) -> str:
    """アイコンサイズに連動する余白（ツールバー高さ）。

    中（既定）は空文字でテーマ既定のまま。小はボタン・
    検索欄の余白も詰めないと、検索欄の高さが支配して
    ツールバーが細くならない。大は余白も広げる。
    """
    size = sanitize_toolbar_icon_size(size)
    if size == DEFAULT_TOOLBAR_ICON_SIZE:
        return ""
    if size < DEFAULT_TOOLBAR_ICON_SIZE:
        return (
            "QToolBar#main_toolbar { padding: 2px 6px; spacing: 2px; }"
            "QToolBar#main_toolbar QToolButton {"
            " padding: 2px 4px; border-radius: 6px; }"
            "QToolBar#main_toolbar QComboBox { padding: 1px 6px; }"
            "QToolBar#main_toolbar QLineEdit { padding: 1px 6px; }")
    return (
        "QToolBar#main_toolbar { padding: 6px 8px; spacing: 6px; }"
        "QToolBar#main_toolbar QToolButton {"
        " padding: 8px 12px; border-radius: 8px; }"
        "QToolBar#main_toolbar QComboBox { padding: 8px 10px; }"
        "QToolBar#main_toolbar QLineEdit { padding: 8px 10px; }")


def icon_kind_for(action_name: str | None, label: str) -> str | None:
    if action_name and action_name in _ACTION_ICONS:
        return _ACTION_ICONS[action_name]
    for needle, kind in _LABEL_ICONS:
        if needle in label:
            return kind
    return None


def make_icon(kind: str, dark: bool):
    """簡易図形アイコンを描いて QIcon を返す（キャッシュ付き）。"""
    key = (kind, bool(dark))
    cached = _icon_cache.get(key)
    if cached is not None:
        return cached
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap

    size = 32
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    color = QColor("#d7dae0" if dark else "#3c4048")
    accent = QColor("#7ab3ff" if dark else "#1a66cc")
    pen = QPen(color, 2.6)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    c = size / 2

    def line(x1, y1, x2, y2):
        painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))

    def rect(x, y, w, h):
        painter.drawRoundedRect(QRectF(x, y, w, h), 2, 2)

    if kind == "close":
        line(9, 9, 23, 23); line(23, 9, 9, 23)
    elif kind == "refresh":
        painter.drawArc(QRectF(7, 7, 18, 18), 40 * 16, 280 * 16)
        line(25, 6, 25, 13); line(25, 6, 18, 6)
    elif kind == "pencil":
        line(8, 24, 10, 18); line(10, 18, 21, 7); line(21, 7, 25, 11)
        line(25, 11, 14, 22); line(14, 22, 8, 24)
    elif kind == "new":
        rect(8, 6, 16, 20); line(16, 12, 16, 20); line(12, 16, 20, 16)
    elif kind == "star":
        painter.setBrush(accent)
        painter.setPen(QPen(accent, 1.5))
        from PySide6.QtGui import QPolygonF
        import math
        points = []
        for i in range(10):
            r = 11 if i % 2 == 0 else 4.6
            ang = -math.pi / 2 + i * math.pi / 5
            points.append(QPointF(c + r * math.cos(ang),
                                  c + r * math.sin(ang)))
        painter.drawPolygon(QPolygonF(points))
    elif kind == "block":
        painter.drawEllipse(QRectF(7, 7, 18, 18)); line(10, 22, 22, 10)
    elif kind == "gear":
        painter.drawEllipse(QRectF(11, 11, 10, 10))
        for ang in range(0, 360, 45):
            import math
            rad = math.radians(ang)
            line(c + 8 * math.cos(rad), c + 8 * math.sin(rad),
                 c + 12 * math.cos(rad), c + 12 * math.sin(rad))
    elif kind == "search":
        painter.drawEllipse(QRectF(7, 7, 14, 14)); line(19, 19, 26, 26)
    elif kind == "filter":
        line(7, 8, 25, 8); line(7, 8, 14, 17); line(25, 8, 18, 17)
        line(14, 17, 14, 25); line(18, 17, 18, 25); line(14, 25, 18, 25)
    elif kind == "external":
        rect(7, 10, 15, 15); line(15, 7, 25, 7); line(25, 7, 25, 17)
        line(25, 7, 15, 17)
    elif kind == "info":
        painter.drawEllipse(QRectF(7, 7, 18, 18))
        line(16, 15, 16, 22)
        painter.setBrush(color)
        painter.drawEllipse(QRectF(14.8, 10.2, 2.4, 2.4))
    elif kind == "exit":
        line(12, 7, 7, 7); line(7, 7, 7, 25); line(7, 25, 12, 25)
        line(13, 16, 25, 16); line(20, 11, 25, 16); line(20, 21, 25, 16)
    elif kind == "copy":
        rect(11, 11, 14, 14); line(11, 21, 7, 21); line(7, 21, 7, 7)
        line(7, 7, 21, 7); line(21, 7, 21, 11)
    elif kind == "trash":
        line(7, 10, 25, 10); rect(10, 10, 12, 15)
        line(13, 10, 13, 7); line(19, 10, 19, 7); line(13, 7, 19, 7)
        line(14, 14, 14, 21); line(18, 14, 18, 21)
    elif kind == "folder":
        line(6, 10, 13, 10); line(13, 10, 16, 14); line(26, 14, 26, 24)
        line(26, 24, 6, 24); line(6, 24, 6, 10); line(16, 14, 26, 14)
    elif kind == "link":
        painter.drawArc(QRectF(5, 11, 13, 10), 90 * 16, 180 * 16)
        painter.drawArc(QRectF(14, 11, 13, 10), -90 * 16, 180 * 16)
        line(12, 16, 20, 16)
    elif kind == "check":
        line(7, 17, 13, 23); line(13, 23, 25, 9)
    elif kind == "undo":
        painter.drawArc(QRectF(8, 8, 17, 17), 60 * 16, 260 * 16)
        line(9, 7, 9, 14); line(9, 7, 16, 7)
    elif kind == "next":
        line(11, 8, 20, 16); line(20, 16, 11, 24)
    elif kind == "prev":
        line(21, 8, 12, 16); line(12, 16, 21, 24)
    elif kind == "up":
        line(8, 20, 16, 11); line(16, 11, 24, 20)
    elif kind == "down":
        line(8, 12, 16, 21); line(16, 21, 24, 12)
    elif kind == "window":
        rect(7, 8, 18, 16); line(7, 13, 25, 13)
    elif kind == "split":
        rect(6, 8, 20, 16); line(16, 8, 16, 24)
    elif kind == "image":
        rect(6, 8, 20, 16)
        painter.drawEllipse(QRectF(10, 11, 4, 4))
        line(8, 22, 14, 16); line(14, 16, 18, 20); line(18, 20, 22, 15)
    elif kind == "sun":
        painter.drawEllipse(QRectF(11, 11, 10, 10))
        for ang in range(0, 360, 45):
            import math
            rad = math.radians(ang)
            line(c + 8.5 * math.cos(rad), c + 8.5 * math.sin(rad),
                 c + 12 * math.cos(rad), c + 12 * math.sin(rad))
    elif kind == "moon":
        painter.drawArc(QRectF(8, 6, 18, 20), 100 * 16, 220 * 16)
        painter.drawArc(QRectF(13, 6, 16, 20), 110 * 16, -200 * 16)
    elif kind == "pin":
        line(16, 6, 16, 18); line(10, 10, 22, 10)
        line(12, 10, 12, 18); line(20, 10, 20, 18)
        line(12, 18, 20, 18); line(16, 18, 16, 26)
    elif kind == "lock":
        rect(9, 15, 14, 10)
        painter.drawArc(QRectF(11, 6, 10, 12), 0, 180 * 16)
    elif kind == "plus":
        line(16, 8, 16, 24); line(8, 16, 24, 16)
    elif kind == "minus":
        line(8, 16, 24, 16)
    elif kind == "save":
        rect(7, 7, 18, 18); rect(11, 7, 10, 7); rect(11, 17, 10, 8)
    elif kind == "stop":
        painter.drawEllipse(QRectF(7, 7, 18, 18)); rect(12, 12, 8, 8)
    else:
        painter.setBrush(color)
        painter.drawEllipse(QRectF(13, 13, 6, 6))
    painter.end()
    icon = QIcon(pixmap)
    _icon_cache[key] = icon
    return icon


def _original_text(action) -> str:
    """項目の既定文字（初回に見た文字を控える）。

    表示文字を変えた後も hidden/order/アイコンの照合は
    既定文字で行う（変えた文字で照合すると、隠す・並べる
    指定が効かなくなる）。指定が無くなればこれへ戻す。
    """
    original = getattr(action, "_oj_original_text", None)
    if original is None:
        original = action.text()
        action._oj_original_text = original
    return original


def _action_ids(action, names: dict,
                kind: str | None = None) -> list:
    if action.isSeparator():
        return []
    ids = []
    name = names.get(id(action))
    if name:
        ids.append(name)
    ids.extend(label_candidates(_original_text(action), kind))
    return ids


def relabel_actions(actions, kind: str, config: MenuConfig,
                    action_names: dict | None = None) -> None:
    """トップレベル項目の表示文字を指定どおり／既定へ戻す。

    チェック状態・有効無効・ショートカットは QAction 自体が
    持つので触らない（文字だけ変える）。同じメニュー内で
    アクセスキー (&X) が重複したら後の項目の分を落とす。
    サブメニューの中身は対象外（段階表示のように文字が
    動的に変わる項目を既定へ巻き戻さない）。
    """
    names = action_names or {}
    # 既定文字のアクセスキーを先に予約する。カスタム側が
    # 先に来ると、後ろの既定項目と重複したままになるため
    # （既定同士の重複は元のメニューのまま触らない）
    prepared = []
    used_mnemonics: set[str] = set()
    for action in actions:
        if action.isSeparator():
            continue
        original = _original_text(action)
        found = find_custom_label(
            config, kind, _action_ids(action, names, kind))
        prepared.append((action, original, found))
        if found is None:
            # 既定は「レス(&R)...」のように末尾でない形もある
            mnemonic = custom_label_mnemonic(
                original.rstrip(".… "))
            if mnemonic:
                used_mnemonics.add(mnemonic)
    for action, original, found in prepared:
        if found is None:
            if action.text() != original:
                action.setText(original)
            continue
        key, custom = found
        text = display_custom_label(custom, original, key)
        mnemonic = custom_label_mnemonic(text)
        if mnemonic and mnemonic in used_mnemonics:
            # 重複アクセスキーは落とす（文字自体は残す）
            text = text[:text.rfind("(&")]
        elif mnemonic:
            used_mnemonics.add(mnemonic)
        if text and action.text() != text:
            action.setText(text)


def relabel_menu(menu, kind: str, config: MenuConfig,
                 action_names: dict | None = None) -> None:
    """表示直前にそのメニューの文字だけ当て直す。

    同じアクションが複数のメニューで共有されていても、
    メニューごとに違う文字を指定できる（表示する側が正）。
    """
    relabel_actions(list(menu.actions()), kind, config,
                    action_names)


def apply_to_menu(menu, kind: str, config: MenuConfig, *,
                  icons_enabled: bool, dark: bool,
                  action_names: dict | None = None) -> None:
    """QMenu へ表示／順序／文字／アイコンを適用する。

    元の並びは初回に menu._oj_menu_original へ控え、再適用時は
    そこから組み直す（設定変更を再起動なしで反映・戻せる）。
    チェック状態・有効無効は QAction 自体が持つので触らない。
    サブメニューにもアイコンだけ付ける（順序・非表示は
    トップレベルの項目単位。サブメニュー自体は項目として扱う）。
    """
    from PySide6.QtGui import QIcon

    original = getattr(menu, "_oj_menu_original", None)
    if original is None:
        original = list(menu.actions())
        menu._oj_menu_original = original
    else:
        # 初回適用の後に insertAction された項目（表示メニュー
        # のペイン表示トグル等）を元の並びへ取り込む。取り
        # 込まないと再適用のたび組み直しで消えてしまう。
        # 位置は現在の並びで直前にあった既知項目の後ろ
        known = {id(a) for a in original}
        merged = list(original)
        prev = None
        for action in menu.actions():
            if id(action) in known:
                prev = action
                continue
            if prev is None:
                merged.insert(0, action)
            else:
                merged.insert(merged.index(prev) + 1, action)
            known.add(id(action))
            prev = action
        original = merged
        menu._oj_menu_original = original
    names = action_names or {}

    def id_of(action):
        if action.isSeparator():
            return None
        return _action_ids(action, names, kind)

    arranged = arrange(list(original), kind, config, id_of)
    for action in list(menu.actions()):
        menu.removeAction(action)
    for action in arranged:
        menu.addAction(action)
    relabel_actions(arranged, kind, config, names)
    # アイコン（サブメニュー含め再帰）
    stack = [menu]
    seen = set()
    while stack:
        current = stack.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        for action in current.actions():
            if action.isSeparator():
                continue
            sub = action.menu()
            if sub is not None:
                stack.append(sub)
            if not icons_enabled:
                if not action.icon().isNull() and getattr(
                        action, "_oj_menu_icon", False):
                    action.setIcon(QIcon())
                    action._oj_menu_icon = False
                continue
            # アイコンは既定文字で決める（文字を変えても
            # アイコンが変わらない）
            kind_icon = icon_kind_for(
                names.get(id(action)), _original_text(action))
            if kind_icon:
                action.setIcon(make_icon(kind_icon, dark))
                action._oj_menu_icon = True
