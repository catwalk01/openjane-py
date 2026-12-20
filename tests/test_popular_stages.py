"""人気レス抽出の三段階設定（被アンカー色分けと閾値共通）。"""

import json
from pathlib import Path

from openjane.config import Settings
from openjane.popular import (extract_threshold, popular_note,
                              sanitize_stage, sanitize_thresholds)

ROOT = Path(__file__).resolve().parents[1]


def test_stage_thresholds_share_anchor_stages():
    thresholds = [1, 3, 10]
    assert [extract_threshold(thresholds, s) for s in (1, 2, 3)] \
        == [1, 3, 10]
    # 壊れた段階・閾値は既定（2段階目・1/3/10）へ寄せる
    assert sanitize_stage(0) == 2
    assert sanitize_stage("3") == 2
    assert sanitize_stage(True) == 2
    assert sanitize_thresholds([10, 1, 3]) == [1, 3, 10]
    assert sanitize_thresholds(None) == [1, 3, 10]
    assert extract_threshold([2, 5, 9], 3) == 9


def test_old_config_defaults_to_stage2(tmp_path):
    # 旧設定（popular_stage なし）は2段階目＝従来の閾値
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"popular_threshold": 5}),
                    encoding="utf-8")
    s = Settings.load(path)
    assert s.popular_stage == 2
    assert s.popular_extract_threshold() == 5
    assert s.popular_threshold == 5


def test_stage_roundtrip_and_broken_values(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "anchor_color_thresholds": [2, 4, 8],
        "popular_stage": 3}), encoding="utf-8")
    s = Settings.load(path)
    assert s.popular_stage == 3
    assert s.popular_extract_threshold() == 8
    # 2段階目は popular_threshold と同期（タブ色の重要判定）
    assert s.popular_threshold == 4
    s.save(path)
    again = Settings.load(path)
    assert again.popular_stage == 3
    assert again.popular_extract_threshold() == 8

    path.write_text(json.dumps({
        "anchor_color_thresholds": [2, 4, 8],
        "popular_stage": 99}), encoding="utf-8")
    broken = Settings.load(path)
    assert broken.popular_stage == 2
    assert broken.popular_extract_threshold() == 4


def test_popular_note_counts_and_zero_reason():
    assert "表示3レス" in popular_note(2, 3, 3)
    assert "他条件とのAND" in popular_note(3, 10, 0, combined=True)
    zero = popular_note(1, 1, 0)
    assert "1段階目" in zero and "ありません" in zero


def test_wiring_menu_keyconf_settings_threadops():
    menus = (ROOT / "src/openjane/menus.py").read_text(
        encoding="utf-8")
    assert "人気レス抽出の段階" in menus
    assert "popular_stage_actions" in menus
    # QAction.triggered(bool) が段階を潰さない束縛
    assert "lambda _checked=False, s=stage" in menus
    for action in ("popular_stage1", "popular_stage2",
                   "popular_stage3", "popular_stage_cycle"):
        assert f'"{action}"' in menus
    keyconf = (ROOT / "src/openjane/keyconf.py").read_text(
        encoding="utf-8")
    for action in ("popular_stage1", "popular_stage_cycle"):
        assert f'"{action}"' in keyconf
    sample = (ROOT / "sample/keyconf.ini").read_text(
        encoding="utf-8")
    assert "popular_stage_cycle" in sample

    settings = (ROOT / "src/openjane/settings_dialog.py").read_text(
        encoding="utf-8")
    assert "_popular_stage_combo" in settings
    assert "settings.popular_stage" in settings

    threadops = (ROOT / "src/openjane/threadops.py").read_text(
        encoding="utf-8")
    # 抽出・折りたたみ文脈とも選択段階の実効閾値を使う
    assert threadops.count("popular_extract_threshold()") >= 2
    assert "popular_note(" in threadops
    # 重要レスのNG除外は維持（抽出条件の免除はしない）
    assert "exempt_numbers=marked" in threadops

    viewops = (ROOT / "src/openjane/viewops.py").read_text(
        encoding="utf-8")
    assert "def set_popular_stage" in viewops
    assert "def cycle_popular_stage" in viewops
    assert "def sync_popular_menu" in viewops
