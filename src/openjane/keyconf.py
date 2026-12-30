"""keyconf.ini / mouse.dat — ショートカットとマウスジェスチャ。

keyconf.ini 書式:
    [Key]
    close_tab = Ctrl+W
    [Caption]
    close_tab = タブを閉じる
設定→操作→キーコンフィグで編集でき、保存で即反映される。
メニューの「ツール」→「keyconf.ini更新」でも現在の割り当てを書き出せる。

mouse.dat 書式（1行1件）:
    ←=prev_tab
    ↓→=close_tab
右ボタンドラッグの方向列（←→↑↓）をアクション名に対応付ける。
"""

from __future__ import annotations

import configparser
from dataclasses import dataclass
from pathlib import Path

# アクション名 → (既定キー, 既定キャプション)
# Jane Style のデフォルトショートカットに合わせる
DEFAULT_ACTIONS: dict[str, tuple[str, str]] = {
    "close_tab": ("Ctrl+W", "スレッドのタブを閉じる"),
    "restore_closed_tab": ("Ctrl+Shift+T", "直前に閉じたスレを戻す"),
    "check_new": ("Ctrl+R", "スレッドの新着チェック"),
    "jump_url": ("Ctrl+Return", "URLにジャンプ"),
    # 前のペイン/次のペインは廃止し、Jane式のペイン配置切替に置き換えた。
    # 旧 keyconf.ini / mouse.dat に next_pane 等が残っていても、
    # 読み込み時に未知のアクションとして無視される
    "pane_toggle_2_3": ("F4", "2⇔3ペイン切替"),
    "pane_right_switch": ("Shift+F4", "右側切替（スレ一覧⇔スレビュー）"),
    "pane_normal": ("", "ペイン配置: 3ペイン（通常）"),
    "pane_two": ("", "ペイン配置: 2ペイン（右側切替）"),
    "pane_columns3": ("", "ペイン配置: 縦3列"),
    "pane_review_only": ("", "ペイン配置: スレビューのみ"),
    "toggle_thread_list_dock_title": (
        "", "スレ一覧ドックのタイトルバーの表示・非表示"),
    "toggle_board_tabs_auto_hide": (
        "", "板タブ帯の自動非表示（ヘッダー上の線にホバーで表示）"),
    # 戻る/進む（back/forward）は専ブラでは使わないので廃止し、
    # スレを閉じる／直前に閉じたスレを戻すに置き換えた。
    # 旧 keyconf.ini に残っていても未知のアクションとして無視される
    "favorites_board": ("Shift+Ctrl+X", "お気に入りを板として開く"),
    "log_list": ("Shift+Ctrl+Y", "ログ一覧を開く"),
    "open_one_new": ("Shift+Ctrl+N", "新着のあるスレッドを一件開く"),
    "next_res": ("Ctrl+Down", "次のレス"),
    "prev_res": ("Ctrl+Up", "前のレス"),
    "toggle_viewer": ("Ctrl+I", "ビューアの表示・非表示"),
    "switch_media_viewer": ("", "画像／動画ビューアを切り替え"),
    "show_image_viewer": ("", "画像ビューアを表示"),
    "show_video_viewer": ("", "動画ビューアを表示"),
    "show_cache_viewer": ("", "画像キャッシュ履歴を表示"),
    "show_video_favorites": ("", "動画お気に入りを表示"),
    "show_auth_viewer": ("", "外部板認証（ちょっと見ビューワー）"),
    "toggle_video_favorite": ("", "この動画をお気に入りに入れる／外す"),
    "search_focus": ("Ctrl+F", "検索バーにフォーカス"),
    "next_tab": ("Ctrl+PgDown", "次のタブ"),
    "prev_tab": ("Ctrl+PgUp", "前のタブ"),
    "cascade": ("Shift+F5", "スレッドを重ねて表示"),
    "tile_h": ("Shift+F6", "スレッドを左右に並べて表示"),
    "tile_v": ("Shift+F7", "スレッドを上下に並べて表示"),
    "restore_windows": ("Ctrl+F5", "スレッドをすべて元のサイズに戻す"),
    "maximize_windows": ("Ctrl+F6", "スレッドをすべて最大化"),
    "detach_tab": ("", "タブを別ウィンドウで開く"),
    "split_h": ("", "左右に分割ビュー"),
    "split_v": ("", "上下に分割ビュー"),
    "unsplit": ("", "分割を解除"),
    "move_tab_other": ("", "タブを反対側のビューへ移動"),
    "detach_board_pane": ("", "板一覧を分離／結合"),
    "detach_list_pane": ("", "スレッド一覧を分離／結合"),
    "reattach_all": ("", "分離ウィンドウをすべて戻す"),
    "reset_window_layout": ("", "ウィンドウ・ペイン配置を初期設定に戻す"),
    "toggle_menubar": ("Alt+M", "メニューバーの表示・非表示"),
    "toggle_toolbar": ("", "ツールバーの表示・非表示"),
    "toggle_address": ("Alt+A", "アドレスバーの表示・非表示"),
    "toggle_vertical_bars": ("", "縦バーの表示・非表示"),
    "toggle_board_edge_hover": ("", "板一覧を左端ホバーで開閉"),
    "toggle_board_pin": ("", "板一覧を固定表示（ピン留め）"),
    "search_dialog": ("Ctrl+Shift+F", "ログ検索"),
    "find_next": ("F3", "スレッド内検索（次）"),
    "find_prev": ("Shift+F3", "スレッド内検索（前）"),
    "reload": ("F5", "再読込"),
    "write": ("", "書き込む"),
    "new_thread": ("", "新規スレッド"),
    "favorite": ("", "お気に入り追加"),
    "ng_add": ("", "NG追加"),
    "ng_manage": ("", "NG管理"),
    "external": ("", "外部板登録"),
    "board_info": ("", "板情報"),
    "board_reload": ("", "板一覧を再取得"),
    "list_reload": ("", "スレ一覧を更新"),
    "settings": ("", "設定"),
    "keyconf_update": ("", "keyconf.ini更新"),
    "about": ("", "バージョン情報"),
    "quit": ("Ctrl+Q", "終了"),
    "aa_list": ("Ctrl+Space", "AA入力支援"),
    # 以下は後から増えた主要操作（メニュー／右クリックにあるもの）。
    # 既定キー・既定ジェスチャは付けず未割り当てで追加するので、
    # 保存済み mouse.dat / keyconf.ini の割り当ては変わらない。
    # ジェスチャ編集画面（と keyconf.ini）で割り当てて使う
    "delete_log": ("", "ログを削除"),
    "clean_all_logs": ("", "datログを一括削除（まっさら化）"),
    "close_tab_unread": ("", "未読として閉じる"),
    "close_other_tabs": ("", "他のタブを全て閉じる"),
    "close_right_tabs": ("", "右側のタブを閉じる"),
    "close_duplicate_tabs": ("", "重複スレッドを閉じる"),
    "close_write_ng_tabs": ("", "書き込み不可（DAT落ち）のタブを閉じる"),
    "close_no_new_tabs": ("", "新着なしのタブを閉じる"),
    "close_board_tab": ("", "現在の板タブを閉じる"),
    "restore_closed_board_tab": ("", "閉じた板を開く"),
    "open_thread_new_tab": ("", "現在のスレを新しいタブで開く"),
    "open_selected_threads": ("", "選択したスレを全部タブで開く"),
    "open_thread_board": ("", "この板を開く"),
    "check_new_only": ("", "更新だけチェック"),
    "check_all_tabs_new": ("", "全タブの新着チェック"),
    "copy_thread_title": ("", "スレタイをコピー"),
    "copy_thread_url": ("", "スレURLをコピー"),
    "open_thread_browser": ("", "スレッドをブラウザで開く"),
    "toggle_tab_lock": ("", "タブをロック／解除"),
    "scroll_top": ("", "スレの一番上へ"),
    "scroll_bottom": ("", "スレの一番下へ（最新レスへ）"),
    "font_bigger": ("", "スレ欄フォントを大きく"),
    "font_smaller": ("", "スレ欄フォントを小さく"),
    "ng_add_word_selection": ("", "選択ワードでNGワード追加"),
    "ng_add_id_selection": ("", "選択IDでNGID追加"),
    "ng_add_name_selection": ("", "選択文字列でNGネーム追加"),
    "ng_add_be_selection": ("", "選択BEでNGBE追加"),
    "find_bar": ("", "スレ内検索バーの表示切替"),
    "list_search_bar": ("", "スレ一覧検索バーの表示切替"),
    "find_extract": ("", "検索語で抽出"),
    "find_extract_tree": ("", "検索語で抽出＋返信ツリー"),
    "ref_tree_off": ("", "返信ツリー表示を解除"),
    "popular_toggle": ("", "人気レスのみ抽出の切替"),
    "popular_threshold": ("", "人気レス閾値の設定（三段階）"),
    "popular_stage1": ("", "人気レス抽出: 1段階目以上"),
    "popular_stage2": ("", "人気レス抽出: 2段階目以上"),
    "popular_stage3": ("", "人気レス抽出: 3段階目以上"),
    "popular_stage_cycle": ("", "人気レス抽出の段階を送る"),
    "media_toggle": ("", "画像・動画レスのみ抽出の切替"),
    "link_toggle": ("", "リンクを含むレスのみ抽出の切替"),
    "res_mode_normal": ("", "レス表示: 通常表示"),
    "res_mode_outline": ("", "レス表示: アウトライン表示"),
    "res_mode_tree": ("", "レス表示: ツリー表示"),
    "multi_row_board_toggle": ("", "多段タブ（スレ一覧）の切替"),
    "multi_row_thread_toggle": ("", "多段タブ（スレ欄）の切替"),
    "tab_size_board": ("", "タブ固定幅・サイズの設定（スレ一覧）"),
    "tab_size_thread": ("", "タブ固定幅・サイズの設定（スレ欄）"),
    "unread_first_toggle": ("", "取得済み新着スレを上位に並べる切替"),
    "past_logs_toggle": ("", "スレ一覧に過去ログも表示する切替"),
    "list_sort_reset_toggle": ("", "スレ一覧の更新時に番号順へ並べ直す切替"),
    "past_log_list_new_tab": ("", "過去ログ一覧を新しいタブで開く"),
    "board_rebuild": ("", "ボードを再構成"),
    "theme_light": ("", "ライトテーマ"),
    "theme_dark": ("", "ダークテーマ"),
    "theme_blackboard": ("", "黒板テーマ"),
    "theme_toggle": ("", "テーマ切替（ライト→ダーク→黒板）"),
    "always_on_top_toggle": ("", "最前面に固定の切替"),
    "id_colors": ("", "ID色分けの設定"),
    "follow_latest_toggle": ("", "新着で最新レスへ移動の切替"),
    "auto_reload_toggle": ("", "オートリロードの切替"),
    "gesture_edit": ("", "マウスジェスチャ編集"),
    "drafts_reply": ("", "返信下書きを開く"),
    "drafts_thread": ("", "スレ立て下書きを開く"),
    "drafts_memo": ("", "メモ欄を開く"),
    "memo_panel_toggle": ("", "メモ欄（下書き）の表示切替"),
    "memo_window_toggle": ("", "メモ欄をウィンドウに切り離す／戻す"),
    "proofread_toggle": ("", "簡易校正（書き込み欄・下書き）"),
    "menu_customize": ("", "メニューカスタマイズ（設定）"),
    "command_edit": ("", "外部コマンドの編集（設定）"),
    "keyconf_edit": ("", "キーコンフィグの編集（設定）"),
    "menu_icons_toggle": ("", "メニューアイコンの表示切替"),
    "favorites_check": ("", "お気に入り巡回（更新チェック）"),
    "favorites_check_cancel": ("", "お気に入り巡回をキャンセル"),
    "open_next_new_favorite": ("", "新着のあるお気に入りを1件開く"),
    "next_thread_search": ("", "次スレ候補検索"),
    "open_next_thread": ("", "次スレ候補を開く"),
    "prev_thread_search": ("", "前スレ候補検索"),
    "open_prev_thread": ("", "前スレ候補を開く"),
    "past_fetch": ("", "前スレをたどって過去ログを取得"),
    "past_fetch_stop": ("", "過去ログ取得を停止"),
    # 書き込み欄・下書き／メモ欄の中だけで効く（メイン画面の
    # Shift+Enter＝検索の前へ等を奪わないよう全体には張らない）
    "post_submit": ("Shift+Return", "書き込み実行（書き込み欄・下書き）"),
    "open_selected_urls": ("", "選択したURLをすべて開く"),
    "open_selected_urls_browser": (
        "", "選択したURLをブラウザで開く"),
    "open_selected_images_spread": (
        "", "選択した画像を見開きで開く"),
    "delete_selected_image_cache": (
        "", "選択した画像のキャッシュを削除"),
    # Ctrl+A は標準通りスレ全体。入力欄・一覧ではそちらの
    # 全選択に譲る（select_all_thread_body_action 側で
    # フォーカス判定）。レス単位は右クリック
    # 「このレスを全部選択」（アクション名は互換のため据置）
    "select_all_thread": ("Ctrl+A", "スレ全体を全部選択"),
    "close_image_viewer": ("", "画像ビューアを閉じる"),
    "close_video_player": ("", "動画プレイヤーを閉じる"),
    "toggle_video_window": ("", "動画プレイヤーを別ウィンドウ／ドック切替"),
    "toggle_video_repeat": ("", "動画リピート再生の切替"),
    "toggle_video_volume_normalize": (
        "", "動画の音量差を均す切替（ボリュームノーマライズ）"),
    "video_ab_set_a": ("", "動画A-B区間: A点を設定"),
    "video_ab_set_b": ("", "動画A-B区間: B点を設定"),
    "video_ab_repeat_toggle": ("", "動画A-B区間リピートの切替"),
    "video_ab_clear": ("", "動画A-B区間を解除"),
    "video_gif_export": ("", "動画A-B区間をGIFに切り出し"),
    "video_stop": ("", "動画を停止（先頭に戻す）"),
    "save_session_now": ("", "現在の状態を保存（次回起動復元用）"),
    "config_backup_now": ("", "設定を今すぐバックアップ"),
    "config_backup_restore": ("", "設定バックアップから復元"),
    "profile_manage": ("", "プロファイルの管理"),
    "profile_create": ("", "新しいプロファイル"),
    "title_search": ("", "スレッドタイトル検索（外部サイト）"),
    "title_search_ff5ch": ("", "スレタイ検索: ff5ch（5ch）"),
    "title_search_eddi": ("", "スレタイ検索: エッヂの過去ログ"),
}

