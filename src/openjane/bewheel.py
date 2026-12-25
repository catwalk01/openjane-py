"""BE欄のホイール切替（純粋ロジック）。

書き込み画面の BE アカウント欄にカーソルを乗せて
ホイールを回すと、BEIDList.txt（configフォルダ）から
読み込んだアカウントを順に切り替える。表示はメアド
だけ（パスワードは出さない）。
"""

from __future__ import annotations

# ホイール1ノッチ分の angleDelta（Qt の標準値）
NOTCH_UNITS = 120
# タッチパッドの pixelDelta はこのピクセル数で1件分とみなす
PIXELS_PER_STEP = 40


def wheel_units(angle_y: int, pixel_y: int) -> int:
    """ホイールイベント1回分を angleDelta 換算の量にする。

    angleDelta があればそちら（マウスホイール）、無ければ
    pixelDelta（タッチパッド）を換算する。どちらも無ければ0。
    """
    if angle_y:
        return int(angle_y)
    if pixel_y:
        return int(pixel_y) * NOTCH_UNITS // PIXELS_PER_STEP
    return 0


def accumulate_steps(units: int, remainder: int) -> tuple[int, int]:
    """ホイール量を「何件進めるか」と余りに分ける。

    下向き（units<0）で次のアカウント、上向きで前のアカウント。
    1ノッチ未満の量（タッチパッドの細かいスクロール）は
    remainder に貯めて、たまったら1件進める。方向が逆転
    したら貯めた分は捨てる（逆向きに余分に進まない）。
    返り値は (進める件数, 新しい余り)。件数は下向きが正。
    """
    if not units:
        return 0, remainder
    if remainder and (remainder > 0) != (units > 0):
        remainder = 0
    total = remainder + units
    # 下向き（total<0）を正の件数、上向きを負の件数にする。
    # 余りは消費しなかった分（符号は total と同じ）。
    steps = abs(total) // NOTCH_UNITS
    if total > 0:
        steps = -steps
    return steps, total + steps * NOTCH_UNITS


def cycled_index(current: int, count: int, steps: int) -> int:
    """steps 件進めた先のインデックス（端で反対側へ回る）。

    アカウントが無い／1件だけなら現在値をそのまま返す
    （無い場合は -1 のまま）。
    """
    if count <= 0:
        return -1
    if count == 1:
        return 0
    if current < 0:
        # 未選択（選んだアカウントが見つからない等）からは、
        # 下向きで先頭、上向きで末尾へ入る。先頭基準で
        # 進めると下向き1ノッチで2件目へ飛んでしまう
        if steps > 0:
            return (steps - 1) % count
        if steps < 0:
            return (count + steps) % count
        return -1
    base = current if current < count else 0
    return (base + steps) % count


def occurrence_of(mails: list[str], index: int) -> int:
    """index のメアドが一覧で何番目の同名行か（0始まり）。

    同じメアドでパスワード違いの行が複数あるとき、メアド
    だけの記憶（be_last_mail）ではどの行か分からず次回
    先頭の同名行へ戻ってしまうため、行の順番も覚える。
    パスワード自体は記憶しない。
    """
    if not 0 <= index < len(mails):
        return 0
    return mails[:index].count(mails[index])


def initial_index(mails: list[str], last_mail: str,
                  occurrence: int = 0) -> int:
    """最初に選ぶアカウントの位置。

    前回選んだメアド（be_last_mail）が一覧にあればそれ
    （同名行が複数あれば occurrence 番目の行。行数が
    減っていたら最後の同名行へ寄せる）、無ければ先頭
    （設定のBEメールが先頭に入る従来動作）。
    一覧が空なら -1。
    """
    if not mails:
        return -1
    last = (last_mail or "").strip()
    if last:
        matches = [i for i, mail in enumerate(mails)
                   if mail == last]
        if matches:
            if isinstance(occurrence, bool) or not isinstance(
                    occurrence, int) or occurrence < 0:
                occurrence = 0
            return matches[min(occurrence, len(matches) - 1)]
    return 0
