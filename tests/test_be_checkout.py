from openjane.be import be_checkout_due
from openjane.config import Settings


def test_be_checkout_due_only_after_interval():
    now = 1_000_000.0
    assert be_checkout_due(now - 31 * 60, 30, now)
    assert not be_checkout_due(now - 29 * 60, 30, now)
    # 未使用・無効設定ではチェックアウトしない
    assert not be_checkout_due(0, 30, now)
    assert not be_checkout_due(now - 999 * 60, 0, now)


def test_be_last_used_survives_restart(tmp_path):
    path = tmp_path / "config.json"
    settings = Settings(be_checkout_minutes=30, be_last_used=123456.0)
    settings.save(path)
    loaded = Settings.load(path)
    assert loaded.be_checkout_minutes == 30
    assert loaded.be_last_used == 123456.0