# 専ブラでは戻る/進むよりタブ移動・更新・閉じるが使うのでそちらを既定に
DEFAULT_GESTURES: dict[str, str] = {
    "←": "prev_tab",
    "→": "next_tab",
    "↑": "prev_res",
    "↓": "next_res",
    "↓→": "close_tab",
    "↓←": "restore_closed_tab",
    "↑↓": "check_new",
    "↓↑": "list_reload",
    "→↓": "next_res",
    "→↑": "prev_res",
}

# 旧既定。mouse.dat がどれかと完全一致する場合は未カスタマイズと
# みなして新しい既定へ移行する。V1 の back/forward は廃止済みで、
# V2 との差は ↓←（直前に閉じたスレを戻す）の追加だけなので、
# 編集画面で保存されたファイルでも移行してよい。
_OLD_DEFAULT_GESTURES_V1: dict[str, str] = {
    "←": "back",
    "→": "forward",
    "↑": "prev_tab",
    "↓": "next_tab",
    "↓→": "close_tab",
    "↑↓": "check_new",
    "→↓": "next_res",
    "→↑": "prev_res",
}
_OLD_DEFAULT_GESTURES_V2: dict[str, str] = {
    "←": "prev_tab",
    "→": "next_tab",
    "↑": "prev_res",
    "↓": "next_res",
    "↓→": "close_tab",
    "↑↓": "check_new",
    "↓↑": "list_reload",
    "→↓": "next_res",
    "→↑": "prev_res",
}
# カスタム済み mouse.dat に残る廃止アクションの移行先。
# 割り当てた方向列はそのまま、意味の近い現行アクションへ読み替える
_RETIRED_GESTURE_ACTIONS: dict[str, str] = {
    "back": "restore_closed_tab",
    "forward": "close_tab",
}


