"""市区町村マスタを取り込む。何度流しても同じ結果になる（upsert）。

  python manage.py import_municipalities            # data/municipalities_v1.json
  python manage.py import_municipalities --dry-run  # 件数だけ見る

データは AURA の muni_point_v2（Wikidata P625、境界外は国土数値情報 N03 の重心）を複製したもの。
自治体の移住ページ等の URL は管理画面で入れるので、ここでは上書きしない。
"""
import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from places.models import Municipality, Prefecture
from places.prefectures import PREFECTURES

DEFAULT_PATH = Path(settings.BASE_DIR) / "data" / "municipalities_v1.json"
AURA_SLUGS_PATH = Path(settings.BASE_DIR) / "data" / "aura_slugs_v1.json"
OFFICIAL_SITES_PATH = Path(settings.BASE_DIR) / "data" / "official_sites_v1.json"


class Command(BaseCommand):
    help = "都道府県と市区町村を JSON から取り込む"

    def add_arguments(self, parser):
        parser.add_argument("--path", default=str(DEFAULT_PATH))
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, path, dry_run, **opts):
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        points = payload.get("points")
        if not isinstance(points, dict) or not points:
            raise CommandError(f"{path} に points がありません")

        pref_names = dict(PREFECTURES)
        bad = [c for c in points if len(c) != 5 or c[:2] not in pref_names]
        if bad:
            raise CommandError(f"不正なコード {len(bad)} 件: {bad[:5]}")

        aura_slugs = {}
        if AURA_SLUGS_PATH.exists():
            aura_slugs = json.loads(AURA_SLUGS_PATH.read_text(encoding="utf-8")).get("slugs", {})
            unknown = set(aura_slugs) - set(points)
            if unknown:
                raise CommandError(f"AURA slug に未知のコード {len(unknown)} 件: {sorted(unknown)[:5]}")

        official_sites = {}
        if OFFICIAL_SITES_PATH.exists():
            official_sites = json.loads(OFFICIAL_SITES_PATH.read_text(encoding="utf-8")).get("sites", {})

        self.stdout.write(f"都道府県 {len(PREFECTURES)} / 市区町村 {len(points)} 件")
        self.stdout.write(f"AURA へのリンク {len(aura_slugs)} 件")
        self.stdout.write(f"公式サイト {len(official_sites)} 件")
        if dry_run:
            self.stdout.write("dry-run: 書き込みなし")
            return

        created = updated = 0
        with transaction.atomic():
            prefs = {}
            for code, name in PREFECTURES:
                prefs[code], _ = Prefecture.objects.update_or_create(code=code, defaults={"name": name})
            for code, p in sorted(points.items()):
                _, was_created = Municipality.objects.update_or_create(
                    code=code,
                    defaults={
                        "prefecture": prefs[code[:2]],
                        "name": p["name"],
                        "short_name": p.get("short") or p["name"],
                        "lat": p.get("lat"),
                        "lng": p.get("lng"),
                        "point_source": p.get("src", ""),
                        "aura_slug": aura_slugs.get(code, ""),
                        "official_site_url": official_sites.get(code, ""),
                    },
                )
                created += was_created
                updated += not was_created
        self.stdout.write(self.style.SUCCESS(f"新規 {created} / 更新 {updated}"))
