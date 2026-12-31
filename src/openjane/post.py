"""書き込み — bbs.cgi への POST と確認画面フロー。

旧 OpenJane UWriteForm.pas の仕様に対応:
- レス投稿: POST https://{host}/test/bbs.cgi
  submit=書き込む & FROM & mail & MESSAGE & bbs & key & time
- スレ立て: submit=新規スレッド作成 & subject（key なし）
- 確認画面（2ch_X:check / 「書き込み確認」）が返ったら、隠しフィールド
  （code 等）を引き継いで再POSTする
  （submit=全責任を負うことを承諾して書き込む）。
  フォームの送り先は元の書き込み先と同一オリジンの
  bbs.cgi のときだけ採用し、板・スレ・本文・名前・メール・
  スレタイは隠しフィールドで書き換えさせない
- 成功判定: 「書きこみました」「書き込みました」/ 2ch_X:true|false / 302
- 文字コードは Shift_JIS で URL エンコード、Cookie は保持して送り返す
"""

from __future__ import annotations

import http.client
import http.cookiejar
import re
import threading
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
    # 確認画面フォームの送り先（同一オリジンの bbs.cgi の
    # ときだけ採用済み。空なら元の書き込み先へ再POST）
    confirm_url: str = ""
    # X-Resnum ヘッダで分かった自分のレス番（無ければ None。
    # その場合は再取得後の本文一致で探し、駄目なら手動指定）
    res_number: int | None = None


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
    # 板キー・スレキーもエンコードする。生で入れると
    # 保存値に & や = が混ざったときに別フィールドを
    # 注入できてしまう（確認画面の隠し項目と同じ理由）
    parts.append(f"bbs={_enc(board)}")
    if key is not None:
        parts.append(f"key={_enc(key)}")
    parts.append(f"time={time_value}")
    return "&".join(parts)


_XCODE_RE = re.compile(r"2ch_X:([^\s\-]+)")
_INPUT_RE = re.compile(r"<input\b[^>]*>", re.IGNORECASE)
# 属性値は二重引用符・単一引用符・引用符なしのどれでも読む。
# 外部板の確認画面は単一引用符や空白入り value のことがあり、
# 読めないと code を落として確認の再POSTが必ず失敗する
_ATTR_RE = re.compile(
    r"""(\w+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""")
_TAG_RE = re.compile(r"<[^>]+>")
_SUCCESS_PHRASES = ("書きこみました", "書き込みました",
                    "書きこみが終わりました")


_FORM_RE = re.compile(r"<form\b([^>]*)>(.*?)</form>",
                      re.IGNORECASE | re.DOTALL)


def _confirm_form(html_text: str):
    """確認フォームの (属性dict, 内側HTML) を選ぶ。

    hidden code を持つフォームを最優先し、承諾文句だけの
    フォームは次点にする。先行する検索フォームの隠し値に
    承諾文句が入っていると、文句一致だけではそちらを
    選んで code を取り落とし、確認再POSTが失敗する。
    どちらも無ければ None。
    """
    import html as _html
    phrase_form = None
    for attrs_text, inner in _FORM_RE.findall(html_text):
        has_code = ('name="code"' in inner
                    or "name='code'" in inner
                    or "name=code" in inner)
        if not has_code and \
                "全責任を負うことを承諾して書き込む" not in inner:
            continue
        attrs = {}
        for name, dq, sq, bare in _ATTR_RE.findall(attrs_text):
            attrs[name.lower()] = _html.unescape(dq or sq or bare)
        if has_code:
            return attrs, inner
        if phrase_form is None:
            phrase_form = (attrs, inner)
    return phrase_form


