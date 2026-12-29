"""出典ページと自治体サイトの変化を、AI を使わずに見つける（標準ライブラリだけで動く）。

  python tools/watch.py --prefs 01 --state <前回の記録のフォルダー>

見るもの
  1. data/programs_v1.json と data/business/programs_v1.json（法人向け）の出典ページ … 本文の行と、本文にある PDF などの差し替え・追加
  2. 自治体の公式サイト … 支援制度の一覧らしいページをたどり、新しく増えた補助・助成などのリンク

記録（--state のフォルダー）
  state.json            前回の状態。本文は載せず、行ごとの短い照合値だけを持つ
  reports/<日付>.json   その回に見つかった変化。読んで直す側は、まだ見ていない日付の分を読む
  reports/<日付>.md     同じ内容の要約
  business_links.json   企業立地など法人向けのリンク（市区町村、題名、URL）。中身は確かめていない

制度データは変えない。直すのは、報告を読んだ人か Claude。
"""
import argparse
import datetime as dt
import hashlib
import heapq
import json
import re
import ssl
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UA = "Mozilla/5.0 (compatible; program-page-checker/1.0)"
TIMEOUT = 25
DELAY = 1.0            # 同じサイトへ続けて読みに行くときの間隔（秒）
MAX_BYTES = 30_000_000
MAX_HUBS = 14          # 1自治体でたどる一覧ページの数
FAILS_TO_REPORT = 3    # 続けて読めなかったら報告する回数

FILE_RE = re.compile(r"\.(pdf|docx?|xlsx?)$", re.I)
SKIP_TAGS = {"script", "style", "noscript", "template", "svg", "nav", "header", "footer", "aside", "form", "select"}
VOID = {"br", "img", "input", "hr", "meta", "link", "area", "base", "col", "embed", "source", "track", "wbr"}
BLOCK = {"p", "div", "li", "tr", "td", "th", "dt", "dd", "h1", "h2", "h3", "h4", "h5", "h6", "br", "table", "ul", "ol",
         "dl", "section", "article", "main", "caption", "body"}
MAIN_RE = re.compile(r"(^|[\s_-])(tmp_)?(honbun|main|maincontents?|main_?body|contents?_?body|article|entry-content)($|[\s_-])", re.I)
SIDE_RE = re.compile(
    r"(^|[\s_-])(g?navi?|gnav|side(bar|menu|navi)?|breadcrumbs?|pankuzu|topicpath|footer|header|ranking|counter|sns|share|recommend|related)($|[\s_-])",
    re.I)
# 毎回変わるだけで、制度の中身ではない行
NOISE_RE = re.compile(
    r"^(最終)?(更新|掲載|公開|登録|作成)(日|日時)?[:：]?|^(ページ番号|ページID|記事ID|閲覧数|アクセス(数|カウンター)?|本日|昨日|累計)"
    r"|^(令和\d+年|20\d\d年|20\d\d[/.\-])\d*[月/.\-]?\d*日?(\([月火水木金土日]\))?$|^[\d\s,./:\-]+$|adobe\s*(acrobat\s*)?reader", re.I)
