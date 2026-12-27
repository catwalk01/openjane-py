"""動画サムネイル・内部プレイヤーのテスト。

QtWidgets/QtMultimedia はこのVMで起動確認できない（libEGLなし）
ため、純粋ロジックは直接、配線はソース検査で確認する。
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "openjane"
sys.path.insert(0, str(ROOT / "src"))

from openjane.render import body_to_html
from openjane.video import (classify_video_url, format_time,
                            is_video_url, sanitize_rate,
                            sanitize_volume, save_filename,
                            video_thumbnail_resource, video_urls,
                            youtube_thumbnail_url, youtube_video_id)


def test_youtube_id_forms():
    vid = "dQw4w9WgXcQ"
    for url in (
            f"https://www.youtube.com/watch?v={vid}",
            f"https://www.youtube.com/watch?v={vid}&t=42s",
            f"https://youtube.com/watch?list=PLx&v={vid}",
            f"https://m.youtube.com/watch?v={vid}",
            f"https://www.youtube.com/shorts/{vid}",
            f"https://www.youtube.com/live/{vid}?si=abc",
            f"https://www.youtube.com/embed/{vid}",
            f"https://youtu.be/{vid}",
            f"https://youtu.be/{vid}?t=10",
            f"https://www.youtube-nocookie.com/embed/{vid}"):
        assert youtube_video_id(url) == vid, url
        assert classify_video_url(url) == ("youtube", vid), url
    for url in ("https://www.youtube.com/watch",
                "https://www.youtube.com/@somechannel",
                "https://example.com/watch?v=dQw4w9WgXcQ",
                "https://youtu.be/",
                "https://www.youtube.com/shorts/!!bad!!"):
        assert youtube_video_id(url) == "", url


def test_video_file_urls():
    for url in ("https://example.com/a.mp4",
                "https://example.com/a.MP4?token=1",
                "https://example.com/a.webm",
                "https://example.com/a.mov",
                "https://example.com/a.m4v",
                "https://example.com/a.ogv"):
        assert classify_video_url(url) == ("file", ""), url
    for url in ("https://example.com/a.mp4.html",
                "https://example.com/page?file=a.mp4",
                "https://example.com/a.jpg",
                "ftp://example.com/a.mp4"):
        assert not is_video_url(url), url
    body = ("見て https://example.com/a.mp4 と "
            "https://youtu.be/dQw4w9WgXcQ と https://example.com/p.jpg")
    assert video_urls(body) == [
        "https://example.com/a.mp4",
        "https://youtu.be/dQw4w9WgXcQ"]


def test_thumbnail_urls_and_helpers():
    assert youtube_thumbnail_url("dQw4w9WgXcQ") == \
        "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg"
    key = video_thumbnail_resource("https://example.com/a b.mp4")
    assert key.startswith("ojvideo-thumb:")
    assert " " not in key
    assert format_time(0) == "0:00"
    assert format_time(65_000) == "1:05"
    assert format_time(3_661_000) == "1:01:01"
    assert format_time(-5) == "0:00"
    assert sanitize_rate(2.0) == 2.0
    assert sanitize_rate(99) == 2.0
    assert sanitize_rate(0.1) == 0.5
    assert sanitize_rate("x") == 1.0
    assert sanitize_volume(0.5) == 0.5
    assert sanitize_volume(2) == 1.0
    assert sanitize_volume("x") == 0.8
    assert save_filename("https://example.com/a%20b.mp4?x=1") == \
        "a b.mp4"
    assert save_filename("https://example.com/") == "video.mp4"


def test_embed_html():
    body = ("https://example.com/a.mp4 "
            "https://www.youtube.com/shorts/dQw4w9WgXcQ")
    html = body_to_html(body, embed_images=True)
    assert 'class="video-link" href="https://example.com/a.mp4"' in html
    assert 'class="thumb video-thumb"' in html
    assert "ojvideo-thumb:" in html
    assert 'src="https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg"' \
        in html
    # 埋め込みオフ（ポップアップ含む）はサムネイルを出さず
    # リンクだけ。勝手に取得・再生しない
    plain = body_to_html(body)
    assert "<img" not in plain
    assert 'class="video-link"' in plain


def test_config_roundtrip_and_sanitize(tmp_path):
    from openjane.config import Settings
    settings = Settings()
    assert settings.video_volume == 0.8
    assert settings.video_rate == 1.0
    settings.video_volume = 0.3
    settings.video_rate = 1.75
    path = tmp_path / "config.json"
    settings.save(path)
    loaded = Settings.load(path)
    assert loaded.video_volume == 0.3
    assert loaded.video_rate == 1.75
    path.write_text(
        '{"video_volume": "大", "video_rate": 99,'
        ' "video_viewer_geometry": "x"}', encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.video_volume == 0.8
    assert loaded.video_rate == 2.0
    assert loaded.video_viewer_geometry == []


def test_download_streaming(tmp_path):
    from openjane.net import download
    src = tmp_path / "src.mp4"
    src.write_bytes(b"x" * 700_000)
    dest = tmp_path / "out" / "a.mp4"
    dest.parent.mkdir()
    result = download(src.as_uri(), dest)
    assert result.status == 200
    assert result.size == 700_000
    assert dest.read_bytes() == b"x" * 700_000
    assert not Path(f"{dest}.part").exists()
    # 失敗時は既存ファイルを壊さない
    result = download((tmp_path / "none.mp4").as_uri(), dest)
    assert result.status != 200
    assert dest.read_bytes() == b"x" * 700_000


def test_wiring_source():
    player = (SRC / "video_player.py").read_text(encoding="utf-8")
    ops = (SRC / "videoops.py").read_text(encoding="utf-8")
    popup = ((SRC / "popupops.py").read_text(encoding="utf-8") + (SRC / "thumbnailops.py").read_text(encoding="utf-8"))
    dialogs = (SRC / "dialogs.py").read_text(encoding="utf-8")
    app = (SRC / "app.py").read_text(encoding="utf-8")
    # プレイヤー: 速度0.5〜2・音量・保存・シーク・外部フォールバック
    for label in ("一時停止", "保存", "外部ブラウザで再生",
                  "YouTube は内部再生できません",
                  "setPlaybackRate", "setVolume", "setPosition",
                  "errorOccurred.connect", "pause_all"):
        assert label in player, label
    # QtMultimedia は遅延import（無い環境でも起動を壊さない）
    assert "except Exception" in player
    # フレーム取得はミュート・上限・タイムアウト・理由表示
    assert "setMuted(True)" in ops
    assert "MAX_VIDEO_THUMBS" in ops
    assert "CAPTURE_TIMEOUT_MS" in ops
    assert "サムネイル取得失敗" in ops
    # 表示中レスだけ取得（NG・抽出で隠れた分は取らない）
    assert "visible_res" in popup
    threadops = (SRC / "threadops.py").read_text(encoding="utf-8")
    assert "visible_res=thumb_res" in threadops
    # クリック配線（通常タブ・重複タブ・ミックスイン）
    assert "view.on_video = self.open_video_player" in threadops
    contextmenus = ((SRC / "contextmenus.py").read_text(encoding="utf-8") + (SRC / "logdeleteops.py").read_text(encoding="utf-8"))
    assert "view.on_video = self.open_video_player" in contextmenus
    assert "VideoOpsMixin" in app
    assert "self.on_video" in dialogs
    # ホバーでは再生しない（YouTubeは公式サムネイルのみ、
    # 動画ファイル自体は取得も再生もしない）
    assert "動画ファイル自体はホバーで取得・再生しない" in popup
    # spec: QtMultimedia を除外せず hiddenimports でフックを走らせる
    spec = (ROOT / "packaging" / "openjane.spec").read_text(
        encoding="utf-8")
    assert "PySide6.QtMultimedia" in spec
    assert '"PySide6.QtMultimedia",' not in spec.split("EXCLUDES")[1] \
        .split("]")[0]


def test_video_close_button():
    src = open("src/openjane/video_player.py", encoding="utf-8").read()
    assert 'QPushButton("閉じる"' in src
    assert "def request_close" in src
    # 窓の×・最大化・最小化はdialogutil共通化
    assert "make_dialog_resizable(self, minimum=(200, 150)" in src
    assert "size_grip=True" in src
    assert "Qt.WindowType.Window" in src
    ops = open("src/openjane/videoops.py", encoding="utf-8").read()
    assert "on_close_requested" in ops
    # 閉じるボタンにフォーカスを残さない（開き直して Space を
    # 押したら再生/一時停止でなくまた閉じる、を防ぐ）。
    # Enter で発火するダイアログ既定ボタンにもしない
    assert "close_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)" in src
    assert "close_btn.setAutoDefault(False)" in src
    # 終端まで見て閉じた動画を開き直したら頭から再生する
    # （A-Bリピート中はA点から。全体より区間が優先）
    play_body = src.split("def play(self)")[1].split("def ")[0]
    assert "setPosition(ab[0] if ab else 0)" in play_body


def test_video_detach_window():
    src = open("src/openjane/video_player.py", encoding="utf-8").read()
    ops = open("src/openjane/videoops.py", encoding="utf-8").read()
    config = open("src/openjane/config.py", encoding="utf-8").read()
    # ドックから分離できるボタンと右クリック項目、戻す導線
    assert 'QPushButton("別ウィンドウ"' in src
    assert "def request_window_toggle" in src
    assert "def set_window_mode" in src
    assert "ドックに戻す" in src
    assert "on_window_toggle_requested" in ops
    assert "def toggle_video_window" in ops
    # 好みを覚えて次回も窓で開く（壊れた値はオフへ）
    assert "video_viewer_in_window" in config
    assert "obj.video_viewer_in_window is True" in config
    assert "self.settings.video_viewer_in_window" in ops
    # 付け替えで再生が止まっても続きを再生する
    assert "current_is_playing" in src
    assert "resume=resume" in ops
    # 画像ビューアがドックにいるときはドックを隠さない
    assert "was_in_dock" in ops
    # 分離してもタブは作り直さない（同じ player を付け替える）
    assert "_ensure_video_dialog" in ops
    assert "dialog.layout().addWidget(player)" in ops


def test_video_detach_adjacent_paths(tmp_path):
    """別ウィンドウ化の隣接経路（入口・共有ドック・保存失敗）。"""
    from openjane.config import Settings
    from openjane.keyconf import DEFAULT_ACTIONS, DEFAULT_GESTURES

    # 壊れた好み値はオフへ寄せる（文字列・数値で勝手に窓にしない）
    path = tmp_path / "config.json"
    for raw, expected in (('"true"', False), ("1", False),
                          ("true", True), ("false", False)):
        path.write_text(
            '{"video_viewer_in_window": %s,'
            ' "video_viewer_always_on_top": %s}' % (raw, raw),
            encoding="utf-8")
        loaded = Settings.load(path)
        assert loaded.video_viewer_in_window is expected, raw
        assert loaded.video_viewer_always_on_top is expected, raw

    # 表示メニュー／keyconf／ジェスチャ／アイコン／サンプルへ登録。
    # 既定キー・既定ジェスチャは付けない（保存済み割り当て不変）。
    # 表示メニューに入るのでメニューカスタマイズのカタログ
    # （実メニューから生成）にも自動で出る
    assert DEFAULT_ACTIONS["toggle_video_window"][0] == ""
    assert "toggle_video_window" not in DEFAULT_GESTURES.values()
    menus = (SRC / "menus.py").read_text(encoding="utf-8")
    assert '"toggle_video_window":' in menus
    assert 'view_menu.addAction(a["toggle_video_window"])' in menus
    # triggered(bool) をハンドラへ素通ししない
    assert "lambda: self.toggle_video_window_action()" in menus
    menuui = (SRC / "menuui.py").read_text(encoding="utf-8")
    assert '"toggle_video_window": "window"' in menuui
    sample = (ROOT / "sample" / "keyconf.ini").read_text(
        encoding="utf-8")
    assert "toggle_video_window = \n" in sample
    assert "toggle_video_window = 動画プレイヤーを" in sample

    # 設定画面でも好みを切り替えられる（初期値・保存とも同期）
    settings_dialog = ((SRC / "settings_dialog.py").read_text(encoding="utf-8") + (SRC / "settings_pages.py").read_text(encoding="utf-8"))
    assert "video_in_window_check" in settings_dialog
    assert "settings.video_viewer_in_window is True" \
        in settings_dialog
    assert "settings.video_viewer_in_window = \\" in settings_dialog

    ops = (SRC / "videoops.py").read_text(encoding="utf-8")
    # 開いていないときは空の窓／ドックを作らず理由を出す
    action_body = ops.split(
        "def toggle_video_window_action")[1].split("def ")[0]
    assert "動画プレイヤーは開いていません" in action_body
    assert "_ensure_video_player" not in action_body
    # 保存失敗で切替が止まらず、成功文で失敗を上書きしない
    # （付け替え→保存→成功文の順）
    toggle_body = ops.split(
        "def toggle_video_window(self)")[1].split(
            "def toggle_video_window_action")[0]
    assert toggle_body.index("_show_video_in_dock") < \
        toggle_body.index("_save_video_config")
    assert toggle_body.index("_show_video_in_window") < \
        toggle_body.rindex("_save_video_config")
    assert "except OSError" in ops
    assert "を保存できませんでした" in ops
    # 位置・最前面・音量の保存も同じ経路で包む
    assert ops.count("_save_video_config(") >= 4

    # 共有ドック: 画像⇔動画の付け替えで旧子を退避し、
    # 動画は一時停止する。分離後の空ドックは理由表示へ戻す
    windowops = (SRC / "windowops.py").read_text(encoding="utf-8")
    assert "def _park_viewer_dock_widget" in windowops
    assert "pause_all()" in windowops
    assert "def _ensure_viewer_dock_content" in windowops
    assert "_ensure_viewer_dock_content()" in windowops
    popup = ((SRC / "popupops.py").read_text(encoding="utf-8") + (SRC / "thumbnailops.py").read_text(encoding="utf-8"))
    assert "_park_viewer_dock_widget(keep=viewer)" in popup
    assert "_park_viewer_dock_widget(keep=player)" in ops
    app = (SRC / "app.py").read_text(encoding="utf-8")
    assert "self.viewer_placeholder = viewer_scroll" in app
    assert "画像・動画をクリックするとここに表示" in app
    # メイン窓終了で別窓も閉じ、位置保存の取りこぼしを防ぐ
    close_body = app.split("def closeEvent")[1].split("def ")[0]
    assert "_video_dialog" in close_body
    assert "dialog.close()" in close_body
    assert close_body.index("dialog.close()") < \
        close_body.index("self.settings.save")

    # ドック復帰で全画面を持ち越さない
    dock_body = ops.split("def _show_video_in_dock")[1].split(
        "def ")[0]
    assert "WindowFullScreen" in dock_body

    # 閉じるアクションは実体の場所を閉じる（空窓だけ閉じない）
    context = ((SRC / "contextmenus.py").read_text(encoding="utf-8") + (SRC / "logdeleteops.py").read_text(encoding="utf-8"))
    for name in ("close_image_viewer_action",
                 "close_video_player_action"):
        body = context.split(f"def {name}")[1].split("def ")[0]
        assert "parent() is dialog" in body, name
        assert "parent() is self.viewer_dock" in body, name
