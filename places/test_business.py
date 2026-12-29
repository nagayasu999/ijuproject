"""法人向けページ（/business/）の表示と絞り込み。"""
from datetime import date
from unittest import mock

from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from . import business
from .models import Municipality, Prefecture, SupportProgram
from .templatetags.ijuu import oku_yen


class OkuYenTests(SimpleTestCase):
    def test_oku_yen(self):
        for value, text in ((1_000_000_000, "10億円"), (150_000_000, "1億5,000万円"), (4_500_000, "450万円")):
            self.assertEqual(oku_yen(value), text)


class BusinessPageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        hokkaido = Prefecture.objects.create(code="01", name="北海道")
        Municipality.objects.create(prefecture=hokkaido, code="01100", name="北海道札幌市", short_name="札幌市")

    def setUp(self):
        today = mock.patch("places.business.timezone.localdate", return_value=date(2026, 12, 27))
        today.start()
        self.addCleanup(today.stop)
        self.url = reverse("places:business")

    def keys(self, group="programs", **query):
        return [p["key"] for p in self.client.get(self.url, query).context[group]]

    def test_programs_that_may_have_ended_are_hidden(self):
        rows = business._load()
        self.assertFalse([p["key"] for p in rows if p["needs_check"]])
        res = self.client.get(self.url)
        shown = [p["key"] for g in ("programs", "short", "ended") for p in res.context[g]]
        self.assertCountEqual(shown, [p["key"] for p in rows])
        self.assertNotIn("biz-40100-building", shown)
        self.assertContains(res, f"公式サイトで確認した{len(rows)}件")

    def test_what_the_source_does_not_say_is_told(self):
        programs = {p["key"]: p for p in business._programs()}
        self.assertEqual(programs["biz-01469-ritchi"]["note"], "公式ページの更新日は2013年1月です。")
        # 例規集は今の条文なので、最後の改正が古くても知らせない
        self.assertNotIn("更新日", programs["biz-45206-ritchi"]["note"])
        self.assertIn("載っていません", programs["biz-08-hq"]["note"])
        self.assertEqual(programs["biz-07-hq"]["note"], "")
        self.assertEqual(programs["biz-14203-office"]["missing"], "公式の資料をご覧ください")
        self.assertContains(self.client.get(self.url), "<dt>申請の時期</dt><dd>出典に記載なし</dd>")
        self.assertContains(
            self.client.get(reverse("places:business_compare"), {"k": "biz-08-hq"}), programs["biz-08-hq"]["note"])

    def test_amounts_and_sort(self):
        res = self.client.get(self.url)
        amounts = [p["max_amount_yen"] or 0 for p in res.context["programs"]]
        self.assertEqual(amounts, sorted(amounts, reverse=True))
        self.assertContains(res, '<span class="amount-value"><b>10</b>億円</span>')
        self.assertContains(res, '<span class="amount-label">年</span><span class="amount-value"><b>1,000</b>万円</span>')
        self.assertContains(res, '<span class="owner">札幌市</span>')

    def test_conditions(self):
        self.assertNotIn("biz-07-hq", self.keys(jobs="1", inv="10000000"))
        self.assertIn("biz-07-hq", self.keys("short", jobs="1", inv="10000000"))
        self.assertIn("biz-07-hq", self.keys(jobs="1", inv="10000000", sme="1"))
        # 賃借なら投資額の条件が無い制度は、投資額で落とさない
        self.assertIn("biz-19-hq", self.keys(inv="0"))
        self.assertTrue(all(p["form"] == "tax" for p in self.client.get(self.url, {"form": "tax"}).context["programs"]))

    def test_prefecture_includes_national(self):
        res = self.client.get(self.url, {"pref": "01"})
        self.assertEqual({p["pref"] for p in res.context["programs"]}, {"", "01"})
        self.assertContains(res, 'href="/pref/hokkaido/"')
        with mock.patch("places.business._load", return_value=[p for p in business._load() if not p["area"]]):
            self.assertContains(self.client.get(self.url, {"pref": "01"}), "北海道の本社移転・オフィスの制度は、まだ見つかっていません")

    def test_unknown_values_are_ignored(self):
        everything = self.keys()
        self.assertEqual(self.keys(goal="x", pref="99", jobs="-1", inv="abc", form="x", sort="x"), everything)

    def test_ended_programs_are_apart(self):
        self.assertIn("biz-24-kinou", self.keys("ended"))
        self.assertIn("biz-25-it", self.keys())
        with mock.patch("places.business.timezone.localdate", return_value=date(2027, 1, 30)):
            self.assertNotIn("biz-25-it", self.keys())
            self.assertIn("biz-25-it", self.keys("ended"))

    def test_compare(self):
        url = reverse("places:business_compare")
        res = self.client.get(url, {"k": ["biz-07-hq", "x", "biz-33-hq", "biz-07-hq", "biz-01100-hq", "biz-05-hq"]})
        self.assertEqual([p["key"] for p in res.context["programs"]], ["biz-07-hq", "biz-33-hq", "biz-01100-hq"])
        self.assertContains(res, "?k=biz-33-hq&amp;k=biz-01100-hq")
        self.assertContains(res, 'content="noindex,follow"')
        self.assertContains(self.client.get(url), "比べる制度が選ばれていません")

    def test_links_and_search_engines(self):
        self.assertContains(self.client.get("/"), 'href="/business/"', count=2)
        self.assertContains(self.client.get("/sitemap.xml"), "<loc>http://testserver/business/</loc>")
        self.assertNotContains(self.client.get(self.url), "noindex")
        self.assertContains(self.client.get(self.url, {"goal": "hq"}), 'content="noindex,follow"')

    def test_personal_pages_do_not_mix(self):
        self.assertFalse(SupportProgram.objects.exists())
        self.assertContains(self.client.get(reverse("places:program_search")), "<strong>0</strong>件")
