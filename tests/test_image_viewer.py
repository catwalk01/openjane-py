"""画像ビューア拡張（タブ/見開き/ホイール/メニュー）のテスト。

QtWidgets はこのVMで import できない（libEGLなし）ため、
純粋ロジックは AST で切り出して実行し、配線はソース検査する。
"""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src" / "openjane"


def _logic():
    tree = ast.parse((SRC / "image_viewer.py").read_text(encoding="utf-8"))
    names = {"spread_indices", "spread_slot_widths",
             "spread_alignment", "wheel_step", "next_index",
             "tab_title"}
    nodes = [n for n in tree.body
             if isinstance(n, ast.FunctionDef) and n.name in names]
    assert {n.name for n in nodes} == names
    namespace: dict = {}
    exec(compile(ast.Module(body=nodes, type_ignores=[]),
                 "image_viewer_logic", "exec"), namespace)
    return namespace


def test_spread_indices():
    f = _logic()["spread_indices"]
    assert f(0, 3, False, True) == (0, None)       # 単画面
    assert f(0, 3, True, True) == (1, 0)           # 右開き: 現在が右
    assert f(0, 3, True, False) == (0, 1)          # 左開き: 現在が左
    assert f(2, 3, True, True) == (2, None)        # 次が無い
    assert f(0, 1, True, True) == (0, None)
    assert f(-1, 0, True, True) == (-1, None)


def test_spread_center_gap_minimized():
    logic = _logic()
    widths = logic["spread_slot_widths"]
    # 見開き時は左右合計が表示幅ちょうどで中央余白なし
    assert widths(1000, True) == (500, 500)
    assert widths(1001, True) == (500, 501)
    assert sum(widths(999, True)) == 999
    # 単画面は従来の左右余白を維持
    assert widths(1000, False) == (996, 0)
    align = logic["spread_alignment"]
    # 左ページは右端、右ページは左端へ寄せて中央で接する
    assert align(0, True) == "right"
    assert align(1, True) == "left"
    assert align(0, False) == "center"
    assert align(1, False) == "center"
    viewer = (SRC / "image_viewer.py").read_text(encoding="utf-8")
    assert "self._image_row.setSpacing(0 if spread else 2)" in viewer
    assert "label.setMargin(0)" in viewer
    assert "slot_widths[slot]" in viewer
    # フィット時の旧 -4px は単画面側の純粋ロジックにだけ残る
    assert "max(width - 4, 1), max(viewport.height()" not in viewer
    # スロット幅はラベル幅としても強制する（強制しないと余り配分で
    # 縦横比の違う2枚・片側テキストの継ぎ目が中央からずれる）。
    # 原寸・単画面では固定を外してスクロール／中央寄せに戻す
    assert "label.setFixedWidth(slot_widths[slot])" in viewer
    assert "label.setMinimumWidth(0)" in viewer
    assert "label.setMaximumWidth(16777215)" in viewer
    # 長い失敗文言でコンテナを広げないよう折り返す
    assert "label.setWordWrap(True)" in viewer
    # リサイズ・表示・viewport変化の直後はレイアウト未確定で
    # 旧サイズを読むことがあるため、確定後にも当て直す
    assert "_fit_refresh_timer" in viewer
    assert "_schedule_fit_refresh" in viewer
    assert "QEvent.Type.Resize" in viewer
    assert "def showEvent" in viewer


def test_wheel_and_next_index():
    logic = _logic()
    assert logic["wheel_step"](-120) == 1
    assert logic["wheel_step"](120) == -1
    assert logic["wheel_step"](0) == 0
    nxt = logic["next_index"]
    assert nxt(0, 5, 1) == 1
    assert nxt(0, 5, 1, two_page=True) == 2        # 見開きは2枚ずつ
    assert nxt(4, 5, 1, two_page=True) == 4        # 端で止まる
    assert nxt(3, 5, 1, two_page=True) == 4
    assert nxt(0, 5, -1) == 0
    assert nxt(0, 0, 1) == -1


def test_tab_title():
    f = _logic()["tab_title"]
    assert f("https://example.com/a/b.jpg") == "b.jpg"
    assert f("https://example.com/a/b.jpg?x=1") == "b.jpg"
    assert len(f("https://example.com/" + "a" * 40 + ".jpg")) <= 24


