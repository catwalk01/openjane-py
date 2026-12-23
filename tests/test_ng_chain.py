"""連鎖NG（連鎖あぼーん）のテスト。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.config import Settings
from openjane.model import Res
from openjane.ng import NGFilter, sanitize_chain_depth

ROOT = Path(__file__).resolve().parents[1]


def _res(number, body="本文", name="名無し"):
    return Res(number=number, name=name, mail="",
               date_id="2026/12/24 ID:xyz", body=body)


def _thread():
    # 1=NGワード、2=>>1、3=>>2、4=無関係、5=>>4と>>1
    return [_res(1, "荒らし"), _res(2, "&gt;&gt;1 それな"),
            _res(3, ">>2 ほんと"), _res(4, "普通"),
            _res(5, ">>4 >>1 両方")]


def _ng(**kw):
    ng = NGFilter(**kw)
    ng.add("word", "荒らし")
    return ng


def test_chain_unlimited_by_default():
    ng = _ng()
    assert ng.chain_enabled and ng.chain_depth == 0
    assert ng.ng_numbers(_thread()) == {1, 2, 3, 5}
    out = ng.apply(_thread())
    assert [r.body for r in out] == [
        "あぼーん", "あぼーん", "あぼーん", "普通", "あぼーん"]


def test_chain_depth_limits():
    assert _ng(chain_depth=1).ng_numbers(_thread()) == {1, 2, 5}
    assert _ng(chain_depth=2).ng_numbers(_thread()) == {1, 2, 3, 5}


def test_chain_disabled():
    assert _ng(chain_enabled=False).ng_numbers(_thread()) == {1}


def test_chain_transparent_removes():
    out = _ng(transparent=True, chain_depth=1).apply(_thread())
    assert [r.number for r in out] == [3, 4]


def test_marked_exempt_and_breaks_chain():
    # 2が重要レス: 伏せられず、>>2 の3へも連鎖しない。
    # ただし5は>>1へ直接返信しているので連鎖する
    ng = _ng()
    assert ng.ng_numbers(_thread(), exempt_numbers={2}) == {1, 5}
    out = ng.apply(_thread(), exempt_numbers={2})
    assert out[1].body == "&gt;&gt;1 それな"
    assert out[2].body == ">>2 ほんと"


def test_marked_direct_ng_not_seed():
    # 直接NGでも重要レスなら表示され、返信へ連鎖しない
    assert _ng().ng_numbers(_thread(), exempt_numbers={1}) == set()


def test_range_anchor_and_invalid_anchors():
    res = [_res(1, "荒らし"), _res(2, ">>1-2 範囲"),
           _res(3, ">>99 存在しない"), _res(4, ">>4 自分"),
           _res(5, ">>6 未来"), _res(6, "普通")]
    assert _ng().ng_numbers(res) == {1, 2}


def test_sanitize_chain_depth():
    assert sanitize_chain_depth(0) == 0
    assert sanitize_chain_depth(3) == 3
    assert sanitize_chain_depth(99) == 10
    assert sanitize_chain_depth(-1) == 0
    assert sanitize_chain_depth(True) == 0
    assert sanitize_chain_depth("2") == 0
    assert sanitize_chain_depth(None) == 0


def test_config_roundtrip_and_sanitize(tmp_path):
    s = Settings(ng_chain_enabled=False, ng_chain_depth=2)
    path = tmp_path / "config.json"
    s.save(path)
    loaded = Settings.load(path)
    assert loaded.ng_chain_enabled is False
    assert loaded.ng_chain_depth == 2
    path.write_text(
        '{"ng_chain_enabled": "yes", "ng_chain_depth": 99}',
        encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.ng_chain_enabled is True
    assert loaded.ng_chain_depth == 10


def test_wiring_settings_and_popup():
    settings = (ROOT / "src/openjane/settings_dialog.py").read_text(
        encoding="utf-8")
    assert "連鎖NG（NGレスへ返信したレスもあぼーん）" in settings
    assert "settings.ng_chain_depth = sanitize_chain_depth(" in settings
    app = (ROOT / "src/openjane/app.py").read_text(encoding="utf-8")
    assert app.count("self.ng_filter.chain_enabled") == 2
    assert app.count("self.ng_filter.chain_depth") == 2
    threadops = (ROOT / "src/openjane/threadops.py").read_text(
        encoding="utf-8")
    # ポップアップ等の単体判定も連鎖集合で見る（直接NGだけだと漏れる）
    assert "ng.ng_numbers(thread.res_list, marked)" in threadops
