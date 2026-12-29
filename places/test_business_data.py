"""法人向けのデータ（data/business/）の形を検査する。DB は使わない。"""
import json
import re
from datetime import date
from pathlib import Path

from django.test import SimpleTestCase

DATA = Path(__file__).resolve().parent.parent / "data"
KINDS = {"hq", "factory", "research", "office", "jobs", "tax", "site"}
FORMS = {"subsidy", "tax", "loan", "facility", "service"}
FIELDS = {
    "key", "scope", "area", "kinds", "form", "title", "industries", "summary", "min_investment_yen", "min_new_jobs",
    "sme_min_investment_yen", "sme_min_new_jobs", "investment_text", "jobs_text", "investment_optional",
    "rate", "max_amount_yen", "max_amount_period", "max_amount_note", "apply_timing", "valid_until", "contact", "source_url", "source_updated_on",
    "verified_on", "closed_on", "site_note", "needs_check",
}


def load(name):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


class BusinessDataTests(SimpleTestCase):
    def setUp(self):
        self.programs = load("business/programs_v1.json")["programs"]

    def test_each_program_is_well_formed(self):
        codes = set(load("municipalities_v1.json")["points"])
        for p in self.programs:
            with self.subTest(p["key"]):
                self.assertEqual(set(p), FIELDS)
                area = {"national": "nat"}.get(p["scope"], p["area"])
                self.assertRegex(p["key"], rf"^biz-{area}-[a-z0-9-]+$")
                if p["scope"] == "national":
                    self.assertIsNone(p["area"])
                elif p["scope"] == "prefecture":
                    self.assertRegex(p["area"], r"^(0[1-9]|[1-3]\d|4[0-7])$")
                else:
                    self.assertEqual(p["scope"], "municipality")
                    self.assertIn(p["area"], codes)
                self.assertTrue(p["kinds"] and set(p["kinds"]) <= KINDS)
                self.assertIn(p["form"], FORMS)
                self.assertTrue(p["title"] and p["summary"] and p["industries"])
                self.assertRegex(p["source_url"], r"^https?://")
                date.fromisoformat(p["verified_on"])
                for name in ("valid_until", "source_updated_on", "closed_on"):
                    if p[name]:
                        date.fromisoformat(p[name])
                for name in ("min_investment_yen", "min_new_jobs", "sme_min_investment_yen", "sme_min_new_jobs", "max_amount_yen"):
                    self.assertTrue(p[name] is None or (type(p[name]) is int and p[name] > 0), name)
                self.assertIn(p["max_amount_period"], ("", "年", "初年度"))
                self.assertIs(type(p["investment_optional"]), bool)
                self.assertIsNone(re.search(r"確認すること", p["summary"] + p["site_note"]))
                self.assertFalse(p["site_note"] and p["needs_check"], "画面に出さない制度に site_note は要らない")

    def test_keys_are_unique_and_separate_from_personal_programs(self):
        keys = [p["key"] for p in self.programs]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertFalse(set(keys) & {p["key"] for p in load("programs_v1.json")["programs"]})

    def test_leads_cover_every_prefecture(self):
        codes = [x["code"] for x in load("business/prefecture_leads_v1.json")["prefectures"]]
        self.assertEqual(codes, [f"{i:02}" for i in range(1, 48)])
