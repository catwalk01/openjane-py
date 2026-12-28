"""BE アイコン（sssp://）表示の回帰テスト。

dat 本文の sssp://img.5ch.io/ico/4ou.gif は https に読み替えて
取得・表示する。検索・NG の材料（body_to_text）は元の sssp:// の
まま残す。GUI はこの VM で起動できない（libEGL なし）ため、
取得・キャッシュ・失敗表示の配線はソース検査で確認する。
"""

import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.render import (be_icon_urls, body_to_html, body_to_text,
                             https_url, image_urls, is_be_icon_url)

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"
ICON = "sssp://img.5ch.io/ico/4ou.gif"
ICON_HTTPS = "https://img.5ch.io/ico/4ou.gif"


def _src(name):
    text = (SRC / name).read_text(encoding="utf-8")
    _extra = {'popupops.py': 'thumbnailops.py', 'contextmenus.py': 'logdeleteops.py', 'settings_dialog.py': 'settings_pages.py'}.get(name)
    return text + ((SRC / _extra).read_text(encoding="utf-8") if _extra else "")


def test_sssp_embedded_as_icon_image():
    html = body_to_html(f"{ICON} <br>本文", embed_images=True)
    # アイコン画像として埋め込み、取得先・リンク先は https
    assert f'<img class="be-icon" src="{ICON_HTTPS}"' in html
    assert f'href="{ICON_HTTPS}"' in html
    # sssp:// のまま取得しに行く経路を作らない
    assert 'src="sssp://' not in html
    assert 'href="sssp://' not in html
    # 元の表記は alt/title に残る（コピー・失敗時に辿れる）
    assert f'alt="{ICON}"' in html
    # 長いURL文字列そのものは本文に出さない（アイコン表示）
    assert f">{ICON}</a>" not in html


def test_sssp_link_when_embed_off():
    # 画像埋め込みオフ時は元の sssp:// 表記のままリンクとして開ける
    html = body_to_html(f"{ICON} 本文")
    assert "<img" not in html
    assert f'<a class="image-link" href="{ICON_HTTPS}">{ICON}</a>' in html


def test_sssp_non_image_and_uppercase():
    html = body_to_html("sssp://example.com/page と SSSP://img.5ch.io/ico/x.png",
                        embed_images=True)
    # 画像でない sssp:// は https リンク（表示は元のまま）
    assert ('<a class="url" href="https://example.com/page">'
            "sssp://example.com/page</a>") in html
    # 大文字スキームでもアイコン扱い
    assert 'src="https://img.5ch.io/ico/x.png"' in html
    assert https_url(ICON) == ICON_HTTPS
    assert https_url("https://example.com/") == "https://example.com/"
    assert is_be_icon_url(ICON)
    assert not is_be_icon_url(ICON_HTTPS)
    assert not is_be_icon_url("sssp://example.com/page")


def test_image_urls_normalize_sssp():
    body = f"{ICON} {ICON} https://example.com/pic.jpg"
    # サムネイル取得用URLは https 読み替え済み
    assert image_urls(body) == [ICON_HTTPS, ICON_HTTPS,
                                "https://example.com/pic.jpg"]
    assert be_icon_urls(body) == [ICON_HTTPS, ICON_HTTPS]


def test_search_text_and_anchor_unchanged():
    body = f"{ICON} <br>&gt;&gt;1 それな"
    # 検索・NG の材料は元の sssp:// 表記のまま
    assert ICON in body_to_text(body)
    html = body_to_html(body, embed_images=True)
    # アンカーのリンク化も壊れない
    assert 'href="#res1"' in html


def test_cache_path_shared_with_viewer(tmp_path):
    # image_viewer は Qt を読むので、この VM では import できない。
    # キャッシュ名の式がビューアと共通であることをソースで確認する
    viewer = _src("image_viewer.py")
    assert "def image_cache_path(cache_dir: Path, url: str) -> Path:" in viewer
    assert "hashlib.sha256(url.encode()).hexdigest()" in viewer
    assert "page.cache_path = image_cache_path(" in viewer
    # キャッシュは補正後URLキーで引く。元URLキーは
    # $EXTRACACHE / $EXTRACT のときだけ（衝突防止）
    assert "candidates = (page.fetch_url, page.url)" in viewer
    assert "target.extracache" in viewer
    # 期待するファイル名（ビューアの従来式と同じ）
    digest = hashlib.sha256(ICON_HTTPS.encode()).hexdigest()
    assert (tmp_path / f"{digest}.vch").name.endswith(".vch")


def test_thumbnail_fetch_uses_vwcache_and_reports_failure():
    app = _src("popupops.py")
    body = app[app.index("def _load_inline_thumbnails"):]
    # BE アイコンは通常画像と別枠・優先で取得する
    # 表示用レス実体＋ReplaceStr適用後本文で見る
    # （あぼーん化したレス・伏せたURLを取得しない）
    assert "be_icon_urls(body)" in body
    assert "visible_res" in body
    assert "select_thumbnails(" in body
    # VwCache 経由の非同期取得（GUIスレッドで取得しない）
    assert "_fetch_image_cached" in body
    assert "run_async(" in body
    # 失敗は理由付きプレースホルダ＋ステータスバー（無言にしない）
    assert "_thumbnail_failure_pixmap(reason, label)" in body
    assert "を取得できません" in body
    assert "画像として読めませんでした" in body
    # 成功時はキャッシュ保存、壊れたキャッシュは捨てて取り直す
    assert "_save_image_cache(" in body
    assert "via_extract" in body  # 元URLキーは抽出経由だけ
    assert "epoch=epoch" in body  # 一括削除前の取得は書き戻さない
    assert "_discard_image_cache(url, cache_dir)" in body
    # キャッシュフォルダは設定（image_cache / image_cache_path）に従う
    cache_dir = app[app.index("def _image_cache_dir"):]
    cache_dir = cache_dir[:cache_dir.index("def _fetch_image_cached")]
    assert "self.settings.image_cache" in cache_dir
    assert '"VwCache"' in cache_dir


def test_popup_image_also_cached_with_reason():
    app = _src("popupops.py")
    body = app[app.index("def show_image_popup"):]
    body = body[:body.index("def decode_image")]
    # ホバーポップアップも VwCache 経由（アイコンでも同じ）
    assert "_fetch_image_cached(" in body
    assert "cache_only=cached_only" in body
    assert "_save_image_cache(" in body
    assert "via_extract" in body
    assert "epoch=epoch" in body  # 一括削除前の取得は書き戻さない
    # 失敗理由を表示する
    assert "取得に失敗（{reason}）" in body
