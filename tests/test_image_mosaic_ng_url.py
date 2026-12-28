"""URLをNGに登録＋画像モザイク。"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.config import Settings
from openjane.imagemask import (image_mosaic_needed,
                                normalize_url_ng_pattern,
                                url_ng_matches,
                                url_ng_pattern_error,
                                url_ng_patterns_from_url)
from openjane.model import Res
from openjane.ng import NGFilter, ng_pattern_broad, ng_pattern_error

SRC = Path(__file__).resolve().parent.parent / "src" / "openjane"


def test_url_ng_domain_path_exact_and_wildcard():
    assert url_ng_matches(
        "example.com", "https://img.example.com/a/b.jpg")
    assert url_ng_matches(
        "https://EXAMPLE.com:443/images/",
        "http://example.com/images/x.jpg?size=1")
    assert not url_ng_matches(
        "example.com/images/", "https://example.com/other/x.jpg")
    assert url_ng_matches(
        "*.example.com/*.jpg", "https://img.example.com/a.jpg")
    assert not url_ng_matches(
        "example.com", "https://notexample.com/a.jpg")
    assert normalize_url_ng_pattern(
        "HTTPS://Example.COM:443/") == "example.com"
    assert url_ng_patterns_from_url(
        "https://img.example.com/a.jpg?x=1") == (
            "img.example.com/a.jpg?x=1", "img.example.com")


def test_url_ng_rejects_too_broad_and_broad_domain_confirms():
    assert url_ng_pattern_error("*")
    assert url_ng_pattern_error("*.com")
    assert url_ng_pattern_error("localhost")
    assert ng_pattern_error("url", "*.com")
    # ドメイン全体は登録できるが確認対象
    assert ng_pattern_broad("url", "example.com")
    assert not ng_pattern_broad("url", "example.com/images/")


def test_ng_url_does_not_abone_res_but_matches_image(tmp_path):
    ng = NGFilter()
    assert ng.add("url", "https://img.example.com/")
    assert ng.has("url", "img.example.com")
    res = Res(number=1, name="名無し", mail="",
              date_id="2026/12/27 ID:abcd",
              body="見て https://img.example.com/a.jpg")
    # レス自体は残り、画像だけが対象になる
    assert ng.apply([res])[0].body == res.body
    assert ng.matches_url("https://img.example.com/a.jpg")
    assert not ng.matches_url("https://other.example/a.jpg")
    path = tmp_path / "ng.json"
    ng.save(path)
    assert NGFilter.load(path).matches_url(
        "https://img.example.com/a.jpg")
    ng.export_jane_txt(tmp_path)
    assert (tmp_path / "NGurls.txt").read_text(
        encoding="utf-8").strip() == "img.example.com"
    imported = NGFilter()
    assert imported.import_jane_txt(tmp_path) == 1
    assert imported.matches_url("https://img.example.com/a.jpg")


def test_mosaic_settings_defaults_and_reveal():
    settings = Settings()
    assert settings.image_mosaic_all is False
    assert settings.image_mosaic_ng_url is True
    ng = NGFilter()
    ng.add("url", "example.com")
    url = "https://example.com/a.jpg"
    assert image_mosaic_needed(settings, ng, [url])
    assert not image_mosaic_needed(
        settings, ng, [url], revealed={url})
    settings.image_mosaic_ng_url = False
    assert not image_mosaic_needed(settings, ng, [url])
    settings.image_mosaic_all = True
    assert image_mosaic_needed(
        settings, NGFilter(), ["https://other.example/a.jpg"])


def test_mosaic_config_broken_values(tmp_path):
    path = tmp_path / "config.json"
    settings = Settings()
    settings.image_mosaic_all = True
    settings.image_mosaic_ng_url = False
    settings.save(path)
    loaded = Settings.load(path)
    assert loaded.image_mosaic_all is True
    assert loaded.image_mosaic_ng_url is False
    data = json.loads(path.read_text(encoding="utf-8"))
    data["image_mosaic_all"] = "オン"
    data["image_mosaic_ng_url"] = 0
    path.write_text(json.dumps(data), encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.image_mosaic_all is False
    assert loaded.image_mosaic_ng_url is True


def test_wiring_all_display_surfaces():
    dialog = ((SRC / "settings_dialog.py").read_text(encoding="utf-8") + (SRC / "settings_pages.py").read_text(encoding="utf-8"))
    assert "NG URLに当たる画像にモザイクを掛ける" in dialog
    assert "すべての画像にモザイクを掛ける" in dialog
    popup = ((SRC / "popupops.py").read_text(encoding="utf-8") + (SRC / "thumbnailops.py").read_text(encoding="utf-8"))
    # サムネイル投入口・ホバー・クリック解除・GIF除外
    assert "_mosaic_pixmap_for(" in popup
    assert "target_url, pixmap" in popup
    assert "_reveal_image_mosaic(entry[\"url\"], click_url)" in popup
    assert "アニメGIFのフレームでモザイクをすり抜けない" in popup
    viewer = (SRC / "image_viewer.py").read_text(encoding="utf-8")
    assert "モザイク表示中（クリックで解除）" in viewer
    assert "URLをNGに追加（画像）" in viewer
    assert "page.animated and not mosaic" in viewer
    context = ((SRC / "contextmenus.py").read_text(encoding="utf-8") + (SRC / "logdeleteops.py").read_text(encoding="utf-8"))
    assert "_add_image_ng_menu_items(menu, anchor)" in context
    assert "このドメイン" in context
    # プレースホルダ理由文はモザイクで潰さない
    video = (SRC / "videoops.py").read_text(encoding="utf-8")
    assert video.count("mosaic=False") >= 4


def test_adjacent_paths_do_not_steal_normal_links():
    ops = (SRC / "image_replace_ops.py").read_text(
        encoding="utf-8")
    assert "通常リンクは全画像モザイク" in ops
    assert "target.matched and target.opens_in_viewer()" in ops
    for name in ("contextmenus.py", "dialogs.py"):
        text = (SRC / name).read_text(encoding="utf-8")
        assert "そのドメインの画像がモザイクになります" in text
    app = (SRC / "app.py").read_text(encoding="utf-8")
    assert "_sync_ng_url_rules(_prev_url_ng)" in app
    for name in ("backup.py", "paths.py", "janeimport.py"):
        assert "NGurls.txt" in (SRC / name).read_text(
            encoding="utf-8")
