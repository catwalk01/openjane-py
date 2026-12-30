"""動画プレイヤーのボリュームノーマライズ（純粋ロジック）。

QtMultimedia の QAudioBufferOutput で再生中のデコード済み
音声レベルを監視し、QAudioOutput の音量を緩やかに寄せる。
音声そのものを加工するコンプレッサ／リミッタではないため、
瞬間的なピークや冒頭数秒の音量差は完全には均せない。
また QAudioOutput は最大でも等倍（1.0）までしか上げられ
ないので、極端に小さい動画を持ち上げる力にも上限がある。

手動音量スライダーは「目標の大きさ」として扱う。目標RMSは
手動音量 × TARGET_RMS_AT_FULL_VOLUME で、自動調整した実効
音量を手動音量として保存し直すことはしない。
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass

# 手動音量1.0のときの目標RMS（-20 dBFS）。手動0.8なら
# 目標RMS 0.08（約-21.9 dBFS）になる。
TARGET_RMS_AT_FULL_VOLUME = 0.10
# これより静かな区間は無音／間として推定に使わない
# （間を埋めようとしてノイズを持ち上げない）。
SILENCE_GATE_DB = -55.0
# ピーク側の上限（約-1 dBFS）。RMSだけ合わせると
# ピークの大きい動画で割れるため、こちらでも抑える。
PEAK_CEILING = 0.89
# 実効音量の下限。これ未満へは下げない（無音化しない）。
MIN_EFFECTIVE_VOLUME = 0.02
# レベル推定の時定数と、ゲインを動かす速さ。
# 下げる方は大音量から守るため速く、上げる方は
# ポンピング（音量がうねる感じ）を避けるため遅くする。
LEVEL_TIME_CONSTANT_MS = 2500.0
GAIN_DOWN_DB_PER_SECOND = 6.0
GAIN_UP_DB_PER_SECOND = 2.0
# 1バッファで調べるサンプル数の上限（GUIを塞がない）。
MAX_SAMPLES_PER_BUFFER = 16384


def sanitize_volume_normalize(value) -> bool:
    """明示的な True のときだけオン（既定オフ）。"""
    return value is True


@dataclass(frozen=True)
class AudioLevel:
    rms: float
    peak: float

    @property
    def rms_db(self) -> float:
        return _to_db(self.rms)

    @property
    def peak_db(self) -> float:
        return _to_db(self.peak)


def _to_db(value: float) -> float:
    if value <= 0 or not math.isfinite(value):
        return -120.0
    return 20.0 * math.log10(value)


def _from_db(value: float) -> float:
    return 10.0 ** (value / 20.0)


_FORMATS = {
    # sample_format名: (struct書式, バイト数, 割る数, 中心)
    "uint8": ("B", 1, 128.0, 128.0),
    "int16": ("h", 2, 32768.0, 0.0),
    "int32": ("i", 4, 2147483648.0, 0.0),
    "float": ("f", 4, 1.0, 0.0),
}


def level_from_pcm(data, sample_format: str) -> AudioLevel | None:
    """PCMバイト列からRMS／ピーク（0〜1程度）を測る。

    sample_format は QAudioFormat.SampleFormat の名前
    （UInt8 / Int16 / Int32 / Float）。未知形式・空・
    壊れたデータは None。ホストのエンディアン前提
    （Qtのサンプルはホスト順）。
    """
    spec = _FORMATS.get(str(sample_format).strip().lower())
    if spec is None or data is None:
        return None
    try:
        raw = bytes(data)
    except (TypeError, ValueError):
        return None
    fmt, size, scale, center = spec
    count = len(raw) // size
    if count <= 0:
        return None
    # 大きいバッファは均等に間引いて調べる
    step = max(1, count // MAX_SAMPLES_PER_BUFFER)
    unpack = struct.Struct("<" + fmt).unpack_from \
        if size > 1 else None
    total = 0.0
    peak = 0.0
    seen = 0
    for index in range(0, count, step):
        if unpack is not None:
            value = unpack(raw, index * size)[0]
        else:
            value = raw[index]
        sample = (float(value) - center) / scale
        if not math.isfinite(sample):
            continue
        total += sample * sample
        peak = max(peak, abs(sample))
        seen += 1
    if seen <= 0:
        return None
    return AudioLevel(rms=math.sqrt(total / seen), peak=peak)


class VolumeNormalizeController:
    """動画1本分のレベル推定と実効音量の計算。

    最初の有効なレベルが測れるまでは手動音量そのまま。
    無音区間では推定もゲインも動かさない。
    """

    def __init__(self) -> None:
        self._level_db: float | None = None
        self._peak_db: float | None = None
        self._effective: float | None = None
        self._manual: float | None = None

    def reset(self) -> None:
        """シーク／先頭再生などで推定を捨てる。

        実効音量は保持し、次の測定から緩やかに寄せ直す
        （急に手動音量へ戻って大音量にならないため）。
        """
        self._level_db = None
        self._peak_db = None

    @property
    def measured(self) -> bool:
        return self._effective is not None

    def effective_volume(self, manual_volume: float) -> float:
        manual = _clamp_volume(manual_volume)
        if manual <= 0.0:
            return 0.0
        self._manual = manual
        if self._effective is None:
            return manual
        return _clamp_volume(self._effective)

    def update(self, level: AudioLevel | None, *,
               manual_volume: float,
               duration_ms: float) -> float:
        """レベル1バッファ分を取り込み、実効音量を返す。"""
        manual = _clamp_volume(manual_volume)
        if manual <= 0.0:
            return 0.0
        if level is None or level.rms_db < SILENCE_GATE_DB:
            return self.effective_volume(manual)
        dt = duration_ms if _finite_positive(duration_ms) else 20.0
        dt = min(max(dt, 1.0), 1000.0)
        if self._level_db is None:
            self._level_db = level.rms_db
            self._peak_db = level.peak_db
        else:
            alpha = 1.0 - math.exp(
                -dt / LEVEL_TIME_CONSTANT_MS)
            self._level_db += alpha * (
                level.rms_db - self._level_db)
            # ピークは上がるのは速く、下がるのは遅く
            if level.peak_db > self._peak_db:
                self._peak_db = level.peak_db
            else:
                self._peak_db += alpha * (
                    level.peak_db - self._peak_db)
        desired = self._desired_volume(manual)
        if self._effective is None:
            # 最初の測定では手動音量から緩やかに寄せる。
            # ただし大音量側は速めに下げる（下のslewで処理）
            self._effective = manual
        current_db = _to_db(max(self._effective,
                                MIN_EFFECTIVE_VOLUME))
        desired_db = _to_db(max(desired, MIN_EFFECTIVE_VOLUME))
        if desired_db < current_db:
            step = GAIN_DOWN_DB_PER_SECOND * dt / 1000.0
            current_db = max(desired_db, current_db - step)
        else:
            step = GAIN_UP_DB_PER_SECOND * dt / 1000.0
            current_db = min(desired_db, current_db + step)
        self._effective = _clamp_volume(_from_db(current_db))
        if self._effective > 0.0:
            self._effective = max(self._effective,
                                  MIN_EFFECTIVE_VOLUME)
        return self.effective_volume(manual)

    def manual_changed(self, manual_volume: float) -> float:
        """手動音量変更を即反映する。

        測定済みなら新しい目標へ一気に寄せるのではなく、
        目標との差を保ったまま実効音量を比例させる
        （スライダーを上げればその分大きくなる）。
        """
        manual = _clamp_volume(manual_volume)
        if manual <= 0.0:
            self._manual = manual
            return 0.0
        if self._effective is not None \
                and self._manual is not None \
                and self._manual > 0.0:
            # 目標が手動音量に比例するので、実効音量も
            # 同じ比率で動かす（スライダー操作が即効く）
            self._effective = _clamp_volume(
                self._effective * manual / self._manual)
        elif self._level_db is not None:
            self._effective = self._desired_volume(manual)
        self._manual = manual
        return self.effective_volume(manual)

    def _desired_volume(self, manual: float) -> float:
        target_rms = TARGET_RMS_AT_FULL_VOLUME * manual
        desired = target_rms / max(_from_db(self._level_db), 1e-9)
        if self._peak_db is not None:
            peak = _from_db(self._peak_db)
            if peak > 0:
                desired = min(desired, PEAK_CEILING / peak)
        return _clamp_volume(desired)


def _clamp_volume(value) -> float:
    try:
        volume = float(value)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(volume):
        return 0.0
    return max(0.0, min(1.0, volume))


def _finite_positive(value) -> bool:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False
    return math.isfinite(number) and number > 0
