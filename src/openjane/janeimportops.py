"""Jane インポート後の再読込（MainWindow ミックスイン）。

設定画面で取り込んだ直後に、再起動なしでお気に入り・NG・
板一覧・置換・外部コマンド・スキンへ反映する。失敗した
部分は例外として呼び出し側へ返し、理由表示に使う。
"""

from __future__ import annotations

from .boardcfg import BoardCustomize
from .favorites import Favorites
from .ng import NGFilter
from .replace import Replacer
from .session import RecentList, TextList
from .susie import SusieLoader


class JaneImportOpsMixin:
    def apply_jane_import(self, result) -> None:
        config = self.config_dir
        self.favorites = Favorites.load(config / "favorites.json")
        ng_filter = NGFilter.load(config / "ng.json")
        ng_filter.transparent = self.settings.ng_transparent
        ng_filter.chain_enabled = \
            self.settings.ng_chain_enabled is not False
        ng_filter.chain_depth = self.settings.ng_chain_depth
        self.ng_filter = ng_filter
        self.replacer = Replacer.load(config / "ReplaceStr.txt")
        self.board_customize = BoardCustomize.load(
            config / "brdcustomize.ini")
        self.susie = SusieLoader(config / "Susie",
                                 config / "DeniedSPI.txt")
        self.name_history = TextList.load(config / "name.dat")
        self.mail_history = TextList.load(config / "mail.dat")
        self.search_history = TextList.load(
            config / "SearchHistory.txt")
        self.recent_closed = RecentList.load(
            config / "RecentlyClosed.dat")
        from .session import RecentBoardList
        self.recent_closed_boards = RecentBoardList.load(
            config / "RecentlyClosedBoards.dat")
        self.recent_read = RecentList.load(
            config / "RecentlyRead.dat")
        self.recent_wrote = RecentList.load(
            config / "RecentlyWrote.dat")
        # keyconf は即反映、mouse（ジェスチャ）は再起動で反映
        from .keyconf import KeyConf
        apply_keyconf = getattr(self, "apply_keyconf", None)
        if callable(apply_keyconf):
            apply_keyconf(KeyConf.load(config / "keyconf.ini"))
            # キャプションで上書きした分へメニューカスタマイズ
            # （表示文字等）を当て直す
            apply_menu = getattr(
                self, "apply_menu_customization", None)
            if callable(apply_menu):
                apply_menu()
        self.ensure_image_replacer(
            force=True, rerender_on_change=False)
        self.ensure_commands(force=True)
        self._load_board_cache()
        self.refresh_favorites_tree()
        self.reload_skin()
        self._refresh_thread_list_for_ng()
        self.statusBar().showMessage(
            "Janeからインポートしました"
            "（ジェスチャは再起動で反映）")