# 旧既定キャプション → 現行キャプション。keyconf.ini更新や
# 設定保存で旧既定のまま書き出された [Caption] が、新しい
# 既定名を上書きして素の「ブラウザで開く」に戻らないよう、
# 旧既定と完全一致する分だけ読み替えする（自分で付けた
# 別の名前はそのまま残す）
LEGACY_CAPTIONS: dict[str, dict[str, str]] = {
    "open_thread_browser": {
        "ブラウザで開く": "スレッドをブラウザで開く"},
}


def migrate_caption(name: str, caption: str) -> str:
    """旧既定キャプションなら現行名へ、それ以外はそのまま。"""
    return LEGACY_CAPTIONS.get(name, {}).get(caption, caption)


@dataclass
class KeyConf:
    keys: dict[str, str]
    captions: dict[str, str]

    @classmethod
    def load(cls, path: str | Path) -> "KeyConf":
        keys = {name: key for name, (key, _c) in DEFAULT_ACTIONS.items()}
        captions = {name: cap for name, (_k, cap) in DEFAULT_ACTIONS.items()}
        p = Path(path)
        if p.exists():
            # % 入りのキー／キャプションで補間エラーにしない。
            # 重複セクション／項目や Shift_JIS の手編集でも
            # 起動を止めず、後の行を効かせる
            parser = configparser.ConfigParser(
                interpolation=None, strict=False)
            parser.optionxform = str
            try:
                raw = p.read_bytes()
                try:
                    text = raw.decode("utf-8-sig")
                except UnicodeDecodeError:
                    text = raw.decode("cp932", errors="replace")
                parser.read_string(text)
            except (configparser.Error, OSError):
                return cls(keys, captions)
            if parser.has_section("Key"):
                for name, key in parser.items("Key"):
                    if name in keys:
                        keys[name] = key
            if parser.has_section("Caption"):
                for name, cap in parser.items("Caption"):
                    if name in captions and cap:
                        captions[name] = migrate_caption(name, cap)
        return cls(keys, captions)

    def save(self, path: str | Path) -> None:
        p = Path(path)
        if p.exists():
            # 手編集のコメント・未知項目を消さないよう、
            # 既存ファイルへ差分だけ反映する
            from .keyconfedit import KeyConfDocument
            doc = KeyConfDocument.from_bytes(p.read_bytes())
            doc.apply_keys(self.keys, self.captions)
            p.write_bytes(doc.to_bytes())
            return
        parser = configparser.ConfigParser(interpolation=None)
        parser.optionxform = str
        parser["Key"] = {name: self.keys[name]
                         for name in DEFAULT_ACTIONS}
        parser["Caption"] = {name: self.captions[name]
                             for name in DEFAULT_ACTIONS}
        with p.open("w", encoding="utf-8") as f:
            parser.write(f)