# 金額、条件、受付に関わる行
KEY_RE = re.compile(r"[\d,]+(万|千)?円|\d+(%|パーセント)|\d+分の\d+|令和\d+年度|年度|上限|限度|対象|要件|条件|期間|期限|締切|受付|終了|廃止|休止|募集|予算|申請|以上|以下|未満|歳")
PROGRAM_RE = re.compile(r"補助|助成|支援金|支援制度|奨励金|奨学金?|祝い?金|給付金|報奨金|貸付|無償化|無料化|お試し|体験住宅|体験施設|空き?家バンク|定住促進")
# 法人向け。移住の制度とは分けて、題名とURLだけを残す
BUSINESS_RE = re.compile(r"企業立地|企業誘致|立地(支援|奨励|促進|優遇|助成|補助)|サテライトオフィス|本社(機能|移転)|工業団地|産業団地|工場(適地|用地|立地|跡)|空き?工場|事業用地|産業用地|設備投資|雇用(助成|奨励|促進)|オフィス(開設|誘致|進出)|進出(支援|企業)|固定資産税.{0,8}(免除|減免)|地方拠点強化")
NOT_PROGRAM_RE = re.compile(r"結果|入札|落札|議事録|会議録|パブリックコメント|職員給与|決算|政務活動|様式|申請書|請求書|証明書|報告書|内訳書|変更届|交付要綱|記入例|記載例")
HUB_WORDS = [(re.compile(p), w) for p, w in (
    (r"支援制度|補助金|助成", 9), (r"移住|定住", 8), (r"空き?家", 6), (r"住宅|住まい", 5), (r"子育て|出産", 4),
    (r"就農|漁業|起業|創業|しごと|就業|企業立地|企業誘致", 3), (r"くらし|暮らし|産業", 2),
    (r"行政情報|町政|村政|市政|メニュー|サイトマップ", 1))]
# 「見つかりません」の案内を、エラーではなく普通のページとして返すサイトがある
MISSING_RE = re.compile(r"(ページ|ファイル|記事|URL).{0,25}(見つかりません|見つかりませんでした|存在しません|ありません|削除された)|not found|^404|404 error|エラー404", re.I)
THIN = 80              # 本文がこの字数より少ないページは、中身を読めていないとみなす


def norm(text):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).strip()


def short_hash(text):
    return hashlib.sha256(text.encode()).hexdigest()[:12]


class Page(HTMLParser):
    """本文の行、リンク、添付ファイルを取り出す。"""

    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.stack = []       # (タグ, 読み飛ばすか, 本文の中か)
        self.lines = {True: [], False: []}
        self.links = []       # (URL, 文字, 本文の中か, 読み飛ばす所か)
        self.buf = []
        self.buf_plain = False
        self.a = None
        self.title = ""
        self.in_title = False
        self.refresh = None   # 入口のページにある自動転送の先

    @property
    def skip(self):
        return bool(self.stack and self.stack[-1][1])

    @property
    def main(self):
        return bool(self.stack and self.stack[-1][2])

    def flush(self):
        line = norm("".join(self.buf))
        # リンクだけの行は、お知らせや関連記事の並びで入れ替わるので本文に数えない
        if line and self.buf_plain and not NOISE_RE.search(line):
            self.lines[self.main].append(line)
        self.buf, self.buf_plain = [], False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "base" and a.get("href"):
            self.base = urllib.parse.urljoin(self.base, a["href"])
        if tag == "title":
            self.in_title = True
        if tag == "meta" and (a.get("http-equiv") or "").lower() == "refresh":
            m = re.search(r"url\s*=\s*['\"]?([^'\";]+)", a.get("content") or "", re.I)
            self.refresh = urllib.parse.urljoin(self.base, m[1].strip()) if m else None
        if tag in BLOCK:
            self.flush()
        if tag == "a":
            self.end_link()
            if a.get("href"):
                self.a = [a["href"], []]
        if tag == "img" and self.a and a.get("alt"):
            self.a[1].append(a["alt"])
        if tag in VOID:
            return
        name = f"{a.get('id') or ''} {a.get('class') or ''}"
        is_main = self.main or tag in ("main", "article") or bool(MAIN_RE.search(name))
        skip = self.skip or tag in SKIP_TAGS or (tag not in ("body", "html") and bool(SIDE_RE.search(name)))
        self.stack.append((tag, skip, is_main))

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        if tag == "a":
            self.end_link()
        if tag in BLOCK:
            self.flush()
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                self.flush()
                del self.stack[i:]
                break

    def end_link(self):
        if self.a:
            href, text = self.a
            try:
                url = urllib.parse.urldefrag(urllib.parse.urljoin(self.base, href.strip()))[0]
            except ValueError:
                url = ""
            if url.startswith("http"):
                self.links.append((url, norm("".join(text)), self.main, self.skip))
            self.a = None

    def handle_data(self, data):
        if self.in_title:
            self.title += data
            return
        if self.a:
            self.a[1].append(data)
        if self.skip:
            return
        self.buf.append(data)
        if data.strip() and not self.a:
            self.buf_plain = True

    def result(self):
        self.end_link()
        self.flush()
        # 本文の囲みが見つからない、または中身がほとんどないページは、残り全部で比べる
        use_main = sum(map(len, self.lines[True])) >= 80
        lines = self.lines[True] if use_main else self.lines[True] + self.lines[False]
        files = {u: t for u, t, m, s in self.links
                 if FILE_RE.search(urllib.parse.urlsplit(u).path) and not s and (m or not use_main)}
        return list(dict.fromkeys(lines)), files