def test_config_roundtrip(tmp_path):
    import sys
    sys.path.insert(0, str(SRC.parent))
    from openjane.config import Settings
    settings = Settings()
    assert settings.image_two_page is False
    assert settings.image_right_to_left is True
    assert settings.image_fit is True
    settings.image_two_page = True
    settings.image_right_to_left = False
    settings.image_fit = False
    path = tmp_path / "config.json"
    settings.save(path)
    loaded = Settings.load(path)
    assert loaded.image_two_page is True
    assert loaded.image_right_to_left is False
    assert loaded.image_fit is False


def test_wiring_source():
    viewer = (SRC / "image_viewer.py").read_text(encoding="utf-8")
    dialogs = (SRC / "dialogs.py").read_text(encoding="utf-8")
    app = ((SRC / "popupops.py").read_text(encoding="utf-8") + (SRC / "thumbnailops.py").read_text(encoding="utf-8"))
    # 既存import互換（dialogs から再エクスポート）
    assert "from .image_viewer import ImageViewerDialog" in dialogs
    assert "class ImageViewerDialog" not in dialogs
    # タブ・ホイール・メニュー
    assert "tabCloseRequested.connect(self.close_tab)" in viewer
    assert "QEvent.Type.Wheel" in viewer
    for label in ("画像をブラウザで開く", "URLをコピー", "画像を保存",
                  "見開き（二画面）", "右開き（マンガ式）",
                  "画面にフィット", "このタブを閉じる",
                  "次の画像", "前の画像"):
        assert label in viewer, label
    # tabInserted/tabRemoved はシグナルでないので connect しない
    assert "tabInserted.connect" not in viewer
    assert "tabRemoved.connect" not in viewer
    # app はビューアを1つ保持してタブ追加、ドック表示も維持
    assert "_ensure_image_viewer" in app
    assert "viewer_dock.setWidget(viewer)" in app
    assert "_save_image_viewer_settings" in app
    # VwCache / 非同期取得 / decode コールバック維持
    assert "VwCache" in app
    assert "run_async" in viewer and ".vch" in viewer
    assert "decode_image" in app


def _logic2():
    tree = ast.parse((SRC / "image_viewer.py").read_text(encoding="utf-8"))
    names = {"reorder", "clamp_geometry"}
    nodes = [n for n in tree.body
             if isinstance(n, ast.FunctionDef) and n.name in names]
    assert {n.name for n in nodes} == names
    namespace: dict = {}
    exec(compile(ast.Module(body=nodes, type_ignores=[]),
                 "image_viewer_logic2", "exec"), namespace)
    return namespace


def test_tab_reorder_syncs_pages():
    reorder = _logic2()["reorder"]
    assert reorder(["a", "b", "c"], 0, 2) == ["b", "c", "a"]
    assert reorder(["a", "b", "c"], 2, 0) == ["c", "a", "b"]
    assert reorder(["a"], 5, 0) == ["a"]


def test_clamp_geometry():
    clamp = _logic2()["clamp_geometry"]
    screens = [(0, 0, 1920, 1080)]
    assert clamp([100, 100, 900, 700], screens) == (100, 100, 900, 700)
    # モニタを外した後の画面外位置は画面内へ寄せる
    assert clamp([3000, 100, 900, 700], screens) == (1020, 100, 900, 700)
    assert clamp([-500, -500, 900, 700], screens) == (0, 0, 900, 700)
    # 壊れた保存値では落ちない
    assert clamp([], screens) is None
    assert clamp(["x", 0, 900, 700], screens) is None
    assert clamp([0, 0, 10, 10], screens) is None
    assert clamp([0, 0, 900, 700], []) is None


