"""誤爆防止（表示中と違うスレ／板への投稿前確認）の回帰テスト。"""

from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src" / "openjane"


def _src(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8")


class _Thread:
    def __init__(self, board_url, dat_name, title=""):
        self.board_url = board_url
        self.dat_name = dat_name
        self.title = title


def test_reply_confirm_only_when_target_not_visible():
    from openjane.postguard import needs_post_target_confirm
    visible = [_Thread("https://hayabusa9.5ch.io/news4vip/",
                       "111", "表示中スレ")]
    # 同じスレなら確認なし（スキーム・末尾スラッシュ違いも同一）
    assert not needs_post_target_confirm(
        True, "http://hayabusa9.5ch.io/news4vip", "111", visible)
    # 別スレ・別板の同dat・表示中なしは確認
    assert needs_post_target_confirm(
        True, "https://hayabusa9.5ch.io/news4vip/", "222", visible)
    assert needs_post_target_confirm(
        True, "https://egg.5ch.io/applism/", "111", visible)
    assert needs_post_target_confirm(
        True, "https://hayabusa9.5ch.io/news4vip/", "111", [])
    # 分割・分離で複数表示中なら、どれかと一致すれば確認なし
    split = visible + [_Thread("http://kenmo.org/poverty/",
                               "999", "反対側スレ")]
    assert not needs_post_target_confirm(
        True, "http://kenmo.org/poverty/", "999", split)
    # 設定オフなら確認しない
    assert not needs_post_target_confirm(
        False, "https://egg.5ch.io/applism/", "111", visible)


def test_new_thread_confirm_only_when_board_differs():
    from openjane.postguard import needs_post_target_confirm
    visible = [_Thread("https://hayabusa9.5ch.io/news4vip/",
                       "111", "表示中スレ")]
    # 現在の板と同じ／表示中スレの板と同じなら確認なし
    assert not needs_post_target_confirm(
        True, "https://egg.5ch.io/applism/", None, visible,
        current_board_url="http://egg.5ch.io/applism")
    assert not needs_post_target_confirm(
        True, "https://hayabusa9.5ch.io/news4vip/", "", visible,
        current_board_url="https://egg.5ch.io/applism/")
    # 違う板へのスレ立ては確認
    assert needs_post_target_confirm(
        True, "https://egg.5ch.io/applism/", None, visible,
        current_board_url="https://hayabusa9.5ch.io/news4vip/")
    assert needs_post_target_confirm(
        True, "https://egg.5ch.io/applism/", None, [],
        current_board_url=None)


def test_confirm_message_shows_target_and_visible():
    from openjane.postguard import post_target_confirm_message
    visible = [_Thread("https://hayabusa9.5ch.io/news4vip/",
                       "111", "表示中スレ"),
               _Thread("https://hayabusa9.5ch.io/news4vip/",
                       "111", "表示中スレ")]  # 重複タブ
    message = post_target_confirm_message(
        "貧困板", "http://kenmo.org/poverty/", "投稿先スレ", "999",
        visible, board_name_of=lambda url: "ニュー速VIP")
    assert "投稿先: 投稿先スレ" in message
    assert "貧困板" in message
    assert "現在表示中:" in message
    assert message.count("表示中スレ") == 1  # 重複は1件
    assert "ニュー速VIP" in message
    # スレ立ては板同士で示す
    message = post_target_confirm_message(
        "アプリ板", "https://egg.5ch.io/applism/", None, None, [],
        current_board_name="ニュー速VIP",
        current_board_url="https://hayabusa9.5ch.io/news4vip/")
    assert "投稿先の板: アプリ板" in message
    assert "現在表示中の板: ニュー速VIP" in message


def test_config_default_on_and_sanitize(tmp_path):
    from openjane.config import Settings
    assert Settings().post_target_confirm is True
    path = tmp_path / "config.json"
    path.write_text('{"post_target_confirm": false}',
                    encoding="utf-8")
    assert Settings.load(path).post_target_confirm is False
    # 手編集の文字列等で勝手にオフにならない
    path.write_text('{"post_target_confirm": "no"}',
                    encoding="utf-8")
    assert Settings.load(path).post_target_confirm is True
    settings = Settings(post_target_confirm=False)
    settings.save(path)
    assert Settings.load(path).post_target_confirm is False


def test_all_post_paths_go_through_guard():
    write = _src("write_dialog.py")
    # do_post（書き込み画面・直接投稿・Shift+Enter共通）で、
    # BE確認より前に誤爆防止確認をし、確認画面再投稿では
    # 聞き直さない。承認済み投稿先も二重に聞かない
    guard = write.index("confirm_post_target")
    be = write.index('"BE確認"')
    assert guard < be
    assert "self.confirm_fields is None" in write
    assert "_post_guard_approved" in write
    assert "書き込み先の確認で中止しました" in write
    # 直接投稿は do_post 経由（中止時は理由が返る）
    assert "self.do_post()" in write
    writeops = _src("writeops.py")
    # 表示中判定は分割両側＋分離窓、裏タブは含めない
    assert "def _visible_threads_for_post_guard" in writeops
    assert "thread_tabs_b" in writeops
    assert "detached_windows" in writeops
    # 既定・Esc は中止側
    assert "box.setDefaultButton(cancel_button)" in writeops
    assert "box.setEscapeButton(cancel_button)" in writeops
    # 設定UI（既定オン）
    settings = _src("settings_dialog.py")
    assert "post_target_confirm_check" in settings
    assert "誤爆防止" in settings
    assert "settings.post_target_confirm = \\" in settings
