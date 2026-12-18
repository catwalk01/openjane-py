"""書き込み — bbs.cgi への POST と確認画面フロー。

旧 OpenJane UWriteForm.pas の仕様に対応:
- レス投稿: POST https://{host}/test/bbs.cgi
  submit=書き込む & FROM & mail & MESSAGE & bbs & key & time
- スレ立て: submit=新規スレッド作成 & subject（key なし）
- 確認画面（2ch_X:check / 「書き込み確認」）が返ったら、隠しフィールド
  （code 等）をそのまま /test/bbs.cgi へ再POSTする
  （submit=全責任を負うことを承諾して書き込む）
- 成功判定: 「書きこみました」「書き込みました」/ 2ch_X:true|false / 302
- 文字コードは Shift_JIS で URL エンコード、Cookie は保持して送り返す
"""

from __future__ import annotations

import http.client
import http.cookiejar
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from enum import Enum

from .dat import decode
from .net import USER_AGENT


class PostStatus(Enum):
    SUCCESS = "success"
    CONFIRM = "confirm"  # 確認画面 → confirm() で再POST
    ERROR = "error"


@dataclass
class PostResult:
    status: PostStatus
    message: str = ""
    confirm_fields: dict[str, str] = field(default_factory=dict)
    confirm_text: str = ""  # 確認画面の同意文（表示用）


def _enc(text: str) -> str:
    """Shift_JIS バイト列として URL エンコードする。

    絵文字など Shift_JIS にない文字は数値文字参照（&#127994; 等）に
    変換して送る（5ch 側で絵文字として表示される）。
    """
    return urllib.parse.quote_from_bytes(
        text.encode("cp932", errors="xmlcharrefreplace"), safe="")


def build_params(board: str, *, name: str, mail: str, message: str,
                 key: str | None = None, subject: str | None = None,
                 time_value: int | None = None) -> str:
    """bbs.cgi へ送る POST ボディを組み立てる。"""
    if time_value is None:
        time_value = int(time.time())
    parts: list[str] = []
    if subject is not None:
        parts.append(f"subject={_enc(subject)}")
        parts.append(f"submit={_enc('新規スレッド作成')}")
    else:
        parts.append(f"submit={_enc('書き込む')}")
    parts.append(f"FROM={_enc(name)}")
    parts.append(f"mail={_enc(mail)}")
    parts.append(f"MESSAGE={_enc(message)}")
    parts.append(f"bbs={board}")
    if key is not None:
        parts.append(f"key={key}")
    parts.append(f"time={time_value}")
    return "&".join(parts)


_XCODE_RE = re.compile(r"2ch_X:([^\s\-]+)")
_HIDDEN_RE = re.compile(
    r'<input[^>]*type="?hidden"?[^>]*>', re.IGNORECASE)
_ATTR_RE = re.compile(r'(\w+)="?([^">\s]*)"?')
_TAG_RE = re.compile(r"<[^>]+>")


def parse_response(html_text: str, http_status: int) -> PostResult:
    """bbs.cgi の応答HTMLを判定する。

    仕様メモ準拠: <title> の中身と 2ch_X タグの両方を見る。
    - 書きこみました / 2ch_X:true|false → 成功
    - 書き込み確認 / 2ch_X:check|cookie → 確認画面（再POST）
    - ＥＲＲＯＲ / 2ch_X:error → 失敗
    - お茶でも → サーバ負荷で書き込めない
    """
    if http_status == 302:
        return PostResult(PostStatus.SUCCESS, "書き込めたかも（302）")
    m = _XCODE_RE.search(html_text)
    xcode = m.group(1) if m else ""
    if xcode in ("true", "false"):
        return PostResult(PostStatus.SUCCESS, "書きこみました")
    if "お茶でも" in html_text:
        return PostResult(PostStatus.ERROR,
                          "サーバの負荷が高いので書きこめません"
                          "（お茶でも飲みましょう）")
    # 成功文句があれば確認画面より先に成功と判定する。
    # 外部板の成功ページ本文に「書き込み確認」という語が
    # 含まれているだけで確認扱いになると、下書き直接投稿でも
    # 書き込み画面が立ち上がり、承諾で二重投稿しかねない
    if xcode not in ("check", "cookie") and (
            "書きこみました" in html_text
            or "書き込みました" in html_text
            or "書きこみが終わりました" in html_text):
        return PostResult(PostStatus.SUCCESS, "書きこみました")
    lines = html_text.split("\n")
    title_m = re.search(r"<title[^>]*>(.*?)</title>",
                        html_text, re.IGNORECASE | re.DOTALL)
    title = title_m.group(1) if title_m else ""
    fields: dict[str, str] = {}
    for tag in _HIDDEN_RE.findall(html_text):
        attrs = dict(_ATTR_RE.findall(tag))
        if "name" in attrs:
            fields[attrs["name"]] = attrs.get("value", "")
    # code フィールドは value の書き方が緩い場合がある（旧版の取得法）
    if "code" not in fields:
        cm = re.search(r"code value=([^\s>]+)", html_text)
        if cm:
            fields["code"] = cm.group(1).strip('"')
    # 確認画面は 2ch_X / タイトル / 先頭付近の見出しで判定し、
    # 本文のどこかに語があるだけでは確認扱いにしない。
    # ただし承諾フォーム（隠しフィールド＋承諾ボタン文句）が
    # 揃っていれば、タイトルが違う外部板でも確認として拾う
    head = "\n".join(lines[:3])
    if xcode in ("check", "cookie") \
            or "書き込み確認" in title \
            or "書き込み確認" in head \
            or (fields and "全責任を負うことを承諾して書き込む"
                in html_text):
        text = _TAG_RE.sub(" ", html_text)
        text = re.sub(r"\s+", " ", text).strip()
        return PostResult(PostStatus.CONFIRM, "書き込み確認", fields,
                          confirm_text=text[:2000])
    # エラー: 最初の <b> の中身がエラーの内容（仕様メモ）。なければ本文抜粋。
    bold = re.search(r"<b>(.*?)</b>", html_text, re.IGNORECASE | re.DOTALL)
    if bold:
        text = re.sub(r"\s+", " ", _TAG_RE.sub(" ", bold.group(1))).strip()
        if text:
            return PostResult(PostStatus.ERROR, text[:500])
    text = _TAG_RE.sub(" ", html_text)
    text = re.sub(r"\s+", " ", text).strip()
    return PostResult(PostStatus.ERROR, text[:500] or f"HTTP {http_status}")