def test_fullscreen_top_geometry_wiring():
    viewer = (SRC / "image_viewer.py").read_text(encoding="utf-8")
    app = ((SRC / "popupops.py").read_text(encoding="utf-8") + (SRC / "thumbnailops.py").read_text(encoding="utf-8"))
    # タブ並べ替えで pages も動く
    assert "tabMoved.connect(self._on_tab_moved)" in viewer
    # 最前面切替で全画面・最大化を失わない
    assert "WindowFullScreen" in viewer
    assert "self.setWindowState(state)" in viewer
    # 全画面のまま閉じても元の位置・サイズを保存、移動でも保存
    assert "_normal_geometry" in viewer
    assert "_geometry_timer" in viewer
    # Esc/F11 はビューア側でも拾う（窓ごと閉じない）
    assert "Key_F11" in viewer and "Key_Escape" in viewer
    # 保存位置は画面内に収めてから復元、ドック⇔窓の付け直しは親で判定
    assert "clamp_geometry" in app
    assert "viewer.parent() is not self.viewer_dock" in app
    assert "viewer.parent() is not self._image_dialog" in app


def test_minimize_maximize_adjacent_wiring():
    viewer = (SRC / "image_viewer.py").read_text(encoding="utf-8")
    app = ((SRC / "popupops.py").read_text(encoding="utf-8") + (SRC / "thumbnailops.py").read_text(encoding="utf-8"))
    # 最大化・最小化ボタン（dialogutil共通化。ヒント自体は
    # dialogutil側にあり、初回サイズも画面内へクランプする）
    assert "make_dialog_resizable(self, minimum=(200, 150)" in viewer
    util = (SRC / "dialogutil.py").read_text(encoding="utf-8")
    assert "WindowMinimizeButtonHint" in util
    assert "WindowMaximizeButtonHint" in util
    # 最小化中に画像を開いたら最小化だけ解除して表示する
    assert "self.isMinimized()" in viewer
    assert "~Qt.WindowState.WindowMinimized" in viewer
    # 最大化・全画面・最小化中は通常ジオメトリを保存する
    # （移動直後に最大化して閉じても最後の通常位置を失わない）
    assert "geo = self.normalGeometry()" in viewer
    assert "self._normal_geometry = None" in viewer
    # 最前面切替で最大化矩形を通常サイズへ焼き込まない
    assert "self.normalGeometry() if state &" in viewer
    dialogs = (SRC / "dialogs.py").read_text(encoding="utf-8")
    assert "window.normalGeometry() if state &" in dialogs
    # ドックへ移したら空のビューア窓を隠す
    assert "self._image_dialog.hide()" in app


def _gif_logic():
    tree = ast.parse((SRC / "image_viewer.py").read_text(encoding="utf-8"))
    names = {"_gif_skip_sub_blocks", "gif_info", "animated_gif_note",
             "gif_loop_count", "gif_should_repeat",
             "gif_error_is_fatal", "gif_stopped_unexpectedly",
             "restart_gif_movie", "fit_size"}
    nodes = [n for n in tree.body
             if isinstance(n, ast.FunctionDef) and n.name in names]
    assert {n.name for n in nodes} == names
    consts = [n for n in tree.body if isinstance(n, ast.Assign)
              and getattr(n.targets[0], "id", "").startswith(
                  "MAX_ANIMATED_GIF")]
    namespace: dict = {}
    exec(compile(ast.Module(body=consts + nodes, type_ignores=[]),
                 "gif_logic", "exec"), namespace)
    return namespace


def _make_gif(frames, loop=0):
    import io
    from PIL import Image
    images = [Image.new("RGB", (8, 6), color)
              for color in ("red", "blue", "green")[:frames]]
    buf = io.BytesIO()
    kwargs = {} if loop is None else {"loop": loop}
    images[0].save(buf, format="GIF", save_all=frames > 1,
                   append_images=images[1:], duration=100, **kwargs)
    return buf.getvalue()


def test_animated_gif_detection():
    logic = _gif_logic()
    animated = _make_gif(3)
    assert logic["gif_info"](animated) == (8, 6, 2)  # 2で打ち切り
    assert logic["animated_gif_note"](animated) == (True, "")
    static = _make_gif(1)
    assert logic["gif_info"](static) == (8, 6, 1)
    assert logic["animated_gif_note"](static) == (False, "")
    # GIFでない・切れたデータは再生しない
    assert logic["gif_info"](b"\x89PNG....") is None
    assert logic["animated_gif_note"](animated[:20])[0] is False
    assert logic["animated_gif_note"](None) == (False, "")
    # 大きすぎるGIFは理由付きで静止画表示
    big = bytearray(animated)
    big[6:10] = (8000).to_bytes(2, "little") + \
        (8000).to_bytes(2, "little")
    ok, note = logic["animated_gif_note"](bytes(big))
    assert ok is False and "静止画" in note


