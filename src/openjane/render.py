"""レス本文の整形 — アンカー・URL・絵文字。

絵文字の扱い:
- dat 本文中の数値文字参照（&#x1F600; / &#128512;）を Unicode 絵文字へ復元する
- そのまま HTML に流し、カラー絵文字フォントで描画する（スキンの CSS で指定）
- 旧 Jane のように画像へ置換しないので、拡大・コピー・検索がそのまま効く
"""

from __future__ import annotations

import html
import re
from html.entities import html5 as _HTML5_ENTITIES

from .video import (classify_video_url, video_thumbnail_resource,
                    video_title, video_urls, youtube_thumbnail_url)

_NCR_RE = re.compile(r"&#(x[0-9a-fA-F]+|\d+);?")
# 数値文字参照はセミコロン無し（&#127994）も5chのdatに現れる。
# 名前付き実体参照（&quot; 等）はセミコロン付きだけを対象にする。
_ENTITY_RE = re.compile(
    r"&(?:#(x[0-9a-fA-F]+|\d+);?|([a-zA-Z][a-zA-Z0-9]+);)")
_ANCHOR_RE = re.compile(r"&gt;&gt;(\d+(?:-\d+)?)")
# sssp:// は BE アイコン用スキーム（例 sssp://img.5ch.io/ico/4ou.gif）。
# 実体は https で取れるので、リンク先・取得先は https に読み替える。
_URL_RE = re.compile(r"(?:https?|sssp)://[^\s<>\"]+", re.IGNORECASE)
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".gif", ".webp")
# URLの直後に付く文中の句読点・閉じ括弧（URLの一部ではない）
_URL_TRAILING_PUNCT = "。、・…！？（）【】「」『』〈〉《》"
_URL_TRAILING_ASCII = ".,;:!?'\""


def split_url_trailing_punct(url: str) -> tuple[str, str]:
    """URL末尾の文中の句読点を切り分ける（本体, 句読点）。

    「https://…/a.jpg。」「（https://…/movie.mp4）」の
    ような貼り付けで、句読点までURLに含めて判定・取得
    しないため。ASCIIの閉じ括弧は開きと釣り合っていない
    ときだけ外す（Wikipedia等の括弧入りURLを壊さない）。
    """
    suffix = ""
    while url:
        ch = url[-1]
        if ch in _URL_TRAILING_PUNCT or ch in _URL_TRAILING_ASCII:
            suffix = ch + suffix
            url = url[:-1]
            continue
        pairs = {")": "(", "]": "[", "}": "{"}
        if ch in pairs and url.count(ch) > url.count(pairs[ch]):
            suffix = ch + suffix
            url = url[:-1]
            continue
        break
    return url, suffix


def is_image_url(url: str) -> bool:
    """画像ファイル直リンクか（パス末尾の拡張子で判定）。

    クエリ内の .jpg（page.html?x=a.jpg）や .jpg.html の
    ような中間一致は画像ではない。動画判定
    （video.is_video_file_url）と同じ数え方に揃える。
    """
    # urlparse はレス×URLごとに呼ぶと描画の無視できない
    # 割合を占める。判定に要るのはスキームとパス末尾だけ
    # なので文字列で見る（クエリ・フラグメントは落とし、
    # ホストだけの https://a.jpg はパスが無いので対象外）
    core, _suffix = split_url_trailing_punct(url)
    scheme, sep, rest = core.partition("://")
    if not sep or scheme.lower() not in ("http", "https", "sssp"):
        return False
    path = rest.split("?", 1)[0].split("#", 1)[0]
    slash = path.find("/")
    if slash < 0:
        return False
    return path[slash:].lower().endswith(IMAGE_EXTS)