class Poster:
    """Cookie を保持する書き込みクライアント。"""

    def __init__(self, cookie_file: str | None = None, opener=None,
                 proxy: str = "", session_id: str = ""):
        self.jar = http.cookiejar.MozillaCookieJar(cookie_file) \
            if cookie_file else http.cookiejar.CookieJar()
        if cookie_file:
            try:
                self.jar.load(ignore_discard=True)
            except (FileNotFoundError, http.cookiejar.LoadError):
                pass
        self.cookie_file = cookie_file
        self.session_id = session_id  # ●ログインの sid（あれば付与）
        handlers = [urllib.request.HTTPCookieProcessor(self.jar),
                    _NoRedirect()]
        if proxy:
            handlers.append(urllib.request.ProxyHandler(
                {"http": proxy, "https": proxy}))
        self.opener = opener or urllib.request.build_opener(*handlers)

    def save_cookies(self) -> None:
        if self.cookie_file and isinstance(
                self.jar, http.cookiejar.MozillaCookieJar):
            self.jar.save(ignore_discard=True)

    def _post(self, url: str, body: str, referer: str) -> PostResult:
        if self.session_id:
            body = f"{body}&sid={_enc(self.session_id)}"
        req = urllib.request.Request(url, data=body.encode("ascii"),
                                     method="POST")
        req.add_header("User-Agent", USER_AGENT)
        req.add_header("Referer", referer)
        req.add_header("Content-Type", "application/x-www-form-urlencoded")
        try:
            with self.opener.open(req, timeout=30) as resp:
                html_text = decode(resp.read())
                status = resp.status
        except urllib.error.HTTPError as e:
            if e.code == 302:
                return PostResult(PostStatus.SUCCESS, "書き込めたかも（302）")
            html_text = decode(e.read())
            status = e.code
        except (urllib.error.URLError, OSError, EOFError,
                http.client.HTTPException) as e:
            # 接続失敗で例外を投げると書き込みボタンが
            # 「送信中…」のまま戻らないのでエラー結果で返す
            return PostResult(PostStatus.ERROR, f"接続に失敗しました: {e}")
        self.save_cookies()
        result = parse_response(html_text, status)
        if status >= 400:
            result.message = f"{result.message}（POST先: {url}）"
        return result

    @staticmethod
    def _host_and_board(board_url: str) -> tuple[str, str, str]:
        """板URL → (投稿cgiの親URL, 板キー, 板URL)

        板URLが /prefix/板/ の形（外部板）なら投稿先は
        /prefix/test/bbs.cgi。prefix を落としてホスト直下へ
        送ると、外部板宛てのはずが別掲示板へ書き込む。
        """
        parts = urllib.parse.urlparse(board_url)
        segments = [s for s in parts.path.split("/") if s]
        board = segments[-1] if segments else ""
        prefix = "/".join(segments[:-1])
        origin = f"{parts.scheme}://{parts.netloc}"
        if prefix:
            origin = f"{origin}/{prefix}"
        return origin, board, board_url

    def post_reply(self, board_url: str, dat_name: str, *, name: str,
                   mail: str, message: str,
                   time_value: int | None = None) -> PostResult:
        origin, board, _ = self._host_and_board(board_url)
        body = build_params(board, name=name, mail=mail, message=message,
                            key=dat_name, time_value=time_value)
        # Referer は板のURL（仕様メモの要求例に準拠）
        return self._post(f"{origin}/test/bbs.cgi", body, board_url)

    def post_new_thread(self, board_url: str, *, subject: str, name: str,
                        mail: str, message: str,
                        time_value: int | None = None) -> PostResult:
        origin, board, _ = self._host_and_board(board_url)
        body = build_params(board, name=name, mail=mail, message=message,
                            subject=subject, time_value=time_value)
        return self._post(f"{origin}/test/bbs.cgi", body, board_url)

    def confirm(self, board_url: str, fields: dict[str, str], *,
                name: str, mail: str, message: str,
                dat_name: str | None = None,
                subject: str | None = None) -> PostResult:
        """確認画面の隠しフィールドを引き継いで bbs.cgi へ再POST。"""
        origin, board, _ = self._host_and_board(board_url)
        merged = dict(fields)
        merged.setdefault("bbs", board)
        if dat_name is not None:
            merged.setdefault("key", dat_name)
        merged.setdefault("subject", subject or "")
        merged["FROM"] = name
        merged["mail"] = mail
        merged["MESSAGE"] = message
        merged.setdefault("time", str(int(time.time())))
        merged["submit"] = "全責任を負うことを承諾して書き込む"
        body = "&".join(f"{k}={_enc(v)}" for k, v in merged.items())
        # 確認画面の再POST先は同じ bbs.cgi（subbbs.cgi は現行仕様にない）
        return self._post(f"{origin}/test/bbs.cgi", body, board_url)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """302 を成功判定に使うため、リダイレクトを追わない。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None
