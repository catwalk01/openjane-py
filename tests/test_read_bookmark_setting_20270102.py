"""「ここまで読んだ」区切り表示設定（既定オフ）のテスト。"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.config import Settings
from openjane.model import Res, Thread
from openjane.skin import Skin

ROOT = Path(__file__).resolve().parent.parent


def _src(name: str) -> str:
    return (ROOT / "src" / "openjane" / name).read_text(
        encoding="utf-8")


def test_show_read_bookmark_default_off_and_explicit_on(tmp_path):
    # 新規・未設定では既定オフ
    assert Settings().show_read_bookmark is False
    path = tmp_path / "config.json"
    path.write_text("{}", encoding="utf-8")
    assert Settings.load(path).show_read_bookmark is False
    # 保存済みの明示オンは尊重する
    path.write_text(json.dumps({"show_read_bookmark": True}),
                    encoding="utf-8")
    assert Settings.load(path).show_read_bookmark is True
    # 手編集の文字列・数値では勝手にオンにならない
    for broken in ("true", 1, [True], None):
        path.write_text(
            json.dumps({"show_read_bookmark": broken}),
            encoding="utf-8")
        assert Settings.load(path).show_read_bookmark is False
    # 保存・再読み込みで往復する
    Settings(show_read_bookmark=True).save(path)
    assert Settings.load(path).show_read_bookmark is True


def test_read_bookmark_render_gate_and_new_mark_kept():
    skin = Skin(ROOT / "skins" / "default")
    thread = Thread(
        board_url="https://example.5ch.io/test/",
        dat_name="1700000000", title="テスト", res_count=2,
        res_list=[
            Res(number=1, name="名無し", mail="", date_id="",
                body="一", title="テスト"),
            Res(number=2, name="名無し", mail="", date_id="",
                body="二"),
        ])
    body = {1: "一", 2: "二"}
    # 表示オフ相当（bookmark_at=None）では区切りが出ないが、
    # 新着レスの区切りは別なので残る
    html = skin.render_thread(thread, body, new_from=2,
                              bookmark_at=None)
    assert "ここまで読んだ" not in html
    assert "新着レス" in html
    # 表示オン相当では既読の境目に区切りが出る
    html = skin.render_thread(thread, body, new_from=2,
                              bookmark_at=1)
    assert "ここまで読んだ" in html


def test_read_bookmark_setting_wiring():
    config = _src("config.py")
    assert "show_read_bookmark: bool = False" in config
    assert "obj.show_read_bookmark is True" in config
    # 設定→閲覧→スレ表示にチェックがあり、保存へ反映される
    dialog = _src("settings_dialog.py")
    assert "「ここまで読んだ」の区切りを表示する" in dialog
    assert "self.show_read_bookmark_check" in dialog
    assert "settings.show_read_bookmark = \\" in dialog
    # 描画は設定オンのときだけ自動・手動しおりを渡す
    threadops = _src("threadops.py")
    assert '"show_read_bookmark"' in threadops
    assert "bookmark_at=bookmark_at" in threadops
    # 表示オフで手動しおりを付けても、見えない理由と
    # 切り替え場所を知らせる（しおり自体は保存される）
    contextmenus = _src("contextmenus.py")
    assert "区切りの表示はオフです" in contextmenus
    assert "設定→閲覧→" in contextmenus