def body_url_text(body: str) -> str:
    """URL抽出用の本文テキスト（表示側と同じ前処理）。

    dat内の <a href="…a.jpg">リンク</a> は表示ではタグが
    消えてURLも残らないので、抽出・取得でも href 内のURLを
    拾わない。タグ除去は実体参照をほどく前に行う
    （&lt;a …&gt; は表示でもテキストとして残るため）。
    """
    if "<" not in body:
        # タグが無ければ除去する物も無い。実体参照だけほどく
        # （decode_entities 側にも & 無しの高速経路がある）。
        # サムネイル候補走査は全表示レス分これを通るため、
        # 正規表現2本を無条件に回さない
        return decode_entities(body)
    text = re.sub(r'<a\s[^>]*>(.*?)</a>', r'\1', body,
                  flags=re.IGNORECASE)
    text = text.replace("<br>", " ")
    text = re.sub(r'</?[a-zA-Z][^>]*>', '', text)
    return decode_entities(text)


def https_url(url: str) -> str:
    """sssp:// を https:// に読み替える（それ以外はそのまま）。"""
    if url.lower().startswith("sssp://"):
        return "https://" + url[len("sssp://"):]
    return url


def is_be_icon_url(url: str) -> bool:
    """BE アイコン（sssp:// の画像URL）かどうか。"""
    return url.lower().startswith("sssp://") and is_image_url(url)


def is_be_icon_https_url(url: str) -> bool:
    """BE アイコンの https 読み替え先かどうか。

    本文HTMLでは sssp:// の href が https://img.5ch.io/ico/…
    になるため、ホバー・クリック側でも補正対象外と判定
    できるよう読み替え先の形でも見分ける（直貼りの
    https アイコンURLも同じ扱い）。
    """
    from urllib.parse import urlparse
    try:
        parsed = urlparse(url or "")
    except ValueError:
        return False
    return parsed.scheme.lower() in ("http", "https") \
        and (parsed.hostname or "").lower() in (
            "img.5ch.io", "img.5ch.net") \
        and (parsed.path or "").lower().startswith("/ico/") \
        and is_image_url(url)


def _classifier_target(classifier, url: str):
    """分類器の結果オブジェクト（文字列分類器では None）。"""
    if classifier is None:
        return None
    try:
        result = classifier(url)
    except Exception:
        return None
    return None if isinstance(result, str) else result


def _video_suppressed(classifier, url: str) -> bool:
    """ImageViewURLReplace に当たった動画URLか。

    ブロック・$FLASH・$EXTRACACHE・$VIEWER 等に当たった
    動画/YouTube を動画サムネイル経路で素通りさせると、
    無アクセス保証やブロックが表示だけで破れる。当たった
    URLは動画として扱わず、クリック時の補正経路に寄せる。
    """
    target = _classifier_target(classifier, url)
    return bool(target is not None
                and getattr(target, "matched", False))


def _classifier_kind(classifier, url: str, method: str) -> str:
    """ImageViewURLReplace 分類器の結果を文字列で得る。

    classifier は URL -> ImageTarget（thumbnail_kind /
    all_open_kind を持つ）か、URL -> 文字列を返す。
    """
    if classifier is None:
        return ""
    try:
        result = classifier(url)
    except Exception:
        return ""
    if isinstance(result, str):
        return result
    fn = getattr(result, method, None)
    return fn() if callable(fn) else ""


def _body_url_tokens(body: str) -> list[str]:
    """本文中のURL候補（末尾句読点を落とした形）。

    "://" が無ければURLはあり得ないので、タグ除去・
    実体参照・正規表現走査を全部省く。実体参照で
    書かれた ://（&#58;// 等）も拾えるよう、& がある
    ときだけ前処理を通す。
    """
    if "://" not in body and "&" not in body:
        return []
    tokens = []
    for token in _URL_RE.findall(body_url_text(body)):
        core, _suffix = split_url_trailing_punct(token)
        tokens.append(core)
    return tokens


def _body_image_urls(body: str, classifier=None) -> list[str]:
    urls = []
    for core in _body_url_tokens(body):
        if is_be_icon_url(core):
            if is_image_url(core):
                urls.append(core)
            continue
        if classifier is not None:
            if _classifier_kind(
                    classifier, core, "thumbnail_kind") == "image":
                urls.append(core)
        elif is_image_url(core):
            urls.append(core)
    return urls


