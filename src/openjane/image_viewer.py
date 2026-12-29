"""画像ビューア（タブ式・見開き対応）。

- 画像を開くたびにタブを追加する（同じURLは既存タブへ）
- 見開き（二画面）: 現在のタブと次のタブの画像を左右に並べる。
  右開き（マンガ式: 現在が右・次が左）/ 左開きを切替可能
- タブバー上のホイール、Ctrl+ホイール、フィット表示中のホイールで
  タブ移動。原寸表示中の通常ホイールはスクロール
- 右クリックメニュー: 外部ブラウザ / URLコピー / 画像保存 /
  画像コピー / 次・前 / 見開き・右開き・フィット切替 / タブを閉じる

取得は VwCache（キャッシュ）＋ run_async の非同期取得。
コールバックは run_async の仕組みでGUIスレッドに届く。
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from PySide6.QtCore import (QBuffer, QByteArray, QEvent, QIODevice,
                            QSize, Qt, QTimer, Slot)
from PySide6.QtGui import (QGuiApplication, QImageReader, QMovie,
                           QPixmap)
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from .asyncutil import _fail_reason, run_async
from .net import fetch
from .viewerswitch import switch_button_label, switch_button_state


# --- 純粋ロジック（テスト対象） -------------------------------------

def image_cache_path(cache_dir: Path, url: str) -> Path:
    """VwCache 内のキャッシュファイル（ビューアとサムネイルで共通）。

    同じURLは同じファイルになるので、スレビューの BE アイコンや
    サムネイルで取得した画像をビューアでも再利用できる。
    """
    digest = hashlib.sha256(url.encode()).hexdigest()
    return cache_dir / f"{digest}.vch"


def delete_image_cache_files(cache_dir, urls):
    """指定URLの VwCache ファイルだけを消す。

    戻り値 (消えたURLの集合, 無かったURLの集合, エラー文の列)。
    URLは重複除去し、空・非文字列は無視する。消すのは
    image_cache_path が指す .vch だけで、フォルダ内の
    他のファイルには触らない。
    """
    deleted: set[str] = set()
    missing: set[str] = set()
    errors: list[str] = []
    if cache_dir is None:
        return deleted, missing, errors
    seen: set[str] = set()
    for url in urls or []:
        if not isinstance(url, str):
            continue
        url = url.strip()
        if not url or url in seen:
            continue
        seen.add(url)
        path = image_cache_path(Path(cache_dir), url)
        try:
            if path.is_file():
                path.unlink()
                deleted.add(url)
            else:
                missing.add(url)
        except OSError as e:
            errors.append(f"{url}: {e}")
    return deleted, missing, errors

def spread_indices(current: int, count: int, two_page: bool,
                   right_to_left: bool) -> tuple[int, int | None]:
    """見開きで左右に置くタブ番号 (左, 右) を返す。

    単画面、または次が無い場合は (current, None)。
    右開き: 現在が右・次が左。左開き: 現在が左・次が右。
    """
    if not two_page or current < 0 or current + 1 >= count:
        return (current, None)
    if right_to_left:
        return (current + 1, current)
    return (current, current + 1)


def spread_slot_widths(viewport_width: int,
                       spread: bool) -> tuple[int, int]:
    """左右スロット幅。見開き時は合計が表示幅と一致し、
    中央に余白を作らない（奇数幅は右側へ1px寄せる）。
    単画面は従来どおり左右余白分を引いた幅を左に返す。"""
    width = max(int(viewport_width), 1)
    if not spread:
        return (max(width - 4, 1), 0)
    left = width // 2
    return (max(left, 1), max(width - left, 1))


def spread_alignment(slot: int, spread: bool) -> str:
    """画像の水平寄せ。見開き時は左ページを右端、右ページを
    左端へ寄せて中央で接するようにし、単画面は中央。"""
    if not spread:
        return "center"
    return "right" if slot == 0 else "left"


def wheel_step(angle_delta_y: int) -> int:
    """ホイール量からタブ移動方向（+1=次 / -1=前 / 0=なし）。"""
    if angle_delta_y < 0:
        return 1
    if angle_delta_y > 0:
        return -1
    return 0


def next_index(current: int, count: int, step: int,
               two_page: bool = False) -> int:
    """次/前タブ番号。見開き時は2枚ずつ進む（端では1枚）。"""
    if count <= 0:
        return -1
    move = step * (2 if two_page else 1)
    return max(0, min(count - 1, current + move))


def batch_image_order(existing: list, selected: list) -> tuple[list, int]:
    """選択画像を連続した並びで開くためのタブ順と現在位置。

    既に開いている選択画像は元の位置から外し、選択順の
    ブロックとして、最初にあった選択画像の位置（無ければ
    末尾）へ置く。見開きの相手が選択順の次になるように
    するためで、選択外タブの相対順は保つ。
    selected は重複除去済みを前提とする。
    """
    if not selected:
        return list(existing), -1
    selected_set = set(selected)
    rest = [url for url in existing if url not in selected_set]
    positions = [i for i, url in enumerate(existing)
                 if url in selected_set]
    insert_at = min(positions) if positions else len(rest)
    insert_at = min(insert_at, len(rest))
    order = rest[:insert_at] + list(selected) + rest[insert_at:]
    return order, insert_at


def reorder(items: list, from_index: int, to_index: int) -> list:
    """タブのドラッグ並べ替えに合わせて中身の並びも動かす。"""
    items = list(items)
    if 0 <= from_index < len(items) and 0 <= to_index < len(items):
        items.insert(to_index, items.pop(from_index))
    return items


def clamp_geometry(values, screens) -> tuple[int, int, int, int] | None:
    """保存した [x, y, w, h] を検証し、画面内に収まる形に直す。

    screens は各画面の (x, y, w, h)。値が壊れていれば None。
    モニタを外した後など保存位置が画面外なら、重なりが最大の
    画面（無ければ先頭画面）の中へ寄せる。
    """
    try:
        raw = list(values)
    except TypeError:
        return None
    if len(raw) != 4:
        return None
    import math
    coords = []
    for value in raw:
        # NaN/Infinity・bool・巨大値は int() で落ちる／
        # 画面外へ飛ぶため、有限数だけ受ける
        if isinstance(value, bool) \
                or not isinstance(value, (int, float)) \
                or (isinstance(value, float)
                    and not math.isfinite(value)):
            return None
        coords.append(max(-100000, min(100000, int(value))))
    x, y, w, h = coords
    if w < 200 or h < 150 or not screens:
        return None
    def overlap(sx, sy, sw, sh):
        return (max(0, min(x + w, sx + sw) - max(x, sx))
                * max(0, min(y + h, sy + sh) - max(y, sy)))
    sx, sy, sw, sh = max(screens, key=lambda scr: overlap(*scr))
    w, h = min(w, sw), min(h, sh)
    x = min(max(x, sx), sx + sw - w)
    y = min(max(y, sy), sy + sh - h)
    return (x, y, w, h)


def tab_title(url: str, limit: int = 24) -> str:
    """タブ表示名（URL末尾のファイル名）。"""
    name = url.split("?")[0].rstrip("/").rsplit("/", 1)[-1]
    name = name or url
    return name if len(name) <= limit else name[:limit - 1] + "…"


# 大きすぎるGIFはフレーム展開で固まるため静止画表示にする上限
MAX_ANIMATED_GIF_BYTES = 64 * 1024 * 1024
MAX_ANIMATED_GIF_PIXELS = 16 * 1024 * 1024


def _gif_skip_sub_blocks(body: bytes, pos: int) -> int | None:
    while pos < len(body):
        size = body[pos]
        pos += 1
        if size == 0:
            return pos
        pos += size
        if pos > len(body):
            return None
    return None


def gif_info(body) -> tuple[int, int, int] | None:
    """GIFの (幅, 高さ, フレーム数[2で打ち切り])。GIFでなければ None。

    拡張ブロック・画像記述子を辿って数えるので、圧縮データ中に
    たまたま現れるバイト列をフレームと誤認しない。途中で切れた
    フレームは数えない。
    """
    if not isinstance(body, (bytes, bytearray)) or len(body) < 13:
        return None
    if bytes(body[:6]) not in (b"GIF87a", b"GIF89a"):
        return None
    width = body[6] | (body[7] << 8)
    height = body[8] | (body[9] << 8)
    if width <= 0 or height <= 0:
        return None
    pos = 13
    packed = body[10]
    if packed & 0x80:
        pos += 3 * (2 ** ((packed & 0x07) + 1))
    frames = 0
    while pos < len(body):
        marker = body[pos]
        pos += 1
        if marker == 0x3B:  # trailer
            break
        if marker == 0x21:  # extension: label + sub-blocks
            if pos >= len(body):
                break
            pos = _gif_skip_sub_blocks(body, pos + 1)
            if pos is None:
                break
        elif marker == 0x2C:  # image descriptor
            if pos + 9 > len(body):
                break
            local_packed = body[pos + 8]
            pos += 9
            if local_packed & 0x80:
                pos += 3 * (2 ** ((local_packed & 0x07) + 1))
            if pos >= len(body):
                break
            pos = _gif_skip_sub_blocks(body, pos + 1)  # LZW最小符号長
            if pos is None:
                break
            frames += 1
            if frames >= 2:
                break
        else:
            break
    return (width, height, frames)


def animated_gif_note(body) -> tuple[bool, str]:
    """(アニメ再生してよいか, 再生しない理由)。静止画GIFは (False, "")。"""
    info = gif_info(body)
    if info is None or info[2] < 2:
        return (False, "")
    width, height, _frames = info
    if len(body) > MAX_ANIMATED_GIF_BYTES or \
            width * height > MAX_ANIMATED_GIF_PIXELS:
        return (False, "大きなGIFのため静止画表示")
    return (True, "")


def gif_loop_count(body) -> int | None:
    """GIFのループ指定（NETSCAPE2.0／ANIMEXTS1.0）を返す。

    拡張が無ければ None（1回だけ再生）。0 は無限ループ、
    正の値は「最初の再生のあと何回繰り返すか」（1なら計2回）。
    構造を辿って読むので、圧縮データ中の偶然の一致は拾わない。
    """
    if not isinstance(body, (bytes, bytearray)) or len(body) < 13:
        return None
    if bytes(body[:6]) not in (b"GIF87a", b"GIF89a"):
        return None
    pos = 13
    packed = body[10]
    if packed & 0x80:
        pos += 3 * (2 ** ((packed & 0x07) + 1))
    while pos < len(body):
        marker = body[pos]
        pos += 1
        if marker == 0x3B:  # trailer
            break
        if marker == 0x21:  # extension
            if pos >= len(body):
                break
            label = body[pos]
            pos += 1
            if label == 0xFF and pos < len(body):  # application ext
                size = body[pos]
                ident = bytes(body[pos + 1:pos + 1 + size])
                pos += 1 + size
                if ident in (b"NETSCAPE2.0", b"ANIMEXTS1.0"):
                    # 次のサブブロック: 03 01 <count lo> <count hi>
                    if pos + 4 <= len(body) and body[pos] == 3 \
                            and body[pos + 1] == 1:
                        return body[pos + 2] | (body[pos + 3] << 8)
                    return None
                pos = _gif_skip_sub_blocks(body, pos)
            else:
                pos = _gif_skip_sub_blocks(body, pos)
            if pos is None:
                break
        elif marker == 0x2C:  # image descriptor
            if pos + 9 > len(body):
                break
            local_packed = body[pos + 8]
            pos += 9
            if local_packed & 0x80:
                pos += 3 * (2 ** ((local_packed & 0x07) + 1))
            if pos >= len(body):
                break
            pos = _gif_skip_sub_blocks(body, pos + 1)
            if pos is None:
                break
        else:
            break
    return None


def gif_should_repeat(loop_count, repeats_done: int) -> bool:
    """再生終了後に繰り返すべきか。

    loop_count は gif_loop_count の値（None=1回だけ、0=無限、
    正=最初の再生のあとの繰り返し回数）。repeats_done は
    既に始まった繰り返しの回数（QMovie内部で回った分と
    手動で再開した分の合計）で、内部で回り切っていたら
    手動では繰り返さない。
    """
    if loop_count is None:
        return False
    if loop_count == 0:
        return True
    return repeats_done < loop_count


def gif_error_is_fatal(is_unknown_error: bool,
                       movie_valid: bool) -> bool:
    """QMovie の error を再生失敗として扱うべきか。

    CacheNone で再生すると、ループで先頭へ巻き戻るたびに
    QMovie が UnknownError を出す（Qt 6.12 で実測。再生自体は
    そのまま続いてフレームも進む）。これを失敗として扱うと
    1周した時点で静止画＋「再生できませんでした」へ落ち、
    サムネイルも1周で止まってしまう。妥当なままの
    UnknownError は無視し、InvalidData 等の具体的なエラーや
    妥当でなくなった場合だけ失敗として静止画へ縮退する。
    """
    if not movie_valid:
        return True
    return not is_unknown_error


def gif_stopped_unexpectedly(started: bool, not_running: bool,
                             paused: bool,
                             finished: bool = False) -> bool:
    """開始済みGIFが意図せず止まっているか（エラー停止の検出）。

    一時停止中（非表示で意図的に止めた分も一時停止で保持する）
    ・正常終了済み（finished）は対象外。正常終了をエラーと
    誤判定すると、再描画のたびに start() を繰り返して
    「再生できませんでした」へ落としてしまう。errorシグナルを
    取りこぼしても、同じエラーを出し続けないための判定。
    """
    return bool(started and not_running and not paused
                and not finished)


def restart_gif_movie(movie, buffer) -> bool:
    """止まったQMovieを先頭から再生し直す。

    CacheNone の QMovie は stop() 後の start() で入力デバイスを
    先頭へ戻さないことがあり（Qt 6.12 で実測。大きなGIFで
    途中位置から読み直して InvalidData になる）、開始後の
    jumpToFrame（途中フレームへの移動）でも同じく壊れる。
    そのため再開は「バッファを先頭へ戻してから start()」だけに
    し、途中位置へのジャンプはしない。非表示の間は stop() では
    なく一時停止で保持し、再表示で続きから再生する。
    """
    if movie is None:
        return False
    if buffer is not None:
        try:
            if not buffer.seek(0):
                return False
        except Exception:  # noqa: BLE001 — 再開失敗は呼び側で縮退
            return False
    movie.start()
    return True


def fit_size(width: int, height: int, max_width: int,
             max_height: int) -> tuple[int, int]:
    """縦横比を保って枠に収まる大きさ（拡大もする）。"""
    width, height = max(int(width), 1), max(int(height), 1)
    max_width, max_height = max(int(max_width), 1), max(int(max_height), 1)
    scale = min(max_width / width, max_height / height)
    return (max(1, round(width * scale)),
            max(1, round(height * scale)))


# --- ビューア本体 ----------------------------------------------------

class _ImagePage:
    """タブ1枚分の画像状態。

    target は ImageViewURLReplace.dat の補正結果
    （ImageTarget）。url は元リンク、fetch_url が実際に
    取得するURL（リファラ・抽出・キャッシュ限定も含む）。
    """

    def __init__(self, url: str, target=None):
        self.target = target
        self.url = target.original_url if target is not None else url
        self.fetch_url = target.url if target is not None else url
        self.pixmap: QPixmap | None = None
        self.body: bytes | None = None
        self.status = "読み込み中…"
        self.cache_path: Path | None = None
        self.load_started = False
        # キャッシュ削除で進める世代。取得中に削除された
        # 旧取得の完了が、消したキャッシュを書き戻したり
        # 古い画像を表示したりしないため
        self.load_generation = 0
        # アニメーションGIF再生状態（movie は表示時に作る）
        self.animated = False
        self.gif_paused = False
        self.gif_note = ""
        self.gif_size: tuple[int, int] | None = None
        self.gif_frame = 0
        # ループ指定（None=1回だけ、0=無限、正=繰り返し回数）と
        # 既に始まった繰り返し数・正常終了・最終フレーム。
        # finished をエラー停止と混同しないための状態
        self.gif_loop_count: int | None = None
        self.gif_repeats_done = 0
        self.gif_finished = False
        self.gif_prev_frame = 0
        self.gif_last_frame = 0
        self.gif_restarting = False
        self.movie = None
        self.movie_buffer = None
        self.movie_data = None  # QBufferの元データ（寿命を保持）
        self.movie_started = False
        # URL不明の旧キャッシュを実体で開いたときの強制モザイク
        self.force_mosaic = False

    @property
    def key(self) -> str:
        # 抽出型は元URLが同一性、それ以外は補正後URLで重複除去
        if self.target is not None and self.target.needs_extract:
            return self.url
        return self.fetch_url

    @property
    def tooltip(self) -> str:
        text = self.url
        if self.fetch_url and self.fetch_url != self.url:
            text = f"{self.url}\n→ {self.fetch_url}"
        if self.gif_note:
            text += f"\n{self.gif_note}"
        return text


class ImageViewerWidget(QWidget):
    """タブ式画像ビューア本体（ダイアログにもドックにも置ける）。"""

    def __init__(self, parent=None, *, cache_dir: Path | None = None,
                 proxy: str = "", decode=None, open_external=None,
                 two_page: bool = False, right_to_left: bool = True,
                 fit: bool = True, on_settings_changed=None,
                 replacer_provider=None, tab_wheel_provider=None,
                 delete_cache_handler=None, mosaic_provider=None,
                 mosaic_revealed=None, ng_url_handler=None,
                 on_switch_viewer=None,
                 switch_target_available=None,
                 on_pages_changed=None, on_cache_saved=None):
        super().__init__(parent)
        self.cache_dir = cache_dir
        self.proxy = proxy
        # $EXTRACT の抽出適用に使う現在の ImageURLReplacer
        self._replacer_provider = replacer_provider
        # decode(url, body) -> QPixmap | None（Susie対応は呼び出し側）
        self._decode = decode
        self._open_external = open_external
        self.two_page = two_page
        self.right_to_left = right_to_left
        self.fit = fit
        self._on_settings_changed = on_settings_changed
        # タブホイール設定（切替・方向反転・中クリック閉じ）。
        # 未指定なら既定（オン・下回しで次・中クリックで閉じる）
        self._tab_wheel_provider = tab_wheel_provider
        # キャッシュ削除は本体側（サムネイル・ステータス表示と
        # 一緒に処理する）。無ければビューア単独で消す
        self._delete_cache_handler = delete_cache_handler
        # モザイク判定は本体側（設定・NG URL・解除済み集合）。
        # 単独利用ではモザイクなし
        self._mosaic_provider = mosaic_provider
        self._mosaic_revealed = mosaic_revealed \
            if mosaic_revealed is not None else set()
        self._ng_url_handler = ng_url_handler
        # 動画ビューアへの切り替え（本体が show_media_viewer を
        # 渡す）。単独利用では切り替え先が無いので無効表示
        self._on_switch_viewer = on_switch_viewer
        self._switch_target_available = switch_target_available
        self._on_pages_changed = on_pages_changed
        # キャッシュ保存の通知（履歴索引への記録用）
        self._on_cache_saved = on_cache_saved
        self._tab_wheel_remainder = 0.0
        self._tab_middle_candidate = None
        self.pages: list[_ImagePage] = []
        # リサイズ直後はレイアウト未確定で viewport が旧サイズの
        # ことがあるため、確定後にもう一度フィットを当て直す
        # （全画面・ドック⇔窓・設定保存直後も同じ）。連続リサイズ
        # ではタイマーを再始動して1回にまとめる。eventFilter は
        # 生成途中でも呼ばれ得るので先に用意する
        self._last_viewport_size: tuple[int, int] | None = None
        self._fit_refresh_timer = QTimer(self)
        self._fit_refresh_timer.setSingleShot(True)
        self._fit_refresh_timer.timeout.connect(
            self._refresh_if_fit)

        self.tabs = QTabBar(self)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setExpanding(False)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(lambda _i: self._refresh())
        # ドラッグ並べ替えはタブだけ動くので pages も合わせる
        # （合わせないと表示・閉じる対象が別の画像になる）
        self.tabs.tabMoved.connect(self._on_tab_moved)
        self.tabs.installEventFilter(self)
        self.tabs.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu)
        self.tabs.customContextMenuRequested.connect(
            self._tab_context_menu)

        # 表示エリア（見開き時はラベル2枚を横並び）
        self._labels = [QLabel(self), QLabel(self)]
        for label in self._labels:
            label.installEventFilter(self)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setContentsMargins(0, 0, 0, 0)
            label.setMargin(0)
            # 読み込み中・失敗の文言（例外文字列で長くなり得る）が
            # スロット幅を超えてコンテナを広げ、フィット表示に
            # スクロールバーを出さないよう折り返す。画像表示には
            # 影響しない
            label.setWordWrap(True)
        container = QWidget(self)
        self._image_row = QHBoxLayout(container)
        self._image_row.setContentsMargins(0, 0, 0, 0)
        self._image_row.setSpacing(2)
        for label in self._labels:
            self._image_row.addWidget(label, 1)
        self.scroll = QScrollArea(self)
        self.scroll.setWidget(container)
        self.scroll.setWidgetResizable(True)
        self.scroll.viewport().installEventFilter(self)
        self.scroll.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu)
        self.scroll.customContextMenuRequested.connect(
            lambda pos: self._context_menu(
                self.scroll.viewport().mapToGlobal(pos)))

        # タブ行の右端に動画ビューアへの切り替えボタン。
        # フォーカスを持たせない（Space の GIF 一時停止等を
        # ボタンが奪わない。動画側の閉じるボタンと同じ作法）
        self.switch_btn = QPushButton(
            switch_button_label("video"), self)
        self.switch_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.switch_btn.setAutoDefault(False)
        self.switch_btn.setDefault(False)
        self.switch_btn.clicked.connect(
            lambda _checked=False: self.request_switch_viewer())
        tab_row = QHBoxLayout()
        tab_row.setContentsMargins(0, 0, 0, 0)
        tab_row.addWidget(self.tabs, 1)
        tab_row.addWidget(self.switch_btn)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(tab_row)
        layout.addWidget(self.scroll, 1)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.refresh_switch_button()

    # --- 動画ビューアへの切り替えボタン --------------------------
    def set_switch_viewer_handler(self, handler, available=None,
                                  on_pages_changed=None) -> None:
        self._on_switch_viewer = handler
        self._switch_target_available = available
        if on_pages_changed is not None:
            self._on_pages_changed = on_pages_changed
        self.refresh_switch_button()

    def refresh_switch_button(self) -> None:
        available = True
        if self._switch_target_available is not None:
            try:
                available = bool(
                    self._switch_target_available("video"))
            except Exception:  # noqa: BLE001 — 判定失敗で落とさない
                available = False
        enabled, tooltip = switch_button_state(
            "video", available,
            has_handler=self._on_switch_viewer is not None)
        self.switch_btn.setEnabled(enabled)
        self.switch_btn.setToolTip(tooltip)

    def request_switch_viewer(self) -> bool:
        if self._on_switch_viewer is None:
            self.refresh_switch_button()
            return False
        shown = bool(self._on_switch_viewer("video"))
        self.refresh_switch_button()
        return shown

    def _notify_pages_changed(self) -> None:
        # 自分のボタンと、もう一方のビューアのボタン（こちらが
        # 切り替え先になる）の有効状態をそろえる
        self.refresh_switch_button()
        if self._on_pages_changed is not None:
            self._on_pages_changed()

    def _page_mosaic_needed(self, page) -> bool:
        if page is None:
            return False
        if getattr(page, "force_mosaic", False) and \
                page.url not in self._mosaic_revealed:
            return True
        if self._mosaic_provider is None:
            return False
        try:
            return bool(self._mosaic_provider(
                [page.url, page.fetch_url]))
        except Exception:  # noqa: BLE001 — 判定失敗で落とさない
            return False

    def _toggle_page_mosaic(self, page) -> bool:
        """表示中ページのモザイクを解除／掛け直す。"""
        if page is None:
            return False
        urls = {page.url, page.fetch_url} - {""}
        if self._page_mosaic_needed(page):
            self._mosaic_revealed.update(urls)
            self._refresh()
            return True
        if urls & self._mosaic_revealed:
            self._mosaic_revealed.difference_update(urls)
            self._refresh()
            return True
        return False

    def forget_mosaic_reveals(self, pattern: str = "") -> None:
        """NG登録等で解除済みを戻す（pattern一致分だけ）。"""
        if not pattern:
            self._mosaic_revealed.clear()
        else:
            from .imagemask import url_ng_matches
            # 本体と共有した集合の同一性を保つ
            self._mosaic_revealed.difference_update({
                u for u in list(self._mosaic_revealed)
                if url_ng_matches(pattern, u)})
        self._refresh()

    def _refresh_if_fit(self) -> None:
        if self.fit:
            self._refresh()

    def _schedule_fit_refresh(self) -> None:
        if self.fit:
            self._fit_refresh_timer.start(0)

    # --- 開く / 閉じる ------------------------------------------------

    def open_image(self, url: str) -> int:
        """画像をタブで開く。既に開いていればそのタブへ移動。"""
        return self.open_images([url])[0]

    def open_cached_body(self, key: str, body: bytes, *,
                         force_mosaic: bool = False) -> int:
        """URL不明の旧キャッシュ実体をそのままタブで開く。

        key は ``cache:<ダイジェスト>`` 形式の同一性キーで、
        ネットワーク取得はしない。同じキーは既存タブへ移動。
        """
        for index, page in enumerate(self.pages):
            if page.url == key:
                page.force_mosaic = force_mosaic
                self.tabs.setCurrentIndex(index)
                self._refresh()
                self._notify_pages_changed()
                return index
        page = _ImagePage(key)
        page.force_mosaic = force_mosaic
        page.load_started = True
        self.pages.append(page)
        index = self.tabs.addTab(tab_title(key))
        self.tabs.setTabToolTip(index, "URL不明の旧キャッシュ")
        self.tabs.setCurrentIndex(index)
        if not self._set_body(page, body):
            page.status = "画像として読めませんでした"
            self._refresh()
        self._notify_pages_changed()
        return index

    def open_images(self, urls, *, two_page: bool | None = None
                    ) -> tuple[int, int, int]:
        """複数画像をまとめて開く。(現在位置, 新規数, 既存数)。

        選択順に連続するよう既存タブも並べ替え、先頭を選択
        する。two_page=True で見開きにし、右開き／左開きの
        設定はそのまま使う。取得は表示分（と次の見開き分）
        だけ始め、残りはページ送りで表示されたときに取る
        （まとめて開いただけで全件取得しない）。
        """
        # 文字列URLと ImageTarget（補正済み）の両方を受ける
        items: list[tuple[str, object]] = []
        seen: set[str] = set()
        for item in urls or []:
            if isinstance(item, str):
                url = item.strip()
                target = None
                key = url
            else:
                target = item
                url = target.original_url
                key = url if target.needs_extract else target.url
            if url and key not in seen:
                seen.add(key)
                items.append((key, target, url))
        if not items:
            return (-1, 0, 0)
        selected = [key for key, _t, _u in items]
        by_key = {page.key: page for page in self.pages}
        added = 0
        for key, target, url in items:
            page = by_key.get(key)
            if page is None:
                page = _ImagePage(url, target=target)
                by_key[key] = page
                added += 1
            else:
                if target is not None:
                    page.target = target
                    page.url = target.original_url
                    page.fetch_url = target.url
                if page.pixmap is None and page.load_started \
                        and page.status not in ("", "読み込み中…"):
                    # 前回失敗した画像は開き直しで再試行する
                    page.load_started = False
                    page.status = "読み込み中…"
        order, current = batch_image_order(
            [page.key for page in self.pages], selected)
        self.pages = [by_key[key] for key in order]
        # タブバーを作り直す。currentChanged の連発で途中状態を
        # 描かないようシグナルを止める（tabMoved も出ない）
        self.tabs.blockSignals(True)
        try:
            while self.tabs.count():
                self.tabs.removeTab(0)
            for page in self.pages:
                title_url = page.fetch_url \
                    if page.fetch_url != page.url else page.url
                index = self.tabs.addTab(tab_title(title_url))
                self.tabs.setTabToolTip(index, page.tooltip)
            self.tabs.setCurrentIndex(current)
        finally:
            self.tabs.blockSignals(False)
        if two_page is not None and two_page != self.two_page:
            self.two_page = two_page
            self._settings_changed()
        else:
            self._refresh()
        self._notify_pages_changed()
        return (current, added, len(selected) - added)

    def refresh_targets(self, replacer) -> None:
        """補正ルール再読込時に未取得ページを引き直す。

        取得済み・取得中のページはそのまま（表示中の画像を
        差し替えない）。未取得分は旧補正でサーバーへ行か
        ないよう新しいルールで解決し直す。
        """
        changed = False
        for page in self.pages:
            if page.load_started or page.pixmap is not None:
                continue
            if page.target is None and replacer is None:
                continue
            target = replacer.resolve(page.url, "open") \
                if replacer is not None else None
            page.target = target
            page.fetch_url = target.url \
                if target is not None else page.url
            page.status = "読み込み中…"
            changed = True
        if changed:
            for index, page in enumerate(self.pages):
                title_url = page.fetch_url \
                    if page.fetch_url != page.url else page.url
                self.tabs.setTabText(index, tab_title(title_url))
                self.tabs.setTabToolTip(index, page.tooltip)
            self._refresh()

    def _ensure_page_loaded(self, page: _ImagePage) -> None:
        """表示される画像の取得を1回だけ始める（キャッシュ優先）。"""
        if page.pixmap is not None or page.load_started:
            return
        page.load_started = True
        generation = page.load_generation
        target = page.target
        if target is not None and (target.blocked or target.flash):
            page.status = target.reason or \
                "ビューアで開けません"
            return
        if self.cache_dir is not None:
            try:
                self.cache_dir.mkdir(parents=True, exist_ok=True)
                candidates = (page.fetch_url, page.url) \
                    if target is not None and (
                        target.extracache
                        or target.needs_extract
                        or getattr(target, "via_extract", False)) \
                    else (page.fetch_url,)
                for candidate in candidates:
                    path = image_cache_path(
                        self.cache_dir, candidate)
                    if path.exists():
                        body = path.read_bytes()
                        if body:
                            page.cache_path = image_cache_path(
                                self.cache_dir, page.fetch_url)
                            if self._set_body(
                                    page, body, refresh=False):
                                return
                            # 壊れたキャッシュは捨てて取り直す
                            # （$EXTRACACHE は下で理由表示のみ）
                            for stale in candidates:
                                image_cache_path(
                                    self.cache_dir,
                                    stale).unlink(missing_ok=True)
                            break
                page.cache_path = image_cache_path(
                    self.cache_dir, page.fetch_url)
            except OSError:
                pass  # キャッシュが読めなければ取得に回す
        if target is not None and target.extracache:
            # $EXTRACACHE はサーバーへアクセスしない
            page.status = ("キャッシュがありません"
                           "（$EXTRACACHE のためサーバーへは"
                           "アクセスしません）")
            return
        if target is not None:
            from .image_url_replace import fetch_target_image
            replacer = self._replacer_provider() \
                if self._replacer_provider is not None else None
            run_async(
                self,
                lambda t=target: fetch_target_image(
                    t, self.cache_dir, self.proxy, fetch,
                    image_cache_path, replacer=replacer,
                    allow_cache_write=False),
                lambda packed, p=page, g=generation:
                self._on_target_loaded(p, packed, generation=g))
            return
        run_async(self, lambda u=page.url: fetch(u, proxy=self.proxy),
                  lambda r, p=page, g=generation:
                  self._on_loaded(p, r, generation=g))

    def _on_target_loaded(self, page: _ImagePage, packed,
                          generation=None) -> None:
        if generation is not None and \
                generation != page.load_generation:
            return  # 取得中にキャッシュ削除で無効化された
        result, _from_cache, final = packed
        page.target = final
        page.fetch_url = final.url
        if self.cache_dir is not None:
            page.cache_path = image_cache_path(
                self.cache_dir, final.url)
        self._on_loaded(page, result, generation=generation)

    def _on_tab_moved(self, from_index: int, to_index: int) -> None:
        self.pages = reorder(self.pages, from_index, to_index)
        self._refresh()

    def close_tab(self, index: int) -> None:
        if not 0 <= index < len(self.pages):
            return
        self._discard_movie(self.pages[index])
        del self.pages[index]
        self.tabs.removeTab(index)
        self._refresh()
        self._notify_pages_changed()

    def close_other_tabs(self, keep: int) -> None:
        for i in range(len(self.pages) - 1, -1, -1):
            if i != keep:
                self.close_tab(i)

    def current_page(self) -> _ImagePage | None:
        index = self.tabs.currentIndex()
        return self.pages[index] if 0 <= index < len(self.pages) \
            else None

    def move_tab(self, step: int) -> None:
        index = next_index(self.tabs.currentIndex(), len(self.pages),
                           step, two_page=self.two_page)
        if index >= 0:
            self.tabs.setCurrentIndex(index)

    # --- 取得 ---------------------------------------------------------

    def _on_loaded(self, page: _ImagePage, result,
                   generation=None) -> None:
        if page not in self.pages:
            return  # 取得中にタブが閉じられた
        if generation is not None and \
                generation != page.load_generation:
            return  # 取得中にキャッシュ削除で無効化された
        if result.status != 200:
            page.status = f"取得に失敗（{_fail_reason(result)}）"
            self._refresh()
            return
        if self._set_body(page, result.body) \
                and page.cache_path is not None:
            # デコードできたものだけキャッシュへ（壊れた
            # レスポンスを残すと次回も同じ失敗になる）。
            # 補正後URLと元URLの両方で引けるようにする
            try:
                page.cache_path.parent.mkdir(
                    parents=True, exist_ok=True)
                page.cache_path.write_bytes(result.body)
                if self._on_cache_saved is not None:
                    self._on_cache_saved(
                        page.fetch_url, page.url,
                        len(result.body))
                if page.url != page.fetch_url and getattr(
                        page.target, "via_extract", False):
                    # 元URLキーへ書くのは $EXTRACT の
                    # ページ取得省略用だけ（衝突防止）
                    image_cache_path(
                        page.cache_path.parent,
                        page.url).write_bytes(result.body)
                    if self._on_cache_saved is not None:
                        self._on_cache_saved(
                            page.url, page.url,
                            len(result.body))
            except OSError:
                pass

    def _set_body(self, page: _ImagePage, body: bytes,
                  refresh: bool = True) -> bool:
        pixmap = self._decode(page.fetch_url, body) \
            if self._decode else None
        if pixmap is None:
            pixmap = QPixmap()
            if not pixmap.loadFromData(body):
                pixmap = None
        if pixmap is None:
            page.status = "画像として読めませんでした"
            if refresh:
                self._refresh()
            return False
        self._discard_movie(page)
        page.pixmap = pixmap
        page.body = body
        page.animated, page.gif_note = animated_gif_note(body)
        info = gif_info(body)
        page.gif_size = (info[0], info[1]) if info else None
        page.gif_paused = False
        page.gif_frame = 0
        page.gif_loop_count = gif_loop_count(body) \
            if page.animated else None
        page.gif_repeats_done = 0
        page.gif_finished = False
        page.gif_prev_frame = 0
        page.gif_last_frame = 0
        page.gif_restarting = False
        page.status = ""
        if refresh:
            self._refresh()
        return True

    def forget_pages(self, urls) -> int:
        """指定URLの保持画像を捨て、表示分は取り直す。

        キャッシュ削除後に古い画像が残って再取得できない
        状態にしない。取得中の旧結果は世代で捨てる。
        戻り値は対象ページ数。
        """
        targets = {u.strip() for u in urls or []
                   if isinstance(u, str) and u.strip()}
        if not targets:
            return 0
        count = 0
        for page in self.pages:
            if targets & {page.url, page.fetch_url, page.key}:
                page.load_generation += 1
                self._discard_movie(page)
                page.animated = False
                page.gif_note = ""
                page.gif_size = None
                page.gif_loop_count = None
                page.gif_repeats_done = 0
                page.gif_finished = False
                page.gif_prev_frame = 0
                page.gif_last_frame = 0
                page.gif_restarting = False
                page.pixmap = None
                page.body = None
                page.load_started = False
                page.cache_path = None
                page.status = "読み込み中…"
                count += 1
        if count:
            self._refresh()
        return count

    def delete_cache_for_pages(self, pages) -> None:
        """ページ群のキャッシュ削除（右クリックメニュー用）。"""
        pages = list(pages or [])
        if self._delete_cache_handler is not None:
            # 本体側は元URLから補正後・抽出最終キーまで広げる。
            # 元と補正後を別対象として渡すと件数が膨らみ、
            # 補正後URLを再補正して別キーを消す恐れもある
            urls = []
            for page in pages:
                if page.url and page.url not in urls:
                    urls.append(page.url)
            if urls:
                self._delete_cache_handler(urls)
            return
        urls = []
        for page in pages:
            for url in (page.url, page.fetch_url):
                if url and url not in urls:
                    urls.append(url)
        if not urls:
            return
        # 本体なしの単独利用: ファイルと保持画像だけ消して
        # 表示分を取り直す
        delete_image_cache_files(self.cache_dir, urls)
        self.forget_pages(urls)

    # --- GIF再生 ------------------------------------------------------

    def _discard_movie(self, page: _ImagePage) -> None:
        page.movie_started = False
        page.gif_restarting = False
        if page.movie is not None:
            page.movie.stop()
            # バッファは movie の子にしてある。ここで先に
            # close すると、deleteLater 待ちの movie が閉じた
            # デバイスを読んで警告を出すため、破棄は movie と
            # 一緒に任せる
            page.movie.deleteLater()
            page.movie = None
        page.movie_buffer = None
        page.movie_data = None

    def _stop_movie(self, page: _ImagePage) -> None:
        """非表示タブの再生を止める（再表示時に続きから）。

        stop() すると CacheNone の再開で入力位置が戻らず
        静止画へ落ちるため、一時停止で保持する（再開方法は
        restart_gif_movie の注記参照）。
        """
        movie = page.movie
        if movie is not None and \
                movie.state() == QMovie.MovieState.Running:
            if not page.gif_finished:
                page.gif_frame = max(movie.currentFrameNumber(), 0)
            movie.setPaused(True)

    def _movie_for(self, page: _ImagePage):
        if page.movie is not None:
            return page.movie
        if not page.animated or not page.body:
            return None
        # 元のQByteArrayもページに保持する（一時オブジェクトの
        # 寿命に依存して再生途中でデータが消える経路を作らない）
        data = QByteArray(page.body)
        buffer = QBuffer(data, self)
        if not buffer.open(QIODevice.OpenModeFlag.ReadOnly):
            page.animated = False
            page.gif_note = "GIFを再生できませんでした（静止画表示）"
            buffer.deleteLater()
            return None
        movie = QMovie(buffer, b"gif", self)
        buffer.setParent(movie)
        # 全フレームをメモリへ溜めない（大きなGIF対策）。
        # CacheNone ではループ巻き戻りごとに UnknownError が
        # 出るが、再生は続くのでエラー判定側で無視する
        # （gif_error_is_fatal）
        movie.setCacheMode(QMovie.CacheMode.CacheNone)
        # error(QImageReader::ImageReaderError) を素のlambdaで
        # 受けると、実機で列挙型を変換できずスロットが呼ばれず
        # エラーが繰り返し出た。型宣言したスロットで受ける
        movie.error.connect(self._movie_error_slot)
        movie.finished.connect(self._movie_finished_slot)
        # QMovie内部でループした分を数え、手動再開と二重に
        # 繰り返さない（frameChanged(int) も型宣言スロットで）
        movie.frameChanged.connect(self._movie_frame_slot)
        page.movie_data = data
        page.movie_buffer = buffer
        page.movie = movie
        return movie

    def _page_for_movie(self, movie) -> _ImagePage | None:
        for page in self.pages:
            if page.movie is movie:
                return page
        return None

    @Slot(QImageReader.ImageReaderError)
    def _movie_error_slot(self, error) -> None:
        movie = self.sender()
        page = self._page_for_movie(movie)
        if page is None:
            return
        if not gif_error_is_fatal(
                error == QImageReader.ImageReaderError.UnknownError,
                movie.isValid()):
            # ループ巻き戻り時の見かけのエラー。再生は
            # 続いているので静止画へ落とさない
            return
        detail = ""
        try:
            detail = movie.lastErrorString().strip()
        except Exception:  # noqa: BLE001 — 理由取得で落とさない
            detail = ""
        self._on_movie_error(page, detail)

    @Slot()
    def _movie_finished_slot(self) -> None:
        page = self._page_for_movie(self.sender())
        if page is not None:
            self._on_movie_finished(page)

    @Slot(int)
    def _movie_frame_slot(self, frame: int) -> None:
        page = self._page_for_movie(self.sender())
        if page is None:
            return
        frame = max(int(frame), 0)
        # フレーム番号が巻き戻ったら QMovie 内部で1回
        # 繰り返しが始まった。手動再開・位置復元の
        # jumpToFrame は gif_restarting で除く
        if not page.gif_restarting and frame < page.gif_prev_frame:
            page.gif_repeats_done += 1
        page.gif_prev_frame = frame
        page.gif_last_frame = max(page.gif_last_frame, frame)

    def _on_movie_error(self, page: _ImagePage, detail: str = "",
                        refresh: bool = True) -> None:
        if page not in self.pages or not page.animated:
            return
        page.animated = False
        page.gif_note = "GIFを再生できませんでした（静止画表示）"
        if detail:
            page.gif_note += f": {detail[:120]}"
        self._discard_movie(page)
        if refresh:
            self._refresh()

    def _on_movie_finished(self, page: _ImagePage) -> None:
        # 正常終了。ループ指定が残っていれば最初から繰り返し、
        # 無ければ最終フレームで止める。どちらもエラーではない
        # ので「再生できませんでした」へは落とさない
        if page not in self.pages or not page.animated:
            return
        movie = page.movie
        if movie is not None:
            page.gif_last_frame = max(
                page.gif_last_frame,
                movie.currentFrameNumber(), 0)
        if movie is not None and not page.gif_paused and \
                gif_should_repeat(page.gif_loop_count,
                                  page.gif_repeats_done):
            # QMovie が内部で回さなかった分を手動で繰り返す。
            # 終端のまま start() だけでは再開できないため、
            # バッファを先頭へ戻してから始める
            page.gif_repeats_done += 1
            page.gif_finished = False
            page.gif_frame = 0
            page.gif_prev_frame = 0
            page.movie_started = True
            page.gif_restarting = True
            try:
                restarted = restart_gif_movie(
                    movie, page.movie_buffer)
            finally:
                page.gif_restarting = False
            if not restarted:
                self._on_movie_error(page)
                return
            if page.movie is not movie or not page.animated:
                return  # 再開直後のエラーで静止画へ縮退済み
            if not movie.isValid():
                detail = ""
                try:
                    detail = movie.lastErrorString().strip()
                except Exception:  # noqa: BLE001
                    detail = ""
                self._on_movie_error(page, detail)
                return
            movie.setPaused(False)
            return
        page.gif_finished = True
        page.movie_started = False
        page.gif_frame = page.gif_last_frame
        page.gif_paused = True

    def _show_movie(self, label, page: _ImagePage,
                    slot_width: int, viewport_height: int) -> bool:
        movie = self._movie_for(page)
        if movie is None:
            return False
        width, height = page.gif_size or (
            page.pixmap.width(), page.pixmap.height())
        if self.fit:
            target = fit_size(width, height, slot_width,
                              max(viewport_height - 4, 1))
        else:
            target = (width, height)
        size = QSize(*target)
        if movie.scaledSize() != size:
            movie.setScaledSize(size)
        if label.movie() is not movie:
            label.setMovie(movie)
        if not self.isVisible() or self.window().isMinimized():
            # 隠れている間の再描画（設定反映・開く前の準備）で
            # 再生を始めない。表示時に showEvent の再描画で始める
            self._stop_movie(page)
            label.resize(size)
            return True
        if movie.state() == QMovie.MovieState.NotRunning:
            if page.gif_finished:
                # 正常終了済み。最終フレームのまま止めておく
                # （途中フレームへの jumpToFrame は CacheNone
                # 再生を壊すため使わない）
                label.resize(size)
                return True
            if gif_stopped_unexpectedly(
                    page.movie_started, True, page.gif_paused,
                    page.gif_finished):
                # エラーで止まったのに縮退できていない分。
                # start()を繰り返すとエラー表示も繰り返すため
                # ここで静止画へ落とす（外側の再描画で描く）
                detail = ""
                try:
                    detail = movie.lastErrorString().strip()
                except Exception:  # noqa: BLE001
                    detail = ""
                self._on_movie_error(page, detail, refresh=False)
                return False
            page.movie_started = True
            # 止まったmovieはバッファを先頭へ戻して最初から
            # 始める。非表示で止めた分は一時停止で保持される
            # のでここには来ず、続きから再生される。開始後の
            # jumpToFrame は CacheNone 再生を壊すため使わない
            page.gif_frame = 0
            page.gif_prev_frame = 0
            page.gif_restarting = True
            try:
                restarted = restart_gif_movie(
                    movie, page.movie_buffer)
            finally:
                page.gif_restarting = False
            if not restarted:
                self._on_movie_error(page, refresh=False)
                return False
            page.gif_prev_frame = max(movie.currentFrameNumber(), 0)
            if page.movie is not movie or not page.animated:
                return False  # 開始直後のエラーで静止画へ縮退済み
            if not movie.isValid():
                detail = ""
                try:
                    detail = movie.lastErrorString().strip()
                except Exception:  # noqa: BLE001
                    detail = ""
                self._on_movie_error(page, detail, refresh=False)
                return False
        if movie.state() != QMovie.MovieState.NotRunning:
            movie.setPaused(page.gif_paused)
        label.resize(size)
        return True

    def toggle_gif_pause(self, page=None) -> None:
        page = page or self.current_page()
        if page is not None and page.animated:
            page.gif_paused = not page.gif_paused
            if not page.gif_paused and page.movie is not None and \
                    page.movie.state() == \
                    QMovie.MovieState.NotRunning:
                # 終了済みGIFの再生し直し。エラー停止と
                # 誤判定しないよう開始済み印を戻し、ループ
                # 回数も最初から数え直す
                page.movie_started = False
                page.gif_frame = 0
                page.gif_finished = False
                page.gif_repeats_done = 0
                page.gif_prev_frame = 0
            self._refresh()

    # --- 表示 ---------------------------------------------------------

    def _refresh(self) -> None:
        current = self.tabs.currentIndex()
        left, right = spread_indices(current, len(self.pages),
                                     self.two_page, self.right_to_left)
        shown = [left, right]
        # 表示分と次の見開きの先頭だけ取得を始める
        # （まとめて開いた残り全部は取りに行かない）
        for index in shown:
            if index is not None and 0 <= index < len(self.pages):
                self._ensure_page_loaded(self.pages[index])
        nxt = current + (2 if self.two_page else 1)
        if 0 <= nxt < len(self.pages):
            self._ensure_page_loaded(self.pages[nxt])
        shown_set = {i for i in shown
                     if i is not None and 0 <= i < len(self.pages)}
        for index, page in enumerate(self.pages):
            if index not in shown_set:
                self._stop_movie(page)
        # 一時停止で保持する非表示movieがタブ数ぶん溜まらない
        # よう、古い分から捨てる（本文は残るので再表示時に
        # 最初から作り直して再生できる）
        paused = [page for index, page in enumerate(self.pages)
                  if index not in shown_set
                  and page.movie is not None
                  and page.movie.state()
                  == QMovie.MovieState.Paused]
        for page in paused[:-8]:
            self._discard_movie(page)
            page.gif_frame = 0
        viewport = self.scroll.viewport().size()
        self._last_viewport_size = (viewport.width(),
                                    viewport.height())
        spread = right is not None
        # 見開き時は中央ギャップをゼロにし、単画面は従来の
        # 間隔のまま（隠れた右ラベルとの間隔は表示に影響しない）
        self._image_row.setSpacing(0 if spread else 2)
        slot_widths = spread_slot_widths(viewport.width(), spread)
        for slot, label in enumerate(self._labels):
            if spread and self.fit:
                # スロット幅をラベル幅としても強制する。強制しないと
                # レイアウトが余りを sizeHint 比で配分し、縦横比の
                # 違う2枚や片側テキスト（読み込み中・失敗）で継ぎ目が
                # 中央からずれる。原寸・単画面では固定を外す（大きい
                # 画像を切らずスクロールできるようにするため）
                label.setFixedWidth(slot_widths[slot])
            else:
                label.setMinimumWidth(0)
                label.setMaximumWidth(16777215)  # QWIDGETSIZE_MAX
            index = shown[slot] if slot < len(shown) else None
            if index is None or not 0 <= index < len(self.pages):
                if label.movie() is not None:
                    label.setMovie(None)
                label.clear()
                label.setAlignment(Qt.AlignmentFlag.AlignCenter)
                if slot == 0 and not self.pages:
                    label.setText("画像をクリックするとここに表示")
                label.setVisible(slot == 0)
                continue
            label.setVisible(True)
            page = self.pages[index]
            if page.pixmap is None:
                if label.movie() is not None:
                    label.setMovie(None)
                # 読み込み中・失敗の文言は各画面の中央で読めるように
                label.setAlignment(Qt.AlignmentFlag.AlignCenter)
                label.setText(page.status)
                continue
            # 高さで決まる画像でも中央に隙間が残らないよう、
            # 左ページは右端、右ページは左端へ寄せる
            align = spread_alignment(slot, spread)
            horizontal = {
                "left": Qt.AlignmentFlag.AlignLeft,
                "right": Qt.AlignmentFlag.AlignRight,
                "center": Qt.AlignmentFlag.AlignHCenter,
            }[align]
            label.setAlignment(
                horizontal | Qt.AlignmentFlag.AlignVCenter)
            mosaic = self._page_mosaic_needed(page)
            if page.animated and not mosaic and self._show_movie(
                    label, page, slot_widths[slot],
                    viewport.height()):
                continue
            if label.movie() is not None:
                label.setMovie(None)
            source = page.pixmap
            if mosaic:
                from .imagemask import mosaic_pixmap
                source = mosaic_pixmap(source)
                label.setToolTip(
                    "モザイク表示中（クリックで解除）")
            else:
                label.setToolTip("")
            if self.fit:
                scaled = source.scaled(
                    slot_widths[slot], max(viewport.height() - 4, 1),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation)
                label.setPixmap(scaled)
            else:
                label.setPixmap(source)
            label.resize(label.pixmap().size())

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self.fit:
            self._refresh()
            # この時点では viewport が旧サイズのことがあるため、
            # レイアウト確定後にも当て直す
            self._schedule_fit_refresh()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        # 隠れている間に動画タブが増減していたらボタンの
        # 有効状態を合わせ直す
        self.refresh_switch_button()
        # 隠れている間止めたGIFを再開し、ドック⇔窓の
        # 付け替え直後のレイアウト未確定にも当て直す
        self._refresh()
        self._schedule_fit_refresh()

    def hideEvent(self, event) -> None:  # noqa: N802
        # 窓・ドックが隠れたらGIF再生を止める（裏で回し続けない）
        for page in self.pages:
            self._stop_movie(page)
        super().hideEvent(event)

    # --- 設定切替 -----------------------------------------------------

    def _settings_changed(self) -> None:
        if self._on_settings_changed is not None:
            self._on_settings_changed(self.two_page, self.right_to_left,
                                      self.fit)
        self._refresh()

    def set_two_page(self, on: bool) -> None:
        self.two_page = on
        self._settings_changed()

    def set_right_to_left(self, on: bool) -> None:
        self.right_to_left = on
        self._settings_changed()

    def set_fit(self, on: bool) -> None:
        self.fit = on
        self._settings_changed()

    def _tab_wheel(self) -> tuple[bool, bool, bool]:
        if self._tab_wheel_provider is not None:
            try:
                enabled, reverse, middle = \
                    self._tab_wheel_provider()
                return bool(enabled), bool(reverse), bool(middle)
            except Exception:  # noqa: BLE001 — 設定取得で落とさない
                pass
        return True, False, True

    # --- ホイール / キー ----------------------------------------------

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.Resize \
                and obj is self.scroll.viewport():
            # スクロールバー出現やタブバー高さ変化など、ビューア
            # 自体のリサイズを伴わない viewport 変化でも、最後に
            # 当てたサイズと違えばフィットを当て直す
            size = (event.size().width(), event.size().height())
            if size != self._last_viewport_size:
                self._schedule_fit_refresh()
        if event.type() == QEvent.Type.KeyPress:
            window = self.window()
            if hasattr(window, "toggle_fullscreen"):
                if event.key() == Qt.Key.Key_F11:
                    window.toggle_fullscreen()
                    return True
                if event.key() == Qt.Key.Key_Escape \
                        and window.isFullScreen():
                    # 全画面の Esc で窓ごと閉じない
                    window.toggle_fullscreen(False)
                    return True
        if obj is self.tabs \
                and event.type() == QEvent.Type.MouseMove \
                and not event.buttons() & Qt.MouseButton.MiddleButton:
            # バー外で解放済みの古い中クリック候補を捨てる
            self._tab_middle_candidate = None
        # タブの中クリックで閉じる（設定オフでも消費して
        # Qt既定の中クリック閉じを止める）
        if obj is self.tabs and event.type() in (
                QEvent.Type.MouseButtonPress,
                QEvent.Type.MouseButtonRelease,
                QEvent.Type.MouseButtonDblClick) and \
                event.button() == Qt.MouseButton.MiddleButton:
            index = self.tabs.tabAt(event.position().toPoint())
            if event.type() == QEvent.Type.MouseButtonPress:
                if index < 0:
                    return False
                self._tab_middle_candidate = \
                    self.pages[index] \
                    if 0 <= index < len(self.pages) else None
                return True
            if event.type() == QEvent.Type.MouseButtonRelease:
                candidate = self._tab_middle_candidate
                self._tab_middle_candidate = None
                if index < 0:
                    return candidate is not None
                if candidate is not None and \
                        index < len(self.pages) and \
                        self.pages[index] is candidate and \
                        self._tab_wheel()[2]:
                    self.close_tab(index)
                return True
            if event.type() == QEvent.Type.MouseButtonDblClick:
                return index >= 0
        if obj in self._labels and event.type() in (
                QEvent.Type.MouseButtonPress,
                QEvent.Type.MouseButtonDblClick) and \
                event.button() == Qt.MouseButton.LeftButton:
            # モザイク中／解除済みの画像クリックで切替。
            # 通常画像のクリック挙動は変えない
            slot = self._labels.index(obj)
            current = self.tabs.currentIndex()
            shown = spread_indices(
                current, len(self.pages), self.two_page,
                self.right_to_left)
            index = shown[slot] if slot < len(shown) else None
            if index is not None and 0 <= index < len(self.pages):
                page = self.pages[index]
                if self._page_mosaic_needed(page) or \
                        {page.url, page.fetch_url} & \
                        self._mosaic_revealed:
                    if event.type() == \
                            QEvent.Type.MouseButtonPress:
                        self._toggle_page_mosaic(page)
                    return True
            return False
        if event.type() == QEvent.Type.Wheel:
            on_tab_bar = obj is self.tabs
            ctrl = bool(event.modifiers()
                        & Qt.KeyboardModifier.ControlModifier)
            # タブバー上 / Ctrl+ホイール / フィット中（スクロール不要）
            # はタブ移動。原寸表示中の通常ホイールはスクロールに任せる。
            # 設定でホイール切替オフならどれも移動しない
            if on_tab_bar or ctrl or self.fit:
                enabled, reverse, _middle = self._tab_wheel()
                if not enabled:
                    return on_tab_bar
                from .tabwheel import wheel_tab_steps
                steps, self._tab_wheel_remainder = wheel_tab_steps(
                    event.angleDelta().y(), event.pixelDelta().y(),
                    self._tab_wheel_remainder, reverse=reverse)
                for _ in range(abs(steps)):
                    self.move_tab(1 if steps > 0 else -1)
                return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        key = event.key()
        window = self.window()
        if hasattr(window, "toggle_fullscreen") and (
                key == Qt.Key.Key_F11 or (
                    key == Qt.Key.Key_Escape and window.isFullScreen())):
            window.toggle_fullscreen(
                False if key == Qt.Key.Key_Escape else None)
            return
        forward = Qt.Key.Key_Left if self.right_to_left \
            else Qt.Key.Key_Right
        backward = Qt.Key.Key_Right if self.right_to_left \
            else Qt.Key.Key_Left
        if key == Qt.Key.Key_Space:
            page = self.current_page()
            if page is not None and page.animated:
                self.toggle_gif_pause(page)
            else:
                super().keyPressEvent(event)
        elif key == forward or key == Qt.Key.Key_PageDown:
            self.move_tab(1)
        elif key == backward or key == Qt.Key.Key_PageUp:
            self.move_tab(-1)
        elif key == Qt.Key.Key_W and event.modifiers() \
                & Qt.KeyboardModifier.ControlModifier:
            self.close_tab(self.tabs.currentIndex())
        else:
            super().keyPressEvent(event)

    # --- コンテクストメニュー ------------------------------------------

    def _tab_context_menu(self, pos) -> None:
        index = self.tabs.tabAt(pos)
        if index >= 0:
            self.tabs.setCurrentIndex(index)
        self._context_menu(self.tabs.mapToGlobal(pos))

    def _page_at(self, global_pos):
        """右クリックした位置の画像（見開きの左右どちらか）。"""
        current = self.tabs.currentIndex()
        shown = spread_indices(current, len(self.pages),
                               self.two_page, self.right_to_left)
        for slot, label in enumerate(self._labels):
            index = shown[slot]
            if index is None or not 0 <= index < len(self.pages):
                continue
            if label.isVisible() and label.rect().contains(
                    label.mapFromGlobal(global_pos)):
                return self.pages[index]
        return self.current_page()

    def _context_menu(self, global_pos) -> None:
        page = self._page_at(global_pos)
        menu = QMenu(self)
        if page is not None:
            target = page.target
            external = page.url
            if target is not None and target.external_url:
                external = target.external_url
            elif target is not None and not target.needs_extract:
                external = page.fetch_url
            menu.addAction(
                "画像をブラウザで開く",
                lambda _checked=False, u=external:
                self._external(u))
            menu.addAction(
                "URLをコピー",
                lambda _checked=False, u=page.fetch_url:
                QGuiApplication.clipboard().setText(u))
            if page.url != page.fetch_url:
                menu.addAction(
                    "元URLをコピー",
                    lambda _checked=False, u=page.url:
                    QGuiApplication.clipboard().setText(u))
            menu.addAction("画像をコピー",
                           lambda _checked=False, p=page: self._copy_image(p))
            menu.addAction("画像を保存…",
                           lambda _checked=False, p=page: self._save_image(p))
            if self._page_mosaic_needed(page):
                menu.addAction(
                    "モザイクを解除",
                    lambda _checked=False, p=page:
                    self._toggle_page_mosaic(p))
            elif {page.url, page.fetch_url} & \
                    self._mosaic_revealed:
                menu.addAction(
                    "モザイクを掛ける",
                    lambda _checked=False, p=page:
                    self._toggle_page_mosaic(p))
            if self._ng_url_handler is not None:
                from .imagemask import url_ng_patterns_from_url
                exact, host = url_ng_patterns_from_url(page.url)
                if exact:
                    ng_menu = menu.addMenu("URLをNGに追加（画像）")
                    ng_menu.addAction(
                        f"このURL「{exact}」",
                        lambda _checked=False, pat=exact:
                        self._ng_url_handler(pat))
                    if host and host != exact:
                        ng_menu.addAction(
                            f"このドメイン「{host}」",
                            lambda _checked=False, pat=host:
                            self._ng_url_handler(pat))
            menu.addAction(
                "この画像のキャッシュを削除",
                lambda _checked=False, p=page:
                self.delete_cache_for_pages([p]))
            if len(self.pages) > 1:
                menu.addAction(
                    f"開いている全画像のキャッシュを削除"
                    f"（{len(self.pages)}件）",
                    lambda _checked=False:
                    self.delete_cache_for_pages(list(self.pages)))
            if page.animated:
                menu.addAction(
                    "GIFを再生" if page.gif_paused else "GIFを一時停止",
                    lambda _checked=False, p=page:
                    self.toggle_gif_pause(p))
            elif page.gif_note:
                note = menu.addAction(page.gif_note)
                note.setEnabled(False)
            menu.addSeparator()
        menu.addAction("次の画像", lambda: self.move_tab(1))
        menu.addAction("前の画像", lambda: self.move_tab(-1))
        menu.addSeparator()
        two = menu.addAction("見開き（二画面）")
        two.setCheckable(True)
        two.setChecked(self.two_page)
        two.triggered.connect(self.set_two_page)
        rtl = menu.addAction("右開き（マンガ式）")
        rtl.setCheckable(True)
        rtl.setChecked(self.right_to_left)
        rtl.setEnabled(self.two_page)
        rtl.triggered.connect(self.set_right_to_left)
        fit = menu.addAction("画面にフィット")
        fit.setCheckable(True)
        fit.setChecked(self.fit)
        fit.triggered.connect(self.set_fit)
        window = self.window()
        if hasattr(window, "toggle_fullscreen"):
            menu.addSeparator()
            full = menu.addAction("全画面表示 (F11)")
            full.setCheckable(True)
            full.setChecked(window.isFullScreen())
            full.triggered.connect(window.toggle_fullscreen)
            top = menu.addAction("最前面に固定")
            top.setCheckable(True)
            top.setChecked(bool(window.windowFlags()
                                & Qt.WindowType.WindowStaysOnTopHint))
            top.triggered.connect(window.set_always_on_top)
        menu.addSeparator()
        switch = menu.addAction(
            f"{switch_button_label('video')}切り替え",
            lambda _checked=False: self.request_switch_viewer())
        switch.setEnabled(self.switch_btn.isEnabled())
        switch.setToolTip(self.switch_btn.toolTip())
        menu.addAction("このタブを閉じる",
                       lambda: self.close_tab(self.tabs.currentIndex()))
        menu.addAction("他のタブを全て閉じる",
                       lambda: self.close_other_tabs(
                           self.tabs.currentIndex()))
        menu.exec(global_pos)

    def _external(self, url: str) -> None:
        if self._open_external is not None:
            self._open_external(url)

    def _copy_image(self, page=None) -> None:
        page = page or self.current_page()
        if page is None:
            return
        # GIFは表示中のフレームをコピーする
        if page.movie is not None:
            frame = page.movie.currentPixmap()
            if not frame.isNull():
                if self._page_mosaic_needed(page):
                    from .imagemask import mosaic_pixmap
                    frame = mosaic_pixmap(frame)
                QGuiApplication.clipboard().setPixmap(frame)
                return
        if page.pixmap is not None:
            pixmap = page.pixmap
            if self._page_mosaic_needed(page):
                # 表示で伏せているものをコピーで素通ししない
                from .imagemask import mosaic_pixmap
                pixmap = mosaic_pixmap(pixmap)
            QGuiApplication.clipboard().setPixmap(pixmap)

    def _save_image(self, page=None) -> None:
        page = page or self.current_page()
        if page is None or page.pixmap is None:
            return
        name = tab_title(page.fetch_url, limit=128)
        if "." not in name:
            name += ".png"
        path, _ = QFileDialog.getSaveFileName(
            self, "画像を保存", name,
            "画像 (*.png *.jpg *.jpeg *.gif *.webp *.bmp)")
        if not path:
            return
        orig = Path(tab_title(page.fetch_url, limit=128))\
            .suffix.lower()
        chosen = Path(path).suffix.lower()
        same = chosen == orig or {chosen, orig} <= {".jpg", ".jpeg"}
        if page.body is not None and same:
            Path(path).write_bytes(page.body)  # 元データをそのまま保存
        else:
            page.pixmap.save(path)


class ImageViewerDialog(QDialog):
    """画像ビューア窓（従来互換: url を渡すと1枚目を開く）。"""

    def __init__(self, parent, url: str | None = None,
                 cache_dir: Path | None = None, proxy: str = "",
                 decode=None, open_external=None,
                 two_page: bool = False, right_to_left: bool = True,
                 fit: bool = True, on_settings_changed=None,
                 viewer: ImageViewerWidget | None = None,
                 tab_wheel_provider=None, on_switch_viewer=None,
                 switch_target_available=None,
                 on_pages_changed=None):
        super().__init__(parent)
        # 最大化・最小化ボタン付きでリサイズ可能にし、保存
        # ジオメトリが無い初回も画面からはみ出して開かない
        # （保存値がある場合は呼び出し側が上書きする）
        from .dialogutil import (make_dialog_resizable,
                                 resize_dialog_clamped)
        make_dialog_resizable(self, minimum=(200, 150),
                                size_grip=False)
        self.setWindowTitle("画像ビューア")
        resize_dialog_clamped(self, [900, 700],
                              minimum=(200, 150))
        # decode は旧来 (body) 形式も受ける
        def decode_fn(url_, body, _d=decode):
            if _d is None:
                return None
            import inspect
            if len(inspect.signature(_d).parameters) >= 2:
                return _d(url_, body)
            return _d(body)
        self.viewer = viewer or ImageViewerWidget(
            self, cache_dir=cache_dir, proxy=proxy, decode=decode_fn,
            open_external=open_external, two_page=two_page,
            right_to_left=right_to_left, fit=fit,
            on_settings_changed=on_settings_changed,
            tab_wheel_provider=tab_wheel_provider,
            on_switch_viewer=on_switch_viewer,
            switch_target_available=switch_target_available,
            on_pages_changed=on_pages_changed)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.viewer)
        self._on_geometry_changed = None
        # 小さい画面でクランプされて開いたまま閉じても、
        # 元の保存ジオメトリを浸食しないための基準
        self._saved_geometry_values = None
        self._shown_geometry_values = None
        self._on_always_on_top_changed = None
        self._normal_geometry = None
        self._was_maximized = False
        # 移動・リサイズのたびに config を書かないよう少し待つ
        self._geometry_timer = QTimer(self)
        self._geometry_timer.setSingleShot(True)
        self._geometry_timer.setInterval(500)
        self._geometry_timer.timeout.connect(self._save_geometry)
        self.viewer.tabs.currentChanged.connect(
            lambda _i: self._sync_title())
        if url:
            self.open_image(url)

    def refresh_targets(self, replacer) -> None:
        self.viewer.refresh_targets(replacer)

    def _sync_title(self) -> None:
        page = self.viewer.current_page()
        self.setWindowTitle(page.url if page is not None
                            else "画像ビューア")

    def toggle_fullscreen(self, on: bool | None = None) -> None:
        if on is None:
            on = not self.isFullScreen()
        if on:
            self._was_maximized = self.isMaximized()
            if not self._was_maximized:
                self._normal_geometry = self.geometry()
            else:
                # 古い通常ジオメトリを残すと、全画面のまま
                # 閉じたときに新しい保存値を上書きしてしまう
                self._normal_geometry = None
            self.showFullScreen()
        else:
            self.showNormal()
            if self._was_maximized:
                self.showMaximized()
            elif self._normal_geometry is not None:
                self.setGeometry(self._normal_geometry)

    def set_always_on_top(self, on: bool) -> None:
        flags = self.windowFlags()
        if on:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        else:
            flags &= ~Qt.WindowType.WindowStaysOnTopHint
        was_visible = self.isVisible()
        state = self.windowState()
        # 最大化・全画面中は geometry() がその矩形なので、
        # 復元時の通常サイズへ焼き込まないよう normalGeometry
        geometry = self.normalGeometry() if state & (
            Qt.WindowState.WindowMaximized
            | Qt.WindowState.WindowFullScreen
            | Qt.WindowState.WindowMinimized) else self.geometry()
        self.setWindowFlags(flags)  # 窓が一旦隠れ、全画面・最大化が外れる
        if was_visible:
            self.setGeometry(geometry)
            self.show()
            if state & (Qt.WindowState.WindowMaximized
                        | Qt.WindowState.WindowFullScreen):
                self.setWindowState(state)
        if self._on_always_on_top_changed is not None:
            self._on_always_on_top_changed(on)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_F11:
            self.toggle_fullscreen()
            return
        if event.key() == Qt.Key.Key_Escape and self.isFullScreen():
            self.toggle_fullscreen(False)
            return
        super().keyPressEvent(event)

    def _save_geometry(self) -> None:
        if self._on_geometry_changed is None:
            return
        # 最大化・全画面・最小化中はその矩形でなく通常時の
        # 位置・サイズを保存する（移動直後に最大化して閉じても
        # 最後の通常位置を失わない／最小化矩形を保存しない）
        if self.isFullScreen() or self.isMaximized() \
                or self.isMinimized():
            geo = self.normalGeometry()
            if not geo.isValid() or geo.width() <= 0 \
                    or geo.height() <= 0:
                return
        else:
            geo = self.geometry()
        values = [geo.x(), geo.y(), geo.width(), geo.height()]
        saved = getattr(self, "_saved_geometry_values", None)
        shown = getattr(self, "_shown_geometry_values", None)
        if shown is not None and values == list(shown) \
                and saved and list(saved) != list(shown):
            return  # クランプ表示のまま未変更: 保存値を守る
        self._saved_geometry_values = values
        self._shown_geometry_values = values
        self._on_geometry_changed(values)

    def moveEvent(self, event) -> None:  # noqa: N802
        super().moveEvent(event)
        if self.isVisible():
            self._geometry_timer.start()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self.isVisible():
            self._geometry_timer.start()

    def closeEvent(self, event) -> None:  # noqa: N802
        self._geometry_timer.stop()
        # 全画面・最大化・最小化のまま閉じても通常時の
        # 位置・サイズを覚える（_save_geometry が寄せる）
        self._save_geometry()
        super().closeEvent(event)

    def open_image(self, url: str) -> None:
        self.open_images([url])

    def open_images(self, urls, *, two_page: bool | None = None
                    ) -> tuple[int, int, int]:
        result = self.viewer.open_images(urls, two_page=two_page)
        self._sync_title()
        # 最小化中は show() だけでは戻らないことがある。
        # 最大化・全画面は解除せず最小化ビットだけ落とす
        if self.isMinimized():
            self.setWindowState(
                self.windowState()
                & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()
        return result
