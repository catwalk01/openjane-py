"""スレビュー読み込みまわりリファクタリングの回帰テスト。

挙動を変えずに重複走査・二乗キュー・GUIスレッドI/Oを
整理した分を、出力同一性で固定する。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.render import (be_icon_urls, body_media_urls,
                             body_url_text, has_image_or_video,
                             has_link, image_urls, is_image_url)
from openjane.skin import Skin, apply_markers, name_to_html, wrap_date_font
from openjane.thumblimits import ThumbnailFetchQueue
from openjane.video import is_video_file_url, video_urls, youtube_video_id

SRC = Path(__file__).resolve().parent.parent / "src" / "openjane"

BODIES = [
    "本文だけ",
    ">>1 画像 https://example.com/a.jpg。次",
    "sssp://img.5ch.io/ico/abc.gif BEアイコン",
    "動画 https://example.com/movie.mp4?x=1 と "
    "https://www.youtube.com/watch?v=abcdefghijk",
    "<a href=\"https://example.com/hidden.jpg\">リンク</a> "
    "https://example.com/seen.png",
    "実体参照 https&#58;//example.com/entity.jpg",
    "クエリ内 https://example.com/page.html?x=a.jpg は画像でない",
    "ホストだけ https://a.jpg は画像でない",
    "ttp://example.com/h-nuki.jpg は対象外",
    "https://example.com/a.JPG#frag",
]


def test_body_media_urls_matches_separate_extractors():
    for body in BODIES:
        icons, images, videos = body_media_urls(body)
        assert icons == be_icon_urls(body), body
        assert images == image_urls(body), body
        assert videos == video_urls(body), body


def test_body_media_urls_with_classifier():
    def classifier(url):
        return "image" if url.endswith(".bin") else "none"

    body = "https://example.com/a.bin https://example.com/b.jpg"
    icons, images, videos = body_media_urls(body, classifier)
    assert images == image_urls(body, classifier)
    assert icons == be_icon_urls(body)
    assert videos == video_urls(body)


def test_url_fast_paths_keep_semantics():
    assert body_url_text("タグなし &amp; 実体") == "タグなし & 実体"
    assert not has_image_or_video("URLなし本文")
    assert not has_link(">>1 アンカーだけ")
    assert has_link("https://example.com/page")
    assert is_image_url("https://example.com/a.jpg?x=1")
    assert not is_image_url("https://a.jpg")
    assert not is_image_url("https://example.com/page?x=a.jpg")
    assert is_video_file_url("https://example.com/a.mp4?x=1")
    assert not is_video_file_url("https://a.mp4")
    assert youtube_video_id("https://example.com/watch?v=abcdefghijk") == ""
    assert youtube_video_id(
        "https://www.youtube.com/watch?v=abcdefghijk") == "abcdefghijk"


def test_fetch_queue_lazy_prune_keeps_order_and_bounds():
    queue = ThumbnailFetchQueue(max_active=2)
    for entry in ("old1", "old2", "old3", "new1", "new2"):
        queue.enqueue(entry)
    assert queue.pump(lambda e: True) == ["old1", "old2"]
    # 枠が無い間の pump では待ち行列を全走査しない
    # （旧世代分は枠が空いた時点で先頭から捨てる）
    assert queue.pump(lambda e: e.startswith("new")) == []
    assert queue.finish(lambda e: e.startswith("new")) == ["new1"]
    assert queue.finish(lambda e: e.startswith("new")) == ["new2"]
    assert len(queue) == 0
    # 大量投入でも枠内だけ開始する
    queue = ThumbnailFetchQueue()
    for n in range(2000):
        queue.enqueue(n)
        queue.pump(lambda e: True)
    assert queue.active == queue.max_active
    assert len(queue) == 2000 - queue.max_active


def test_skin_render_invariants_cached():
    assert name_to_html("名無し") == "<b>名無し</b>"
    assert name_to_html("") == ""
    assert name_to_html("a &lt;b&gt;") == "<b>a &lt;b&gt;</b>"
    text = "<!--MYPOSTBEGIN/>自分<MYPOSTEND/-->" \
           "<!--NOMARKBEGIN/>通常<NOMARKEND/-->"
    assert apply_markers(text) == "通常"
    assert apply_markers(text, my_post=True) == "自分"
    assert wrap_date_font("x") == wrap_date_font("x", "", 0)
    assert "font-size:12px" in wrap_date_font("x", "", 12)
    assert wrap_date_font("x", "", ["bad"]) == wrap_date_font("x")


def test_skin_base_and_effective_background_stable(tmp_path):
    skin = Skin(tmp_path)
    assert skin.base_colors() == skin.base_colors()
    assert skin.effective_background() == \
        skin.effective_background()
    skin.css = "body{background-color:#123456}"
    # css を差し替えたら古いキャッシュを返さない
    assert skin.effective_background() == "#123456"


def test_fetch_start_is_shared_and_dat_read_off_gui():
    threadops = (SRC / "threadops.py").read_text(encoding="utf-8")
    # 取得ガード・シリアル・dat読み込みは共通経路に1か所だけ
    assert threadops.count("def _begin_thread_fetch") == 1
    assert threadops.count("def _fetch_dat_job") == 1
    assert threadops.count("self._begin_thread_fetch(thread)") == 2
    assert threadops.count("self._fetch_dat_job(thread)") == 2
    # GUIスレッド側の入口では dat を読まない
    load = threadops[threadops.index("def load_thread"):]
    load = load[:load.index("def _consume_tab_dblclick_suppress")]
    assert "read_bytes" not in load
    check = threadops[threadops.index("def check_new_only"):]
    check = check[:check.index("def _is_current_thread")]
    assert "read_bytes" not in check


def test_capture_scroll_anchor_avoids_full_text():
    dialogs = (SRC / "dialogs.py").read_text(encoding="utf-8")
    capture = dialogs[dialogs.index("def capture_scroll_anchor"):]
    capture = capture[:capture.index("def restore_scroll_anchor")]
    assert "characterCount()" in capture
    assert "char_count <= 8192" in capture