_GESTURE_HEADER = "// マウスジェスチャ: 方向列=アクション名（右ボタンドラッグ）"
# 編集画面で保存したファイルの目印。これがあれば旧既定と完全一致しても
# 意図的な割り当てとして移行しない。
_GESTURE_VERSION_LINE = "// gesture-defaults: 3"


def load_gestures(path: str | Path) -> dict[str, str]:
    p = Path(path)
    if not p.exists():
        return dict(DEFAULT_GESTURES)
    gestures: dict[str, str] = {}
    saved_by_editor = False
    for line in p.read_text(encoding="utf-8",
                            errors="replace").splitlines():
        line = line.strip()
        if line == _GESTURE_HEADER:
            saved_by_editor = True
            continue
        if not line or line.startswith("//") or "=" not in line:
            continue
        seq, _, action = line.partition("=")
        seq, action = seq.strip(), action.strip()
        if seq and (action in DEFAULT_ACTIONS
                    or action in _RETIRED_GESTURE_ACTIONS):
            gestures[seq] = action
    # 編集画面で全部削除して保存した場合は空のまま（既定を復活させない）。
    # ヘッダーのない壊れた/旧形式ファイルだけ既定にフォールバックする。
    if gestures in (_OLD_DEFAULT_GESTURES_V1, _OLD_DEFAULT_GESTURES_V2):
        # 旧既定のまま保存されていただけなら新既定へ移行して書き戻す。
        # 書き戻しに失敗しても今回の起動では新既定を使う。
        migrated = dict(DEFAULT_GESTURES)
        try:
            save_gestures(p, migrated)
        except OSError:
            pass
        return migrated
    if gestures or saved_by_editor:
        # カスタム済みは方向列を尊重し、廃止アクションだけ読み替える
        return {seq: _RETIRED_GESTURE_ACTIONS.get(action, action)
                for seq, action in gestures.items()}
    return dict(DEFAULT_GESTURES)


def save_gestures(path: str | Path, gestures: dict[str, str]) -> None:
    lines = [_GESTURE_HEADER, _GESTURE_VERSION_LINE]
    lines += [f"{seq}={action}" for seq, action in gestures.items()]
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def gesture_sequence(points: list[tuple[int, int]],
                     threshold: int = 24) -> str:
    """ドラッグ軌跡から方向列（←→↑↓）を作る。"""
    if len(points) < 2:
        return ""
    seq: list[str] = []
    anchor_x, anchor_y = points[0]
    for x, y in points[1:]:
        dx, dy = x - anchor_x, y - anchor_y
        if abs(dx) < threshold and abs(dy) < threshold:
            continue
        if abs(dx) >= abs(dy):
            direction = "→" if dx > 0 else "←"
        else:
            direction = "↓" if dy > 0 else "↑"
        if not seq or seq[-1] != direction:
            seq.append(direction)
        anchor_x, anchor_y = x, y
    return "".join(seq)
