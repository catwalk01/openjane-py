"""誤爆防止: 投稿先が表示中のスレ／板と違うときの確認判定。

Qt に依存しない純粋ロジック。下書き／メモ欄から直接投稿
できるようになったため、開いているスレと下書きの投稿先が
違う場合に投稿前確認を出すための判定をここに集める。
"""

from __future__ import annotations

from urllib.parse import urlsplit


def normalize_board_url(url: str | None) -> str:
    """板URLを比較用に正規化する。

    スキーム（http/https）・ホストの大小・末尾スラッシュの
    違いで別板扱いしない（外部板は http/https 両表記があり、
    下書き保存時の表記と表示中スレの表記が食い違いうる）。
    パスの大小は板キーの一部なのでそのまま残す。
    """
    text = (url or "").strip()
    if not text:
        return ""
    parts = urlsplit(text if "://" in text else f"//{text}")
    host = (parts.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if not host:
        return text.rstrip("/").lower()
    port = f":{parts.port}" if parts.port else ""
    path = parts.path.rstrip("/")
    return f"{host}{port}{path}"


def thread_key(board_url: str | None,
               dat_name: str | None) -> tuple[str, str]:
    """スレの同一性キー（正規化した板URL, dat名）。"""
    return (normalize_board_url(board_url),
            (dat_name or "").strip())


def needs_post_target_confirm(
        enabled: bool,
        target_board_url: str | None,
        target_dat_name: str | None,
        visible_threads,
        current_board_url: str | None = None) -> bool:
    """投稿前に誤爆防止の確認が要るか。

    target_dat_name があれば返信: 表示中スレ（分割の両側・
    分離窓を含む）のどれかと同一スレなら確認なし。表示中が
    無い場合も「見ているスレではない」ので確認する。
    target_dat_name が空ならスレ立て: 現在の板、または表示中
    スレの板のどちらかと同一板なら確認なし。板が違うときだけ
    確認する（同じ板へのスレ立てで毎回聞かない）。
    """
    if not enabled:
        return False
    visible = list(visible_threads or ())
    if target_dat_name:
        target = thread_key(target_board_url, target_dat_name)
        return all(
            thread_key(getattr(t, "board_url", ""),
                       getattr(t, "dat_name", "")) != target
            for t in visible)
    target_board = normalize_board_url(target_board_url)
    if not target_board:
        return False
    if normalize_board_url(current_board_url) == target_board:
        return False
    return all(
        normalize_board_url(getattr(t, "board_url", ""))
        != target_board
        for t in visible)


def _label(name: str | None, fallback: str) -> str:
    text = (name or "").strip()
    return text if text else fallback


def post_target_confirm_message(
        target_board_name: str | None,
        target_board_url: str | None,
        target_thread_title: str | None,
        target_dat_name: str | None,
        visible_threads,
        current_board_name: str | None = None,
        current_board_url: str | None = None,
        board_name_of=None) -> str:
    """確認ダイアログ本文（投稿先と表示中を明示する）。

    board_name_of は板URL→板名の解決関数（無ければURL表示）。
    """
    def board_label(name, url):
        # 板名だけでなくURLも出す。外部板宛てのはずが5ch宛てに
        # なっている等、板名だけでは気づけない宛先違いを
        # 投稿前に見分けられるようにするため
        label = name.strip() if name and name.strip() else ""
        if not label and board_name_of is not None and url:
            label = (board_name_of(url) or "").strip()
        if label and url:
            return f"{label}（{url}）"
        return label or _label(url, "（板不明）")

    target_board = board_label(target_board_name, target_board_url)
    lines = []
    if target_dat_name:
        title = _label(target_thread_title,
                       f"（スレタイ不明: {target_dat_name}）")
        lines.append("表示中のスレとは別のスレに書き込もうとしています。")
        lines.append("")
        lines.append(f"投稿先: {title}")
        lines.append(f"　　　　（{target_board}）")
    else:
        lines.append("表示中の板とは別の板にスレを立てようとしています。")
        lines.append("")
        lines.append(f"投稿先の板: {target_board}")
    lines.append("")
    visible = list(visible_threads or ())
    if visible:
        lines.append("現在表示中:")
        seen = set()
        for thread in visible:
            key = thread_key(getattr(thread, "board_url", ""),
                             getattr(thread, "dat_name", ""))
            if key in seen:
                continue
            seen.add(key)
            title = _label(getattr(thread, "title", ""),
                           f"（スレタイ不明: {key[1]}）")
            board = board_label(
                None, getattr(thread, "board_url", ""))
            lines.append(f"・{title}（{board}）")
            if len(seen) >= 4:
                rest = len({
                    thread_key(getattr(t, "board_url", ""),
                               getattr(t, "dat_name", ""))
                    for t in visible} - seen)
                if rest:
                    lines.append(f"・ほか {rest} スレ")
                break
    elif target_dat_name:
        lines.append("現在表示中: （開いているスレはありません）")
    else:
        current = board_label(current_board_name, current_board_url)
        lines.append(f"現在表示中の板: {current}")
    lines.append("")
    lines.append("このまま書き込みますか？")
    return "\n".join(lines)
