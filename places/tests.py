import datetime as dt
import io
import json
import re
import tempfile
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.db import IntegrityError
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import aura, dots
from .management.commands.fetch_aura_teasers import parse
from .models import Municipality, PageHit, Prefecture, SiteEvent, SupportProgram, Target
from .prefectures import PREF_SLUGS, PREFECTURES, REGIONS
from .stats import classify_source


class ImportTests(TestCase):
    def test_import_municipalities_from_bundled_data(self):
        call_command("import_municipalities", verbosity=0)
        self.assertEqual(Prefecture.objects.count(), 47)
        self.assertEqual(Municipality.objects.count(), 1741)
        sapporo = Municipality.objects.get(code="01100")
        self.assertEqual(sapporo.prefecture.name, "北海道")
        self.assertEqual(sapporo.short_name, "札幌市")
        self.assertEqual(sapporo.aura_slug, "muni-hokkaido-sapporo")
        self.assertTrue(sapporo.official_site_url.startswith("http"))
        self.assertEqual(Municipality.objects.filter(aura_slug="").count(), 0)
        self.assertEqual(Municipality.objects.get(code="20202").aura_path, "/area/muni-nagano-matsumoto/")
        # 2回流しても件数は変わらない
        call_command("import_municipalities", verbosity=0)
        self.assertEqual(Municipality.objects.count(), 1741)

    def test_load_programs_from_bundled_data(self):
        call_command("import_municipalities", verbosity=0)
        call_command("load_programs", verbosity=0)
        p = SupportProgram.objects.get(key="national-ijuu-shienkin")
        self.assertEqual(p.scope, "national")
        self.assertIn("with-children", set(p.targets.values_list("slug", flat=True)))

    def test_bundled_nagano_programs(self):
        call_command("import_municipalities", verbosity=0)
        call_command("load_programs", verbosity=0)
        local = SupportProgram.objects.filter(key__startswith="nagano-uij-ijuu-shienkin-")
        self.assertEqual(local.count(), 69)
        self.assertFalse(local.exclude(municipality__prefecture__code="20").exists())
        self.assertFalse(local.filter(verified_on__isnull=True).exists())
        matsumoto = Municipality.objects.get(code="20202")
        karuizawa = Municipality.objects.get(short_name="軽井沢町")
        self.assertTrue(matsumoto.applicable_programs().filter(key__startswith="nagano-uij").exists())
        # 令和8年度の実施市町村に載っていない町には出さない
        self.assertFalse(karuizawa.applicable_programs().filter(key__startswith="nagano-uij").exists())
        # 県の一覧から入れた制度は、詳細を確かめるまで確認日を入れない（画面で「未確認」と出す）
        listed = SupportProgram.objects.filter(key__startswith="nagano-listed-")
        self.assertGreater(listed.count(), 50)
        # 次の制度は、2026-12-27 と 2026-12-29 に市町村の公式ページで詳細を確かめた
        checked = [
            "nagano-listed-20207-63",
            "nagano-listed-20213-75",
            "nagano-listed-20219-08",
            "nagano-listed-20219-09",
            "nagano-listed-20323-06",
            "nagano-listed-20349-10",
            "nagano-listed-20386-25",
            "nagano-listed-20403-29",
            "nagano-listed-20409-32",
            "nagano-listed-20412-34",
            "nagano-listed-20425-45",
            "nagano-listed-20425-46",
            "nagano-listed-20452-56",
        ]
        self.assertEqual(sorted(listed.filter(verified_on__isnull=False).values_list("key", flat=True)), checked)
        self.assertFalse(listed.exclude(municipality__prefecture__code="20").exists())
        # 県の保育士移住支援金は県内すべての自治体に出る
        self.assertTrue(karuizawa.applicable_programs().filter(key="nagano-hoikushi-ijuu-shienkin").exists())

    def test_bundled_gunma_programs(self):
        call_command("import_municipalities", verbosity=0)
        call_command("load_programs", verbosity=0)
        shienkin = SupportProgram.objects.filter(key__startswith="gunma-ijuu-shienkin-")
        # 令和8年度の実施は35市町村のうち34（吉岡町は載っていない）
        self.assertEqual(shienkin.count(), 34)
        self.assertFalse(shienkin.exclude(municipality__prefecture__code="10").exists())
        yoshioka = Municipality.objects.get(short_name="吉岡町")
        self.assertFalse(yoshioka.applicable_programs().filter(key__startswith="gunma-ijuu-shienkin").exists())
        listed = SupportProgram.objects.filter(key__startswith="gunma-pref-list-")
        self.assertGreater(listed.count(), 100)
        self.assertFalse(listed.exclude(municipality__prefecture__code="10").exists())
        p = SupportProgram.objects.get(title="移住者支援空き家改修補助事業（伊勢崎市）")
        self.assertEqual(p.max_amount_yen, 2000000)

    def test_bundled_shizuoka_programs(self):
        call_command("import_municipalities", verbosity=0)
        call_command("load_programs", verbosity=0)
        shienkin = SupportProgram.objects.filter(key__startswith="shizuoka-ijuu-shienkin-")
        # 令和8年度は県内35市町すべてが担当課名簿に載っている
        self.assertEqual(shienkin.count(), 35)
        self.assertFalse(shienkin.exclude(municipality__prefecture__code="22").exists())
        listed = SupportProgram.objects.filter(key__startswith="shizuoka-pref-list-")
        self.assertGreater(listed.count(), 60)
        self.assertFalse(listed.exclude(municipality__prefecture__code="22").exists())
        p = SupportProgram.objects.get(title="ハマライフ住宅取得費等助成事業費補助金（浜松市）")
        self.assertEqual(p.max_amount_yen, 1000000)

    def test_bundled_tochigi_programs(self):
        call_command("import_municipalities", verbosity=0)
        call_command("load_programs", verbosity=0)
        call_command("load_municipality_links", verbosity=0)
        shienkin = SupportProgram.objects.filter(key__startswith="tochigi-ijuu-shienkin-")
        # 県のページに申請窓口が載っている25市町すべて
        self.assertEqual(shienkin.count(), 25)
        self.assertFalse(shienkin.exclude(municipality__prefecture__code="09").exists())
        listed = SupportProgram.objects.filter(key__startswith="tochigi-iju-site-")
        self.assertGreater(listed.count(), 80)
        self.assertFalse(listed.exclude(municipality__prefecture__code="09").exists())
        self.assertEqual(Municipality.objects.get(code="09201").akiya_bank_url, "https://u-akiya.jp/")

    def test_bundled_ibaraki_programs(self):
        call_command("import_municipalities", verbosity=0)
        call_command("load_programs", verbosity=0)
        shienkin = SupportProgram.objects.filter(key__startswith="ibaraki-ijuu-shienkin-")
        # わくわく茨城生活実現事業の実施30市町村（県ページ 2026-08-17 更新）
        self.assertEqual(shienkin.count(), 30)
        self.assertFalse(shienkin.exclude(municipality__prefecture__code="08").exists())
        listed = SupportProgram.objects.filter(key__startswith="ibaraki-rebaraki-")
        self.assertGreater(listed.count(), 120)
        self.assertFalse(listed.exclude(municipality__prefecture__code="08").exists())
        self.assertEqual(SupportProgram.objects.get(key="ibaraki-rebaraki-08231-00").max_amount_yen, 2000000)

    def test_bundled_saitama_programs(self):
        call_command("import_municipalities", verbosity=0)
        call_command("load_programs", verbosity=0)
        call_command("load_municipality_links", verbosity=0)
        shienkin = SupportProgram.objects.filter(key__startswith="saitama-ijuu-shienkin-")
        # 県の移住支援金は条件不利地域を中心とする15市町村だけが対象
        self.assertEqual(shienkin.count(), 15)
        self.assertFalse(shienkin.exclude(municipality__prefecture__code="11").exists())
        listed = SupportProgram.objects.filter(key__startswith="saitama-sumunara-")
        self.assertGreater(listed.count(), 150)
        self.assertFalse(listed.exclude(municipality__prefecture__code="11").exists())
        self.assertEqual(Municipality.objects.get(code="11207").akiya_bank_url, "https://chichibuakiyabank.com/")

    def test_bundled_chiba_programs(self):
        call_command("import_municipalities", verbosity=0)
        call_command("load_programs", verbosity=0)
        call_command("load_municipality_links", verbosity=0)
        shienkin = SupportProgram.objects.filter(key__startswith="chiba-ijuu-shienkin-")
        # 県の移住支援事業は条件不利地域を持つ20市町のみ
        self.assertEqual(shienkin.count(), 20)
        self.assertFalse(shienkin.exclude(municipality__prefecture__code="12").exists())
        self.assertEqual(Municipality.objects.get(code="12347").akiya_bank_url, "https://www.town.tako.chiba.jp/docs/2020042100061/")

    def test_bundled_yamanashi_programs(self):
        call_command("import_municipalities", verbosity=0)
        call_command("load_programs", verbosity=0)
        call_command("load_municipality_links", verbosity=0)
        shienkin = SupportProgram.objects.filter(key__startswith="yamanashi-ijuu-shienkin-")
        # 令和8年度は昭和町と丹波山村を除く25市町村
        self.assertEqual(shienkin.count(), 25)
        self.assertFalse(shienkin.exclude(municipality__prefecture__code="19").exists())
        self.assertFalse(shienkin.filter(municipality__name="昭和町").exists())
        self.assertEqual(Municipality.objects.get(code="19201").official_ijuu_url, "http://kofu-iju.com/")

    def test_bundled_niigata_programs(self):
        call_command("import_municipalities", verbosity=0)
        call_command("load_programs", verbosity=0)
        listed = SupportProgram.objects.filter(key__startswith="niigata-ui-")
        self.assertGreater(listed.count(), 300)
        self.assertFalse(listed.exclude(municipality__prefecture__code="15").exists())
        # 県の一覧では30市町村のうち粟島浦村を除く29市町村が移住支援金を載せている
        shienkin = listed.filter(category="moving", title__startswith="移住支援金")
        self.assertGreaterEqual(shienkin.count(), 25)
        # 長岡市は、18歳未満の人がいる世帯が200万円（市のページで確認）
        nagaoka = shienkin.filter(municipality__code="15202")
        self.assertEqual(nagaoka.get().max_amount_yen, 2000000)
        others = shienkin.exclude(municipality__code="15202")
        self.assertEqual(others.filter(max_amount_yen=1000000).count(), others.count())

    def test_bundled_fukushima_programs(self):
        call_command("import_municipalities", verbosity=0)
        call_command("load_programs", verbosity=0)
        listed = SupportProgram.objects.filter(key__startswith="fukushima-jutaku-")
        self.assertGreater(listed.count(), 120)
        self.assertFalse(listed.exclude(municipality__prefecture__code="07").exists())
        # 原発事故の避難指示等の対象となった12市町村だけの県独自の支援金
        twelve = SupportProgram.objects.filter(key__startswith="fukushima-12-shienkin-")
        self.assertEqual(twelve.count(), 12)
        self.assertTrue(twelve.filter(municipality__code="07547", max_amount_yen=2000000).exists())

    def test_bundled_gifu_programs(self):
        call_command("import_municipalities", verbosity=0)
        call_command("load_programs", verbosity=0)
        listed = SupportProgram.objects.filter(key__startswith="gifu-akiya-")
        self.assertGreater(listed.count(), 50)
        self.assertFalse(listed.exclude(municipality__prefecture__code="21").exists())
        self.assertFalse(listed.exclude(category="housing").exists())

    def test_bundled_national_shienkin(self):
        call_command("import_municipalities", verbosity=0)
        call_command("load_programs", verbosity=0)
        national = SupportProgram.objects.filter(key__startswith="chisou-ijuu-shienkin-")
        # 国の一覧（令和8年4月1日時点）から、県の資料で未登録の都道府県分
        self.assertGreater(national.count(), 1000)
        self.assertTrue(national.filter(municipality__code="01100").exists())  # 札幌市
        self.assertFalse(national.filter(municipality__prefecture__code="13").exists())  # 東京都は対象外
        self.assertFalse(national.filter(municipality__prefecture__code="20").exists())  # 長野県は県の資料で登録済み

    def test_bundled_hiroshima_programs(self):
        call_command("import_municipalities", verbosity=0)
        call_command("load_programs", verbosity=0)
        listed = SupportProgram.objects.filter(key__startswith="hiroshima-akiya-")
        self.assertGreater(listed.count(), 40)
        self.assertFalse(listed.exclude(municipality__prefecture__code="34").exists())
        self.assertFalse(listed.filter(title__contains="太陽光").exists())

    def test_bundled_yamanashi_akiya_programs(self):
        call_command("import_municipalities", verbosity=0)
        call_command("load_programs", verbosity=0)
        listed = SupportProgram.objects.filter(key__startswith="yamanashi-akiya-")
        self.assertGreater(listed.count(), 25)
        self.assertFalse(listed.exclude(municipality__prefecture__code="19").exists())

    def test_bundled_municipal_site_programs(self):
        # 市町村の公式サイトから1つずつ埋めた制度（key は muni-<code>-NN）
        call_command("import_municipalities", verbosity=0)
        call_command("load_programs", verbosity=0)
        listed = SupportProgram.objects.filter(key__startswith="muni-")
        self.assertGreater(listed.count(), 50)
        self.assertFalse(listed.filter(source_url="").exists())
        p = SupportProgram.objects.get(key="muni-38206-00")
        self.assertEqual(p.municipality.code, "38206")
        self.assertEqual(p.max_amount_yen, 4000000)
        self.assertTrue(SupportProgram.objects.filter(key="muni-44206-00", municipality__code="44206").exists())
        # 岡山県の市町村別一覧（R7）から埋めた分
        self.assertTrue(SupportProgram.objects.filter(key="muni-33643-01", municipality__code="33643").exists())

    def test_bundled_programs_fit_column_lengths(self):
        # SQLite は文字数の上限を見ないので、Postgres（本番）で落ちないかをここで確かめる
        import json
        from django.conf import settings
        programs = json.loads((settings.BASE_DIR / "data" / "programs_v1.json").read_text(encoding="utf-8"))["programs"]
        for f in ("key", "title", "source_url"):
            limit = SupportProgram._meta.get_field(f).max_length
            too_long = [p["key"] for p in programs if len(p.get(f) or "") > limit]
            self.assertEqual(too_long, [], f"{f} が {limit} 文字を超える")

    def test_load_municipality_links(self):
        call_command("import_municipalities", verbosity=0)
        Municipality.objects.filter(code="20202").update(trial_stay_url="https://example.com/keep")
        call_command("load_municipality_links", verbosity=0)
        m = Municipality.objects.get(code="20202")
        self.assertEqual(m.akiya_bank_url, "https://matsumoto-akiyabank.jp/")
        # JSON に書いていない項目は上書きしない
        self.assertEqual(m.trial_stay_url, "https://example.com/keep")

    def test_load_municipality_links_rejects_bad_url(self):
        call_command("import_municipalities", verbosity=0)
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            json.dump({"links": [{"code": "20202", "akiya_bank_url": "not a url"}]}, f)
        with self.assertRaisesMessage(Exception, "URLでない"):
            call_command("load_municipality_links", path=f.name, verbosity=0)
        Path(f.name).unlink()

    def test_load_programs_rejects_unknown_target(self):
        bad = {"targets": [], "programs": [{
            "key": "x", "scope": "national", "category": "moving", "title": "t",
            "summary": "s", "source_url": "https://example.com", "targets": ["nope"]}]}
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            json.dump(bad, f)
        with self.assertRaisesMessage(Exception, "未定義の対象"):
            call_command("load_programs", path=f.name, verbosity=0)
        Path(f.name).unlink()

    def test_load_programs_dry_run_reports_changes(self):
        def dry_run():
            out = io.StringIO()
            call_command("load_programs", path=f.name, dry_run=True, stdout=out)
            return out.getvalue()

        data = {"targets": [{"slug": "single", "label": "単身"}], "programs": [{
            "key": "x", "scope": "national", "category": "moving", "title": "t", "summary": "新しい説明",
            "source_url": "https://example.com", "verified_on": "2026-12-20", "targets": ["single"]}]}
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            json.dump(data, f)
        self.assertIn("新規 1 件 / 変更 0 件（項目ごと: なし）", dry_run())
        self.assertFalse(SupportProgram.objects.exists())
        call_command("load_programs", path=f.name, verbosity=0)
        self.assertIn("新規 0 件 / 変更 0 件（項目ごと: なし）", dry_run())
        SupportProgram.objects.update(summary="前の説明")
        self.assertIn("新規 0 件 / 変更 1 件（項目ごと: summary 1）", dry_run())
        self.assertEqual(SupportProgram.objects.get().summary, "前の説明")
        Path(f.name).unlink()