def test_gif_fit_size():
    fit = _gif_logic()["fit_size"]
    assert fit(800, 600, 400, 400) == (400, 300)
    assert fit(100, 50, 400, 400) == (400, 200)  # 拡大もする
    assert fit(0, 0, 0, 0) == (1, 1)


def test_animated_gif_wiring():
    viewer = (SRC / "image_viewer.py").read_text(encoding="utf-8")
    # QMovieで再生し、全フレームを溜めない
    assert "QMovie(buffer, b\"gif\", self)" in viewer
    assert "QMovie.CacheMode.CacheNone" in viewer
    assert "label.setMovie(movie)" in viewer
    assert "movie.setScaledSize(size)" in viewer
    # 非表示タブ・隠れた窓では止め、閉じる/キャッシュ削除で捨てる
    assert "_stop_movie(page)" in viewer
    assert "def hideEvent" in viewer
    assert viewer.count("_discard_movie(") >= 4
    # 一時停止はメニューとSpace、コピーは表示中フレーム
    assert "GIFを一時停止" in viewer and "GIFを再生" in viewer
    assert "Key.Key_Space" in viewer
    assert "movie.currentPixmap()" in viewer
    # エラー時は静止画へ縮退して理由を出す
    assert "movie.error.connect" in viewer
    assert "GIFを再生できませんでした（静止画表示）" in viewer


def test_gif_error_slot_is_typed():
    # 実機で error(QImageReader::ImageReaderError) を素のlambdaで
    # 受けると列挙型を変換できずスロットが呼ばれなかった。
    # 型宣言したスロットで受け、lambda接続へ戻らないこと
    viewer = (SRC / "image_viewer.py").read_text(encoding="utf-8")
    assert "@Slot(QImageReader.ImageReaderError)" in viewer
    assert "movie.error.connect(self._movie_error_slot)" in viewer
    assert "movie.finished.connect(self._movie_finished_slot)" in viewer
    assert "lambda _error" not in viewer
    # QBufferの元データをページに保持し、開始直後の妥当性と
    # 意図しない停止でも静止画へ縮退する（エラー繰り返し防止）
    assert "page.movie_data = data" in viewer
    assert "movie.isValid()" in viewer
    assert "gif_stopped_unexpectedly(" in viewer
    logic = _gif_logic()
    stopped = logic["gif_stopped_unexpectedly"]
    assert stopped(True, True, False) is True    # エラー停止
    assert stopped(True, True, True) is False    # 一時停止保持
    assert stopped(False, True, False) is False  # 意図的な停止・未開始
    assert stopped(True, False, False) is False  # 再生中
    # 正常終了はエラー停止ではない（再描画で再開して
    # 「再生できませんでした」へ落とさない）
    assert stopped(True, True, False, True) is False
    assert stopped(True, True, True, True) is False


def test_gif_loop_count_and_repeat():
    logic = _gif_logic()
    loop_count = logic["gif_loop_count"]
    should_repeat = logic["gif_should_repeat"]
    # NETSCAPE2.0: 0=無限、正=最初の再生のあとの繰り返し回数、
    # 拡張なし=1回だけ
    assert loop_count(_make_gif(3, loop=0)) == 0
    assert loop_count(_make_gif(3, loop=1)) == 1
    assert loop_count(_make_gif(3, loop=2)) == 2
    assert loop_count(_make_gif(3, loop=None)) is None
    assert loop_count(b"\x89PNG....") is None
    assert loop_count(None) is None
    # 無限は常に繰り返す
    assert should_repeat(0, 0) is True
    assert should_repeat(0, 100) is True
    # 拡張なしは繰り返さない
    assert should_repeat(None, 0) is False
    # loop=1 は計2回（繰り返し1回まで）
    assert should_repeat(1, 0) is True
    assert should_repeat(1, 1) is False
    # QMovie内部で回り切っていたら手動では繰り返さない
    assert should_repeat(2, 2) is False
    assert should_repeat(2, 1) is True
    # 配線: finishedで繰り返し判定し、終了済みは再描画で
    # start()し直さず最終フレームで止める
    viewer = (SRC / "image_viewer.py").read_text(encoding="utf-8")
    assert "gif_should_repeat(page.gif_loop_count," in viewer
    assert "page.gif_finished = True" in viewer
    assert "if page.gif_finished:" in viewer
    assert "movie.frameChanged.connect(self._movie_frame_slot)" \
        in viewer
    assert "@Slot(int)" in viewer


