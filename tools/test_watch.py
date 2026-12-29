import http.server
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from . import watch

HEAD = "<html><head><title>t</title></head><body><header>メニュー 100円</header><div id='tmp_honbun'>"
BODY = ("<h1>住宅の助成</h1><p>町内に住宅を新築した人に、費用の20パーセントを助成します。対象は45歳以下の人です。</p>"
        "<p>助成額は上限{yen}万円です。申請は役場の窓口で受け付けます。</p><p>{word}</p><a href='/a.pdf'>要綱</a>")
TAIL = "<p>更新日：{day}</p><ul><li><a href='/n'>{news}</a></li></ul></div><footer>閲覧数 {count}</footer></body></html>"


class Site:
    def __init__(self):
        self.pages = {}
        site = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                page = site.pages.get(self.path)
                if page is None:
                    self.send_error(404)
                    return
                body, extra = page if isinstance(page, tuple) else (page, {"Content-Type": "text/html; charset=utf-8"})
                body = body.encode()
                self.send_response(200)
                for k, v in extra.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if self.command == "GET":
                    self.wfile.write(body)
            do_HEAD = do_GET

            def log_message(self, *a):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.root = f"http://127.0.0.1:{self.server.server_port}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class WatchTests(unittest.TestCase):
    def setUp(self):
        self.site = Site()
        self.addCleanup(self.site.close)
        self.set()

    def set(self, yen=300, word="お気軽にご相談ください。", day="2026年4月1日", news="お知らせ1", count=1, pdf="a"):
        self.site.pages["/p"] = HEAD + (BODY + TAIL).format(yen=yen, word=word, day=day, news=news, count=count)
        self.site.pages["/a.pdf"] = (pdf, {"Content-Type": "application/pdf", "Last-Modified": f"x{pdf}"})

    def check(self, old=None, path="/p"):
        return watch.check_source(watch.Fetcher(delay=0), self.site.root + path, old)

    def test_first_run_only_records(self):
        state, change = self.check()
        self.assertIsNone(change)
        self.assertEqual(len(state["lines"]), 4)
        self.assertEqual(list(state["files"]), [self.site.root + "/a.pdf"])

    def test_date_news_and_counter_are_ignored(self):
        state, _ = self.check()
        self.set(day="2026年12月1日", news="別のお知らせ", count=999)
        self.assertIsNone(self.check(state)[1])

    def test_amount_change_is_key_and_wording_is_not(self):
        state, _ = self.check()
        self.set(yen=200)
        change = self.check(state)[1]
        self.assertEqual((change["added"], change["removed"], change["key"]), (1, 1, 2))
        self.set(word="ぜひご相談ください。")
        self.assertEqual(self.check(state)[1]["key"], 0)

    def test_replaced_pdf(self):
        state, _ = self.check()
        self.set(pdf="bb")
        self.assertEqual(self.check(state)[1]["files"], [self.site.root + "/a.pdf"])
        state, change = self.check(path="/a.pdf")
        self.assertIsNone(change)
        self.set(pdf="ccc")
        self.assertEqual(self.check(state, "/a.pdf")[1]["kind"], "file")

    def test_gone_is_reported_once_and_keeps_the_record(self):
        state, _ = self.check()
        del self.site.pages["/p"]
        gone, change = self.check(state)
        self.assertEqual(change["kind"], "gone")
        self.assertEqual(gone["lines"], state["lines"])
        self.assertIsNone(self.check(gone)[1])
        self.set()
        back, change = self.check(gone)
        self.assertIsNone(change)
        self.assertNotIn("error", back)

    def test_robots_is_respected(self):
        self.site.pages["/robots.txt"] = ("User-agent: *\nDisallow: /p\n", {"Content-Type": "text/plain"})
        self.assertEqual(self.check()[0]["error"], "robots")

    def test_new_program_link_on_hub(self):
        self.site.pages["/"] = "<body><a href='/iju'>移住・定住</a><a href='/x'>入札結果</a></body>"
        self.site.pages["/iju"] = "<body><a href='/1'>住宅取得補助金</a></body>"
        f = watch.Fetcher(delay=0)
        state, fresh = watch.check_site(f, self.site.root + "/", None)
        self.assertEqual(fresh, [])
        self.assertIn(self.site.root + "/1", state["links"])
        self.site.pages["/iju"] = "<body><a href='/2'>出産祝い金</a><a href='/1'>住宅取得補助金</a></body>"
        self.assertEqual([x["text"] for x in watch.check_site(f, self.site.root + "/", state)[1]], ["出産祝い金"])

    def test_not_found_page_with_status_200(self):
        state, _ = self.check()
        self.site.pages["/p"] = "<title>お知らせ</title><body><p>お探しのページは見つかりませんでした。</p></body>"
        self.assertEqual(self.check(state)[1]["kind"], "gone")

    def test_page_with_almost_no_text_is_marked(self):
        self.site.pages["/p"] = "<body><p>補助制度</p></body>"
        self.assertTrue(self.check()[0]["thin"])

    def test_entrance_page_is_followed(self):
        self.site.pages["/"] = "<meta http-equiv='refresh' content='3; url=/home'><body>移動します</body>"
        self.site.pages["/home"] = "<body><a href='/1'>住宅取得補助金</a><a href='/b'>b</a></body>"
        state, _ = watch.check_site(watch.Fetcher(delay=0), self.site.root + "/", None)
        self.assertIn(self.site.root + "/1", state["links"])

    def test_individual_page_sent_to_top_is_gone_but_new_site_is_not(self):
        for final, gone in (("https://a.jp/", True), ("https://www.a.jp/", True), ("https://akiya.a.jp/", False)):
            self.assertEqual(watch.is_missing("https://a.jp/docs/1", final, "", ["あ" * 500]), gone)

    def test_page_whose_own_name_is_404_is_not_gone(self):
        text = ["空き家活用事業補助金"] * 50
        self.assertFalse(watch.is_missing("https://a.jp/docs/404.html", "https://a.jp/docs/404.html", "", text))
        self.assertTrue(watch.is_missing("https://a.jp/docs/1.html", "https://a.jp/404.html", "", text))

    def test_same_file_with_another_date_is_not_a_change(self):
        state, _ = self.check()
        self.site.pages["/a.pdf"] = ("a", {"Content-Type": "application/pdf", "Last-Modified": "another"})
        self.assertIsNone(self.check(state)[1])

    def test_marks_made_the_old_way_are_not_compared(self):
        self.assertFalse(watch.swapped("bbcefda31bcc", "size:10"))
        self.assertTrue(watch.swapped("size:9", "size:10"))

    def run_with(self, check, sites, state=None, business=(), site=None):
        """check(code) がエラー名を返すサイトだけで run を動かす。外のサイトは読まない。"""
        code = {u: c for c, u in sites.items()}
        seen, busy, most, lock = [], {}, {}, threading.Lock()

        def fake(_, url, before):
            lane = watch.lane(code[url])
            with lock:
                seen.append(code[url])
                busy[lane] = busy.get(lane, 0) + 1
                most[lane] = max(most.get(lane, 0), busy[lane])
            time.sleep(0.005)
            with lock:
                busy[lane] -= 1
            err = check(code[url])
            return ({**(before or {}), "error": err} if err else {"hubs": [url], "links": {}, **(site or {})}), []

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        (root / "data/business").mkdir(parents=True)
        put = lambda f, x: (root / f).write_text(json.dumps(x), encoding="utf-8")
        put("data/programs_v1.json", {"programs": []})
        put("data/business/programs_v1.json", {"programs": list(business)})
        put("data/municipalities_v1.json", {"points": {c: {"name": c} for c in sites}})
        put("data/official_sites_v1.json", {"sites": sites})
        if state:
            put("state.json", state)
        with mock.patch.multiple(watch, ROOT=root, check_site=fake):
            report = watch.run({c[:2] for c in sites}, root, delay=0)
        return report, seen, most, json.loads((root / "state.json").read_text(encoding="utf-8"))

    def test_sites_of_one_prefecture_are_read_one_by_one(self):
        sites = {f"{p}{i:03}": f"https://{p}{i}.jp/" for p in ("01", "03", "15", "20") for i in range(8)}
        report, seen, most, _ = self.run_with(lambda c: None, sites)
        self.assertEqual(sorted(seen), sorted(sites))
        self.assertEqual(most, {"01": 1, "03-07,15": 1, "20": 1})
        self.assertEqual(report["paused"], {})

    def test_prefecture_that_refuses_is_left_until_next_time(self):
        sites = {f"{p}{i:03}": f"https://{p}{i}.jp/" for p in ("03", "20") for i in range(8)}
        kept = {"sources": {}, "sites": {c: {"hubs": ["x"], "links": {"y": "z"}} for c in sites}}
        report, seen, _, state = self.run_with(lambda c: "http-403" if c[:2] == "03" else None, sites, kept)
        self.assertEqual(len([c for c in seen if c[:2] == "03"]), 3)
        self.assertEqual(len([c for c in seen if c[:2] == "20"]), 8)
        self.assertEqual(report["paused"], {"03-07,15": {"left": 5, "why": "断られた"}})
        self.assertIn("残り 5 件", watch.summary(report))
        self.assertEqual(state["sites"]["03007"], kept["sites"]["03007"])

    def test_sites_that_always_refuse_do_not_stop_the_rest(self):
        sites = {f"20{i:03}": f"https://a{i}.jp/" for i in range(8)}
        kept = {"sources": {}, "sites": {c: {"error": "http-403"} for c in sites}}
        report, seen, _, _ = self.run_with(lambda c: "http-403", sites, kept)
        self.assertEqual((len(seen), report["paused"]), (8, {}))

    def test_time_limit_leaves_the_rest(self):
        with mock.patch.object(watch, "TIME_LIMIT", -1):
            report, seen, _, _ = self.run_with(lambda c: None, {"20001": "https://a.jp/"})
        self.assertEqual((seen, report["paused"]), ([], {"20": {"left": 1, "why": "時間切れ"}}))

    def test_business_links_are_kept_apart(self):
        self.site.pages["/"] = "<body><a href='/k'>企業立地促進条例の優遇制度</a><a href='/1'>住宅取得補助金</a><a href='/n'>祭り</a></body>"
        state, _ = watch.check_site(watch.Fetcher(delay=0), self.site.root + "/", None)
        self.assertEqual(state["business"], {self.site.root + "/k": "企業立地促進条例の優遇制度"})
        self.assertEqual(list(state["links"]), [self.site.root + "/1"])

    def test_business_sources_and_new_business_links(self):
        root = self.site.root
        self.set(yen=300)
        old, _ = self.check()
        self.set(yen=500)
        row = lambda key, area, path: {"key": key, "area": area, "source_url": root + path}
        business = [row("biz-20001-a", "20001", "/p"), row("biz-13-a", "13", "/other"), row("biz-nat-a", None, "/nat")]
        state = {"sources": {root + "/p": old}, "sites": {"20001": {"business": {"https://a.jp/old": "企業立地"}}}}
        site = {"business": {"https://a.jp/old": "企業立地", "https://a.jp/new": "本社移転の補助"}}
        report, _, _, _ = self.run_with(lambda c: None, {"20001": "https://a.jp/"}, state, business, site)
        self.assertEqual([(c["url"], c["programs"]) for c in report["changes"]], [(root + "/p", ["biz-20001-a"])])
        self.assertEqual(report["sources"], 1)   # 見ていない県と、国の制度は読まない
        self.assertEqual([x["url"] for x in report["new_business_links"]], ["https://a.jp/new"])
        self.assertIn("本社移転の補助", watch.summary(report))