class ProgramWordingTests(SimpleTestCase):
    def test_notes_to_readers_are_polite(self):
        # 読む人への案内は「〜でご確認ください」の形で書く。
        # 制度の要件としての「〜すること」（同居すること、同意すること など）は対象にしない
        path = Path(settings.BASE_DIR) / "data" / "programs_v1.json"
        programs = json.loads(path.read_text(encoding="utf-8"))["programs"]
        blunt = re.compile(r"(確認する|問い合わせる|相談する|参照する|参照の)こと(?=$|[。）])")
        self.assertEqual([p["key"] for p in programs if blunt.search(p["summary"])], [])


class ClosedDataTests(SimpleTestCase):
    def test_closed_wording_matches_flag(self):
        # 説明文に「受付終了の記載がある」と書いた制度が、使える制度の件数に入らないようにする
        path = Path(settings.BASE_DIR) / "data" / "programs_v1.json"
        programs = json.loads(path.read_text(encoding="utf-8"))["programs"]
        said = re.compile(r"受付終了や事業終了の記載がある|募集は終了している")
        self.assertEqual([p["key"] for p in programs if said.search(p["summary"]) and not p.get("closed_on")], [])


class PrefectureRegionTests(SimpleTestCase):
    def test_every_prefecture_is_in_one_region(self):
        for code, name in PREFECTURES:
            with self.subTest(name=name):
                self.assertEqual(sum(first <= code <= last for _, first, last in REGIONS), 1)


class SiteTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.hokkaido = Prefecture.objects.create(code="01", name="北海道")
        cls.aomori = Prefecture.objects.create(code="02", name="青森県")
        cls.sapporo = Municipality.objects.create(code="01100", prefecture=cls.hokkaido, name="北海道札幌市", short_name="札幌市")
        cls.hakodate = Municipality.objects.create(code="01202", prefecture=cls.hokkaido, name="北海道函館市", short_name="函館市")
        cls.aomori_city = Municipality.objects.create(code="02201", prefecture=cls.aomori, name="青森県青森市", short_name="青森市")
        cls.kids = Target.objects.create(slug="with-children", label="子育て世帯")
        cls.national = SupportProgram.objects.create(
            scope="national", category="moving", title="国の移住支援金", summary="国", source_url="https://example.com/n")
        cls.national.targets.add(cls.kids)
        cls.pref_prog = SupportProgram.objects.create(
            scope="prefecture", prefecture=cls.hokkaido, category="housing", title="道の住宅補助", summary="道",
            max_amount_yen=500000, source_url="https://example.com/p", verified_on=dt.date(2026, 12, 1))
        cls.muni_prog = SupportProgram.objects.create(
            scope="municipality", prefecture=cls.hokkaido, municipality=cls.hakodate, category="childcare",
            title="函館の子育て支援", summary="函館", source_url="https://example.com/m")
        cls.hidden = SupportProgram.objects.create(
            scope="municipality", municipality=cls.sapporo, category="other", title="非公開の制度",
            summary="x", source_url="https://example.com/h", is_published=False)

    def test_applicable_programs_scopes(self):
        self.assertEqual(set(self.hakodate.applicable_programs()), {self.national, self.pref_prog, self.muni_prog})
        self.assertEqual(set(self.sapporo.applicable_programs()), {self.national, self.pref_prog})
        self.assertEqual(set(self.aomori_city.applicable_programs()), {self.national})

    def test_scope_constraint(self):
        with self.assertRaises(IntegrityError):
            SupportProgram.objects.create(scope="prefecture", category="other", title="県なし",
                                          summary="x", source_url="https://example.com")

    def test_home_lists_counts_and_regions(self):
        res = self.client.get(reverse("places:home"))
        self.assertContains(res, "住まい（家賃・購入・改修）<small>1件</small>")
        self.assertContains(res, "子育て<small>1件</small>")
        self.assertContains(res, "<h3>北海道・東北</h3>")
        self.assertNotContains(res, "<h3>関東</h3>")  # 県の登録がない地方は出さない

    def test_card_amount(self):
        res = self.client.get(self.hakodate.get_absolute_url())
        self.assertContains(res, '<span class="amount-value"><b>50</b>万円</span>')
        self.assertContains(res, "金額の登録なし", count=2)

    def test_pages_render(self):
        for url in [reverse("places:home"), reverse("places:municipality_list"),
                    reverse("places:program_search"), reverse("places:compare"),
                    self.hakodate.get_absolute_url()]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_detail_shows_programs_and_unverified_mark(self):
        res = self.client.get(self.hakodate.get_absolute_url())
        self.assertContains(res, "函館の子育て支援")
        self.assertContains(res, "道の住宅補助")
        self.assertContains(res, "未確認")
        self.assertNotContains(res, "非公開の制度")

    def _link_hakodate(self):
        self.hakodate.aura_slug = "muni-hokkaido-hakodate"
        self.hakodate.save()

    def test_detail_links_to_aura(self):
        self._link_hakodate()
        with self.settings(AURA_BASE_URL="https://aura.example.com/"):
            res = self.client.get(self.hakodate.get_absolute_url())
        self.assertContains(res, 'href="https://aura.example.com/area/muni-hokkaido-hakodate/?lang=ja&amp;utm_source=ijuproject'
                                 '&amp;utm_medium=referral&amp;utm_content=detail_side"')
        self.assertContains(res, aura.lead("01202"))
        first = aura.nearby("01202", "detail_nearby")[0]
        self.assertContains(res, first["title"])
        self.assertContains(res, 'utm_content=detail_nearby"')
        # AURA へのリンクはどれも日本語ページを指定する
        links = re.findall(r'href="(https://aura\.example\.com[^"]*)"', res.content.decode())
        self.assertGreater(len(links), 2)
        for url in links:
            self.assertIn("?lang=ja&amp;utm_source=", url)
        # slug の無い自治体にはリンクを出さない
        res = self.client.get(self.sapporo.get_absolute_url())
        self.assertNotContains(res, "どんな所")
        self.assertNotContains(res, "detail_nearby")

    def test_search_cards_link_to_town(self):
        self._link_hakodate()
        res = self.client.get(reverse("places:program_search"), {"pref": "01"})
        self.assertContains(res, f'class="owner owner-municipality" href="{self.hakodate.get_absolute_url()}"')
        self.assertContains(res, "utm_content=program_card", count=1)  # 国・道の制度には出さない
        self.assertContains(res, "/pref/hokkaido/?")
        # 県で絞っていないとき、AURA に対応する県が無いときは県の案内を出さない
        self.assertNotContains(self.client.get(reverse("places:program_search")), "search_pref")
        self.assertNotContains(self.client.get(reverse("places:program_search"), {"pref": "02"}), "search_pref")
        self.assertContains(self.client.get(reverse("places:municipality_list"), {"pref": "01"}), "utm_content=list_pref")

    def test_card_has_full_summary(self):
        """説明文はサーバー側で切らずに全文を渡す（たたむのは画面側だけ）。"""
        text = "長い説明。" * 200 + "ここまで全文"
        SupportProgram.objects.create(scope="municipality", municipality=self.hakodate, category="housing",
                                      title="長い説明の制度", summary=text, source_url="https://example.com/long")
        for url in (reverse("places:program_search"), reverse("places:home"), self.hakodate.get_absolute_url()):
            res = self.client.get(url)
            self.assertContains(res, text)
            self.assertContains(res, "js/pcard.js")

    def test_x_link_in_footer(self):
        for url in (reverse("places:home"), self.hakodate.get_absolute_url()):
            self.assertContains(self.client.get(url), 'href="https://x.com/japan_aura58999"', count=1)

    def test_shindan_links(self):
        # 町診断の入り口は # で選ぶ。# は URL の最後に置かないと計測も入り口も効かない
        base = 'href="https://aura.example.com/shindan/?lang=ja&amp;utm_source=ijuproject&amp;utm_medium=referral&amp;utm_content='
        with self.settings(AURA_BASE_URL="https://aura.example.com"):
            home = self.client.get(reverse("places:home"))
            self.assertContains(home, base + 'shindan_home#sumu"', count=1)
            self.assertContains(home, base + 'shindan_home_shima#shima"', count=1)
            self.assertContains(home, base + 'shindan_footer#sumu"', count=1)
            self.assertContains(self.client.get(reverse("places:municipality_list")), base + 'shindan_list#sumu"', count=1)
            self.assertContains(self.client.get(reverse("places:map")), base + 'shindan_map#sumu"', count=1)

    def test_compare_and_home_introduce_town(self):
        self._link_hakodate()
        self.client.post(reverse("places:compare_toggle", args=["01202"]))
        res = self.client.get(reverse("places:compare"))
        self.assertContains(res, aura.lead("01202"))
        self.assertContains(res, "utm_content=compare")
        res = self.client.get(reverse("places:home"))
        self.assertContains(res, aura.lead("01202"))
        self.assertContains(res, "utm_content=home_town", count=1)

    def test_referrer_reaches_other_sites(self):
        res = self.client.get(reverse("places:home"))
        self.assertEqual(res["Referrer-Policy"], "strict-origin-when-cross-origin")

    def test_search_filters(self):
        url = reverse("places:program_search")
        res = self.client.get(url, {"pref": "02"})
        self.assertContains(res, "国の移住支援金")
        self.assertNotContains(res, "道の住宅補助")
        res = self.client.get(url, {"target": "with-children"})
        self.assertContains(res, "国の移住支援金")
        self.assertNotContains(res, "函館の子育て支援")
        res = self.client.get(url, {"q": "函館"})
        self.assertContains(res, "函館の子育て支援")

    def test_municipality_list_filter(self):
        res = self.client.get(reverse("places:municipality_list"), {"pref": "01"})
        self.assertContains(res, "函館市")
        self.assertNotContains(res, "青森市")

    def test_compare_toggle_and_limit(self):
        toggle = lambda m: self.client.post(reverse("places:compare_toggle", args=[m.code]))
        toggle(self.hakodate)
        toggle(self.aomori_city)
        res = self.client.get(reverse("places:compare"))
        self.assertContains(res, "函館市")
        self.assertContains(res, "最大 50万円")
        toggle(self.hakodate)
        self.assertEqual(self.client.session["compare_codes"], ["02201"])
        with self.settings(COMPARE_LIMIT=1):
            res = self.client.post(reverse("places:compare_toggle", args=["01100"]), follow=True)
            self.assertContains(res, "1件まで")
        self.assertEqual(self.client.session["compare_codes"], ["02201"])

    def _close_hakodate_program(self):
        self.muni_prog.closed_on = dt.date(2026, 12, 27)
        self.muni_prog.max_amount_yen = 900000
        self.muni_prog.save()

    def test_closed_program_is_marked_and_not_counted(self):
        self._close_hakodate_program()
        res = self.client.get(self.hakodate.get_absolute_url())
        self.assertContains(res, "使える可能性のある制度 <strong>2</strong>件")
        self.assertContains(res, "ほかに受付終了 1件")
        self.assertContains(res, '<span class="closed-mark">受付終了</span>', count=1)
        body = res.content.decode()
        self.assertLess(body.index("道の住宅補助"), body.index("受付が終わった制度"))
        self.assertLess(body.index("受付が終わった制度"), body.index("函館の子育て支援"))
        # 受付終了が無い自治体には何も出さない
        self.assertNotContains(self.client.get(self.sapporo.get_absolute_url()), "受付終了")

        res = self.client.get(reverse("places:program_search"))
        self.assertContains(res, "<strong>2</strong>件の制度")
        self.assertContains(res, "ほかに受付終了 1件")
        self.assertEqual([p.closed_on is not None for p in res.context["page"]], [False, False, True])
        # 対象で絞っても重複せず、受付終了だけのときは 0 件になる
        self.muni_prog.targets.add(self.kids)
        res = self.client.get(reverse("places:program_search"), {"target": "with-children"})
        self.assertEqual([p.title for p in res.context["page"]], ["国の移住支援金", "函館の子育て支援"])
        res = self.client.get(reverse("places:program_search"), {"q": "函館"})
        self.assertContains(res, "<strong>0</strong>件の制度")
        self.assertContains(res, "函館の子育て支援")

        self.assertContains(self.client.get("/pref/hokkaido/"), "独自制度は受付終了", count=1)
        self.assertNotContains(self.client.get(reverse("places:municipality_list")), "独自制度 1")
        home = self.client.get(reverse("places:home"))
        self.assertEqual(home.context["program_count"], 2)
        self.assertNotContains(home, "函館の子育て支援")

    def test_closed_program_in_map_and_compare(self):
        self._close_hakodate_program()
        self.hakodate.lat, self.hakodate.lng = 41.77, 140.73
        self.hakodate.save()
        item = self.client.get(reverse("places:map_points")).json()["items"][0]
        self.assertEqual((item["count"], item["local"], item["max"]), (1, 0, 500000))
        self.client.post(reverse("places:compare_toggle", args=["01202"]))
        res = self.client.get(reverse("places:compare"))
        self.assertContains(res, "受付終了 1件", count=1)
        self.assertNotContains(res, "90万円")

    def test_search_form_folds_after_search(self):
        url = reverse("places:program_search")
        for query in ({}, {"utm_source": "x"}):
            self.assertNotContains(self.client.get(url, query), "is-folded")
        res = self.client.get(url, {"pref": "01", "category": "housing", "target": "", "q": "空き家"})
        self.assertContains(res, "is-folded")
        self.assertContains(res, "<span>北海道・住まい・「空き家」</span>")
        res = self.client.get(url, {"pref": "", "category": "", "target": "", "q": ""})
        self.assertContains(res, "条件なし（すべての制度）")

    def test_map_page_and_points(self):
        self.hakodate.lat, self.hakodate.lng = 41.77, 140.73
        self.hakodate.save()
        self.aomori_city.lat, self.aomori_city.lng = 40.82, 140.74
        self.aomori_city.save()
        self.assertEqual(self.client.get(reverse("places:map")).status_code, 200)
        items = {d["code"]: d for d in self.client.get(reverse("places:map_points")).json()["items"]}
        # 座標の無い札幌は出さない
        self.assertEqual(set(items), {"01202", "02201"})
        # 函館: 市の制度1 + 道の制度1。国の制度は数えない
        self.assertEqual(items["01202"]["count"], 2)
        self.assertEqual(items["01202"]["local"], 1)
        self.assertEqual(items["01202"]["max"], 500000)
        self.assertEqual(items["02201"]["count"], 0)
        aura_link = self.client.get(reverse("places:map_points")).json()["aura_link"]
        self.assertIn("utm_content=map_popup", aura_link)
        self.assertIn("lang=ja", aura_link)
        # 同じ自治体に分類の違う制度が2つあっても1行にまとまる
        SupportProgram.objects.create(scope="municipality", municipality=self.hakodate, category="housing",
                                      title="函館の住宅補助", summary="x", max_amount_yen=800000,
                                      source_url="https://example.com/m2")
        items = {d["code"]: d for d in self.client.get(reverse("places:map_points")).json()["items"]}
        self.assertEqual(items["01202"]["count"], 3)
        self.assertEqual(items["01202"]["max"], 800000)
        filtered = {d["code"]: d for d in self.client.get(reverse("places:map_points"), {"category": "childcare"}).json()["items"]}
        self.assertEqual(filtered["01202"]["count"], 1)
        self.assertIsNone(filtered["01202"]["max"])

    def test_compare_toggle_requires_post_and_safe_next(self):
        url = reverse("places:compare_toggle", args=["01100"])
        self.assertEqual(self.client.get(url).status_code, 405)
        res = self.client.post(url, {"next": "//evil.example.com/"})
        self.assertEqual(res["Location"], reverse("places:compare"))


class MapDotsTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_dots_follow_program_counts(self):
        pref = Prefecture.objects.create(code="20", name="長野県")
        muni = Municipality.objects.create(code="20202", prefecture=pref, name="長野県松本市", short_name="松本市", lat=36.238, lng=137.972)
        none, one = (f'<path stroke="{color}" stroke-width="{size}" d="M267 360h0"' for _, color, size in dots.LEVELS[:2])
        url = reverse("places:map_dots")
        self.assertContains(self.client.get(reverse("places:home")), f'src="{url}"')
        res = self.client.get(url)
        self.assertEqual(res["Content-Type"], "image/svg+xml")
        self.assertContains(res, none)
        SupportProgram.objects.create(scope="municipality", municipality=muni, prefecture=pref, category="housing",
                                      title="制度", summary="x", source_url="https://example.com/a")
        self.assertContains(self.client.get(url), none)  # しばらくは描いたものを使い回す
        cache.clear()
        self.assertContains(self.client.get(url), one)

    def test_islands(self):
        svg = dots.draw([(26.212, 127.679, 6), (27.094, 142.192, 6)])
        self.assertEqual(svg.count("h0"), 1)  # 那覇は左上の枠の中、小笠原は図の外
        self.assertIn("M160 144h0", svg)


class AuraTests(SimpleTestCase):
    def test_parse_area_page(self):
        card = ('<a class="ev-related-card aura-pillar__card"\n href="{}" data-nav="pillar"><div>'
                '<div class="ev-related-card-date">{}</div><div class="ev-related-card-title">{}</div></div></a>')
        page = ('<div class="detail-story-prose" lang="ja">\n<p>港の町です。坂もあります。</p><p>次の段落。</p></div>'
                + card.format("/aji/ika/", "魚介", "イカ &amp; 丼") + card.format("/aji/ramen/", "2.5 km", "塩ラーメン")
                + card.format("/aji/third/", "3.0 km", "3つめ") + card.format("/islands/x/", "", "対象外"))
        self.assertEqual(parse(page), {"lead": "港の町です。", "near": [
            {"path": "/aji/ika/", "title": "イカ & 丼"}, {"path": "/aji/ramen/", "title": "塩ラーメン", "km": 2.5}]})
        self.assertEqual(parse("<html></html>"), {"lead": "", "near": []})

    def test_bundled_teasers(self):
        slugs = json.loads((settings.BASE_DIR / "data" / "aura_slugs_v1.json").read_text(encoding="utf-8"))["slugs"]
        self.assertEqual(set(aura.teaser_data()), set(slugs))
        for code, t in aura.teaser_data().items():
            self.assertLessEqual(len(t["lead"]), 200, code)
            for item in t["near"]:
                self.assertRegex(item["path"], r"^/(aji|machi|events|onsen)/[^/]+/$")

    def test_pick_of_day_changes_daily(self):
        codes = list(aura.teaser_data())[:100]
        day = dt.date(2026, 12, 22)
        first = aura.pick_of_day(codes, today=day)
        self.assertEqual(len(set(first)), 3)
        self.assertEqual(first, aura.pick_of_day(codes, today=day))
        self.assertNotEqual(first, aura.pick_of_day(codes, today=day + dt.timedelta(days=1)))