def decode(body, ctype):
    names = re.findall(r"charset=[\"']?([\w\-]+)", ctype + " " + body[:3000].decode("ascii", "ignore"), re.I)
    for enc in [*names, "utf-8", "cp932", "euc_jp"]:
        enc = "cp932" if enc.lower() in ("shift_jis", "shift-jis", "x-sjis", "sjis") else enc
        try:
            return body.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue
    return body.decode(names[0] if names and names[0].lower() in ("utf-8", "euc-jp") else "utf-8", "replace")


def quote_url(url):
    p = urllib.parse.urlsplit(url)
    host = p.netloc.encode("idna").decode() if not p.netloc.isascii() else p.netloc
    return urllib.parse.urlunsplit((p.scheme, host, urllib.parse.quote(p.path, safe="/%:@!$&'()*+,;=~-._"),
                                    urllib.parse.quote(p.query, safe="=&%/:?@!$'()*+,;~-._"), ""))


# 2026-12-27 に続けて読んで、まとめて断られた県。同じ仕組みの後ろにあるとみて、合わせて1列で読む
TOGETHER = {"03", "04", "05", "06", "07", "15"}
REFUSED = ("http-403", "http-429")
TIME_LIMIT = 4.5 * 3600   # これを過ぎたら新しいサイトを読み始めず、結果を残す（秒）
REFUSALS_TO_STOP = 3    # 続けてこの数のサイトに断られたら、その県は次の回まで休む


def lane(code):
    """同時に読まない範囲。県ごとに1列。"""
    return "03-07,15" if code[:2] in TOGETHER else code[:2]