def image_urls(body: str, classifier=None) -> list[str]:
    """本文中の画像URLを抜き出す（サムネイル取得用）。

    BE アイコンの sssp:// は取得できる https:// に読み替えて返す。
    classifier（ImageViewURLReplace）があれば補正後の判定で
    拾い、開かない・FLASH のURLは取得対象にしない。
    """
    return [https_url(u)
            for u in _body_image_urls(body, classifier)]


def body_media_urls(body: str, classifier=None):
    """(BEアイコン, 画像, 動画) URLを1回の本文走査で返す。

    サムネイル候補作りは従来 be_icon_urls / image_urls /
    video_urls を別々に呼び、タグ除去とURL走査を全表示
    レス分×3回繰り返していた。判定・順序・重複の扱いは
    各関数と同じ（BEアイコンは画像側にも含まれる）。
    動画は video.video_urls と同じく https 読み替え済み。
    """
    from .video import is_video_url
    icons: list[str] = []
    images: list[str] = []
    videos: list[str] = []
    for core in _body_url_tokens(body):
        if is_be_icon_url(core):
            https = https_url(core)
            icons.append(https)
            images.append(https)
        elif classifier is not None:
            if _classifier_kind(
                    classifier, core, "thumbnail_kind") == "image":
                images.append(https_url(core))
        elif is_image_url(core):
            images.append(https_url(core))
        https = https_url(core)
        if is_video_url(https):
            videos.append(https)
    return icons, images, videos


# 選択テキスト用。5chでよくある h 抜き（ttp://）と
# プロトコル相対（//host/…）も受ける。// は https:// の
# 後半を二重に拾わないよう直前が単語文字・:・/ のものは除く。
# 空白なしで「a.jpg|b.jpg」「a.jpg、b.jpg」と並ぶ貼り方でも
# 1つのURLに融合しないよう、区切りとして使われる |・`・
# 日本語の句読点／括弧はURLに含めない（末尾の句読点切り分け
# だけでは、後ろに次のURLが続く形を分けられない）
_SELECTED_IMAGE_URL_RE = re.compile(
    r"(?:https?|ttps?|sssp)://[^\s<>\"|`。、・…！？（）【】「」『』〈〉《》]+"
    r"|(?<![\w:/])//[^\s<>\"|`。、・…！？（）【】「」『』〈〉《》]+",
    re.IGNORECASE)


def selected_urls(text: str) -> list[str]:
    """選択テキスト中のURLを順序保持・重複除去で返す。

    「選択したURLをすべて開く」用。http/https に加え、
    5chでよくある h 抜き（ttp://／ttps://）とプロトコル相対
    （//host/…）も読み替える。BEアイコンの sssp:// は
    開く対象ではないので除く。文末の句読点・閉じ括弧は
    URLに含めない。mailto: 等のWeb以外のスキームは、
    一括で外部アプリを起動しないよう対象にしない。
    """
    from urllib.parse import urlparse
    urls: list[str] = []
    seen: set[str] = set()
    plain = (text or "").replace("\u2029", "\n").replace(
        "\u2028", "\n")
    for token in _SELECTED_IMAGE_URL_RE.findall(plain):
        core, _suffix = split_url_trailing_punct(token)
        lower = core.lower()
        if lower.startswith("sssp://"):
            continue  # BEアイコン
        if lower.startswith("ttps://"):
            core = "https://" + core[len("ttps://"):]
        elif lower.startswith("ttp://"):
            core = "http://" + core[len("ttp://"):]
        elif core.startswith("//"):
            core = "https:" + core
        try:
            if not urlparse(core).netloc:
                continue
        except ValueError:
            continue
        if core not in seen:
            seen.add(core)
            urls.append(core)
    return urls


