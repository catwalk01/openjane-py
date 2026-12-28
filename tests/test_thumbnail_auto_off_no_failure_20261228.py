"""自動取得オフ時に画像取得失敗表示を出さない回帰テスト。"""

from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src" / "openjane"
ROOT = Path(__file__).resolve().parent.parent


def _read(name):
    return (SRC / name).read_text(encoding="utf-8")


def test_render_auto_off_uses_blank_not_failure():
    thumb = _read("thumbnailops.py")
    assert "_thumbnail_failure_pixmap(\n                                \"自動取得オフ\")" not in thumb
    assert "def _blank_thumbnail_pixmap" in thumb
    # BEアイコンも含め未キャッシュ分は透明1pxで埋める
    assert "for url in icons + urls:" in thumb
    # 壊れたキャッシュも自動取得オフでは失敗表示しない
    assert "自動取得オフでは取り直さず、失敗表示も出さない" in thumb


def test_video_auto_off_uses_blank_not_failure():
    video = _read("videoops.py")
    assert "\"自動取得オフ\"" not in video
    assert "if not fetch_allowed and url not in cached:" in video
    assert "_blank_thumbnail_pixmap" in video
    # 上限省略の表示は従来通り残す
    assert "上限のため省略" in video


def test_hover_auto_off_shows_no_popup():
    popup = _read("popupops.py")
    assert "サムネイル自動取得がオフのため" not in popup
    assert "理由ポップアップも出さない" in popup
    # 壊れたキャッシュ・読み込みエラーでも失敗文を出さない
    assert popup.count("self._close_popups_from(level)") >= 3
    assert "cached_only=cached_only" in popup


def test_docs_and_tooltip_match():
    spec = (ROOT / "docs" / "spec.md").read_text(encoding="utf-8")
    assert "未キャッシュは取得失敗表示を" in spec
    dialog = _read("settings_dialog.py")
    assert "無ければ何も出しません" in dialog