class Fetcher:
    """サイトごとに1件ずつ、間隔を空けて読む。robots.txt で断られた所は読まない。"""

    def __init__(self, delay=DELAY):
        self.delay = delay
        self.lock = threading.Lock()
        self.hosts = {}
        self.count = 0
        # 古い自治体サイトの暗号方式も受け付ける。証明書の確認は外さない
        self.ctx = ssl.create_default_context()
        self.ctx.set_ciphers("DEFAULT@SECLEVEL=1")
        self.ctx.options |= getattr(ssl, "OP_LEGACY_SERVER_CONNECT", 0)

    def _open(self, url, method="GET"):
        req = urllib.request.Request(quote_url(url), method=method, headers={
            "User-Agent": UA, "Accept": "text/html,application/pdf,*/*", "Accept-Language": "ja"})
        with urllib.request.urlopen(req, timeout=TIMEOUT, context=self.ctx) as r:
            body = b"" if method == "HEAD" else r.read(MAX_BYTES)
            return r.geturl(), r.headers, body

    def _robots(self, root):
        rp = urllib.robotparser.RobotFileParser()
        try:
            rp.parse(self._open(root + "/robots.txt")[2].decode("utf-8", "replace").splitlines())
        except urllib.error.HTTPError as e:
            if e.code >= 500 or e.code == 429:
                raise
            rp.parse([])   # robots.txt が無いサイト
        return rp

    def get(self, url, method="GET"):
        """(最後のURL, ヘッダー, 中身, エラー) を返す。"""
        try:
            p = urllib.parse.urlsplit(url)
        except ValueError:
            return url, {}, b"", "bad-url"
        with self.lock:
            host = self.hosts.setdefault(p.netloc, {"lock": threading.Lock(), "robots": None, "next": 0, "dead": 0})
        with host["lock"]:
            if host["dead"] >= 3:
                return url, {}, b"", "unreachable"
            for attempt in (1, 2):
                time.sleep(max(0, host["next"] - time.monotonic()))
                try:
                    if host["robots"] is None:
                        host["robots"] = self._robots(f"{p.scheme}://{p.netloc}")
                        time.sleep(self.delay)
                    if not host["robots"].can_fetch(UA, quote_url(url)):
                        return url, {}, b"", "robots"
                    self.count += 1
                    final, headers, body = self._open(url, method)
                    host["dead"] = 0
                    return final, headers, body, None
                except urllib.error.HTTPError as e:
                    if e.code < 500 and e.code != 429:
                        return url, {}, b"", f"http-{e.code}"
                    err = f"http-{e.code}"
                except Exception as e:  # 接続できない、証明書が合わない、時間切れなど
                    err = type(getattr(e, "reason", e)).__name__
                finally:
                    host["next"] = time.monotonic() + self.delay * attempt * 2 ** (attempt - 1)
            host["dead"] += 1
            return url, {}, b"", err


def file_mark(fetcher, url):
    """ファイルの差し替えを見分ける印。まず大きさ、無ければ中身で比べる。

    更新日時は、同じファイルでも読むたびに違う値を返すサイトがあるので使わない。
    大きさが1バイトも変わらない差し替えは見逃す。
    """
    _, h, _, err = fetcher.get(url, "HEAD")
    if not err and h.get("Content-Length"):
        return f"size:{h['Content-Length']}", None
    if err and err not in ("http-403", "http-405", "http-501"):
        return None, err
    _, _, body, err = fetcher.get(url)
    return (None, err) if err else (short_hash(body.hex()), None)


def swapped(was, now):
    """印の作り方が前回と違うときは比べない。"""
    return bool(was and now and was != now and was.startswith("size:") == now.startswith("size:"))


def check_source(fetcher, url, old):
    """出典1件を読み、(新しい記録, 変化) を返す。変化が無ければ None。"""
    old = old or {}
    if FILE_RE.search(urllib.parse.urlsplit(url).path):
        mark, err = file_mark(fetcher, url)
        if err:
            return failed(old, err)
        new = {"file": mark}
        return new, ({"kind": "file"} if swapped(old.get("file"), mark) else None)
    final, headers, body, err = fetcher.get(url)
    if err:
        return failed(old, err)
    ctype = headers.get("Content-Type") or ""
    if "html" not in ctype and "xml" not in ctype and body[:200].lstrip()[:1] != b"<":
        mark = short_hash(body.hex())
        return {"file": mark}, ({"kind": "file"} if swapped(old.get("file"), mark) else None)
    page = Page(final)
    page.feed(decode(body, ctype))
    lines, files = page.result()
    if is_missing(url, final, page.title, lines):
        return failed(old, "http-404")
    new = {"lines": {short_hash(x): int(bool(KEY_RE.search(x))) for x in lines}, "files": {}}
    for f in list(files)[:12]:
        mark, _ = file_mark(fetcher, f)
        new["files"][f] = mark or old.get("files", {}).get(f)
    if sum(map(len, lines)) < THIN and not files:
        new["thin"] = True
    if final.rstrip("/") != urllib.parse.urldefrag(url)[0].rstrip("/"):
        new["moved"] = final
    if "lines" not in old:
        return new, None
    added = {h: k for h, k in new["lines"].items() if h not in old["lines"]}
    removed = {h: k for h, k in old["lines"].items() if h not in new["lines"]}
    was = old.get("files", {})
    changed_files = [f for f, m in new["files"].items() if f not in was or swapped(was[f], m)]
    moved = new.get("moved") if new.get("moved") != old.get("moved") else None
    if not (added or removed or changed_files or moved):
        return new, None
    change = {"kind": "text", "added": len(added), "removed": len(removed),
              "key": sum(added.values()) + sum(removed.values()), "files": changed_files}
    if moved:
        change["moved"] = moved
    return new, change