def selected_media_urls(text: str, classifier=None) -> list[str]:
    """選択テキスト中の画像・動画URL（キャッシュ削除用）。

    画像直リンクに加え、動画ファイルと YouTube も含める。
    選択画像のキャッシュ削除が画像だけだと、動画サムネイル
    （「上限のため省略」表示）のキャッシュは全選択しても
    消せず取り直せなかった。見開き表示は従来どおり
    selected_image_urls（画像だけ）を使う。
    """
    urls = selected_image_urls(text, classifier=classifier)
    seen = set(urls)
    plain = (text or "").replace("\u2029", "\n").replace(
        "\u2028", "\n")
    for token in _SELECTED_IMAGE_URL_RE.findall(plain):
        core, _suffix = split_url_trailing_punct(token)
        lower = core.lower()
        if lower.startswith("sssp://"):
            continue
        if lower.startswith("ttps://"):
            core = "https://" + core[len("ttps://"):]
        elif lower.startswith("ttp://"):
            core = "http://" + core[len("ttp://"):]
        elif core.startswith("//"):
            core = "https:" + core
        kind, _vid = classify_video_url(core)
        if not kind:
            continue
        if classifier is not None and _video_suppressed(
                classifier, core):
            continue
        if core not in seen:
            seen.add(core)
            urls.append(core)
    return urls


def selected_image_urls(text: str, classifier=None) -> list[str]:
    """選択テキスト中の画像直リンクを順序保持・重複除去で返す。

    BEアイコン（sssp://）は見開きの対象ではないので除く。
    ttp:// は http://、ttps:// と //host/… は https:// に
    読み替える。文末の句読点・閉じ括弧はURLに含めない。
    """
    from urllib.parse import urlparse
    urls: list[str] = []
    seen: set[str] = set()
    plain = (text or "").replace("\u2029", "\n").replace(
        "\u2028", "\n")
    for token in _SELECTED_IMAGE_URL_RE.findall(plain):
        core, _suffix = split_url_trailing_punct(token)
        lower = core.lower()
        if lower.startswith("sssp://"):
            continue  # BEアイコン
        if lower.startswith("ttps://"):
            core = "https://" + core[len("ttps://"):]
        elif lower.startswith("ttp://"):
            core = "http://" + core[len("ttp://"):]
        elif core.startswith("//"):
            core = "https:" + core
        if classifier is not None:
            # 全て開く系の判定（$VIEWER/$EXTRACACHE は画像、
            # $VIEWNOIMAGE は実拡張子、$FLASH は非画像）
            if _classifier_kind(
                    classifier, core, "all_open_kind") != "image":
                continue
        elif not is_image_url(core):
            continue
        try:
            if not urlparse(core).netloc:
                continue
        except ValueError:
            continue
        if core not in seen:
            seen.add(core)
            urls.append(core)
    return urls


def has_image_or_video(body: str, classifier=None) -> bool:
    """本文に画像・動画URLを含むか（画像・動画レス抽出用）。

    画像はサムネイル表示と同じ拡張子（jpg/png/gif/webp）で判定
    するので、抽出されたレスではサムネイル経路がそのまま効く。
    BEアイコン（sssp://）はほぼ全レスに付きうるので対象外。
    動画はファイル直リンクとYouTube（video_urls と同じ判定）。
    """
    for url in _body_image_urls(body, classifier):
        if not is_be_icon_url(url):
            return True
    if classifier is not None:
        # FLASH（非画像ビューアファイル）もメディアとして拾う。
        # 開かない行にマッチしたURLは拾わない
        for core in _body_url_tokens(body):
            if is_be_icon_url(core):
                continue
            if _classifier_kind(
                    classifier, core, "thumbnail_kind") == "flash":
                return True
    return any(not _video_suppressed(classifier, url)
               for url in video_urls(body))