class FilterTests(TestCase):
    def test_man_yen(self):
        from places.templatetags.ijuu import man_yen
        self.assertEqual(man_yen(1000000), "100万円")
        self.assertEqual(man_yen(150000), "15万円")
        self.assertEqual(man_yen(15000), "1.5万円")
        self.assertEqual(man_yen(9800), "9,800円")
        self.assertEqual(man_yen(None), "")


class SeoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.nagano = Prefecture.objects.create(code="20", name="長野県")
        cls.matsumoto = Municipality.objects.create(
            code="20202", prefecture=cls.nagano, name="長野県松本市", short_name="松本市")
        cls.ueda = Municipality.objects.create(code="20203", prefecture=cls.nagano, name="長野県上田市", short_name="上田市")
        for title, category, amount in (("移住支援金", "moving", 1000000), ("改修補助", "housing", 500000)):
            SupportProgram.objects.create(
                scope="municipality", prefecture=cls.nagano, municipality=cls.matsumoto, category=category,
                title=title, summary="x", max_amount_yen=amount, source_url="https://example.com")

    def test_every_prefecture_has_a_slug(self):
        self.assertEqual(set(PREF_SLUGS), {code for code, _ in PREFECTURES})
        self.assertEqual(len(set(PREF_SLUGS.values())), 47)

    def test_prefecture_page(self):
        res = self.client.get("/pref/nagano/")
        self.assertContains(res, "<title>長野県の移住支援金・補助金を市区町村別に比較")
        self.assertContains(res, "独自制度 2件・最大 100万円")
        self.assertContains(res, self.ueda.get_absolute_url())
        self.assertEqual(self.client.get("/pref/nowhere/").status_code, 404)

    def test_municipality_title_and_description_follow_data(self):
        res = self.client.get(self.matsumoto.get_absolute_url())
        self.assertContains(res, "<title>長野県松本市の移住支援金・補助金｜")
        self.assertContains(res, "移住支援制度2件（移住支援金1件、住まい1件）を出典つきで掲載。移住支援金は最大100万円。")
        self.assertContains(res, '"@type": "BreadcrumbList"')
        # 独自の制度が無い自治体で、移住支援金があるように見せない
        self.assertContains(self.client.get(self.ueda.get_absolute_url()), "<title>長野県上田市の移住支援｜")

    def test_link_card_image(self):
        """X などにURLを貼ったときの大きな画像。追跡用の文字が付いたURLでも同じ。"""
        res = self.client.get("/", {"from": "x"})
        self.assertContains(res, '<meta name="twitter:card" content="summary_large_image">')
        self.assertContains(res, '<meta property="og:image" content="http://testserver/static/img/og.png">')
        self.assertContains(res, '<meta property="og:image:width" content="1200">')

    def test_canonical_drops_tracking_and_filters_are_noindex(self):
        res = self.client.get(self.matsumoto.get_absolute_url() + "?utm_source=x")
        self.assertContains(res, '<link rel="canonical" href="http://testserver/municipalities/20202/">')
        self.assertContains(self.client.get("/programs/?page=2"), 'href="http://testserver/programs/?page=2"')
        for url in ("/programs/?pref=20", "/municipalities/?q=松本", "/compare/"):
            with self.subTest(url=url):
                res = self.client.get(url)
                self.assertContains(res, 'content="noindex,follow"')
                self.assertNotContains(res, 'rel="canonical"')

    def test_robots_and_sitemap(self):
        self.assertContains(self.client.get("/robots.txt"), "Sitemap: http://testserver/sitemap.xml")
        res = self.client.get("/sitemap.xml")
        self.assertContains(res, "<loc>http://testserver/pref/nagano/</loc>")
        self.assertContains(res, "<loc>http://testserver/municipalities/20202/</loc>")
        self.assertNotContains(res, "/municipalities/20203/")

    @override_settings(SITE_URL="https://iju.aurapoetry.com", ALLOWED_HOSTS=["*"])
    def test_site_url_redirects_other_hosts(self):
        old, new = "aura-iju-05acc666c4b3.herokuapp.com", "iju.aurapoetry.com"
        res = self.client.get("/pref/nagano/?a=1", HTTP_HOST=old)
        self.assertRedirects(res, f"https://{new}/pref/nagano/?a=1", status_code=301, fetch_redirect_response=False)
        res = self.client.get("/pref/nagano/", HTTP_HOST=new)
        self.assertContains(res, f'<link rel="canonical" href="https://{new}/pref/nagano/">')
        self.assertContains(self.client.get("/robots.txt", HTTP_HOST=new), f"Sitemap: https://{new}/sitemap.xml")
        self.assertEqual(self.client.post("/api/hit/", HTTP_HOST=old).status_code, 204)


