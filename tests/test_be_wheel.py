"""BE欄ホイール切替（BEIDList.txt 読み込み＋スクロール変更）。"""

from pathlib import Path

from openjane.bewheel import (accumulate_steps, cycled_index,
                              initial_index, wheel_units)
from openjane.config import Settings

SRC = Path(__file__).resolve().parent.parent / "src" / "openjane"


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def test_wheel_down_next_up_previous_wraps():
    # 下向き1ノッチ=次、上向き1ノッチ=前、端では反対側へ回る
    steps, rem = accumulate_steps(-120, 0)
    assert (steps, rem) == (1, 0)
    assert cycled_index(0, 3, steps) == 1
    assert cycled_index(2, 3, steps) == 0
    steps, rem = accumulate_steps(120, 0)
    assert (steps, rem) == (-1, 0)
    assert cycled_index(0, 3, steps) == 2


def test_wheel_multiple_notches_and_touchpad_accumulation():
    # 速く回した分（複数ノッチ）はその件数だけ進む
    assert accumulate_steps(-360, 0) == (3, 0)
    assert accumulate_steps(240, 0) == (-2, 0)
    # タッチパッドの細かい量はためて1件分で進む
    steps, rem = accumulate_steps(-40, 0)
    assert (steps, rem) == (0, -40)
    steps, rem = accumulate_steps(-40, rem)
    assert (steps, rem) == (0, -80)
    steps, rem = accumulate_steps(-40, rem)
    assert (steps, rem) == (1, 0)
    # 方向が逆転したらためた分は捨てる
    steps, rem = accumulate_steps(-80, 0)
    assert (steps, rem) == (0, -80)
    steps, rem = accumulate_steps(120, rem)
    assert (steps, rem) == (-1, 0)


def test_wheel_units_angle_then_pixel():
    assert wheel_units(-120, 0) == -120
    assert wheel_units(120, -999) == 120  # angle 優先
    assert wheel_units(0, -40) == -120    # pixel 換算
    assert wheel_units(0, 0) == 0


def test_cycled_index_empty_and_single():
    assert cycled_index(-1, 0, 1) == -1
    assert cycled_index(0, 1, 5) == 0
    # 現在値が壊れていても先頭基準で回る
    assert cycled_index(9, 3, 1) == 1


def test_initial_index_remembers_last_mail():
    mails = ["a@example.jp", "b@example.jp", "c@example.jp"]
    assert initial_index(mails, "b@example.jp") == 1
    # 一覧から消えたアカウントは先頭へ戻る
    assert initial_index(mails, "gone@example.jp") == 0
    assert initial_index(mails, "") == 0
    assert initial_index([], "a@example.jp") == -1


def test_be_last_mail_survives_restart_and_sanitizes(tmp_path):
    path = tmp_path / "config.json"
    # 既定はセッションのみ。永続化は明示オプトイン時だけ
    Settings(be_last_mail="b@example.jp").save(path)
    assert Settings.load(path).be_last_mail == ""
    Settings(be_last_mail="b@example.jp",
             credential_storage="plain").save(path)
    assert Settings.load(path).be_last_mail == "b@example.jp"
    # 手編集で型が壊れていても文字列へ寄せる（画面が落ちない）
    path.write_text('{"be_last_mail": 123}', encoding="utf-8")
    assert Settings.load(path).be_last_mail == ""


