"""メニュー・ツールバー・アクション構築（MainWindowミックスイン）。"""

from __future__ import annotations


from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QComboBox, QLineEdit, QMessageBox, QToolBar

from .version import VERSION_LABEL
from .keyconf import KeyConf, load_gestures
from .model import Thread



class MenuMixin:

    # --- アクション・メニュー・ツールバー ---
    def _build_actions(self) -> None:
        """keyconf.ini の割り当てで全アクションを作る。"""
        self.keyconf = KeyConf.load(self.config_dir / "keyconf.ini")
        self.gestures = load_gestures(self.config_dir / "mouse.dat")
        handlers = {
            "close_tab": self.close_tab_action,
            "check_new": self.check_new_action,
            "jump_url": self.jump_url_dialog,
            "pane_toggle_2_3": self.toggle_pane_2_3,
            "pane_right_switch": self.switch_pane_right_side,
            "pane_normal": lambda: self.set_pane_layout("normal"),
            "pane_two": lambda: self.set_pane_layout("two_pane"),
            "pane_columns3": lambda: self.set_pane_layout("columns3"),
            "pane_review_only": lambda: self.set_pane_layout(
                "review_only"),
            "toggle_thread_list_dock_title":
                self.toggle_thread_list_dock_title,
            "toggle_board_tabs_auto_hide":
                self.toggle_board_tabs_auto_hide,
            "restore_closed_tab": self.restore_closed_tab,
            "favorites_board": self.open_favorites_board,
            "favorites_check": self.check_favorites_action,
            "favorites_check_cancel":
                self.cancel_favorites_check_action,
            "open_next_new_favorite":
                self.open_next_new_favorite_action,
            # triggered(bool) の bool を対象スレとして受け取らない
            "next_thread_search": lambda:
                self.next_thread_search_action(),
            "open_next_thread": lambda:
                self.open_next_thread_action(),
            "prev_thread_search": lambda:
                self.prev_thread_search_action(),
            "open_prev_thread": lambda:
                self.open_prev_thread_action(),
            "past_fetch": lambda: self.past_fetch_action(),
            "past_fetch_stop": lambda:
                self.past_fetch_stop_action(),
            "log_list": self.open_log_list,
            "open_one_new": self.open_one_new,
            "next_res": lambda: self.scroll_res(1),
            "prev_res": lambda: self.scroll_res(-1),
            "toggle_viewer": self.toggle_viewer,
            "switch_media_viewer": lambda:
                self.switch_media_viewer_action(),
            "show_image_viewer": lambda:
                self.show_image_viewer_action(),
            "show_video_viewer": lambda:
                self.show_video_viewer_action(),
            "show_cache_viewer": lambda:
                self.show_cache_viewer_action(),
            "show_video_favorites": lambda:
                self.show_video_favorites_action(),
            "show_auth_viewer": lambda:
                self.show_auth_viewer_action(
                    notify_failure=True),
            "toggle_video_favorite": lambda:
                self.toggle_current_video_favorite_action(),
            "search_focus": self.toggle_search_bar,
            "next_tab": lambda: self.cycle_tab(1),
            "prev_tab": lambda: self.cycle_tab(-1),
            "cascade": lambda: self.arrange_windows("cascade"),
            "tile_h": lambda: self.arrange_windows("tile_h"),
            "tile_v": lambda: self.arrange_windows("tile_v"),
            "restore_windows": lambda: self.arrange_windows("restore"),
            "maximize_windows": lambda: self.arrange_windows("maximize"),
            "detach_tab": self.detach_tab,
            "split_h": lambda: self.split_view(Qt.Orientation.Horizontal),
            "split_v": lambda: self.split_view(Qt.Orientation.Vertical),
            # triggered(bool) を位置引数で受けないよう lambda 経由
            "unsplit": lambda: self.unsplit_view(),
            # triggered(bool) の bool を view として受け取らない
            "move_tab_other": lambda: self.move_tab_other(),
            "detach_board_pane": lambda: self.toggle_detach_pane(
                self.board_dock),
            "detach_list_pane": lambda: self.toggle_detach_pane(
                self.list_dock),
            "reattach_all": self.reattach_all,
            "reset_window_layout": lambda: self.reset_window_layout_action(),
            "toggle_menubar": lambda:
                self.toggle_horizontal_bar("menubar"),
            "toggle_toolbar": lambda:
                self.toggle_horizontal_bar("toolbar"),
            "toggle_address": lambda:
                self.toggle_horizontal_bar("address"),
            "toggle_vertical_bars": lambda:
                self.toggle_vertical_bars_action(),
            "toggle_board_edge_hover": lambda:
                self.toggle_board_edge_hover_action(),
            "toggle_board_pin": lambda:
                self.toggle_board_pin_action(),
            # triggered(bool) の bool を query として受け取らない
            "search_dialog": lambda: self.open_search_dialog(),
            "find_next": lambda: self.find_in_thread(True),
            "find_prev": lambda: self.find_in_thread(False),
            "reload": self.check_new_action,
            "write": lambda: self.open_write_dialog(False),
            "new_thread": lambda: self.open_write_dialog(True),
            "favorite": self.add_favorite,
            "ng_add": self.add_ng,
            "ng_manage": self.manage_ng,
            "external": self.add_external_board,
            "board_info": self.show_board_info,
            "board_reload": self.reload_bbsmenu,
            "list_reload": self.reload_thread_list,
            "settings": self.open_settings,
            "keyconf_update": self.update_keyconf,
            "about": self.show_about,
            "quit": self.close,
            "aa_list": lambda: None,  # 書き込み画面内で処理
            # 後から増えた主要操作。対象が無いときは各ハンドラが
            # ステータスバーに理由を出す（無言の無反応にしない）
            "delete_log": self.delete_log_action,
            "clean_all_logs": self.clean_all_logs_action,
            "close_tab_unread": self.close_tab_unread_action,
            "close_other_tabs": self.close_other_tabs_action,
            "close_right_tabs": self.close_right_tabs_action,
            "close_duplicate_tabs": self.close_duplicate_tabs,
            "close_write_ng_tabs": self.close_write_ng_tabs,
            "close_no_new_tabs": self.close_no_new_tabs,
            "close_board_tab": self.close_board_tab_action,
            # triggered(bool) を受けないよう lambda 経由
            "restore_closed_board_tab": lambda:
                self.restore_closed_board_tab(),
            "open_thread_new_tab": self.open_thread_new_tab_action,
            "open_selected_threads":
                self.open_selected_threads_action,
            "open_thread_board": self.open_thread_board_action,
            "check_new_only": self.check_new_only_action,
            "check_all_tabs_new": self.check_all_tabs_new_action,
            "copy_thread_title": self.copy_thread_title_action,
            "copy_thread_url": self.copy_thread_url_action,
            "open_thread_browser": self.open_thread_browser_action,
            "toggle_tab_lock": self.toggle_tab_lock_action,
            "scroll_top": self.scroll_top_action,
            "scroll_bottom": self.scroll_bottom_action,
            "font_bigger": self.font_bigger_action,
            "font_smaller": self.font_smaller_action,
            "ng_add_word_selection":
                self.ng_add_word_selection_action,
            "ng_add_id_selection": self.ng_add_id_selection_action,
            "ng_add_name_selection":
                self.ng_add_name_selection_action,
            "ng_add_be_selection": self.ng_add_be_selection_action,
            "find_bar": self.toggle_find_bar,
            "list_search_bar": self.toggle_list_search_bar_action,
            "find_extract": lambda:
                self.toggle_find_extract_from_menu("extract"),
            "find_extract_tree": lambda:
                self.toggle_find_extract_from_menu("extract_tree"),
            "ref_tree_off": self.ref_tree_off_action,
            "popular_toggle": self.toggle_popular_action,
            "popular_stage1": lambda: self.set_popular_stage(1),
            "popular_stage2": lambda: self.set_popular_stage(2),
            "popular_stage3": lambda: self.set_popular_stage(3),
            "popular_stage_cycle": self.cycle_popular_stage,
            "media_toggle": self.toggle_media_action,
            "link_toggle": self.toggle_link_action,
            "popular_threshold": self.set_popular_threshold,
            "res_mode_normal": lambda: self.set_res_view_mode("normal"),
            "res_mode_outline": lambda:
                self.set_res_view_mode("outline"),
            "res_mode_tree": lambda: self.set_res_view_mode("tree"),
            "multi_row_board_toggle": lambda: self.set_multi_row_tabs(
                not self.settings.multi_row_board_tabs, "board"),
            "multi_row_thread_toggle": lambda: self.set_multi_row_tabs(
                not self.settings.multi_row_thread_tabs, "thread"),
            "tab_size_board": lambda: self.set_tab_size("board"),
            "tab_size_thread": lambda: self.set_tab_size("thread"),
            "unread_first_toggle": lambda:
                self.set_unread_first(not self.settings.unread_first),
            "past_logs_toggle": lambda:
                self.toggle_past_logs_action(),
            "list_sort_reset_toggle": lambda:
                self.cycle_list_sort_on_reload(),
            "past_log_list_new_tab": lambda:
                self.open_past_log_list_new_tab(),
            "board_rebuild": lambda: self.rebuild_board_action(),
            "theme_light": lambda: self.set_theme_action("light"),
            "theme_dark": lambda: self.set_theme_action("dark"),
            "theme_blackboard":
                lambda: self.set_theme_action("blackboard"),
            "theme_toggle": self.toggle_theme_action,
            "always_on_top_toggle": self.toggle_always_on_top_action,
            "id_colors": self.set_id_colors,
            "follow_latest_toggle": self.toggle_follow_latest,
            "auto_reload_toggle": self.toggle_auto_reload,
            "gesture_edit": self.edit_gestures,
            "drafts_reply": lambda: self.open_drafts("reply"),
            "drafts_thread": lambda: self.open_drafts("thread"),
            "drafts_memo": lambda: self.open_drafts("memo"),
            # triggered(bool) の bool を受け取らない
            "memo_panel_toggle": lambda: self.toggle_memo_panel(),
            "memo_window_toggle": lambda: self.toggle_memo_window(),
            # triggered(bool) の bool を受け取らない
            "proofread_toggle": lambda: self.toggle_proofread(),
            "menu_customize": lambda: self.open_settings(),
            "command_edit": lambda: self.open_settings(
                page=("機能", "外部コマンド")),
            "keyconf_edit": lambda: self.open_settings(
                page=("機能", "キーコンフィグ")),
            "menu_icons_toggle": lambda: self.toggle_menu_icons(),
            "post_submit": self.post_submit_action,
            "open_selected_urls":
                self.open_selected_urls_action,
            "open_selected_urls_browser":
                self.open_selected_urls_in_browser_action,
            "open_selected_images_spread":
                self.open_selected_images_spread_action,
            "delete_selected_image_cache":
                self.delete_selected_image_cache_action,
            "select_all_thread":
                self.select_all_thread_body_action,
            "close_image_viewer": self.close_image_viewer_action,
            "close_video_player": self.close_video_player_action,
            # triggered(bool) の bool を受け取らない
            "toggle_video_window":
                lambda: self.toggle_video_window_action(),
            # triggered(bool) の bool を受け取らない
            "toggle_video_repeat":
                lambda: self.toggle_video_repeat_action(),
            # triggered(bool) の bool を受け取らない
            "toggle_video_volume_normalize":
                lambda: self.toggle_video_volume_normalize_action(),
            "video_ab_set_a": self.video_ab_set_a_action,
            "video_ab_set_b": self.video_ab_set_b_action,
            "video_ab_repeat_toggle":
                self.video_ab_repeat_toggle_action,
            "video_ab_clear": self.video_ab_clear_action,
            "video_gif_export": self.video_gif_export_action,
            "video_stop": self.video_stop_action,
            "save_session_now": self.save_session_now_action,
            "config_backup_now": self.config_backup_now_action,
            "config_backup_restore":
                self.config_backup_restore_action,
            "profile_manage": self.manage_profiles_action,
            "profile_create": self.create_profile_action,
            # triggered(bool) を provider として受け取らない
            "title_search": lambda: self.title_search_action(),
            "title_search_ff5ch": lambda:
                self.title_search_action("ff5ch"),
            "title_search_eddi": lambda:
                self.title_search_action("eddi"),
        }
        self.actions: dict[str, QAction] = {}
        for name, handler in handlers.items():
            action = QAction(self.keyconf.captions[name], self)
            # triggered(bool) の bool を無引数ハンドラへ渡さない
            # （渡ると TypeError で無反応になる経路を断つ。
            # 全ハンドラは無引数で受ける前提）
            action.triggered.connect(
                lambda _checked=False, h=handler: h())
            self.actions[name] = action
            self.addAction(action)  # ウィンドウ全体で効かせる
        self.apply_keyconf(self.keyconf)

    def apply_keyconf(self, keyconf) -> None:
        """キー割り当て・キャプションを実行中アクションへ即反映。

        設定画面の保存・Janeインポート後に使う。競合したキーは
        先に登録されたアクションだけに張る（両方張ると
        ambiguous でどちらも効かなくなるため）。
        """
        self.keyconf = keyconf
        used_keys: set[str] = set()
        for name, action in getattr(self, "actions", {}).items():
            caption = keyconf.captions.get(name)
            if caption:
                action.setText(caption)
            key = keyconf.keys.get(name, "")
            # post_submit は書き込み欄・下書きの中だけで効かせる。
            # 全体に張ると検索バーの Shift+Enter（前へ）を奪う
            from .keyconfedit import normalize_key
            normalized = normalize_key(key).lower()
            if key and name != "post_submit" \
                    and normalized not in used_keys:
                action.setShortcut(key)
                used_keys.add(normalized)
            else:
                action.setShortcut("")
        # 開いている書き込み画面・メモ欄の投稿キー／AAキーも
        # 追随させる（旧キーで投稿できてしまわないように）
        refresh_write = getattr(
            self, "refresh_open_write_dialogs", None)
        if refresh_write is not None:
            refresh_write()
        editor = getattr(self, "memo_editor", None)
        shortcut = getattr(editor, "_post_shortcut", None)
        if shortcut is not None:
            from .postshortcut import resolve_post_key
            shortcut.set_key(resolve_post_key(self))

    def save_keyconf_result(self, result) -> str:
        """設定画面のキーコンフィグ編集を保存して即反映する。

        未編集（None）なら何もしない。保存できたら
        ショートカットへ当て、失敗したら旧割り当てのまま
        理由文字列を返す。
        """
        if result is None:
            return ""
        data, keys, captions = result
        try:
            from .paths import atomic_write_bytes
            atomic_write_bytes(
                self.config_dir / "keyconf.ini", data)
        except OSError as e:
            return (f"keyconf.ini を保存できませんでした: {e}"
                    "（キー割り当ての編集は反映されません）")
        self.apply_keyconf(KeyConf(keys, captions))
        return ""

    def update_keyconf(self) -> None:
        """ツール→keyconf.ini更新: 現在の割り当てを書き出す。"""
        self.keyconf.save(self.config_dir / "keyconf.ini")
        self.statusBar().showMessage(
            "keyconf.ini を書き出しました"
            "（編集は設定→操作→キーコンフィグで即反映）")

    def run_action(self, name: str) -> None:
        action = self.actions.get(name)
        if action is None:
            self.statusBar().showMessage(
                f"アクション {name} は未対応です")
            return
        try:
            action.trigger()
        except Exception as e:  # noqa: BLE001 - 無反応にしない
            from .crashlog import append_current_exception
            append_current_exception(
                getattr(self, "log_dir", None))
            self.statusBar().showMessage(
                f"アクション {name} を実行できませんでした: {e}"
                "（詳細はログフォルダの crash.log）")

    def _build_menus(self) -> None:
        """JaneXeno式メニュー: 板覧/スレ覧/スレ/お気に入り/検索/更新/
        表示/ツール/窓/ヘルプ"""
        from PySide6.QtWidgets import QMenuBar
        self.menu_bar = QMenuBar(self)
        menu_bar = self.menu_bar
        a = self.actions

        board_menu = menu_bar.addMenu("板覧(&B)")
        board_menu.addAction(a["board_reload"])
        board_menu.addAction(a["external"])
        board_menu.addAction(a["board_info"])
        board_menu.addAction(a["board_rebuild"])
        board_menu.addSeparator()
        board_menu.addAction(a["quit"])

        list_menu = menu_bar.addMenu("スレ覧(&L)")
        # ジェスチャ ↓↑ / keyconf と同じ list_reload アクション。
        # 更新だけでは2ペインの右側を一覧へ寄せない
        # （reload_thread_list 側で担保。スレ欄は閉じない）
        list_menu.addAction(a["list_reload"])
        list_menu.addSeparator()
        list_menu.addAction(a["new_thread"])
        list_menu.addAction(a["favorites_board"])
        list_menu.addAction(a["log_list"])
        list_menu.addAction(a["past_log_list_new_tab"])
        list_menu.addAction(a["board_rebuild"])
        self.past_logs_action = a["past_logs_toggle"]
        self.past_logs_action.setCheckable(True)
        self.past_logs_action.setChecked(
            getattr(self.settings, "show_past_logs_in_list", False)
            is True)
        list_menu.addAction(self.past_logs_action)
        list_menu.addAction(a["list_sort_reset_toggle"])
        list_menu.addAction(a["open_one_new"])
        list_menu.addSeparator()
        list_menu.addAction(a["restore_closed_board_tab"])

        thread_menu = menu_bar.addMenu("スレ(&T)")
        thread_menu.addAction(a["write"])
        thread_menu.addAction(a["drafts_reply"])
        thread_menu.addAction(a["drafts_thread"])
        thread_menu.addAction(a["drafts_memo"])
        thread_menu.addAction(a["memo_panel_toggle"])
        thread_menu.addAction(a["memo_window_toggle"])
        self.proofread_action = a["proofread_toggle"]
        self.proofread_action.setCheckable(True)
        self.proofread_action.setChecked(
            getattr(self.settings, "proofread_enabled", True)
            is not False)
        thread_menu.addAction(self.proofread_action)
        thread_menu.addAction(a["check_new"])
        thread_menu.addAction(a["select_all_thread"])
        thread_menu.addAction(a["open_selected_urls"])
        thread_menu.addAction(a["open_selected_urls_browser"])
        thread_menu.addAction(a["open_selected_images_spread"])
        thread_menu.addAction(a["delete_selected_image_cache"])
        thread_menu.addSeparator()
        thread_menu.addAction(a["next_thread_search"])
        thread_menu.addAction(a["open_next_thread"])
        thread_menu.addAction(a["prev_thread_search"])
        thread_menu.addAction(a["open_prev_thread"])
        thread_menu.addAction(a["past_fetch"])
        self.past_fetch_stop_action_item = a["past_fetch_stop"]
        self.past_fetch_stop_action_item.setEnabled(False)
        thread_menu.addAction(self.past_fetch_stop_action_item)
        thread_menu.addSeparator()
        thread_menu.addAction(a["close_tab"])
        thread_menu.addAction(a["close_write_ng_tabs"])
        thread_menu.addAction(a["close_no_new_tabs"])
        thread_menu.addAction(a["restore_closed_tab"])
        thread_menu.addAction(a["detach_tab"])
        thread_menu.addSeparator()
        thread_menu.addAction(a["next_res"])
        thread_menu.addAction(a["prev_res"])

        fav_menu = menu_bar.addMenu("お気に入り(&F)")
        fav_menu.addAction(a["favorite"])
        fav_menu.addAction(a["favorites_board"])
        fav_menu.addSeparator()
        fav_menu.addAction(a["favorites_check"])
        fav_menu.addAction(a["favorites_check_cancel"])
        fav_menu.addAction(a["open_next_new_favorite"])
        # 巡回中かどうかで有効／無効を合わせる
        sync = getattr(self, "_fav_patrol_sync_actions", None)
        if sync is not None:
            sync()

        search_menu = menu_bar.addMenu("検索(&S)")
        search_menu.addAction(a["search_dialog"])
        search_menu.addAction(a["search_focus"])
        search_menu.addAction(
            "検索語で抽出",
            lambda: self.toggle_find_extract_from_menu("extract"))
        search_menu.addAction(
            "検索語で抽出＋返信ツリー",
            lambda: self.toggle_find_extract_from_menu(
                "extract_tree"))
        search_menu.addAction(a["jump_url"])
        search_menu.addSeparator()
        search_menu.addAction(a["title_search"])
        search_menu.addAction(a["title_search_ff5ch"])
        search_menu.addAction(a["title_search_eddi"])

        update_menu = menu_bar.addMenu("更新(&U)")
        update_menu.addAction(a["check_new"])
        # triggered(bool) の bool を thread として受け取らない
        # （直接接続だと thread=False で AttributeError になる）
        update_menu.addAction(
            "更新だけチェック", lambda: self.check_new_only())
        update_menu.addAction(a["list_reload"])
        update_menu.addAction(a["favorites_check"])
        self.follow_latest_action = update_menu.addAction(
            "新着があったら最新レスへ移動",
            self.toggle_follow_latest)
        self.follow_latest_action.setCheckable(True)
        self.follow_latest_action.setChecked(
            self.settings.follow_latest_on_update is True)
        self.auto_reload_action = update_menu.addAction(
            "オートリロード", self.toggle_auto_reload)
        self.auto_reload_action.setCheckable(True)
        self.auto_reload_action.setChecked(self.settings.auto_reload)
        interval_menu = update_menu.addMenu("オートリロード間隔")
        for seconds in (10, 15, 30, 60, 120):
            interval_menu.addAction(
                f"{seconds}秒",
                lambda _checked=False, s=seconds: self.set_auto_reload_interval(s))
        update_menu.addAction(a["board_reload"])

        view_menu = menu_bar.addMenu("表示(&V)")
        self.view_menu = view_menu
        view_menu.addAction(a["toggle_viewer"])
        view_menu.addAction(a["switch_media_viewer"])
        view_menu.addAction(a["show_image_viewer"])
        view_menu.addAction(a["show_video_viewer"])
        view_menu.addAction(a["show_cache_viewer"])
        view_menu.addAction(a["show_video_favorites"])
        view_menu.addAction(a["toggle_video_favorite"])
        view_menu.addAction(a["toggle_video_window"])
        self.video_repeat_action = a["toggle_video_repeat"]
        self.video_repeat_action.setCheckable(True)
        self.video_repeat_action.setChecked(
            self.settings.video_repeat is True)
        view_menu.addAction(self.video_repeat_action)
        self.video_volume_normalize_action = \
            a["toggle_video_volume_normalize"]
        self.video_volume_normalize_action.setCheckable(True)
        self.video_volume_normalize_action.setChecked(
            getattr(self.settings, "video_volume_normalize", False)
            is True)
        view_menu.addAction(self.video_volume_normalize_action)
        self.memo_panel_action = a["memo_panel_toggle"]
        self.memo_panel_action.setCheckable(True)
        self.memo_panel_action.setChecked(False)
        view_menu.addAction(self.memo_panel_action)
        # ペイン配置（Jane式）: プリセット選択＋2⇔3切替・右側切替
        from .pane_layout import PANE_LAYOUTS
        pane_menu = view_menu.addMenu("ペイン配置")
        self.pane_layout_actions = {}
        for layout, action_name in (
                ("normal", "pane_normal"), ("two_pane", "pane_two"),
                ("columns3", "pane_columns3"),
                ("review_only", "pane_review_only")):
            act = a[action_name]
            act.setText(PANE_LAYOUTS[layout])
            act.setCheckable(True)
            act.setChecked(self.settings.pane_layout == layout)
            pane_menu.addAction(act)
            self.pane_layout_actions[layout] = act
        pane_menu.addSeparator()
        pane_menu.addAction(a["pane_toggle_2_3"])
        pane_menu.addAction(a["pane_right_switch"])
        # スレ一覧ドックのタイトルバー（最大化・分離・閉じる
        # ボタンの帯）。隠すとその分一覧が広がる。チェックは
        # 設定値と同期する（分離中だけ一時的に出る）
        self.thread_list_dock_title_action = \
            a["toggle_thread_list_dock_title"]
        self.thread_list_dock_title_action.setCheckable(True)
        self.thread_list_dock_title_action.setChecked(
            getattr(self.settings,
                    "thread_list_dock_title_visible", True)
            is not False)
        pane_menu.addAction(self.thread_list_dock_title_action)
        self.board_tabs_auto_hide_action = \
            a["toggle_board_tabs_auto_hide"]
        self.board_tabs_auto_hide_action.setCheckable(True)
        self.board_tabs_auto_hide_action.setChecked(
            getattr(self.settings, "board_tabs_auto_hide", False)
            is True)
        pane_menu.addAction(self.board_tabs_auto_hide_action)
        pane_menu.addSeparator()
        pane_menu.addAction(a["reset_window_layout"])
        view_menu.addSeparator()
        for name in ("split_h", "split_v", "unsplit", "move_tab_other",
                     "detach_board_pane", "detach_list_pane",
                     "reattach_all"):
            view_menu.addAction(a[name])
        view_menu.addSeparator()
        for name in ("toggle_menubar", "toggle_toolbar",
                     "toggle_address"):
            view_menu.addAction(a[name])
        self.vertical_bars_action = a["toggle_vertical_bars"]
        self.vertical_bars_action.setCheckable(True)
        self.vertical_bars_action.setChecked(
            getattr(self.settings, "vertical_bars_enabled", False)
            is True)
        view_menu.addAction(self.vertical_bars_action)
        self.board_edge_hover_action = \
            a["toggle_board_edge_hover"]
        self.board_edge_hover_action.setCheckable(True)
        self.board_edge_hover_action.setChecked(
            getattr(self.settings, "board_list_edge_hover", True)
            is not False)
        view_menu.addAction(self.board_edge_hover_action)
        self.board_pin_action = a["toggle_board_pin"]
        self.board_pin_action.setCheckable(True)
        self.board_pin_action.setChecked(
            getattr(self.settings, "board_list_pinned", False)
            is True)
        view_menu.addAction(self.board_pin_action)
        res_mode_menu = view_menu.addMenu("レス表示")
        self.res_mode_actions = {}
        for mode, label in (("normal", "通常表示"),
                            ("outline", "アウトライン表示（返信インデント）"),
                            ("tree", "ツリー表示（返信関係・折りたたみ）")):
            act = QAction(label, self)
            act.setCheckable(True)
            act.setChecked(self.settings.res_view_mode == mode)
            act.triggered.connect(
                lambda _c=False, m=mode: self.set_res_view_mode(m))
            res_mode_menu.addAction(act)
            self.res_mode_actions[mode] = act
        self.multi_row_board_action = QAction("多段タブ（スレ一覧）", self)
        self.multi_row_board_action.setCheckable(True)
        self.multi_row_board_action.setChecked(
            self.settings.multi_row_board_tabs)
        self.multi_row_board_action.triggered.connect(
            lambda on: self.set_multi_row_tabs(on, "board"))
        view_menu.addAction(self.multi_row_board_action)
        self.multi_row_thread_action = QAction("多段タブ（スレ欄）", self)
        self.multi_row_thread_action.setCheckable(True)
        self.multi_row_thread_action.setChecked(
            self.settings.multi_row_thread_tabs)
        self.multi_row_thread_action.triggered.connect(
            lambda on: self.set_multi_row_tabs(on, "thread"))
        view_menu.addAction(self.multi_row_thread_action)
        # タブサイズもスレ一覧／スレ欄で別設定（右クリックと同じ）。
        # 以前は表示メニューからだとスレ欄側しか変えられなかった
        tab_size_menu = view_menu.addMenu("タブ固定幅・サイズの設定")
        tab_size_menu.addAction(
            "スレ一覧タブ…", lambda: self.set_tab_size("board"))
        tab_size_menu.addAction(
            "スレ欄タブ…", lambda: self.set_tab_size("thread"))
        self.unread_first_action = QAction(
            "取得済み新着スレを上位に並べる", self)
        self.unread_first_action.setCheckable(True)
        self.unread_first_action.setChecked(self.settings.unread_first)
        self.unread_first_action.triggered.connect(
            lambda on: self.set_unread_first(on))
        view_menu.addAction(self.unread_first_action)
        self.popular_action = QAction("人気レスのみ抽出", self)
        self.popular_action.setCheckable(True)
        self.popular_action.triggered.connect(self.toggle_popular)
        view_menu.addAction(self.popular_action)
        # 三段階（被アンカー色分けと閾値共通）。選ぶとその段階
        # 以上で抽出をオンにする。チェック・閾値表示は
        # sync_popular_menu が実設定へ合わせる
        popular_stage_menu = view_menu.addMenu(
            "人気レス抽出の段階")
        self.popular_stage_actions = []
        for stage in (1, 2, 3):
            stage_action = QAction(
                f"{stage}段階目以上", self)
            stage_action.setCheckable(True)
            stage_action.triggered.connect(
                lambda _checked=False, s=stage:
                self.set_popular_stage(s))
            popular_stage_menu.addAction(stage_action)
            self.popular_stage_actions.append(stage_action)
        self.sync_popular_menu()
        view_menu.addAction("人気レス閾値の設定（三段階）…",
                            self.set_popular_threshold)
        self.media_action = QAction("画像・動画レスのみ抽出", self)
        self.media_action.setCheckable(True)
        self.media_action.triggered.connect(self.toggle_media)
        view_menu.addAction(self.media_action)
        self.link_action = QAction("リンクを含むレスのみ抽出", self)
        self.link_action.setCheckable(True)
        self.link_action.triggered.connect(self.toggle_link)
        view_menu.addAction(self.link_action)
        # 返信ツリーの解除は右クリックの起点レスが隠れていても
        # ここからできるようにする（リロードでも解除される）
        view_menu.addAction(a["ref_tree_off"])
        view_menu.addAction("ID色分けの設定…", self.set_id_colors)
        # 生の toggleViewAction だと、縦バー使用中（横非表示）
        # でも横のスレ一覧検索バーだけ出せて設定と食い違う。
        # keyconf／ジェスチャと同じアクション（縦使用中は
        # 縦検索欄へ寄せる経路）を使う。表示文字は従来の
        # 項目名のままにして MenuConfig のラベル指定も効かせる
        a["list_search_bar"].setText("スレ一覧検索バー")
        view_menu.addAction(a["list_search_bar"])
        find_act = QAction("スレ内検索バー (Ctrl+F)", self)
        find_act.triggered.connect(self.toggle_find_bar)
        view_menu.addAction(find_act)
        view_menu.addSeparator()
        light_act = QAction("ライトテーマ", self)
        # ジェスチャ／keyconf のテーマ切替と揃えて保存する
        # （apply_theme だけだと再起動で戻ってしまう）
        light_act.triggered.connect(
            lambda: self.set_theme_action("light"))
        dark_act = QAction("ダークテーマ", self)
        dark_act.triggered.connect(
            lambda: self.set_theme_action("dark"))
        blackboard_act = QAction("黒板テーマ", self)
        blackboard_act.triggered.connect(
            lambda: self.set_theme_action("blackboard"))
        view_menu.addAction(light_act)
        view_menu.addAction(dark_act)
        view_menu.addAction(blackboard_act)

        tool_menu = menu_bar.addMenu("ツール(&O)")
        tool_menu.addAction(a["show_auth_viewer"])
        tool_menu.addAction("マウスジェスチャ編集", self.edit_gestures)
        tool_menu.addAction(a["clean_all_logs"])
        backup_menu = tool_menu.addMenu("設定バックアップ")
        backup_menu.addAction(a["config_backup_now"])
        backup_menu.addAction(a["config_backup_restore"])
        backup_menu.addAction(
            "バックアップフォルダを開く",
            self.open_backup_folder_action)
        # プロファイル（設定・状態の分離）。表示直前に一覧を
        # 作り直すので、作成・名前変更がすぐ反映される
        self._profile_menu = tool_menu.addMenu("プロファイル")
        self._profile_menu.aboutToShow.connect(
            lambda: self.refresh_profile_menu(self._profile_menu))
        self.refresh_profile_menu(self._profile_menu)
        for name in ("ng_add", "ng_manage", "settings", "keyconf_update"):
            tool_menu.addAction(a[name])
        tool_menu.addAction(a["menu_customize"])
        self.menu_icons_action = a["menu_icons_toggle"]
        self.menu_icons_action.setCheckable(True)
        self.menu_icons_action.setChecked(
            getattr(self.settings, "menu_icons_enabled", True)
            is not False)
        tool_menu.addAction(self.menu_icons_action)
        # 外部コマンド（command.dat）。表示直前に再読込チェック
        # して作り直すので、ファイル編集が再起動なしで効く
        # （aboutToShow は QMenu の実在シグナル）
        self._command_menu = tool_menu.addMenu("外部コマンド")
        self._command_menu.aboutToShow.connect(
            self._refresh_command_menu)
        self._refresh_command_menu()

        window_menu = menu_bar.addMenu("窓(&W)")
        self.always_on_top_action = QAction("最前面に固定", self)
        self.always_on_top_action.setCheckable(True)
        self.always_on_top_action.triggered.connect(
            lambda checked: self.set_always_on_top(self, checked))
        window_menu.addAction(self.always_on_top_action)
        window_menu.addSeparator()
        for name in ("next_tab", "prev_tab", "cascade", "tile_h",
                     "tile_v", "restore_windows", "maximize_windows"):
            window_menu.addAction(a[name])
        window_menu.addSeparator()
        window_menu.addAction(a["reset_window_layout"])

        self.history_menu = menu_bar.addMenu("履歴")
        self._refresh_history_menu()

        help_menu = menu_bar.addMenu("ヘルプ(&H)")
        help_menu.addAction(a["about"])

        # MenuConfig.ini（表示／順序）とメニューアイコンを適用。
        # 履歴メニューは中身が動的なので対象外（アイコンも付けない）
        # 縦メニューのボタン列が開くメニュー（履歴含む全て）
        self._vertical_menus = [
            board_menu, list_menu, thread_menu, fav_menu,
            search_menu, update_menu, view_menu, tool_menu,
            window_menu, self.history_menu, help_menu]
        self._main_menus = {
            "main.board": board_menu, "main.list": list_menu,
            "main.thread": thread_menu, "main.favorite": fav_menu,
            "main.search": search_menu, "main.update": update_menu,
            "main.view": view_menu, "main.tool": tool_menu,
            "main.window": window_menu, "main.help": help_menu,
        }
        # 同じアクションを共有するメニューでも文字を
        # メニューごとに変えられるよう、表示直前に当て直す
        # （aboutToShow は QMenu の実在シグナル。スタブで確認）
        from functools import partial
        for kind, menu in self._main_menus.items():
            menu.aboutToShow.connect(
                partial(self._relabel_main_menu, kind, menu))
        self.reload_menu_config()

    # --- メニューカスタマイズ（MenuConfig.ini）・アイコン ---
    def _relabel_main_menu(self, kind: str, menu) -> None:
        from .menuui import relabel_menu
        config = getattr(self, "menu_config", None)
        if config is None:
            return
        relabel_menu(menu, kind, config,
                     action_names=self._menu_action_names())
    def _menu_action_names(self) -> dict:
        return {id(action): name
                for name, action in self.actions.items()}

    def reload_menu_config(self) -> None:
        """MenuConfig.ini を読み直してメインメニューへ即反映する。"""
        from .menuconfig import MenuConfig
        self.menu_config = MenuConfig.load(
            self.config_dir / "MenuConfig.ini")
        self.apply_menu_customization()

    def apply_toolbar_icon_size(self) -> None:
        """ツールバーのアイコンサイズと余白（高さ）を当てる。

        設定保存・テーマ切替・起動時復元の後（apply_menu_
        customization 経由）とツールバー構築直後に呼ぶ。
        アイコン非表示でも余白はサイズ設定どおり詰まる。
        """
        toolbar = getattr(self, "main_toolbar", None)
        if toolbar is None:
            return
        from PySide6.QtCore import QSize
        from .menuui import (sanitize_toolbar_icon_size,
                             toolbar_stylesheet)
        size = sanitize_toolbar_icon_size(
            getattr(self.settings, "toolbar_icon_size", 24))
        toolbar.setIconSize(QSize(size, size))
        # メニューアイコン非表示では共有QActionのアイコンも
        # 消えるため、ツールバーは文字表示へ切り替える
        # （空白ボタンにならないように）
        from PySide6.QtCore import Qt as _Qt
        toolbar.setToolButtonStyle(
            _Qt.ToolButtonStyle.ToolButtonIconOnly
            if getattr(self.settings, "menu_icons_enabled", True)
            is not False
            else _Qt.ToolButtonStyle.ToolButtonTextOnly)
        toolbar.setStyleSheet(toolbar_stylesheet(size))
        toolbar.updateGeometry()
        if toolbar.isFloating():
            toolbar.adjustSize()
        apply_vertical = getattr(
            self, "apply_vertical_icon_size", None)
        if apply_vertical is not None:
            apply_vertical()

    def apply_menu_customization(self) -> None:
        from .menuui import apply_to_menu
        self.apply_toolbar_icon_size()
        config = getattr(self, "menu_config", None)
        if config is None:
            from .menuconfig import MenuConfig
            config = self.menu_config = MenuConfig()
        icons = getattr(self.settings, "menu_icons_enabled", True) \
            is not False
        dark = getattr(self.settings, "theme", "light") != "light"
        names = self._menu_action_names()
        for kind, menu in getattr(self, "_main_menus", {}).items():
            apply_to_menu(menu, kind, config,
                          icons_enabled=icons, dark=dark,
                          action_names=names)
        action = getattr(self, "menu_icons_action", None)
        if action is not None and action.isChecked() != icons:
            action.setChecked(icons)

    def customize_context_menu(self, menu, kind: str) -> None:
        """右クリックメニュー表示直前に表示／順序／文字／アイコンを当てる。"""
        from .menuui import apply_to_menu
        config = getattr(self, "menu_config", None)
        if config is None:
            self.reload_menu_config()
            config = self.menu_config
        apply_to_menu(
            menu, kind, config,
            icons_enabled=getattr(
                self.settings, "menu_icons_enabled", True)
            is not False,
            dark=getattr(self.settings, "theme", "light") != "light",
            action_names=self._menu_action_names())

    def toggle_menu_icons(self) -> None:
        self.settings.menu_icons_enabled = not (
            getattr(self.settings, "menu_icons_enabled", True)
            is not False)
        self.apply_menu_customization()
        try:
            self.settings.save(self.config_dir / "config.json")
        except OSError as e:
            self.statusBar().showMessage(
                f"メニューアイコン設定を保存できませんでした: {e}")
            return
        self.statusBar().showMessage(
            "メニューアイコンを"
            + ("表示します" if self.settings.menu_icons_enabled
               else "表示しません"))

    def menu_catalog(self) -> dict:
        """設定画面のメニュー編集用カタログ。

        メインメニューは実際の項目（アクション名優先、無ければ
        ラベル）、右クリックは代表項目リスト。現在の
        MenuConfig の並び・非表示を反映した順で返す。
        """
        from .menuconfig import (CONTEXT_CATALOG, MENU_KINDS,
                                 arrange, find_custom_label,
                                 label_candidates, plain_label,
                                 wanted_variants)
        config = getattr(self, "menu_config", None)
        catalog = {}
        names = self._menu_action_names()
        for kind in MENU_KINDS:
            menu = getattr(self, "_main_menus", {}).get(kind)
            if menu is not None:
                original = list(getattr(
                    menu, "_oj_menu_original", list(menu.actions())))
                # 初回適用後に足された項目（ペイン表示トグル等）
                # もカタログに出す（再適用前でも漏らさない）
                known = {id(a) for a in original}
                extras = [a for a in menu.actions()
                          if id(a) not in known]
                original = extras + original
                items = []
                for action in original:
                    if action.isSeparator():
                        continue
                    # 既定文字は控えた元の文字（表示文字を
                    # 変えた後でも設定画面では既定が見える）
                    original_text = getattr(
                        action, "_oj_original_text", None) \
                        or action.text()
                    item_id = names.get(id(action)) or \
                        label_candidates(original_text, kind)[0]
                    label = plain_label(original_text)
                    if item_id not in [i for i, _l in items]:
                        items.append((item_id, label))
            else:
                items = [(label, label) for label in
                         dict.fromkeys(CONTEXT_CATALOG.get(kind, []))]
            default_index = {item_id: i for i, (item_id, _l)
                             in enumerate(items)}
            if config is not None:
                # 手編集のラベル別名（アクション名でなく表示名）
                # で隠した項目も「非表示」として見せる
                hidden = {variant
                          for entry in (config.hidden.get(kind)
                                        or [])
                          for variant in wanted_variants(
                              entry, kind)}
                hidden |= {item_id for item_id, label in items
                           if hidden.intersection(
                               label_candidates(label, kind))}
                # order の手編集がラベル別名でも効くよう、
                # 照合IDにラベル候補も含める（含めないと
                # カタログが既定順のまま出て、設定保存で
                # ラベル指定の順序が黙って消える）
                ordered = arrange(
                    items, kind,
                    type(config)(order=config.order),
                    lambda item, k=kind: [item[0]]
                    + label_candidates(item[1], k))
                items = ordered
                catalog[kind] = [
                    (item_id, label, item_id in hidden,
                     default_index[item_id],
                     (find_custom_label(
                         config, kind,
                         [item_id]
                         + label_candidates(label, kind))
                      or (None, ""))[1])
                    for item_id, label in items]
            else:
                catalog[kind] = [
                    (i, l, False, default_index[i], "")
                    for i, l in items]
        return catalog

    def _refresh_history_menu(self) -> None:
        self.history_menu.clear()
        for label, recent in (("最近閉じたスレ", self.recent_closed),
                              ("最近読んだスレ", self.recent_read),
                              ("最近書いたスレ", self.recent_wrote)):
            sub = self.history_menu.addMenu(label)
            if not recent.entries:
                sub.addAction("（なし）").setEnabled(False)
            for entry in recent.entries[:20]:
                action = QAction(entry.title or entry.dat_name, self)
                action.triggered.connect(
                    lambda _=False, e=entry:
                    self._open_thread_from_list(Thread(
                        board_url=e.board_url, dat_name=e.dat_name,
                        title=e.title)))
                sub.addAction(action)

    def _run_command(self, cmd) -> None:
        # 旧経路互換。現在は commandops の共通実行を通る
        self.run_external_command(
            cmd, self._command_context(
                text=self._current_selection_text()))

    def _build_toolbar(self) -> None:
        toolbar = QToolBar("ツールバー", self)
        toolbar.setObjectName("main_toolbar")
        toolbar.setMovable(True)
        toolbar.setFloatable(True)
        # 横バーは上下だけ。縦は専用の縦バーを使う
        toolbar.setAllowedAreas(
            Qt.ToolBarArea.TopToolBarArea
            | Qt.ToolBarArea.BottomToolBarArea)
        self.main_toolbar = toolbar
        self.addToolBar(toolbar)
        # mtoolbar.txt（1行1アクション名）でツールバー構成を変更できる
        names = ["check_new", "write", "new_thread", "favorite",
                 "ng_add", "external", "board_info", "settings"]
        mtoolbar = self.config_dir / "mtoolbar.txt"
        if mtoolbar.exists():
            listed = [line.strip() for line in
                      mtoolbar.read_text(encoding="utf-8",
                                         errors="replace").splitlines()
                      if line.strip() in self.actions]
            if listed:
                names = listed
        self.toolbar_action_names = list(names)
        for name in names:
            toolbar.addAction(self.actions[name])
        toolbar.addSeparator()
        self.search_edit = QComboBox(self)
        self.search_edit.setEditable(True)
        self.search_edit.addItems(self.search_history.items)
        self.search_edit.setCurrentText("")
        self.search_edit.lineEdit().setPlaceholderText("過去ログ検索（Enter）")
        self.search_edit.lineEdit().returnPressed.connect(self.do_search)
        toolbar.addWidget(self.search_edit)
        # アドレスバー（ツールバーの下段、移動・分離・非表示可能）
        address_bar = QToolBar("アドレスバー", self)
        address_bar.setObjectName("address_toolbar")
        address_bar.setMovable(True)
        address_bar.setFloatable(True)
        address_bar.setAllowedAreas(
            Qt.ToolBarArea.TopToolBarArea
            | Qt.ToolBarArea.BottomToolBarArea)
        self.address_toolbar = address_bar
        self.addToolBarBreak()
        self.addToolBar(address_bar)
        self.url_edit = QLineEdit(self)
        self.url_edit.setPlaceholderText(
            "アドレス（板／スレURL、Enterで開く。例: "
            "https://hayabusa9.5ch.io/news4vip/）")
        self.url_edit.returnPressed.connect(self.open_board_url)
        from PySide6.QtWidgets import QSizePolicy
        self.url_edit.setSizePolicy(QSizePolicy.Policy.Expanding,
                                    QSizePolicy.Policy.Fixed)
        address_bar.addWidget(self.url_edit)
        from PySide6.QtWidgets import QPushButton
        go_button = QPushButton("開く", self)
        go_button.setToolTip("アドレスバーのURLを開く（Enterでも可）")
        go_button.clicked.connect(self.open_board_url)
        address_bar.addWidget(go_button)
        self.apply_toolbar_icon_size()

    def show_about(self) -> None:
        QMessageBox.about(
            self, "OpenJane-Py",
            f"OpenJane-Py {VERSION_LABEL}\n"
            "α版です。挙動は今後変わることがあります。\n"
            "dat互換・3ペイン・スキン対応の現代版2ch/5chブラウザ\n"
            "Delphi製OpenJaneのPython置き換え\n\n"
            "Project Open Jane / Jane Style / Jane Xeno / 5ch とは無関係の"
            "非公式な再実装です。\n"
            "PySide6 / Qt を LGPLv3 で使用しています。"
            "詳細は THIRD_PARTY_NOTICES.md を参照してください。")

    def _auto_reload_submenu(self, menu) -> None:
        sub = menu.addMenu("オートリロード")
        action = sub.addAction("有効にする", self.toggle_auto_reload)
        action.setCheckable(True)
        action.setChecked(self.settings.auto_reload)
        sub.addSeparator()
        for seconds in (10, 15, 30, 60, 120):
            item = sub.addAction(
                f"{seconds}秒",
                lambda _checked=False, s=seconds: self.set_auto_reload_interval(s))
            item.setCheckable(True)
            item.setChecked(
                self.settings.auto_reload_interval == seconds)