def has_link(body: str) -> bool:
    """本文に外部URLリンクを含むか（リンクレス抽出用）。

    表示側のURLリンク化と同じ検出（_URL_RE＋末尾句読点切り分け
    ＋タグ内URL除外）を使うので、抽出されたレスでは実際に
    リンクとして見える。アンカー >>N だけのレスは対象外。
    BEアイコン（sssp:// の画像）はほぼ全レスに付きうるので
    画像・動画抽出と同じく対象外（sssp:// の非画像リンクは
    表示でも https リンクになるので対象）。ホストの無い
    「https://。」のような文字列はリンクとして数えない。
    """
    from urllib.parse import urlparse
    for core in _body_url_tokens(body):
        if is_be_icon_url(core):
            continue
        try:
            if urlparse(core).netloc:
                return True
        except ValueError:
            continue
    return False


def be_icon_urls(body: str) -> list[str]:
    """本文中の BE アイコンURL（https 読み替え済み）を抜き出す。"""
    return [https_url(u) for u in _body_image_urls(body)
            if is_be_icon_url(u)]


def _chr_or_replacement(cp: int) -> str:
    # NUL・サロゲート・範囲外はそのまま渡すとQt/SQLite側で壊れる
    if cp <= 0 or cp > 0x10FFFF or 0xD800 <= cp <= 0xDFFF:
        return "\ufffd"
    return chr(cp)


def decode_ncr(text: str) -> str:
    """数値文字参照を実文字へ。絵文字はここで Unicode になる。"""
    def repl(m: re.Match) -> str:
        code = m.group(1)
        cp = int(code[1:], 16) if code[0] in "xX" else int(code)
        return _chr_or_replacement(cp)
    return _NCR_RE.sub(repl, text)


def decode_entities(text: str) -> str:
    """datのプレーン欄（名前・タイトル等）の実体参照を1回だけほどく。

    &quot; → "、&#127994; / &#127994 → 🏺。1パスで置換するので
    &amp;#127994;（文字として書かれた &#127994;）や &#38;quot; を
    二重にほどいて絵文字・引用符に化けさせない。
    """
    if "&" not in text:
        return text  # 実体参照が無ければ走査しない（索引構築用）
    def repl(m: re.Match) -> str:
        code, name = m.group(1), m.group(2)
        if code is not None:
            cp = int(code[1:], 16) if code[0] in "xX" else int(code)
            return _chr_or_replacement(cp)
        return _HTML5_ENTITIES.get(name + ";", m.group(0))
    return _ENTITY_RE.sub(repl, text)


_SAFE_COLOR_RE = re.compile(r"^(#[0-9a-fA-F]{3,8}|[a-zA-Z]+)$")


def _style_attr(color: str) -> str:
    """安全な色表記だけ style 属性にする（設定の手編集対策）。"""
    color = (color or "").strip()
    return f' style="color:{color}"' if _SAFE_COLOR_RE.match(color) \
        else ""