def test_write_dialog_be_wheel_wiring():
    dialog = _src("write_dialog.py")
    befield = _src("befield.py")
    # BEIDList.txt 読み込み→メアドだけ表示（パスワードを出さない）。
    # 読み込みとホイールコンボは下書き／メモ欄と共通部品
    assert "load_be_accounts(window, settings)" in dialog
    assert "load_be_list(be_path)" in befield
    assert "addItems([a.label for a in self.be_accounts])" in dialog
    assert "a.password" not in dialog.split(
        "self.be_combo.addItems")[1].split("\n")[0]
    # ホイール専用コンボを使い、修飾ホイール・横ホイールでは
    # 切り替えず、開いた一覧のスクロールを優先する
    assert "class BEWheelComboBox(QComboBox)" in befield
    assert "self.be_combo = BEWheelComboBox(self)" in dialog
    wheel = befield[befield.index("def wheelEvent"):]
    wheel = wheel[:wheel.index("def load_be_accounts")]
    assert "ControlModifier" in wheel
    assert "self.view().isVisible()" in wheel
    assert "event.accept()" in wheel
    # チェックを外していても選べる（使うかはチェックで決まる）。
    # アカウント無し・外部板では無効＋理由ツールチップ
    assert "bool(self.be_accounts) and self._be_applies" in dialog
    assert "ホイールでBEアカウントを切り替えられます" in dialog
    # 前回選択から始め、初期選択で _be_touched を立てない
    # （接続前に選ぶ）ので自動チェックアウトが効いたまま
    assert dialog.index("be_selection_index(") < dialog.index(
        "self.be_combo.currentIndexChanged.connect")
    # 切替（ホイール／ドロップダウン共通）で触った扱い＋記憶
    assert "def _on_be_index_changed" in dialog
    assert "settings.be_last_mail = mail" in befield
    # 同じメアドでパスワード違いへ切り替えたらBE確認をやり直す
    assert "_be_confirmed_key" in dialog
    assert "_be_confirmed_label" not in dialog
    # 投稿時は従来どおり Cookie を消してからログインし直す
    assert "clear_be_cookies(self.poster.jar)" in dialog
    # 送信中はBE欄を触れない（実際に書いたアカウントと
    # 記憶が食い違わない）。結果・エラー・直接投稿の同期
    # 例外で元へ戻る
    assert dialog.count("_set_be_controls_posting(True)") == 1
    assert dialog.count("_set_be_controls_posting(False)") == 3
    # アカウント無しは空欄にせず理由を表示する
    assert 'setPlaceholderText("BEアカウントなし")' in dialog


def test_profile_copy_does_not_carry_be_last_mail():
    profiles = _src("profiles.py")
    sensitive = profiles[profiles.index("_SENSITIVE_KEYS"):]
    sensitive = sensitive[:sensitive.index("}")]
    assert '"be_last_mail"' in sensitive


def test_initial_index_same_mail_multiple_rows():
    # 同じメアドでパスワード違いの行が複数あるとき、前回
    # 選んだ行（何番目の同名行か）へ戻る。メアドだけの
    # 記憶だと先頭の同名行へ戻ってしまう
    from openjane.bewheel import occurrence_of
    mails = ["a@example.jp", "b@example.jp", "a@example.jp",
             "a@example.jp"]
    assert occurrence_of(mails, 0) == 0
    assert occurrence_of(mails, 2) == 1
    assert occurrence_of(mails, 3) == 2
    assert initial_index(mails, "a@example.jp", 2) == 3
    assert initial_index(mails, "a@example.jp", 1) == 2
    # 同名行が減っていたら最後の同名行へ寄せる
    assert initial_index(mails[:3], "a@example.jp", 5) == 2
    # 壊れた occurrence は先頭の同名行
    assert initial_index(mails, "a@example.jp", -1) == 0
    assert initial_index(mails, "a@example.jp", True) == 0


def test_be_last_occurrence_survives_restart_and_sanitizes(tmp_path):
    path = tmp_path / "config.json"
    Settings(be_last_mail="a@example.jp",
             be_last_occurrence=2,
             credential_storage="plain").save(path)
    loaded = Settings.load(path)
    assert loaded.be_last_mail == "a@example.jp"
    assert loaded.be_last_occurrence == 2
    path.write_text('{"be_last_occurrence": "x"}',
                    encoding="utf-8")
    assert Settings.load(path).be_last_occurrence == 0
    path.write_text('{"be_last_occurrence": -3}',
                    encoding="utf-8")
    assert Settings.load(path).be_last_occurrence == 0


def test_be_account_repr_hides_password():
    # ログ・例外表示にアカウントを出してもパスワードが
    # 漏れない（表示ラベルがメアドだけなのと揃える）
    from openjane.be import BEAccount
    account = BEAccount("a@example.jp", "secret-pw")
    assert "secret-pw" not in repr(account)
    assert account.label == "a@example.jp"


def test_profile_copy_does_not_carry_be_last_occurrence():
    profiles = _src("profiles.py")
    sensitive = profiles[profiles.index("_SENSITIVE_KEYS"):]
    sensitive = sensitive[:sensitive.index("}")]
    assert '"be_last_occurrence"' in sensitive