def _hidden_fields(html_text: str) -> dict[str, str]:
    import html as _html
    # 確認フォームがある場合はその中の隠しフィールドだけを
    # 引き継ぐ。検索フォーム等の別フォームの項目を投稿へ
    # 混ぜない
    form = _confirm_form(html_text)
    if form is not None:
        html_text = form[1]
    fields: dict[str, str] = {}
    for tag in _INPUT_RE.findall(html_text):
        attrs = {}
        for name, dq, sq, bare in _ATTR_RE.findall(tag):
            attrs[name.lower()] = _html.unescape(
                dq or sq or bare)
        if attrs.get("type", "").lower() == "hidden" \
                and attrs.get("name"):
            fields[attrs["name"]] = attrs.get("value", "")
    # code フィールドは value の書き方が緩い場合がある（旧版の取得法）
    if "code" not in fields:
        cm = re.search(r"code value=([^\s>]+)", html_text)
        if cm:
            fields["code"] = cm.group(1).strip("\"'")
    return fields


def _form_action(html_text: str) -> str:
    """確認画面フォームの action（無ければ空文字）。

    code 隠しフィールドや承諾文句を含むフォームを優先し、
    検索フォーム等の別フォームの送り先を拾わない。
    """
    import html as _html
    form = _confirm_form(html_text)
    if form is not None:
        return (form[0].get("action") or "").strip()
    for attrs_text, _inner in _FORM_RE.findall(html_text):
        attrs = {}
        for name, dq, sq, bare in _ATTR_RE.findall(attrs_text):
            attrs[name.lower()] = _html.unescape(dq or sq or bare)
        action = (attrs.get("action") or "").strip()
        if action:
            return action
    return ""


def confirm_target_url(post_url: str, action: str) -> str:
    """確認フォームの送り先を採用してよいか判定する。

    元の書き込み先と同一オリジン（スキーム・ホスト・
    ポート）で、パスも元の書き込み先と完全一致するとき
    だけそのURLを返す。同一ホストでも別prefixの
    bbs.cgi（別掲示板インストール）や、クエリ／
    パスパラメータに bbs・key 等を仕込んだ action は
    採用しない（クエリ側の保護フィールドで誤投稿する
    経路）。採用しなければ元の書き込み先へ送るので、
    正常な確認投稿は止まらない。
    """
    if not post_url or not action:
        return ""
    try:
        base = urllib.parse.urlparse(post_url)
        dest = urllib.parse.urlparse(
            urllib.parse.urljoin(post_url, action))
    except ValueError:
        return ""
    if dest.scheme not in ("http", "https"):
        return ""
    if (dest.scheme, dest.netloc.lower()) != \
            (base.scheme, base.netloc.lower()):
        return ""
    if dest.path != base.path:
        return ""
    return urllib.parse.urlunparse(
        dest._replace(params="", query="", fragment=""))