class StatsTests(TestCase):
    UA = "Mozilla/5.0 (Macintosh) Safari/605"

    @classmethod
    def setUpTestData(cls):
        pref = Prefecture.objects.create(code="20", name="長野県")
        Municipality.objects.create(code="20202", prefecture=pref, name="長野県松本市", short_name="松本市")
        cls.staff = get_user_model().objects.create_superuser("staff", password="x")

    def hit(self, path="/municipalities/20202/", kind="view", ref="", ua=UA):
        return self.client.post("/api/hit/", {"path": path, "kind": kind, "ref": ref}, HTTP_USER_AGENT=ua)

    def test_hit_counts_by_day_page_and_source(self):
        self.hit(ref="https://www.google.com")
        self.hit(ref="https://www.google.com")
        self.hit(ref="http://testserver")
        self.hit(kind="aura")
        rows = set(PageHit.objects.values_list("kind", "path", "source", "count"))
        path = "/municipalities/20202/"
        self.assertEqual(rows, {("view", path, "search", 2), ("view", path, "internal", 1), ("aura", path, "direct", 1)})

    def test_hit_ignores_bots_and_unknown_pages(self):
        self.hit(ua="Mozilla/5.0 (compatible; Googlebot/2.1)")
        for path in ("/municipalities/99999/", "/pref/nowhere/", "/nope/", "/admin/", "/robots.txt", ""):
            self.hit(path=path)
        self.hit(kind="x")
        self.assertFalse(PageHit.objects.exists())
        self.assertEqual(self.client.get("/api/hit/").status_code, 405)

    def test_classify_source(self):
        for ref, expected in (
            ("", "direct"), ("https://search.yahoo.co.jp", "search"), ("https://www.google.co.jp", "search"),
            ("https://aurapoetry.com", "aura"), ("https://example.com", "other"), ("https://notgoogle.com", "other"),
            ("https://iju.aurapoetry.com", "internal"), ("http://[bad", "direct"),
        ):
            with self.subTest(ref=ref):
                self.assertEqual(classify_source(ref, "iju.aurapoetry.com"), expected)

    def test_stats_page_is_staff_only_and_compares(self):
        self.assertEqual(self.client.get("/admin/stats/").status_code, 302)
        self.client.force_login(self.staff)
        self.assertContains(self.client.get("/admin/stats/"), "まだ記録がありません")
        today = timezone.localdate()
        for ago in range(1, 21):
            PageHit.objects.create(date=today - dt.timedelta(days=ago), kind="view", path="/", source="search",
                                   count=30 if ago < 10 else 10)
        SiteEvent.objects.create(date=today - dt.timedelta(days=10), label="ドメインを変更")
        res = self.client.get("/admin/stats/")
        self.assertEqual(res.context["tiles"][0]["periods"][0], {"days": 7, "now": 210, "before": 110, "change": 91})
        self.assertIsNone(res.context["tiles"][0]["periods"][1]["before"])  # 計測前にかかるので比べない
        self.assertEqual(res.context["effects"][0]["views"], {"before": 10, "after": 30, "change": 200})


class CoverageTests(SimpleTestCase):
    def test_coverage_matches_programs(self):
        data = Path(settings.BASE_DIR) / "data"
        rows = json.loads((data / "coverage_v1.json").read_text(encoding="utf-8"))["results"]
        points = json.loads((data / "municipalities_v1.json").read_text(encoding="utf-8"))["points"]
        programs = json.loads((data / "programs_v1.json").read_text(encoding="utf-8"))["programs"]
        have = {p["municipality"] for p in programs if p["scope"] == "municipality"}
        codes = [r["code"] for r in rows]
        self.assertEqual(len(codes), len(set(codes)))
        for r in rows:
            self.assertIn(r["code"], points)
            self.assertIn(r["result"], ("found", "none", "unreadable"))
            dt.date.fromisoformat(r["checked_on"])
            if r["result"] == "found":
                self.assertIn(r["code"], have)