def is_missing(url, final, title, lines):
    path = lambda u: urllib.parse.urlsplit(u).path.strip("/")
    host = lambda u: urllib.parse.urlsplit(u).netloc.split(":")[0].removeprefix("www.")
    if host(url) == host(final) and path(url) and not path(final) and not urllib.parse.urlsplit(final).query:
        return True    # 個別のページがトップへ転送された
    return bool(MISSING_RE.search(norm(title)) or (path(url) != path(final) and re.search(r"(^|/)(err(or)?_?)?404(\.html?)?$", path(final)))
                or (sum(map(len, lines)) < 400 and any(MISSING_RE.search(x) for x in lines)))


def failed(old, err):
    new = {**old, "fails": old.get("fails", 0) + 1, "error": err}
    gone = err in ("http-404", "http-410")
    if (gone and old.get("error") != err) or (not gone and new["fails"] == FAILS_TO_REPORT):
        return new, {"kind": "gone" if gone else "unreadable", "error": err}
    return new, None


def hub_score(text):
    return max((w for r, w in HUB_WORDS if r.search(text)), default=0)


def check_site(fetcher, top, old):
    """公式サイトの一覧ページをたどり、(新しい記録, 増えたリンク) を返す。"""
    old = old or {}
    host = urllib.parse.urlsplit(top).netloc
    seen_links = dict(old.get("links", {}))
    # 前回たどったページを先に読み、同じ範囲を比べる
    queue = [(-100, 0, top)] + [(-50, i, u) for i, u in enumerate(old.get("hubs", []), 1) if u != top]
    heapq.heapify(queue)
    done, hubs, found, business, n, first_err = set(), [], {}, {}, len(queue), None
    while queue and len(hubs) < MAX_HUBS and len(done) < MAX_HUBS * 2:
        score, _, url = heapq.heappop(queue)
        if url in done:
            continue
        done.add(url)
        final, headers, body, err = fetcher.get(url)
        if err or "html" not in (headers.get("Content-Type") or "html"):
            first_err = first_err or err
            if url == top:
                break
            continue
        hubs.append(url)
        page = Page(final)
        page.feed(decode(body, headers.get("Content-Type") or ""))
        page.result()
        if url == top:
            host = urllib.parse.urlsplit(final).netloc
            links = {u for u, _, _, _ in page.links if urllib.parse.urlsplit(u).netloc}
            # 入口だけのページは、転送先や唯一のリンク先を公式サイトとしてたどる
            onward = page.refresh or (links.pop() if len(links) == 1 else None)
            if onward and onward != top:
                host = urllib.parse.urlsplit(onward).netloc
                heapq.heappush(queue, (-99, 0, onward))
        for link, text, _, _ in page.links:
            if not text or len(text) > 120:
                continue
            same = urllib.parse.urlsplit(link).netloc == host
            if PROGRAM_RE.search(text) and not NOT_PROGRAM_RE.search(text):
                found.setdefault(link, text)
            if BUSINESS_RE.search(text) and not NOT_PROGRAM_RE.search(text):
                business.setdefault(link, text)
            s = hub_score(text)
            # 別ドメインの移住サイトも見る
            if s and link not in done and not FILE_RE.search(link) and (same or re.search(r"移住|定住", text)):
                n += 1
                heapq.heappush(queue, (-s, n, link))
    if not hubs:
        return {**old, "fails": old.get("fails", 0) + 1, "error": first_err or "not-html"}, []
    fresh = [{"url": u, "text": t} for u, t in found.items() if u not in seen_links] if "links" in old else []
    return {"hubs": hubs, "links": {**seen_links, **found},
            "business": {**old.get("business", {}), **business}}, fresh


