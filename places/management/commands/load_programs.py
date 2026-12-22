"""支援制度と対象タグを JSON から取り込む（key で upsert）。

  python manage.py load_programs              # data/programs_v1.json
  python manage.py load_programs --dry-run

市区町村の制度は "municipality": "<5桁コード>"、県の制度は "prefecture": "<2桁コード>" を書く。
先に import_municipalities を流しておくこと。
"""
import datetime as dt
import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from places.models import Municipality, Prefecture, SupportProgram, Target

DEFAULT_PATH = Path(settings.BASE_DIR) / "data" / "programs_v1.json"
REQUIRED = ("key", "scope", "category", "title", "summary", "source_url")


class Command(BaseCommand):
    help = "支援制度を JSON から取り込む"

    def add_arguments(self, parser):
        parser.add_argument("--path", default=str(DEFAULT_PATH))
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, path, dry_run, **opts):
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        targets = payload.get("targets", [])
        programs = payload.get("programs", [])

        scopes = set(SupportProgram.Scope.values)
        categories = set(SupportProgram.Category.values)
        target_slugs = {t["slug"] for t in targets} | set(Target.objects.values_list("slug", flat=True))
        errors = []
        for i, p in enumerate(programs):
            missing = [f for f in REQUIRED if not p.get(f)]
            if missing:
                errors.append(f"#{i} {p.get('key')}: 必須項目なし {missing}")
            if p.get("scope") not in scopes:
                errors.append(f"#{i} {p.get('key')}: scope が不正 {p.get('scope')}")
            if p.get("category") not in categories:
                errors.append(f"#{i} {p.get('key')}: category が不正 {p.get('category')}")
            for f in ("key", "title", "source_url"):
                limit = SupportProgram._meta.get_field(f).max_length
                if len(p.get(f) or "") > limit:
                    errors.append(f"#{i} {p.get('key')}: {f} が {limit} 文字を超える（{len(p[f])}文字）")
            unknown = set(p.get("targets", [])) - target_slugs
            if unknown:
                errors.append(f"#{i} {p.get('key')}: 未定義の対象 {sorted(unknown)}")
        if errors:
            raise CommandError("\n".join(errors))

        self.stdout.write(f"対象 {len(targets)} / 制度 {len(programs)} 件")
        if dry_run:
            self.stdout.write("dry-run: 書き込みなし")
            return

        with transaction.atomic():
            for t in targets:
                Target.objects.update_or_create(
                    slug=t["slug"], defaults={"label": t["label"], "sort_order": t.get("sort_order", 0)}
                )
            for p in programs:
                pref = muni = None
                if p["scope"] == "prefecture":
                    pref = Prefecture.objects.filter(code=p.get("prefecture")).first()
                    if not pref:
                        raise CommandError(f"{p['key']}: 都道府県 {p.get('prefecture')} が無い")
                elif p["scope"] == "municipality":
                    muni = Municipality.objects.filter(code=p.get("municipality")).first()
                    if not muni:
                        raise CommandError(f"{p['key']}: 市区町村 {p.get('municipality')} が無い（先に import_municipalities）")
                    pref = muni.prefecture
                obj, _ = SupportProgram.objects.update_or_create(
                    key=p["key"],
                    defaults={
                        "scope": p["scope"],
                        "prefecture": pref,
                        "municipality": muni,
                        "category": p["category"],
                        "title": p["title"],
                        "summary": p["summary"],
                        "max_amount_yen": p.get("max_amount_yen"),
                        "source_url": p["source_url"],
                        "verified_on": dt.date.fromisoformat(p["verified_on"]) if p.get("verified_on") else None,
                        "valid_until": dt.date.fromisoformat(p["valid_until"]) if p.get("valid_until") else None,
                        "is_published": p.get("is_published", True),
                    },
                )
                obj.targets.set(Target.objects.filter(slug__in=p.get("targets", [])))
        self.stdout.write(self.style.SUCCESS("取り込み完了"))