def body_to_html(body: str, embed_images: bool = False,
                 link_color: str = "",
                 anchor_link_color: str = "",
                 image_classifier=None) -> str:
    """dat 本文（<br> 含む生テキスト）を表示用HTMLへ。

    embed_images=True のとき画像URLの下にサムネイルを埋め込む。
    動画URL（.mp4等・YouTube）も同じ設定でサムネイルを埋め込み、
    クリックで内部動画プレイヤーを開けるよう class="video-link"
    を付ける（ポップアップ等の embed_images=False では埋め込まず、
    リンクだけ残すので勝手に再生・取得はしない）。
    link_color はURLリンク色、anchor_link_color は >>N リンク色
    （空なら link_color、それも空ならスキン/既定のまま）。
    インライン style で付けるのでスキンのCSSより優先される。
    """
    # 本文中の <br> は改行として残す。実体参照はタグ除去の後に
    # 1回だけほどく（&lt;b&gt; をタグと誤認して消さないため）。
    text = body
    # dat内のアンカーリンク <a href="../test/read.cgi/.../42">>>42</a>
    # は >>42 のテキストに戻してからリンク化する
    text = _BODY_ANCHOR_RE.sub(r'\1', text)
    text = text.replace("<br>", "\n")
    # 残りのHTMLタグ（<b>等）は除去
    text = _BODY_TAG_RE.sub('', text)
    text = html.escape(decode_entities(text))
    text = text.replace("\n", "<br>")
    # アンカー >>123 をリンク化
    anchor_style = _style_attr(anchor_link_color or link_color)
    text = _ANCHOR_RE.sub(
        lambda m: f'<a class="anchor" href="#res{m.group(1).split("-")[0]}"'
                  f"{anchor_style}>"
                  f"&gt;&gt;{m.group(1)}</a>", text)
    link_style = _style_attr(link_color)
    # URL をリンク化（画像URLはサムネイル埋め込みも）。
    # BE アイコン（sssp://）は表示テキストを元のまま残しつつ
    # リンク先・取得先だけ https に読み替える。埋め込み時は
    # 長いURL文字列の代わりにアイコン画像そのものを出す
    # （alt に元の sssp:// を残すのでコピー・失敗時も辿れる）。
    def url_repl(m: re.Match) -> str:
        # 末尾の文中の句読点はリンクに含めない（抽出・取得の
        # 判定と揃える。a.jpg。でもサムネイルが付く）
        url, suffix = split_url_trailing_punct(m.group(0))
        href = https_url(url)
        if embed_images and is_be_icon_url(url):
            return (f'<a class="image-link be-icon-link" href="{href}"'
                    f"{link_style}>"
                    f'<img class="be-icon" src="{href}" alt="{url}" '
                    f'title="{url}"></a>{suffix}')
        thumb_kind = _classifier_kind(
            image_classifier, href, "thumbnail_kind") \
            if image_classifier is not None and not is_be_icon_url(url) \
            else ("image" if is_image_url(url) else "none")
        if embed_images and thumb_kind == "image":
            return (f'<a class="image-link" href="{href}"'
                    f"{link_style}>{url}</a>{suffix}<br>"
                    f'<a class="image-link" href="{href}">'
                    f'<img class="thumb" src="{href}" loading="lazy"></a>')
        kind, video_id = classify_video_url(href)
        if kind and _video_suppressed(image_classifier, href):
            kind = ""
        if kind:
            if not embed_images:
                return (f'<a class="video-link" href="{href}"'
                        f"{link_style}>{url}</a>{suffix}")
            # YouTube は公式サムネイル画像、動画ファイルは
            # フレーム取得済みピクスマップを当てる専用資源キー
            thumb_src = youtube_thumbnail_url(video_id) \
                if kind == "youtube" \
                else video_thumbnail_resource(href)
            return (f'<a class="video-link" href="{href}"'
                    f"{link_style}>{url}</a>{suffix}<br>"
                    f'<a class="video-link" href="{href}">'
                    f'<img class="thumb video-thumb" src="{thumb_src}" '
                    f'alt="{video_title(href)}" '
                    f'title="クリックで再生: {href}"></a>')
        cls = "image-link" if thumb_kind in (
            "image", "blocked", "flash") else "url"
        return (f'<a class="{cls}" href="{href}"{link_style}>'
                f"{url}</a>{suffix}")
    text = _URL_RE.sub(url_repl, text)
    return text


_BODY_ANCHOR_RE = re.compile(r'<a\s[^>]*>(.*?)</a>', re.IGNORECASE)
_BODY_TAG_RE = re.compile(r'</?[a-zA-Z][^>]*>')


def body_to_text(body: str) -> str:
    """検索インデックス用のプレーンテキスト。"""
    if "<" not in body:
        return decode_entities(body)
    text = body
    # dat内のアンカーリンク <a href="../test/read.cgi/.../42">>>42</a>
    # は >>42 のテキストに戻してからリンク化する
    text = _BODY_ANCHOR_RE.sub(r'\1', text)
    text = text.replace("<br>", "\n")
    # 残りのHTMLタグ（<b>等）は除去
    text = _BODY_TAG_RE.sub('', text)
    return decode_entities(text)