def test_gif_loop_wrap_unknown_error_is_not_fatal():
    # CacheNone再生ではループで先頭へ巻き戻るたびにQMovieが
    # UnknownErrorを出す（Qt 6.12で実測、再生はそのまま続く）。
    # これを失敗にするとビューアは1周で「再生できませんでした」
    # 静止画へ落ち、サムネイルも1周で止まってしまう
    logic = _gif_logic()
    fatal = logic["gif_error_is_fatal"]
    assert fatal(True, True) is False    # 巻き戻り時の見かけのエラー
    assert fatal(False, True) is True    # InvalidData等の具体エラー
    assert fatal(True, False) is True    # 妥当でなくなった
    assert fatal(False, False) is True
    # 配線: ビューア・サムネイル両方のエラー判定で使う
    viewer = (SRC / "image_viewer.py").read_text(encoding="utf-8")
    assert "gif_error_is_fatal(" in viewer
    assert "UnknownError" in viewer
    thumb = (SRC / "gifthumb.py").read_text(encoding="utf-8")
    assert "gif_error_is_fatal(" in thumb
    assert "UnknownError" in thumb
    # バッファはmovieの子にして破棄を一緒に任せる（先にclose
    # するとdeleteLater待ちのmovieが閉じたデバイスを読む）
    assert "buffer.setParent(movie)" in viewer
    assert "buffer.setParent(movie)" in thumb


def test_gif_restart_after_hide_seeks_buffer_to_start():
    # CacheNoneのQMovieはstop()後のstart()で入力位置が戻らず、
    # 大きなGIFでは途中から読み直してInvalidDataになり静止画へ
    # 落ちる（Qt 6.12で実測。ビューアを閉じて戻す／サムネイルが
    # 表示外から戻る経路で再現）。非表示では一時停止で保持し、
    # 止まったmovieの再開はバッファを先頭へ戻してからstart()する。
    # 開始後のjumpToFrameも同じく再生を壊すため使わない
    restart = _gif_logic()["restart_gif_movie"]
    calls = []

    class Buffer:
        def seek(self, pos):
            calls.append(("seek", pos))
            return True

    class Movie:
        def start(self):
            calls.append(("start",))

    assert restart(Movie(), Buffer()) is True
    assert calls == [("seek", 0), ("start",)]
    assert restart(None, Buffer()) is False

    class BadBuffer:
        def seek(self, pos):
            return False

    calls.clear()
    assert restart(Movie(), BadBuffer()) is False
    assert calls == []  # 先頭へ戻せなければ開始しない

    viewer = (SRC / "image_viewer.py").read_text(encoding="utf-8")
    thumb = (SRC / "gifthumb.py").read_text(encoding="utf-8")
    assert ".jumpToFrame(" not in viewer
    assert ".jumpToFrame(" not in thumb
    assert "restart_gif_movie(" in viewer
    assert "restart_gif_movie(" in thumb
    # 非表示・表示外ではstop()ではなく一時停止で保持する
    stop_movie = viewer.split("def _stop_movie", 1)[1].split(
        "def _movie_for", 1)[0]
    assert "movie.setPaused(True)" in stop_movie
    assert "movie.stop()" not in stop_movie
    stop_thumb = thumb.split("def _stop", 1)[1].split(
        "# --- 表示判定と再生", 1)[0]
    assert "movie.setPaused(True)" in stop_thumb
    assert "movie.stop()" not in stop_thumb
    # 隠れている間の再描画で再生を始めない
    assert "not self.isVisible()" in viewer