def parse_response(html_text: str, http_status: int,
                   post_url: str = "") -> PostResult:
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
    lines = html_text.split("\n")
    title_m = re.search(r"<title[^>]*>(.*?)</title>",
                        html_text, re.IGNORECASE | re.DOTALL)
    title = title_m.group(1) if title_m else ""
    fields = _hidden_fields(html_text)
    head = "\n".join(lines[:3])
    # タイトルが成功を名乗っていれば本文の語に惑わされない
    if any(phrase in title for phrase in _SUCCESS_PHRASES) \
            and xcode not in ("check", "cookie"):
        return PostResult(PostStatus.SUCCESS, "書きこみました")
    # 強い確認信号（タイトル／code隠しフィールド＋承諾文句や
    # 先頭見出し）は本文中の成功文句より先に判定する。同意文や
    # 引用本文に「書きこみました」が混ざった確認画面を成功と
    # 誤判定すると、未投稿なのに下書きが消えてしまう
    strong_confirm = xcode in ("check", "cookie") \
        or "書き込み確認" in title \
        or ("code" in fields and (
            "全責任を負うことを承諾して書き込む" in html_text
            or "書き込み確認" in head))
    if strong_confirm:
        text = _TAG_RE.sub(" ", html_text)
        text = re.sub(r"\s+", " ", text).strip()
        return PostResult(
            PostStatus.CONFIRM, "書き込み確認", fields,
            confirm_text=text[:2000],
            confirm_url=confirm_target_url(
                post_url, _form_action(html_text)))
    # エラータイトルも本文中の成功文句（引用等）より優先する
    if re.search(r"ＥＲＲＯＲ|ERROR|エラー", title, re.IGNORECASE):
        bold = re.search(r"<b>(.*?)</b>", html_text,
                         re.IGNORECASE | re.DOTALL)
        text = _TAG_RE.sub(
            " ", bold.group(1) if bold else html_text)
        text = re.sub(r"\s+", " ", text).strip()
        return PostResult(PostStatus.ERROR, text[:500] or title)
    # 成功文句があれば弱い確認信号より先に成功と判定する。
    # 外部板の成功ページ本文に「書き込み確認」という語が
    # 含まれているだけで確認扱いになると、下書き直接投稿でも
    # 書き込み画面が立ち上がり、承諾で二重投稿しかねない
    if any(phrase in html_text for phrase in _SUCCESS_PHRASES):
        return PostResult(PostStatus.SUCCESS, "書きこみました")
    if "お茶でも" in html_text:
        return PostResult(PostStatus.ERROR,
                          "サーバの負荷が高いので書きこめません"
                          "（お茶でも飲みましょう）")
    # 弱い確認信号: 先頭付近の見出し／承諾フォーム
    if "書き込み確認" in head \
            or (fields and "全責任を負うことを承諾して書き込む"
                in html_text):
        text = _TAG_RE.sub(" ", html_text)
        text = re.sub(r"\s+", " ", text).strip()
        return PostResult(
            PostStatus.CONFIRM, "書き込み確認", fields,
            confirm_text=text[:2000],
            confirm_url=confirm_target_url(
                post_url, _form_action(html_text)))
    # エラー: 最初の <b> の中身がエラーの内容（仕様メモ）。なければ本文抜粋。
    bold = re.search(r"<b>(.*?)</b>", html_text, re.IGNORECASE | re.DOTALL)
    if bold:
        text = re.sub(r"\s+", " ", _TAG_RE.sub(" ", bold.group(1))).strip()
        if text:
            return PostResult(PostStatus.ERROR, text[:500])
    text = _TAG_RE.sub(" ", html_text)
    text = re.sub(r"\s+", " ", text).strip()
    return PostResult(PostStatus.ERROR, text[:500] or f"HTTP {http_status}")


# 外部板Cookieとして永続化してよいドメインか判定するときの
# 除外対象。BE（DMDM/MDMD）・UPLIFT（sid/eid）は .5ch.io に
# 入るので、ドメインで分ければ認証情報保存設定（既定は
# セッションのみ）側に残る。bbspink・旧2ch系も外部板扱いしない
_INTERNAL_COOKIE_DOMAINS = ("5ch.io", "5ch.net", "bbspink.com",
                            "bbspink.org", "2ch.net")


def is_external_cookie_domain(domain: str) -> bool:
    """外部板（5ch/bbspink以外）のCookieドメインか。"""
    host = str(domain or "").strip().lower().lstrip(".")
    if not host:
        return False
    return not any(host == internal
                   or host.endswith("." + internal)
                   for internal in _INTERNAL_COOKIE_DOMAINS)


