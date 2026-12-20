"""自治体の移住関連リンクを JSON から取り込む（市区町村コードで更新）。

  python manage.py load_municipality_links              # data/municipality_links_v1.json
  python manage.py load_municipality_links --dry-run

JSON に書いたキーだけを上書きする。書いていないキー（管理画面で入れた値）は触らない。
"""
import json
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import URLValidator
from django.db import transaction

from places.models import Municipality

DEFAULT_PATH = Path(settings.BASE_DIR) / "data" / "municipality_links_v1.json"
URL_FIELDS = ("official_ijuu_url", "consultation_url", "akiya_bank_url", "trial_stay_url")
ALLOWED = set(URL_FIELDS) | {"code", "verified_on", "source"}  # source: そのURLを載せていた公式一覧


class Command(BaseCommand):
    help = "自治体の移住関連リンクを JSON から取り込む"

    def add_arguments(self, parser):
        parser.add_argument("--path", default=str(DEFAULT_PATH))
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, path, dry_run, **opts):
        rows = json.loads(Path(path).read_text(encoding="utf-8")).get("links", [])
        validate = URLValidator(schemes=["https", "http"])
        codes = set(Municipality.objects.values_list("code", flat=True))
        errors = []
        for i, r in enumerate(rows):
            if r.get("code") not in codes:
                errors.append(f"#{i}: 市区町村 {r.get('code')} が無い（先に import_municipalities）")
            unknown = set(r) - ALLOWED
            if unknown:
                errors.append(f"#{i} {r.get('code')}: 未知のキー {sorted(unknown)}")
            for f in URL_FIELDS:
                if f in r:
                    try:
                        validate(r[f])
                    except ValidationError:
                        errors.append(f"#{i} {r.get('code')}: {f} がURLでない {r[f]!r}")
        if errors:
            raise CommandError("\n".join(errors))

        self.stdout.write(f"リンク {len(rows)} 自治体")
        if dry_run:
            self.stdout.write("dry-run: 書き込みなし")
            return
        with transaction.atomic():
            for r in rows:
                Municipality.objects.filter(code=r["code"]).update(**{f: r[f] for f in URL_FIELDS if f in r})
        self.stdout.write(self.style.SUCCESS("取り込み完了"))
