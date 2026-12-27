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

    def test_only_confirmed_programs_are_shown(self):
        confirmed, pending = business._load()
        self.assertTrue(confirmed and pending)
        self.assertFalse([p["key"] for p in confirmed if p["needs_check"]])
        res = self.client.get(self.url)
        shown = [p["key"] for g in ("programs", "short", "ended") for p in res.context[g]]
        self.assertCountEqual(shown, [p["key"] for p in confirmed])
        self.assertContains(res, f"ほかに{sum(pending.values())}件を確認中です")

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

    def test_prefecture_includes_national_and_tells_what_is_pending(self):
        res = self.client.get(self.url, {"pref": "01"})
        self.assertEqual({p["pref"] for p in res.context["programs"]}, {"", "01"})
        self.assertContains(res, 'href="/pref/hokkaido/"')
        confirmed, pending = business._load()
        code = min(set(pending) - {p["area"][:2] for p in confirmed if p["area"]} - {""})
        self.assertContains(
            self.client.get(self.url, {"pref": code}), f"{business.PREF_NAMES[code]}の制度はまだ載せていません")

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