class Poster:
    """Cookie を保持する書き込みクライアント。

    cookie_file は全Cookieの永続化先（認証情報保存の明示
    オプトイン時のみ）。external_cookie_file は外部板の
    Cookieだけの永続化先で、こちらは認証情報保存設定とは
    独立にオン／オフできる（エッヂ等の認証を再起動後も
    残すため）。外部板ファイルへは5ch/bbspinkのCookieを
    決して書かず、読み込み時も外部板分だけを取り込む。
    """

    def __init__(self, cookie_file: str | None = None, opener=None,
                 proxy: str = "", session_id: str = "",
                 external_cookie_file: str | None = None,
                 persist_external_cookies: bool = True):
        self.jar = http.cookiejar.MozillaCookieJar()
        self.cookie_file = cookie_file
        self.persist_external_cookies = \
            persist_external_cookies is not False
        self.external_cookie_file = external_cookie_file \
            if self.persist_external_cookies else None
        if cookie_file:
            self._load_cookie_file(cookie_file, external_only=False)
        if self.external_cookie_file:
            # 全Cookie側に無い外部板分も取り込む。外部板
            # ファイルに5ch分が混ざっていても取り込まない
            # （sid等の復活防止）
            self._load_cookie_file(self.external_cookie_file,
                                   external_only=True)
        # ログイン〜投稿を直列化する（直接投稿と書き込み画面の
        # 同時投稿でBE/UPLIFT Cookieが互いに消し合わないように）
        self.post_lock = threading.Lock()
        # Cookieファイル書き込みの直列化（投稿ワーカーと
        # 認証ビューワーの取り込みが同時に保存しても
        # ファイルを壊し合わない）
        self._cookie_save_lock = threading.Lock()
        self._session_id = ""
        # UPLIFT（旧●）の sid。Cookieとして板ホストへ送る
        self.session_id = session_id
        handlers = [urllib.request.HTTPCookieProcessor(self.jar),
                    _NoRedirect()]
        if proxy:
            handlers.append(urllib.request.ProxyHandler(
                {"http": proxy, "https": proxy}))
        self.opener = opener or urllib.request.build_opener(*handlers)

    def _load_cookie_file(self, filename: str, *,
                          external_only: bool) -> None:
        temp = http.cookiejar.MozillaCookieJar(filename)
        try:
            temp.load(ignore_discard=True)
        except (FileNotFoundError, http.cookiejar.LoadError,
                OSError):
            return
        for cookie in temp:
            if cookie.is_expired():
                continue
            if external_only and not is_external_cookie_domain(
                    cookie.domain):
                continue
            self.jar.set_cookie(cookie)

    @property
    def session_id(self) -> str:
        return self._session_id

    @session_id.setter
    def session_id(self, value: str) -> None:
        previous = self._session_id
        self._session_id = (value or "").strip()
        # 起動時に空で上書きすると cookies.txt 側のsidまで
        # 消えてしまう。明示的に消した場合だけCookieも消す
        if self._session_id or previous:
            from .uplift import install_sid_cookie
            install_sid_cookie(self.jar, self._session_id)
            # 手動sidを消した場合もファイル側へ反映する
            # （再起動でcookies.txtの旧sidが復活しないように）
            self.save_cookies()

    def set_cookie_persistence(
            self, cookie_file: str | None, *,
            delete_file: bool = False,
            external_cookie_file: str | None = None,
            persist_external_cookies: bool | None = None,
            delete_external_file: bool = False) -> None:
        """Cookie永続化先を切り替える（設定変更時）。

        セッションのみへ切り替えたら以後のsaveで全Cookieを
        書き続けず、明示切替時は旧cookies.txtも消す。
        外部板Cookieの永続化は独立で、オフへ切り替えたら
        外部板ファイルも消して以後書き直さない。オンへ
        切り替えたら再起動を待たず現在の外部板分を保存する。
        persist_external_cookies を渡さない旧来の呼び出しでは
        外部板側の状態を変えない。
        """
        old = self.cookie_file
        old_external = self.external_cookie_file
        self.cookie_file = cookie_file
        if persist_external_cookies is not None:
            self.persist_external_cookies = \
                persist_external_cookies is not False
            self.external_cookie_file = external_cookie_file \
                if self.persist_external_cookies else None
        elif external_cookie_file is not None:
            self.external_cookie_file = external_cookie_file
        self.save_cookies()
        from pathlib import Path
        if not cookie_file and delete_file and old:
            try:
                Path(old).unlink(missing_ok=True)
            except OSError:
                pass
        if not self.persist_external_cookies \
                and delete_external_file:
            for target in {old_external, external_cookie_file}:
                if target:
                    try:
                        Path(target).unlink(missing_ok=True)
                    except OSError:
                        pass

    def save_cookies(self) -> None:
        # 保存失敗（フォルダ消失等）で書き込み自体を落とさない。
        # 投稿ワーカーと認証ビューワーの取り込み（GUI）が
        # 同時に触っても、jar走査の RuntimeError や同じ
        # ファイルへの同時書き込みで壊れないよう、写しを
        # 取ってから保存だけ直列化する
        if not self.cookie_file and not (
                self.persist_external_cookies
                and self.external_cookie_file):
            return
        cookies = None
        for _ in range(5):
            try:
                cookies = list(self.jar)
                break
            except RuntimeError:
                continue
        if cookies is None:
            return
        import copy
        lock = getattr(self, "_cookie_save_lock", None)
        if lock is None:
            lock = self._cookie_save_lock = threading.Lock()
        with lock:
            if self.cookie_file:
                snapshot = http.cookiejar.MozillaCookieJar(
                    self.cookie_file)
                for cookie in cookies:
                    snapshot.set_cookie(copy.copy(cookie))
                try:
                    snapshot.save(ignore_discard=True)
                except (OSError, RuntimeError):
                    pass
            if self.persist_external_cookies \
                    and self.external_cookie_file:
                # 外部板分だけを別ファイルへ。5ch/bbspinkの
                # Cookie（BE・UPLIFT含む）はここへ書かない
                filtered = http.cookiejar.MozillaCookieJar(
                    self.external_cookie_file)
                for cookie in cookies:
                    if cookie.is_expired():
                        continue
                    if is_external_cookie_domain(cookie.domain):
                        filtered.set_cookie(copy.copy(cookie))
                try:
                    filtered.save(ignore_discard=True)
                except (OSError, RuntimeError):
                    pass

    def _post(self, url: str, body: str, referer: str) -> PostResult:
        # UPLIFTのsidはCookieで送るのが現行推奨。確認画面の
        # 隠しフィールド等で本文にもある場合は重複させず、
        # 外部板へはsidを漏らさない
        from .uplift import uplift_applies_to_board
        if self.session_id and uplift_applies_to_board(url) \
                and not any(part.startswith("sid=") and len(part) > 4
                            for part in body.split("&")):
            # 確認画面の隠しsidが残るとCookieと食い違い、
            # UPLIFTなし／別sidで書かれることがある。除いて
            # 現在のsidを付ける（confirm側でも落とす）
            parts = [part for part in body.split("&")
                     if not part.startswith("sid=")]
            body = "&".join(parts + [f"sid={_enc(self.session_id)}"])
        req = urllib.request.Request(url, data=body.encode("ascii"),
                                     method="POST")
        req.add_header("User-Agent", USER_AGENT)
        req.add_header("Referer", referer)
        req.add_header("Content-Type", "application/x-www-form-urlencoded")
        headers = None
        try:
            with self.opener.open(req, timeout=30) as resp:
                html_text = decode(resp.read())
                status = resp.status
                headers = getattr(resp, "headers", None)
        except urllib.error.HTTPError as e:
            if e.code == 302:
                self.save_cookies()
                from .resmarks import parse_resnum_header
                return PostResult(
                    PostStatus.SUCCESS, "書き込めたかも（302）",
                    res_number=parse_resnum_header(
                        getattr(e, "headers", None)))
            html_text = decode(e.read())
            status = e.code
            headers = getattr(e, "headers", None)
        except (urllib.error.URLError, OSError, EOFError,
                http.client.HTTPException) as e:
            # 接続失敗で例外を投げると書き込みボタンが
            # 「送信中…」のまま戻らないのでエラー結果で返す
            return PostResult(PostStatus.ERROR, f"接続に失敗しました: {e}")
        self.save_cookies()
        result = parse_response(html_text, status, post_url=url)
        if result.status is PostStatus.SUCCESS:
            from .resmarks import parse_resnum_header
            result.res_number = parse_resnum_header(headers)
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
        text = (board_url or "").strip()
        if text and "://" not in text:
            # スキーム無しの保存値でも投稿先を組み立てられるように
            text = f"https://{text}"
        parts = urllib.parse.urlparse(text)
        segments = [s for s in parts.path.split("/") if s]
        # 板URLに index.html／subject.txt 等が付いたまま保存
        # されていると、それを板キーと誤認して別所へ送ってしまう
        if segments and segments[-1].lower() in (
                "index.html", "index.htm", "subject.txt",
                "head.txt", "setting.txt"):
            segments = segments[:-1]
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
        # dat名が「123.dat」形式で保存されていてもキーは数字だけ
        key = dat_name[:-4] if dat_name.endswith(".dat") else dat_name
        body = build_params(board, name=name, mail=mail, message=message,
                            key=key, time_value=time_value)
        # Referer は板のURL（仕様メモの要求例に準拠）
        referer = f"{origin}/{board}/" if board else board_url
        return self._post(f"{origin}/test/bbs.cgi", body, referer)

    def post_new_thread(self, board_url: str, *, subject: str, name: str,
                        mail: str, message: str,
                        time_value: int | None = None) -> PostResult:
        origin, board, _ = self._host_and_board(board_url)
        body = build_params(board, name=name, mail=mail, message=message,
                            subject=subject, time_value=time_value)
        referer = f"{origin}/{board}/" if board else board_url
        return self._post(f"{origin}/test/bbs.cgi", body, referer)

    def confirm(self, board_url: str, fields: dict[str, str], *,
                name: str, mail: str, message: str,
                dat_name: str | None = None,
                subject: str | None = None,
                confirm_url: str = "") -> PostResult:
        """確認画面の隠しフィールドを引き継いで bbs.cgi へ再POST。

        板・スレ・本文・名前・メール・スレタイは元の書き込み
        内容を正とし、隠しフィールドで書き換えさせない
        （大文字小文字違いの同名項目も落とす）。送り先は
        同一オリジンの bbs.cgi のときだけ採用し、それ以外は
        元の書き込み先へ送る。
        """
        origin, board, _ = self._host_and_board(board_url)
        protected = {"bbs", "key", "message", "from", "mail",
                     "subject", "submit"}
        if self.session_id:
            # 現在のUPLIFT sidがあるときは隠しsidで
            # 上書きさせない（_post が現在値を付け直す）。
            # セッションsidが無いときはサーバー発行sidを
            # そのまま引き継ぐ従来挙動を保つ
            protected.add("sid")
        merged = {k: v for k, v in (fields or {}).items()
                  if k.lower() not in protected}
        merged["bbs"] = board
        if dat_name is not None:
            key = dat_name[:-4] if dat_name.endswith(".dat") \
                else dat_name
            merged["key"] = key
        if subject is not None:
            merged["subject"] = subject
        merged["FROM"] = name
        merged["mail"] = mail
        merged["MESSAGE"] = message
        merged.setdefault("time", str(int(time.time())))
        merged["submit"] = "全責任を負うことを承諾して書き込む"
        # フィールド名もエンコードする。名前を生で入れると
        # name="x&bbs=他板&MESSAGE=…" のような隠し項目で
        # 保護フィールドを重複注入でき、非ASCII名では
        # ascii化で例外になって確認投稿が止まる
        body = "&".join(f"{_enc(k)}={_enc(v)}"
                        for k, v in merged.items())
        # 確認画面の再POST先は同じ bbs.cgi（subbbs.cgi は現行仕様にない）
        default_url = f"{origin}/test/bbs.cgi"
        post_url = confirm_target_url(default_url, confirm_url) \
            or default_url
        referer = f"{origin}/{board}/" if board else board_url
        return self._post(post_url, body, referer)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """302 を成功判定に使うため、リダイレクトを追わない。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None
