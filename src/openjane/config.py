"""設定ファイル — Jane2ch.ini 相当。

JSON で保存し、保存時に .bak / .bak2 / .bak3 の世代バックアップを取る
（favorites.dat.bak 等の Jane Style の作法に合わせる）。
"""

from __future__ import annotations

import json
import math
import os
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path


def save_with_backup(path: str | Path, text: str) -> None:
    """書き込み前に世代バックアップ（.bak → .bak2 → .bak3）を回す。"""
    p = Path(path)
    if p.exists():
        try:
            if p.read_text(encoding="utf-8") == text:
                # 同内容の再保存で mtime・.bak 世代を回さない
                # （終了時保存のたびに設定変更と誤認され、
                # 自動バックアップ世代が押し出されていた）
                return
        except (OSError, UnicodeDecodeError):
            pass
        for i in (2, 1):
            src = Path(f"{p}.bak{i if i > 1 else ''}")
            dst = Path(f"{p}.bak{i + 1}")
            if src.exists():
                shutil.copyfile(src, dst)
        shutil.copyfile(p, Path(f"{p}.bak"))
    # 書き込み途中のクラッシュで本体が切り詰められたJSONに
    # ならないよう、一時ファイルへ書いてから置き換える
    tmp = Path(f"{p}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, p)


def sanitize_int(value, default: int, low: int,
                 high: int) -> int:
    """手編集configの数値を安全な整数へ寄せる。

    NaN/Infinity（Pythonのjsonは読める）や巨大値は int() で
    例外になるため、有限数チェックを先に行う。bool・文字列
    等は既定へ戻す。
    """
    if isinstance(value, bool) \
            or not isinstance(value, (int, float)):
        return default
    if isinstance(value, float) and not math.isfinite(value):
        return default
    if value <= low:
        return low
    if value >= high:
        return high
    return max(low, min(high, int(value)))


def _sanitize_geometry(values) -> list:
    """ビューアの [x, y, w, h] を有限数のリストへ寄せる。"""
    if not isinstance(values, list) or len(values) != 4:
        return []
    out = []
    for value in values:
        if isinstance(value, bool) \
                or not isinstance(value, (int, float)) \
                or (isinstance(value, float)
                    and not math.isfinite(value)):
            return []
        out.append(max(-100000, min(100000, int(value))))
    return out


@dataclass
class Settings:
    # 基本
    restore_session: bool = True        # 終了時に開いていたスレ・板を次回開く
    # スレを開いたとき前回見ていたレス位置へジャンプする
    # （位置自体はオフでも記録し、オンに戻したとき最新位置へ飛ぶ）
    restore_view_position: bool = True
    # ログ削除の確認ダイアログ。単体／複数選択と一括削除で
    # 別々に切り替える（既定はどちらも表示。一方を非表示に
    # しても他方は確認する）
    log_delete_confirm: bool = True
    log_clean_confirm: bool = True
    # ログ削除のときにそのスレの画像・サムネイルキャッシュも
    # 削除する（既定オフ＝安全側。確認ダイアログのチェック
    # でも切り替えられ、選んだ内容を覚える）
    log_delete_include_image_cache: bool = False
    # 一括削除ダイアログで最後に選んだ選択肢。非表示時は
    # この内容でそのまま実行する
    log_clean_include_cache: bool = True
    log_clean_clear_external: bool = True
    log_clean_clear_favorites: bool = False
    log_clean_close_tabs: bool = True
    sound_on_update: bool = False       # スレッド更新時に効果音
    embed_images: bool = True           # 画像・動画サムネイル埋め込み
    # 高速モード。デコード済みサムネイル・本文HTMLを多めに
    # メモリ保持し、先読み範囲と同時取得数を広げる（既定
    # オフ。オンでは最大約700MBほど多く使うことがある）
    fast_mode: bool = False
    # サムネイル取得タイミング（既定は全てオン＝従来通り）。
    # 自動取得は全体の入口で、オフでは描画・ホバーのどちらでも
    # 新規取得しない（キャッシュ済み表示とクリック取得は残る）
    thumbnail_auto_fetch: bool = True
    thumbnail_fetch_on_render: bool = True
    thumbnail_fetch_on_hover: bool = True
    # 自動取得オフ時、未取得サムネイルの小さな□をクリック
    # した分だけ手動取得する（大きな画像は開かない）
    thumbnail_manual_fetch: bool = True
    # 画像モザイク。全体は既定オフ、NG URLに当たる画像だけ
    # 既定オン（登録した時点で効く）。クリックでその画像だけ
    # セッション中解除できる
    image_mosaic_all: bool = False
    image_mosaic_ng_url: bool = True
    # GIFサムネイルのアニメ再生。フレームごとに再描画が走り
    # 重くなりやすいため既定オフ（明示的にオンにしたときだけ、
    # 表示中ビューポート内・同時再生上限つきで再生する）
    animate_gif_thumbnails: bool = False
    # GIFサムネイル再生のサイズ上限（MB、設定で変更可）
    gif_thumbnail_max_mb: int = 32
    # インラインサムネイルの表示サイズ（幅px、既定320=従来値。
    # 画像・GIF・YouTube・動画フレーム共通。BEアイコンは原寸）
    thumbnail_size_px: int = 320
    # 表示中レス分から取るサムネイル上限（種類ごとに別枠。
    # 0=その種類は取らない。既定は従来値）
    thumbnail_image_limit: int = 30     # 通常画像・YouTube
    thumbnail_be_icon_limit: int = 60   # BEアイコン
    thumbnail_video_limit: int = 8      # 動画ファイルのフレーム
    # レス番付きスレURL（…/read.cgi/板/キー/841）のホバーで、
    # 未取得のスレを先読み取得してポップアップする（既定オン。
    # オフでは取得済みログがあるときだけポップアップし、
    # 表示しただけでサーバーへ取りに行かない）
    res_url_popup_prefetch: bool = True
    # 本文／ポップアップのスレURLリンクを、現在のスレへ
    # フォーカスを残したまま新しいタブで開く（既定オフ＝
    # 従来通り開いたスレへ移動。アドレスバー・ドロップ・
    # 外部コマンド等の明示的な開く操作には効かない）
    open_thread_link_in_background_tab: bool = False
    # 前スレリンクをたどる過去ログのバックグラウンド取得。
    # スレを開いただけでは始めず、右クリック等で自分で選んだ
    # ときだけ手動開始する（旧 past_thread_auto_fetch は
    # 読み込み時に常に False へ寄せ、自動開始には使わない）。
    # 間隔はサーバー負荷配慮で既定10秒、探索は >>1〜>>5
    past_thread_auto_fetch: bool = False
    past_thread_fetch_interval: int = 10
    # 1回でたどるスレッド数の上限（新規取得＋既存分。
    # 既定10000は約1万スレ続く板向け）
    past_thread_fetch_max: int = 10000
    past_thread_search_res: int = 5
    # ID・アンカー・レス番号ポップアップ共通（コンパクト表示。既定は最大7レス。
    # サイズは設定せず自動縮小で収める。旧設定の
    # id_popup_width / id_popup_max_height は読み込み時に
    # 無害に無視される）
    id_popup_max_res: int = 7
    res_view_mode: str = "normal"       # normal/outline/tree
    popular_threshold: int = 3          # 人気レス2段階目の閾値
    # 人気レス抽出で使う段階（1〜3）。閾値は被アンカー色分けの
    # 同じ段階と共通。既定2は従来の popular_threshold と一致し、
    # 旧設定のままでは抽出結果が変わらない
    popular_stage: int = 2
    # 被アンカー色分け（レス番号の色）。三段階の閾値は
    # 人気レス抽出の各段階と共通で、2段階目は
    # popular_threshold と同期する（タブ色の重要判定も2段階目）
    anchor_color_thresholds: list = field(
        default_factory=lambda: [1, 3, 10])
    anchor_colors: list = field(default_factory=lambda: [
        "#e91e63", "#c62828", "#ffffff"])  # ピンク/赤/白
    link_color: str = ""          # URLリンク色（空=スキン/既定。既定スキンは薄赤 #ff7d7d）
    anchor_link_color: str = ""   # >>N リンク色（空=link_color/既定）
    id_base_color: str = ""       # 通常IDの基本色（空=スキン/既定）
    # ID色分けの閾値（既定は2〜4レスが同じ色で、5レスから次段階）
    id_color_thresholds: list = field(
        default_factory=lambda: [2, 5, 10, 20])
    # 段階ごとの色（1段階目=2〜4回目はJaneXenoの薄赤 #ff7d7d）
    id_colors: list = field(default_factory=lambda: [
        "#ff7d7d", "#1565c0", "#e65100", "#c62828"])
    multi_row_tabs: bool = False        # 多段タブ
    multi_row_board_tabs: bool = False  # スレ一覧（板）タブの多段
    multi_row_thread_tabs: bool = False  # スレ欄タブの多段
    tab_width: int = 0                  # タブ幅px（0=自動）
    tab_height: int = 0                 # タブ高さpx（0=自動）
    board_tab_width: int = 0
    board_tab_height: int = 0
    thread_tab_width: int = 0
    thread_tab_height: int = 0
    auto_reload: bool = False           # オートリロード
    # 新着チェックで新着があったら最新レスへ移動して保持する
    # （既定オフ＝見ていた位置を保持し、その次のレスから読める。
    # オンにすると途中を読んでいる最中でも末尾へ移動する）
    follow_latest_on_update: bool = False
    # 「ここまで読んだ」区切り（BookMark.html。既読位置の
    # 自動しおりと手動しおり共通）の表示。既定オフ＝区切りを
    # 出さない。オフでも手動しおり自体は保存され、オンに
    # 戻すと表示される（新着レスの区切りは別で常に出る）
    show_read_bookmark: bool = False
    # 未読（新着あり）のスレタブを選択したら新着取得する
    # （既定オフ＝従来通り選択だけでは取得しない。オンでも
    # 未読なし・取得中・終端スレでは取得しない）
    fetch_unread_on_tab_select: bool = False
    auto_reload_interval: int = 30      # オートリロード間隔（秒）
    image_cache: bool = True            # ビューアのキャッシュ（VwCache）
    image_two_page: bool = False        # 画像ビューア見開き（二画面）
    image_right_to_left: bool = True    # 見開きの右開き（マンガ式）
    image_fit: bool = True              # 画像を画面にフィット
    image_viewer_always_on_top: bool = False  # 画像ビューア最前面
    image_viewer_geometry: list = field(default_factory=list)  # [x,y,w,h]
    video_volume: float = 0.8           # 動画プレイヤーの音量（0〜1）
    video_rate: float = 1.0             # 動画プレイヤーの再生速度（0.5〜2）
    video_repeat: bool = False          # 動画リピート（ループ）再生
    # ボリュームノーマライズ（再生中レベル監視で音量差を均す。
    # 既定オフ＝従来通り手動音量そのまま）
    video_volume_normalize: bool = False
    video_gif_fps: int = 10             # GIF切り出しのフレームレート
    video_gif_width: int = 480          # GIF切り出しの幅px（0=原寸）
    video_viewer_always_on_top: bool = False  # 動画プレイヤー最前面
    video_viewer_geometry: list = field(default_factory=list)  # [x,y,w,h]
    video_viewer_in_window: bool = False  # 別ウィンドウで開く（ドックより優先）
    viewer_default_kind: str = "last"  # Ctrl+Iで出す方 last/image/video
    # 書き込み
    default_name: str = ""   # 全体固定ハンドル（名前）
    default_mail: str = ""   # 全体固定ハンドル（メール。sage可）
    # 空のまま全体固定（名無し・メールなし）も表せるよう指定済みかを持つ
    global_fixed_set: bool = False
    last_name: str = ""      # 前回書き込みで使った名前（自動記憶）
    last_mail: str = ""      # 前回書き込みで使ったメール（自動記憶）
    # 前回値が空（名無しで書いた）でも履歴へ落ちないよう指定済みかを持つ
    last_identity_set: bool = False
    record_kakikomi: bool = True        # kakikomi.txt に履歴保存
    # 誤爆防止: 表示中のスレと違うスレ（スレ立ては違う板）へ
    # 書き込む前に確認する（下書き直接投稿等）
    post_target_confirm: bool = True
    # 簡易校正（textlint相当の警告のみ。投稿はブロックしない）
    proofread_enabled: bool = True
    proofread_rules: dict = field(default_factory=dict)
    # 長すぎる文の閾値（文字数。既定200、50〜1000）
    proofread_long_sentence_limit: int = 200
    # メニューアイコン表示（項目の表示／順序は MenuConfig.ini）
    menu_icons_enabled: bool = True
    toolbar_icon_size: int = 24  # 16/24/32（24=従来の既定）
    menubar_area: str = "top"   # 旧設定（top/bottomのみ。左右は縦バーへ移行）
    toolbar_area: str = "top"   # 旧設定（同上）
    # 縦バー（縦メニュー・縦アイコン・縦アドレス／検索）。
    # enabled=None は旧config（未指定）で、旧左右配置から移行する
    vertical_bars_enabled: bool | None = None
    vertical_bars_side: str = "left"  # left/right
    vertical_hide_horizontal: bool = True  # 縦使用中に横バーを隠す
    # 横バー（メニュー／ツール／アドレス／スレ一覧検索）の
    # 個別表示希望。None は旧configで、起動時に window_state
    # の復元結果から取り込む。縦バーの一括非表示とは分ける
    horizontal_bars_visible: dict | None = None
    # アドレス／検索欄は開閉式。閉じている間は縦バーが細くなる
    vertical_address_open: bool = False
    vertical_search_open: bool = False
    # 板一覧（左ペイン）の左端ホバー自動開閉。閉じているとき
    # 左端（縦バーが左ならその左端）へ寄せると一時的に開き、
    # 離れると閉じる。ピン留め中は自動で閉じない
    board_list_edge_hover: bool = True
    board_list_pinned: bool = False
    write_wait_adjust: int = 0          # Sambaカウント補正（秒）
    # あぼーん
    ng_transparent: bool = False        # 透明あぼーん
    # 連鎖NG: NGレスへ返信したレスもあぼーんする。
    # 深さ 1=直接の返信だけ、0=無制限
    ng_chain_enabled: bool = True
    ng_chain_depth: int = 0
    # 表示
    skin_name: str = "default"           # 同名サブフォルダを優先（default=従来）
    skin_path: str = ""                  # スキンフォルダ（空=実行ファイル直下skin/既定）
    font_size: int = 15                  # スレ欄
    font_size_board: int = 13            # 板一覧
    font_size_list: int = 13             # スレ一覧
    font_size_board_tab: int = 13        # 板タブ
    font_size_thread_tab: int = 13       # スレタブ
    # ホイールスクロール倍率（スレ欄・スレ一覧・板一覧／
    # お気に入り。1.0=従来通り、0.5〜10倍）
    wheel_scroll_multiplier: float = 1.0
    # タブバー上のホイール操作（板・スレ・画像／動画タブ共通。
    # 設定→操作→マウスとスクロール。倍率は掛けず1ノッチ＝1タブ）
    tab_wheel_switch: bool = True       # ホイールでタブ切り替え
    tab_wheel_reverse: bool = False     # 方向反転（下回しで前のタブ）
    tab_middle_click_close: bool = True  # 中クリックでタブを閉じる
    # 板／スレタブバーの空き領域を中クリックして閉じたタブを開く
    # （繰り返すと履歴を古い順にさかのぼる）
    tab_middle_click_restore_closed: bool = True
    theme: str = "light"  # light / dark / blackboard
    # 設定ダイアログの大きさと左ツリー幅（リサイズして閉じたら
    # 次回もその大きさで開く。キャンセルでも大きさだけは覚える）
    settings_dialog_size: list = field(
        default_factory=lambda: [880, 600])
    settings_dialog_tree_width: int = 180
    pane_layout: str = "normal"  # normal/two_pane/columns3/review_only
    pane_right_side: str = "list"  # 2ペイン時の右側 list/review
    # 手動表示／非表示がプリセットから外れた分の上書き
    # （None=プリセット通り。板一覧だけ隠す等を再起動後も保つ）
    pane_board_visible: bool | None = None
    pane_list_visible: bool | None = None
    # スレ一覧ドックのタイトルバー（最大化・分離・閉じるボタン）。
    # 隠すとその分スレ一覧が広がる。戻すのは表示→ペイン配置／
    # 設定→操作→タブとペイン／キー・ジェスチャ割り当て
    thread_list_dock_title_visible: bool = True
    # 板タブ帯を自動で隠し、スレ一覧ヘッダー上の線領域へ
    # マウスオーバーしたときだけ一時表示する
    board_tabs_auto_hide: bool = False
    # 縦3列の [板一覧幅, スレ一覧幅] と通常配置の [板一覧幅, スレ一覧高さ]
    # （境界ドラッグで変えた大きさを再起動・配置切替後も保つ）
    pane_columns3_widths: list = field(default_factory=lambda: [260, 420])
    pane_normal_sizes: list = field(default_factory=lambda: [260, 420])
    # メイン窓の位置・大きさ [x, y, w, h] と最大化状態。
    # 最大化中は通常時の矩形を覚え、次回は最大化で開く
    main_window_geometry: list = field(default_factory=list)
    main_window_maximized: bool = False
    unread_first: bool = False  # 取得済み新着ありスレをスレ一覧の上位へ
    # 板のソート: スレ一覧の更新（板を開く／再読み込み）時の
    # 並び。Janeの設定画面の「板のソート」に相当し、既定は
    # 番号順。momentum/since/title も選べ、keep はタイトル・
    # since・勢い等のカラムソートを更新後も維持する
    list_sort_on_reload: str = "number"
    show_past_logs_in_list: bool = False  # dat落ち過去ログもスレ一覧へ
    # スレタブ分割・ドラッグ移動
    split_tab_drag: bool = True       # タブをドラッグして反対側へ移動
    split_drop_to_split: bool = True  # 未分割時に端へドロップで分割
    split_remember_ratio: bool = True  # 分割の比率を覚える
    split_default_ratio_percent: int = 50  # 分割時の左/上側の割合(%)
    split_ratio: float = 0.5          # 覚えた分割比率（左/上側の割合）
    # メモ欄（下書きパネル）: オンで下書きをダイアログでなく
    # ステータスバー直上のドックで開く（Jane Styleメモ欄風）
    memo_panel_enabled: bool = False
    memo_panel_height: int = 260      # メモ欄の高さpx（ドラッグで記憶）
    memo_panel_list_width: int = 260  # 下書き一覧の幅px
    memo_panel_kind: str = "reply"    # 最後に開いた下書きの種類
    memo_window_geometry: list = field(default_factory=list)  # 切り離し窓 [x,y,w,h]
    memo_window_always_on_top: bool = False  # 切り離し窓の最前面
    # スレビュー内検索・スレ一覧絞り込みで共有する検索オプション
    find_mode: str = "normal"       # normal/regex/migemo
    find_multiword: str = "and"     # and/or
    find_incremental: bool = True   # 入力しながら即時検索
    find_width_insensitive: bool = False  # 全角半角一致
    # 検索の抽出／抽出＋返信ツリーを元タブでなく別タブ
    # （重複タブ）で開く。既定オフ＝従来通り同じタブで抽出
    find_extract_in_new_tab: bool = False
    # レス番号右クリックの返信ツリーを元タブでなく別タブ
    # （重複タブ）で開く。既定オフ＝従来通り同じタブで表示
    ref_tree_in_new_tab: bool = False
    # ログ検索で集める結果の上限（既定300件＝従来値）。
    # 小さくすると候補の確認・dat走査・結果描画を早く
    # 打ち切れるが、索引構築や候補が少ない検索の速さは
    # ほぼ変わらない
    log_search_limit: int = 300
    # ログ検索の方式。index=事前インデックス式（既定。
    # 構築に時間と容量がかかる代わり構築後は速い）、
    # scan=索引を作らず検索のたびにdatを走査（容量ゼロ・
    # 構築待ちなし、その分1回ごとの検索は遅い）
    log_search_mode: str = "index"
    # 検索を実行したら検索欄の語を残さず空にする。
    # 既定オフ＝従来通り残す。オンでも結果・絞り込み・
    # ハイライト・抽出は実行済みの語で維持し、次へ／前へも
    # その語で続けられる（欄だけ空になる）
    clear_search_box_after_search: bool = False
    # 色・フォント（領域別。空=テーマ/既存文字サイズ設定のまま）
    area_styles: dict = field(default_factory=dict)
    # タブ色（Xeno式。状態別の色・おまかせ/カスタム・文字色/マーク）
    tab_colors: dict = field(default_factory=dict)
    hidden_columns: list = field(default_factory=list)  # スレ覧の非表示列
    thread_column_widths: dict = field(default_factory=dict)  # スレ覧列幅 {列名:px}
    new_thread_mark_hours: int = 24  # ！マーク（作成から何時間以内か）
    # 勢い着色（閾値以上の勢いセルを着色＋太字。既定オン・
    # 10000以上・赤。設定→閲覧→スレ一覧で変更）
    momentum_highlight_enabled: bool = True
    momentum_highlight_threshold: int = 10000
    momentum_highlight_color: str = "#d32f2f"
    # 設定バックアップ（config/backups/ へ zip 世代管理。
    # 認証情報は既定で除外する。ポータブル範囲内）
    backup_auto_enabled: bool = True    # 設定変更のたびに自動
    backup_periodic_enabled: bool = True  # 日次・週次・月次
    # 自動バックアップの間引き（分）。変更が続いてもこの間隔
    # より頻繁には取らない（0=間引かない）
    backup_auto_interval_minutes: int = 1
    backup_keep_manual: int = 20
    backup_keep_auto: int = 20
    backup_keep_daily: int = 7
    backup_keep_weekly: int = 4
    backup_keep_monthly: int = 6
    # 認証情報の保存先（session=保存しない既定 / os=DPAPI /
    # plain=平文・非推奨）と、バックアップへの含め方
    # （exclude=除外既定 / encrypted / plain=手動のみ）
    credential_storage: str = "session"
    backup_credential_policy: str = "exclude"
    # 外部板（5ch/bbspink以外）の認証Cookieだけは認証情報
    # 保存設定とは独立に永続化する（既定オン。エッヂ等の
    # 認証が再起動のたびに外れるのを防ぐ。BE/UPLIFTの
    # Cookie・sidは credential_storage に従い既定保存しない）
    external_cookie_persist: bool = True
    # 接続
    proxy_url: str = ""                 # 例: http://127.0.0.1:8080
    external_browser: str = ""          # 外部ブラウザのパス（空=既定）
    log_dir_path: str = ""              # ログフォルダ（空=既定、再起動後反映）
    image_cache_path: str = ""          # 画像キャッシュフォルダ（空=VwCache）
    # アカウント（UPLIFT（旧●）/BE。既定ではディスクへ自動保存しない。
    # credential_storage の明示オプトイン時のみ永続化する）
    account_id: str = ""
    account_password: str = ""
    session_id: str = ""                # UPLIFTログインで得た sid
    be_mail: str = ""
    be_password: str = ""
    be_confirm: bool = False            # BE付き書き込み前に確認する
    be_checkout_minutes: int = 0        # 経過でBE自動チェックアウト（0=無効）
    be_last_used: float = 0.0           # 最後にBEで書いた時刻（epoch秒、再起動後も有効）
    be_last_mail: str = ""              # 最後に選んだBEアカウント（メアドのみ。パスワードは持たない）
    be_last_occurrence: int = 0         # 同じメアドの行が複数あるとき何番目か（パスワードは持たない）
    # その他
    extra: dict = field(default_factory=dict)

    def save(self, path: str | Path) -> None:
        if getattr(self, "_save_frozen", False):
            # バックアップ復元後・再起動前: メモリ上の旧設定で
            # 復元した config.json を上書きしない
            return
        from .credentials import (CredentialError, delete_store,
                                  extract_credentials,
                                  mask_config_data, sanitize_storage,
                                  save_store)
        data = asdict(self)
        storage = sanitize_storage(
            getattr(self, "credential_storage", "session"))
        data["credential_storage"] = storage
        config_dir = Path(path).parent
        self._credential_save_error = ""
        if storage == "os":
            payload = {"fields": extract_credentials(data),
                       "be_accounts": list(getattr(
                           self, "_session_be_accounts", []) or [])}
            try:
                save_store(config_dir, payload)
            except (CredentialError, OSError) as e:
                # 平文へ落とさずセッション保持へ縮退し理由を残す
                self._credential_save_error = str(e)
            data = mask_config_data(data)
        elif storage == "plain":
            delete_store(config_dir)
        else:  # session: 認証情報をディスクへ残さない
            delete_store(config_dir)
            data = mask_config_data(data)
        # 旧ファイルに平文が入っていた場合だけ .bak 世代を
        # 消す（通常の世代バックアップは残す）
        had_plaintext = False
        if storage != "plain":
            from .credentials import has_plaintext_credentials
            for candidate in (Path(path),
                              Path(f"{path}.bak"),
                              Path(f"{path}.bak2"),
                              Path(f"{path}.bak3")):
                try:
                    old = json.loads(candidate.read_text(
                        encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if isinstance(old, dict) and \
                        has_plaintext_credentials(old):
                    had_plaintext = True
                    break
        save_with_backup(
            path, json.dumps(data, ensure_ascii=False, indent=2))
        if had_plaintext:
            for suffix in (".bak", ".bak2", ".bak3"):
                try:
                    Path(f"{path}{suffix}").unlink(missing_ok=True)
                except OSError:
                    pass

    @classmethod
    def load(cls, path: str | Path) -> "Settings":
        p = Path(path)
        if not p.exists():
            return cls()
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            return cls()
        if not isinstance(data, dict):
            # [] 等の非dict JSONで起動時に落ちない
            return cls()
        known = {f for f in cls.__dataclass_fields__}
        obj = cls(**{k: v for k, v in data.items() if k in known})
        if "list_sort_on_reload" not in data and \
                data.get("list_sort_reset_on_reload") is False:
            # 旧・真偽値設定（オフ＝ソート維持）からの移行
            obj.list_sort_on_reload = "keep"
        obj._sanitize_id_colors()
        obj._sanitize_res_colors(
            anchor_present="anchor_color_thresholds" in data)
        from .pane_layout import (sanitize_pane_layout, sanitize_pane_sizes,
                                  sanitize_pane_visible_override,
                                  sanitize_right_side)
        obj.pane_layout = sanitize_pane_layout(obj.pane_layout)
        obj.pane_right_side = sanitize_right_side(obj.pane_right_side)
        obj.pane_board_visible = sanitize_pane_visible_override(
            obj.pane_board_visible)
        obj.pane_list_visible = sanitize_pane_visible_override(
            obj.pane_list_visible)
        obj.pane_columns3_widths = sanitize_pane_sizes(
            obj.pane_columns3_widths)
        obj.pane_normal_sizes = sanitize_pane_sizes(obj.pane_normal_sizes)
        obj.main_window_geometry = _sanitize_geometry(
            obj.main_window_geometry)
        obj.main_window_maximized = \
            obj.main_window_maximized is True
        # 手編集等で文字列等になっていたら既定（オフ）へ寄せる
        obj.unread_first = obj.unread_first is True
        from .list_order import sanitize_board_sort
        obj.list_sort_on_reload = sanitize_board_sort(
            obj.list_sort_on_reload)
        obj.show_past_logs_in_list = \
            obj.show_past_logs_in_list is True
        # 既定はオフ。保存済みの明示的な True だけ尊重し、
        # 未設定・手編集の文字列等では勝手にオンにならない
        obj.follow_latest_on_update = \
            obj.follow_latest_on_update is True
        # 既定オフ。保存済みの明示的な True だけ尊重し、
        # 未設定・手編集の文字列等では勝手にオンにならない
        obj.show_read_bookmark = obj.show_read_bookmark is True
        # 既定オフ。明示的に True のときだけタブ選択で取得する
        # （手編集の文字列等で勝手にオンにならない）
        obj.fetch_unread_on_tab_select = \
            obj.fetch_unread_on_tab_select is True
        # 起動時復元・閲覧位置ジャンプも既定オン。明示的に
        # False のときだけオフ（手編集の文字列等で勝手に切れない）
        obj.restore_session = obj.restore_session is not False
        obj.restore_view_position = \
            obj.restore_view_position is not False
        # ログ削除確認も既定オン。明示的に False のときだけ
        # 非表示（手編集の文字列等で確認なし削除にならない）
        obj.log_delete_confirm = obj.log_delete_confirm is not False
        obj.log_clean_confirm = obj.log_clean_confirm is not False
        # 画像キャッシュ同時削除は明示的に True のときだけ
        # （手編集の壊れた値で勝手に消さない）
        obj.log_delete_include_image_cache = \
            obj.log_delete_include_image_cache is True
        for field_name, default in (
                ("log_clean_include_cache", True),
                ("log_clean_clear_external", True),
                ("log_clean_clear_favorites", False),
                ("log_clean_close_tabs", True)):
            value = getattr(obj, field_name)
            if not isinstance(value, bool):
                setattr(obj, field_name, default)
        # レス表示モードは互換のため normal/outline/tree のまま。
        # 未知の値は通常表示へ寄せる（メニューでどれも選択されて
        # いない状態にしない）
        if obj.res_view_mode not in ("normal", "outline", "tree"):
            obj.res_view_mode = "normal"
        from .findquery import sanitize_find_options
        _find = sanitize_find_options(
            obj.find_mode, obj.find_multiword, obj.find_incremental,
            obj.find_width_insensitive)
        obj.find_mode = _find.mode
        obj.find_multiword = _find.multiword
        obj.find_incremental = _find.incremental
        obj.find_width_insensitive = _find.width_insensitive
        # 既定オフ。明示的に True のときだけ別タブ抽出にする
        # （手編集の文字列等で勝手にオンにならない）
        obj.find_extract_in_new_tab = \
            obj.find_extract_in_new_tab is True
        obj.ref_tree_in_new_tab = obj.ref_tree_in_new_tab is True
        from .searchlimit import sanitize_log_search_limit
        obj.log_search_limit = sanitize_log_search_limit(
            obj.log_search_limit)
        from .searchmode import sanitize_log_search_mode
        obj.log_search_mode = sanitize_log_search_mode(
            obj.log_search_mode)
        # 既定オフ。明示的に True のときだけ検索後に欄を空にする
        obj.clear_search_box_after_search = \
            obj.clear_search_box_after_search is True
        # 文字サイズは手編集等で 0・巨大値・文字列になっていても
        # 起動時 apply_font_sizes で落ちたり真っ白になったり
        # しないよう、設定画面のスピン範囲へ寄せる
        for field_name, default, low, high in (
                ("font_size", 15, 8, 40),
                ("font_size_board", 13, 8, 32),
                ("font_size_list", 13, 8, 32),
                ("font_size_board_tab", 13, 8, 32),
                ("font_size_thread_tab", 13, 8, 32),
                # 他の数値項目もNaN/Infinity・巨大値で
                # 起動・設定画面・タイマーが落ちないよう寄せる
                ("tab_width", 0, 0, 400),
                ("tab_height", 0, 0, 80),
                ("board_tab_width", 0, 0, 400),
                ("board_tab_height", 0, 0, 80),
                ("thread_tab_width", 0, 0, 400),
                ("thread_tab_height", 0, 0, 80),
                ("auto_reload_interval", 30, 5, 86400),
                ("write_wait_adjust", 0, 0, 600),
                ("be_checkout_minutes", 0, 0, 1440)):
            setattr(obj, field_name, sanitize_int(
                getattr(obj, field_name), default, low, high))
        # タブサイズは0=自動、指定時は押せる下限へ寄せる
        # （手編集の1px等でタブが潰れたままにならない）
        from .tabsize import sanitize_tab_height, sanitize_tab_width
        for field_name in ("tab_width", "board_tab_width",
                           "thread_tab_width"):
            setattr(obj, field_name, sanitize_tab_width(
                getattr(obj, field_name)))
        for field_name in ("tab_height", "board_tab_height",
                           "thread_tab_height"):
            setattr(obj, field_name, sanitize_tab_height(
                getattr(obj, field_name)))
        # BE最終使用時刻（epoch秒）も有限数だけ残す
        if isinstance(obj.be_last_used, bool) \
                or not isinstance(obj.be_last_used, (int, float)) \
                or (isinstance(obj.be_last_used, float)
                    and not math.isfinite(obj.be_last_used)):
            obj.be_last_used = 0.0
        obj.image_viewer_geometry = _sanitize_geometry(
            obj.image_viewer_geometry)
        # 名前・メールは手編集等で数値・null 等になっていても
        # 書き込み画面・設定画面で落ちないよう文字列へ寄せる。
        # 前後の空白と sage の表記もここで揃える
        from .write_identity import (normalize_mail, normalize_name,
                                     truthy_flag)
        obj.default_name = normalize_name(obj.default_name)
        obj.default_mail = normalize_mail(obj.default_mail)
        obj.last_name = normalize_name(obj.last_name)
        obj.last_mail = normalize_mail(obj.last_mail)
        obj.global_fixed_set = truthy_flag(obj.global_fixed_set)
        # 旧設定（指定済みフラグなし）で前回値があれば指定済みとみなす。
        # 両方空の旧設定は「まだ書いていない」と区別できないので
        # 従来通り履歴へ落とす
        obj.last_identity_set = truthy_flag(
            obj.last_identity_set) or bool(
            obj.last_name or obj.last_mail)
        if obj.theme not in ("light", "dark", "blackboard"):
            obj.theme = "light"
        from .colors import sanitize_area_styles
        obj.area_styles = sanitize_area_styles(obj.area_styles)
        from .tabcolors import sanitize_tab_colors
        obj.tab_colors = sanitize_tab_colors(obj.tab_colors)
        from .video import (sanitize_gif_fps, sanitize_gif_width,
                            sanitize_rate, sanitize_repeat,
                            sanitize_volume)
        obj.video_volume = sanitize_volume(obj.video_volume)
        obj.video_rate = sanitize_rate(obj.video_rate)
        obj.video_repeat = sanitize_repeat(obj.video_repeat)
        from .videonorm import sanitize_volume_normalize
        obj.video_volume_normalize = sanitize_volume_normalize(
            obj.video_volume_normalize)
        obj.video_gif_fps = sanitize_gif_fps(obj.video_gif_fps)
        obj.video_gif_width = sanitize_gif_width(
            obj.video_gif_width)
        obj.video_viewer_always_on_top = \
            obj.video_viewer_always_on_top is True
        obj.video_viewer_geometry = _sanitize_geometry(
            obj.video_viewer_geometry)
        obj.video_viewer_in_window = \
            obj.video_viewer_in_window is True
        from .viewerswitch import sanitize_viewer_default_kind
        obj.viewer_default_kind = sanitize_viewer_default_kind(
            obj.viewer_default_kind)
        from .scrollspeed import sanitize_wheel_scroll_multiplier
        obj.wheel_scroll_multiplier = \
            sanitize_wheel_scroll_multiplier(
                obj.wheel_scroll_multiplier)
        from .tabwheel import (
            sanitize_tab_middle_click_close,
            sanitize_tab_middle_click_restore_closed,
            sanitize_tab_wheel_reverse,
            sanitize_tab_wheel_switch)
        obj.tab_wheel_switch = sanitize_tab_wheel_switch(
            obj.tab_wheel_switch)
        obj.tab_wheel_reverse = sanitize_tab_wheel_reverse(
            obj.tab_wheel_reverse)
        obj.tab_middle_click_close = \
            sanitize_tab_middle_click_close(
                obj.tab_middle_click_close)
        obj.tab_middle_click_restore_closed = \
            sanitize_tab_middle_click_restore_closed(
                obj.tab_middle_click_restore_closed)
        from .splitdrag import (sanitize_ratio_percent,
                                sanitize_split_ratio)
        # 分割まわりは既定オン。明示的に False のときだけオフ
        obj.split_tab_drag = obj.split_tab_drag is not False
        obj.split_drop_to_split = obj.split_drop_to_split is not False
        obj.split_remember_ratio = obj.split_remember_ratio is not False
        obj.split_default_ratio_percent = sanitize_ratio_percent(
            obj.split_default_ratio_percent)
        obj.split_ratio = sanitize_split_ratio(obj.split_ratio)
        from .memopanel import (sanitize_memo_kind,
                                sanitize_memo_list_width,
                                sanitize_memo_panel_height)
        # メモ欄は既定オフ。明示的に True のときだけオン
        obj.memo_panel_enabled = obj.memo_panel_enabled is True
        obj.memo_panel_height = sanitize_memo_panel_height(
            obj.memo_panel_height)
        obj.memo_panel_list_width = sanitize_memo_list_width(
            obj.memo_panel_list_width)
        obj.memo_panel_kind = sanitize_memo_kind(obj.memo_panel_kind)
        obj.memo_window_geometry = _sanitize_geometry(
            obj.memo_window_geometry)
        obj.memo_window_always_on_top = \
            obj.memo_window_always_on_top is True
        # 誤爆防止確認は既定オン。明示的に False のときだけオフ
        obj.post_target_confirm = obj.post_target_confirm is not False
        # 簡易校正は既定オン。明示的に False のときだけオフ
        obj.proofread_enabled = obj.proofread_enabled is not False
        # メニューアイコンも既定オン。明示的に False のときだけオフ
        obj.menu_icons_enabled = obj.menu_icons_enabled is not False
        from .menuui import sanitize_toolbar_icon_size
        obj.toolbar_icon_size = sanitize_toolbar_icon_size(
            obj.toolbar_icon_size)
        from .windowlayout import (
            migrate_vertical_bars,
            sanitize_horizontal_bars_visible,
            sanitize_toolbar_area)
        (obj.vertical_bars_enabled, obj.vertical_bars_side,
         obj.vertical_hide_horizontal) = migrate_vertical_bars(
            obj.vertical_bars_enabled, obj.vertical_bars_side,
            obj.vertical_hide_horizontal,
            obj.menubar_area, obj.toolbar_area)
        obj.menubar_area = sanitize_toolbar_area(obj.menubar_area)
        obj.toolbar_area = sanitize_toolbar_area(obj.toolbar_area)
        obj.horizontal_bars_visible = \
            sanitize_horizontal_bars_visible(
                obj.horizontal_bars_visible)
        # 開閉式の欄は明示的に True のときだけ開く
        obj.vertical_address_open = \
            obj.vertical_address_open is True
        obj.vertical_search_open = \
            obj.vertical_search_open is True
        from .boardhover import (sanitize_board_pinned,
                                 sanitize_edge_hover)
        obj.board_list_edge_hover = sanitize_edge_hover(
            obj.board_list_edge_hover)
        obj.board_list_pinned = sanitize_board_pinned(
            obj.board_list_pinned)
        # レスURL先読みも既定オン。明示的に False のときだけオフ
        obj.res_url_popup_prefetch = \
            obj.res_url_popup_prefetch is not False
        # 既定オフ。明示的に True のときだけバックグラウンドで
        # 開く（手編集の文字列等で勝手にオンにならない）
        obj.open_thread_link_in_background_tab = \
            obj.open_thread_link_in_background_tab is True
        # 過去ログ取得は手動選択時のみ。旧設定で自動オンでも
        # スレを開いただけで始めないよう常にオフへ寄せる
        obj.past_thread_auto_fetch = False
        from .pastfetch import (
            sanitize_past_fetch_interval, sanitize_past_fetch_max,
            sanitize_past_fetch_search_res)
        obj.past_thread_fetch_interval = \
            sanitize_past_fetch_interval(
                obj.past_thread_fetch_interval)
        obj.past_thread_fetch_max = sanitize_past_fetch_max(
            obj.past_thread_fetch_max)
        obj.past_thread_search_res = \
            sanitize_past_fetch_search_res(
                obj.past_thread_search_res)
        from .popupsize import sanitize_id_popup_max_res
        obj.id_popup_max_res = sanitize_id_popup_max_res(
            obj.id_popup_max_res)
        from .proofread import (sanitize_long_sentence_limit,
                                sanitize_proofread_rules)
        obj.proofread_rules = sanitize_proofread_rules(
            obj.proofread_rules)
        obj.proofread_long_sentence_limit = \
            sanitize_long_sentence_limit(
                obj.proofread_long_sentence_limit)
        from .dialogutil import (sanitize_dialog_size,
                                 sanitize_splitter_width)
        obj.settings_dialog_size = sanitize_dialog_size(
            obj.settings_dialog_size)
        obj.settings_dialog_tree_width = sanitize_splitter_width(
            obj.settings_dialog_tree_width)
        # 設定ダイアログが QLineEdit / setChecked 等へそのまま
        # 渡す項目。手編集等で型が壊れているとダイアログ生成
        # 自体が例外で開かなくなるため、文字列・真偽へ寄せる
        for field_name, default in (
                ("skin_name", "default"), ("skin_path", ""),
                ("proxy_url", ""), ("external_browser", ""),
                ("log_dir_path", ""), ("image_cache_path", ""),
                ("account_id", ""), ("account_password", ""),
                ("session_id", ""), ("be_mail", ""),
                ("be_password", ""), ("be_last_mail", "")):
            value = getattr(obj, field_name)
            if not isinstance(value, str):
                setattr(obj, field_name, default)
        if not obj.skin_name:
            obj.skin_name = "default"
        for field_name, default in (
                ("sound_on_update", False), ("embed_images", True),
                ("thumbnail_auto_fetch", True),
                ("thumbnail_fetch_on_render", True),
                ("thumbnail_fetch_on_hover", True),
                ("thumbnail_manual_fetch", True),
                ("image_mosaic_all", False),
                ("image_mosaic_ng_url", True),
                ("animate_gif_thumbnails", False),
                ("fast_mode", False),
                ("record_kakikomi", True), ("be_confirm", False),
                ("ng_transparent", False), ("image_cache", True),
                ("ng_chain_enabled", True),
                ("image_two_page", False),
                ("image_right_to_left", True),
                ("image_fit", True)):
            value = getattr(obj, field_name)
            if not isinstance(value, bool):
                setattr(obj, field_name, default)
        from .listcolumns import (sanitize_column_widths,
                                  sanitize_momentum_color,
                                  sanitize_momentum_threshold,
                                  sanitize_new_mark_hours)
        obj.thread_column_widths = sanitize_column_widths(
            obj.thread_column_widths)
        obj.new_thread_mark_hours = sanitize_new_mark_hours(
            obj.new_thread_mark_hours)
        # 勢い着色は既定オン。明示的に False のときだけオフ
        # （手編集の文字列等で勝手に切れない／色が壊れても赤へ）
        obj.momentum_highlight_enabled = \
            obj.momentum_highlight_enabled is not False
        obj.momentum_highlight_threshold = \
            sanitize_momentum_threshold(
                obj.momentum_highlight_threshold)
        obj.momentum_highlight_color = sanitize_momentum_color(
            obj.momentum_highlight_color)
        from .ng import sanitize_chain_depth
        obj.ng_chain_depth = sanitize_chain_depth(obj.ng_chain_depth)
        from .thumblimits import (sanitize_be_icon_limit,
                                  sanitize_image_limit,
                                  sanitize_video_limit)
        obj.thumbnail_image_limit = sanitize_image_limit(
            obj.thumbnail_image_limit)
        obj.thumbnail_be_icon_limit = sanitize_be_icon_limit(
            obj.thumbnail_be_icon_limit)
        obj.thumbnail_video_limit = sanitize_video_limit(
            obj.thumbnail_video_limit)
        from .thumblimits import sanitize_gif_thumb_max_mb
        obj.gif_thumbnail_max_mb = sanitize_gif_thumb_max_mb(
            obj.gif_thumbnail_max_mb)
        from .thumblimits import sanitize_thumbnail_size_px
        obj.thumbnail_size_px = sanitize_thumbnail_size_px(
            obj.thumbnail_size_px)
        obj.be_last_occurrence = sanitize_int(
            obj.be_last_occurrence, 0, 0, 10000)
        # 設定バックアップは既定オン。明示的に False のとき
        # だけオフ（手編集の文字列等で勝手に切れない）
        obj.backup_auto_enabled = obj.backup_auto_enabled is not False
        obj.backup_periodic_enabled = \
            obj.backup_periodic_enabled is not False
        obj.backup_auto_interval_minutes = sanitize_int(
            obj.backup_auto_interval_minutes, 1, 0, 1440)
        from .backup import sanitize_keep
        for field_name, kind in (
                ("backup_keep_manual", "manual"),
                ("backup_keep_auto", "auto"),
                ("backup_keep_daily", "daily"),
                ("backup_keep_weekly", "weekly"),
                ("backup_keep_monthly", "monthly")):
            setattr(obj, field_name, sanitize_keep(
                getattr(obj, field_name), kind))
        from .credentials import (CredentialError,
                                  has_plaintext_credentials,
                                  load_store, sanitize_backup_policy,
                                  sanitize_storage)
        obj.credential_storage = sanitize_storage(
            getattr(obj, "credential_storage", "session"))
        obj.backup_credential_policy = sanitize_backup_policy(
            getattr(obj, "backup_credential_policy", "exclude"))
        # 明示的に False のときだけオフ（手編集の文字列等で
        # 勝手に切れない）
        obj.external_cookie_persist = \
            getattr(obj, "external_cookie_persist", True) is not False
        # 旧平文はこのセッションでは使えるが、次回保存で
        # ポリシーに従って取り除かれる（移行警告用に覚える）
        obj._legacy_plaintext_credentials = \
            has_plaintext_credentials(data)
        obj._credential_status = ""
        obj._session_be_accounts = []
        if obj.credential_storage == "os":
            # config.json 側の平文は正にしない
            for _name in ("account_id", "account_password",
                          "session_id", "be_mail", "be_password",
                          "be_last_mail"):
                setattr(obj, _name, "")
            obj.be_last_occurrence = 0
            try:
                payload = load_store(p.parent)
            except CredentialError as e:
                # 復号失敗: 非秘匿設定はそのまま、認証情報だけ
                # 再入力待ちへ縮退する
                obj._credential_status = f"decrypt_failed: {e}"
                payload = None
            if payload:
                fields = payload.get("fields") or {}
                for _name in ("account_id", "account_password",
                              "session_id", "be_mail",
                              "be_password", "be_last_mail"):
                    value = fields.get(_name, "")
                    setattr(obj, _name,
                            value if isinstance(value, str) else "")
                occ = fields.get("be_last_occurrence", 0)
                obj.be_last_occurrence = occ if isinstance(
                    occ, int) and not isinstance(occ, bool) else 0
                accounts = payload.get("be_accounts") or []
                obj._session_be_accounts = [
                    a for a in accounts if isinstance(a, dict)
                    and isinstance(a.get("mail"), str)
                    and isinstance(a.get("password"), str)]
        obj.hidden_columns = [
            col for col in obj.hidden_columns
            if isinstance(col, str)] \
            if isinstance(obj.hidden_columns, list) else []
        return obj

    def _sanitize_res_colors(self, anchor_present: bool = True) -> None:
        """被アンカー色・リンク色・ID基本色を安全な形へ寄せる。

        被アンカー色の2段階目閾値は人気レス閾値と共通。
        旧設定（被アンカー色なし）では人気レス閾値を2段階目へ
        引き継ぎ、両方ある手編集で食い違う場合は被アンカー色側を
        正として人気レス閾値を合わせる。
        """
        import re as _re
        defaults_t = [1, 3, 10]
        defaults_c = ["#e91e63", "#c62828", "#ffffff"]
        thresholds = self.anchor_color_thresholds \
            if isinstance(self.anchor_color_thresholds, list) else []
        colors = self.anchor_colors \
            if isinstance(self.anchor_colors, list) else []
        self.anchor_color_thresholds = [
            thresholds[i] if i < len(thresholds)
            and isinstance(thresholds[i], int)
            and not isinstance(thresholds[i], bool)
            and thresholds[i] >= 1 else defaults_t[i]
            for i in range(3)]
        # 段階順が逆転していたら閾値順に並べ直す（色は段階に付随）
        pairs = sorted(zip(self.anchor_color_thresholds,
                           [colors[i] if i < len(colors)
                            and isinstance(colors[i], str)
                            and _re.match(
                                r"^(#[0-9a-fA-F]{3,8}|[a-zA-Z]+)$",
                                colors[i]) else defaults_c[i]
                            for i in range(3)]))
        self.anchor_color_thresholds = [t for t, _c in pairs]
        self.anchor_colors = [c for _t, c in pairs]
        popular = self.popular_threshold
        popular_ok = isinstance(popular, int) \
            and not isinstance(popular, bool) and popular >= 1
        if anchor_present:
            self.popular_threshold = self.anchor_color_thresholds[1]
        elif popular_ok:
            # 旧設定の人気レス閾値を2段階目へ引き継ぐ
            # （前後の段階が逆転しないよう挟み込む）
            self.anchor_color_thresholds = [
                min(self.anchor_color_thresholds[0], popular), popular,
                max(self.anchor_color_thresholds[2], popular)]
        else:
            self.popular_threshold = self.anchor_color_thresholds[1]
        from .popular import sanitize_stage
        self.popular_stage = sanitize_stage(
            getattr(self, "popular_stage", 2))
        for field_name in ("link_color", "anchor_link_color",
                           "id_base_color"):
            value = getattr(self, field_name)
            if not isinstance(value, str) or (
                    value and not _re.match(
                        r"^(#[0-9a-fA-F]{3,8}|[a-zA-Z]+)$", value)):
                setattr(self, field_name, "")

    def popular_extract_threshold(self) -> int:
        """選択段階の人気レス抽出閾値（色分けと同じ段階）。"""
        from .popular import extract_threshold
        return extract_threshold(
            getattr(self, "anchor_color_thresholds", None),
            getattr(self, "popular_stage", 2))

    def _sanitize_id_colors(self) -> None:
        """手編集等で壊れたID色分け設定を既定値へ寄せる。
        閾値が文字列等のままだと描画時の比較で落ちるため。"""
        import re as _re
        defaults_t = [2, 5, 10, 20]
        defaults_c = ["#ff7d7d", "#1565c0", "#e65100", "#c62828"]
        thresholds = self.id_color_thresholds \
            if isinstance(self.id_color_thresholds, list) else []
        colors = self.id_colors if isinstance(self.id_colors, list) else []
        self.id_color_thresholds = [
            thresholds[i] if i < len(thresholds)
            and isinstance(thresholds[i], int)
            and not isinstance(thresholds[i], bool)
            and thresholds[i] >= 1 else defaults_t[i]
            for i in range(4)]
        self.id_colors = [
            colors[i] if i < len(colors) and isinstance(colors[i], str)
            and _re.match(r"^(#[0-9a-fA-F]{3,8}|[a-zA-Z]+)$", colors[i])
            else defaults_c[i] for i in range(4)]
        # 旧既定のまま保存されていた設定だけ移行する:
        # 2回目=緑はJaneXenoの薄赤 #ff7d7d へ、閾値2/3/10/20は
        # 2〜4レスが同じ色になる2/5/10/20へ。カスタムした
        # 閾値・色は触らない。移行済みの目印を extra に残し、
        # 後から意図的に旧設定へ戻しても再移行しない
        if not isinstance(self.extra, dict):
            self.extra = {}
        old_thresholds = [2, 3, 10, 20]
        old_defaults = ["#2e7d32", "#1565c0", "#e65100", "#c62828"]
        if not self.extra.get("id_second_color_janexeno"):
            self.extra["id_second_color_janexeno"] = True
            if self.id_color_thresholds == old_thresholds and [
                    c.lower() for c in self.id_colors] == old_defaults:
                self.id_colors[0] = defaults_c[0]
        if not self.extra.get("id_color_2_to_4_same"):
            self.extra["id_color_2_to_4_same"] = True
            if self.id_color_thresholds == old_thresholds and [
                    c.lower() for c in self.id_colors] == defaults_c:
                self.id_color_thresholds = list(defaults_t)