def run(prefs, state_dir, sources=True, sites=True, workers=47, delay=DELAY, today=None):
    today = today or dt.date.today().isoformat()
    load = lambda p: json.loads(p.read_text(encoding="utf-8"))
    programs = [p for p in load(ROOT / "data/programs_v1.json")["programs"]
                if p["scope"] == "municipality" and p["municipality"][:2] in prefs]
    names = {c: m["name"] for c, m in load(ROOT / "data/municipalities_v1.json")["points"].items()}
    tops = {c: u for c, u in load(ROOT / "data/official_sites_v1.json")["sites"].items() if c[:2] in prefs}
    # 法人向け。都道府県と国の制度も見る（国の制度は全国を見るときだけ）
    business = [p for p in load(ROOT / "data/business/programs_v1.json")["programs"]
                if (p["area"][:2] in prefs if p["area"] else len(prefs) == 47)]
    path = Path(state_dir) / "state.json"
    old = load(path) if path.exists() else {"sources": {}, "sites": {}}
    state = {"sources": dict(old["sources"]), "sites": dict(old["sites"])}
    code_of = {p["key"]: p["municipality"] for p in programs}
    code_of.update({p["key"]: p["area"] or "00" for p in business})
    by_url = {}
    for p in programs + business:
        by_url.setdefault(p["source_url"], []).append(p["key"])
    fetcher, started = Fetcher(delay), time.monotonic()
    changes, new_links, new_business = [], [], []

    def guard(fn, url, before):
        try:
            return fn(fetcher, url, before)
        except Exception as e:   # 1件の不具合で全体を止めない
            print(f"{url}: {type(e).__name__} {e}", file=sys.stderr)
            before = before or {}
            return ({**before, "fails": before.get("fails", 0) + 1, "error": type(e).__name__},
                    None if fn is check_source else [])

    # 県ごとに1列に並べ、同じ県のサイトを同時に読まない
    lanes = {}
    if sources:
        for u, keys in by_url.items():
            lanes.setdefault(lane(code_of[keys[0]]), []).append(("sources", u, u))
    if sites:
        for c, u in tops.items():
            lanes.setdefault(lane(c), []).append(("sites", c, u))

    def read_lane(jobs):
        done, refused = [], set()
        for i, (part, key, url) in enumerate(jobs):
            if time.monotonic() - started > TIME_LIMIT:
                return done, len(jobs) - i, "時間切れ"
            before = old[part].get(key)
            new, found = guard(check_source if part == "sources" else check_site, url, before)
            done.append((part, key, new, found))
            err = new.get("error")
            if err not in REFUSED:
                refused.clear()
            elif (before or {}).get("error") not in REFUSED:   # 前から断られているサイトは数えない
                refused.add(urllib.parse.urlsplit(url).netloc)
            if len(refused) >= REFUSALS_TO_STOP:
                return done, len(jobs) - i - 1, "断られた"
        return done, 0, None

    read, paused = {"sources": [], "sites": []}, {}
    with ThreadPoolExecutor(workers) as pool:
        for name, (done, skipped, why) in zip(lanes, pool.map(read_lane, lanes.values())):
            if skipped:
                paused[name] = {"left": skipped, "why": why}
            for part, key, new, found in done:
                state[part][key] = new
                read[part].append(key)
                if part == "sites":
                    new_links += [{"code": key, "name": names[key], **x} for x in found]
                    was = old["sites"].get(key, {}).get("business")
                    new_business += [{"code": key, "name": names[key], "url": u, "text": t}
                                     for u, t in new.get("business", {}).items() if was is not None and u not in was]
                elif found:
                    changes.append({"url": key, "programs": by_url[key], **found})
    changes.sort(key=lambda x: (x["kind"] == "text" and not x["key"] and not x["files"], -x.get("key", 99)))
    bad = lambda part, keys: {k: state[part][k]["error"] for k in keys if state[part][k].get("error")}
    report = {
        "date": today, "prefs": sorted(prefs), "first_run": not path.exists(), "seconds": round(time.monotonic() - started),
        "requests": fetcher.count, "sources": len(read["sources"]), "sites": len(read["sites"]),
        "changes": changes, "new_links": new_links, "new_business_links": new_business,
        "thin_sources": [u for u in read["sources"] if state["sources"][u].get("thin")],
        "thin_sites": [c for c in read["sites"] if len(state["sites"][c].get("hubs", [])) == 1],
        "unreadable_sources": bad("sources", read["sources"]), "unreadable_sites": bad("sites", read["sites"]),
        "paused": paused,
    }
    write(state_dir, state, report)
    rows = [{"code": c, "name": names[c], "title": t, "url": u}
            for c, v in sorted(state["sites"].items()) for u, t in sorted(v.get("business", {}).items())]
    (Path(state_dir) / "business_links.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return report


def write(state_dir, state, report):
    folder = Path(state_dir) / "reports"
    folder.mkdir(parents=True, exist_ok=True)
    name, n = report["date"], 1
    while (folder / f"{name}.json").exists():
        n += 1
        name = f"{report['date']}-{n}"
    dump = lambda x: json.dumps(x, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    (Path(state_dir) / "state.json").write_text(dump(state), encoding="utf-8")
    (folder / f"{name}.json").write_text(dump(report), encoding="utf-8")
    (folder / f"{name}.md").write_text(summary(report), encoding="utf-8")


def summary(r):
    out = [f"# {r['date']} の確認", "",
           f"出典 {r['sources']} ページ、自治体サイト {r['sites']}。読み込み {r['requests']} 回、{r['seconds']} 秒。",
           f"変化 {len(r['changes'])}、新しいリンク {len(r['new_links'])}、新しい法人向けリンク {len(r['new_business_links'])}、"
           f"読めない出典 {len(r['unreadable_sources'])}、読めないサイト {len(r['unreadable_sites'])}、"
           f"本文をほとんど取れない出典 {len(r['thin_sources'])}、一覧をたどれないサイト {len(r['thin_sites'])}。"]
    if r["paused"]:
        out.append("途中でやめた県: " + "、".join(f"{k}（{v['why']}、残り {v['left']} 件）" for k, v in sorted(r["paused"].items())))
    if r["first_run"]:
        out.append("初回なので、比べる相手がない。次の回から変化が出る。")
    label = {"text": "本文", "file": "ファイルの差し替え", "gone": "ページが無い", "unreadable": "続けて読めない"}
    out += ["", "## 変化"] + [
        f"- {label[c['kind']]}: {c['url']} （{', '.join(c['programs'])}）"
        + (f" 増えた行 {c['added']}、消えた行 {c['removed']}、うち金額や条件など {c['key']}、添付 {len(c['files'])}"
           if c["kind"] == "text" else "") for c in r["changes"]]
    out += ["", "## 新しいリンク"] + [f"- {x['name']}: {x['text']} {x['url']}" for x in r["new_links"]]
    out += ["", "## 新しい法人向けリンク"] + [f"- {x['name']}: {x['text']} {x['url']}" for x in r["new_business_links"]]
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--prefs", default="01", help="都道府県コード（例: 01,02）。all で全国")
    ap.add_argument("--state", required=True)
    ap.add_argument("--workers", type=int, default=47)
    a = ap.parse_args()
    prefs = {f"{i:02}" for i in range(1, 48)} if a.prefs == "all" else set(a.prefs.split(","))
    r = run(prefs, a.state, workers=a.workers)
    print(summary(r)[:3000])


if __name__ == "__main__":
    main()
