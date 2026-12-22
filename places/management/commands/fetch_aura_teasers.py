"""AURA の自治体ページから、書き出しの一文と近くの名物・まち・催し・温泉を取り込む。

    python manage.py fetch_aura_teasers              # 全自治体（10分ほど）
    python manage.py fetch_aura_teasers --only 20202 # 指定した市区町村だけ更新

結果は data/aura_teasers_v1.json に書く。画面はこのファイルだけを読み、閲覧時に AURA へは問い合わせない。
AURA 本番に負荷をかけないよう、同時に読むのは2ページまでにし、間をあける。
"""
import datetime as dt
import html
import json
import re
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from places.aura import KINDS, TEASERS_PATH, teaser_data

SLUGS_PATH = settings.BASE_DIR / "data" / "aura_slugs_v1.json"
PER_KIND = 2

STORY = re.compile(r'class="detail-story-prose"[^>]*>\s*<p>(.*?)</p>', re.S)
CARD = re.compile(r'<a class="[^"]*aura-pillar__card[^"]*"\s+href="(/[a-z]+/[^"/]+/)"(.*?)</a>', re.S)
TITLE = re.compile(r'class="ev-related-card-title">(.*?)</div>', re.S)
KM = re.compile(r'class="ev-related-card-date">\s*([\d.]+) km\s*</div>')


def clean(fragment):
    # ruby の読みがなは落とす
    fragment = re.sub(r"<(rt|rp)\b[^>]*>.*?</\1>", "", fragment, flags=re.S)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", fragment))).strip()


def parse(page):
    """AURA の自治体ページの HTML から {"lead": 書き出し, "near": [...]} を作る。"""
    story = STORY.search(page)
    lead = ""
    if story:
        text = clean(story.group(1))
        lead = text[: text.index("。") + 1] if "。" in text else text
    near, counts = [], {}
    for path, body in CARD.findall(page):
        kind = path.split("/")[1]
        title = TITLE.search(body)
        if kind not in KINDS or not title or counts.get(kind, 0) >= PER_KIND:
            continue
        counts[kind] = counts.get(kind, 0) + 1
        item = {"path": path, "title": clean(title.group(1))}
        km = KM.search(body)
        if km:
            item["km"] = float(km.group(1))
        near.append(item)
    return {"lead": lead, "near": near}


class Command(BaseCommand):
    help = "AURA の自治体ページから紹介用の一文と近くの見どころを取り込む"

    def add_arguments(self, parser):
        parser.add_argument("--only", nargs="+", metavar="CODE", help="市区町村コード（5桁）")
        parser.add_argument("--wait", type=float, default=0.1, help="1ページごとの間隔（秒）")

    def handle(self, *args, **opts):
        slugs = json.loads(SLUGS_PATH.read_text(encoding="utf-8"))["slugs"]
        codes = opts["only"] or sorted(slugs)
        unknown = set(codes) - set(slugs)
        if unknown:
            raise CommandError(f"AURA の slug が無いコード: {sorted(unknown)}")
        towns = dict(teaser_data())
        failed = []

        def fetch(code):
            url = f"{settings.AURA_BASE_URL.rstrip('/')}/area/{slugs[code]}/"
            time.sleep(opts["wait"])
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; teaser-fetch)"})
                with urllib.request.urlopen(req, timeout=30) as res:
                    return code, parse(res.read().decode("utf-8"))
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                self.stderr.write(f"{code} {url}: {e}")
                return code, None

        # 50件ずつ区切り、失敗が続いたら残りは読みに行かない
        with ThreadPoolExecutor(max_workers=2) as pool:
            for start in range(0, len(codes), 50):
                for code, teaser in pool.map(fetch, codes[start:start + 50]):
                    if teaser is None:
                        failed.append(code)
                    else:
                        towns[code] = teaser
                if len(failed) >= 20:
                    self.stderr.write("失敗が続くので中断します")
                    break
        rows = ",\n".join(
            f'  "{c}": {json.dumps(towns[c], ensure_ascii=False, separators=(",", ":"))}' for c in sorted(towns)
        )
        TEASERS_PATH.write_text(
            f'{{\n "fetched_on": "{dt.date.today().isoformat()}",\n "towns": {{\n{rows}\n }}\n}}\n', encoding="utf-8"
        )
        teaser_data.cache_clear()
        self.stdout.write(f"{len(towns)} 自治体を保存（失敗 {len(failed)} 件: {' '.join(failed)}）")
