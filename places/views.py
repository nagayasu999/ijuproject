from collections import OrderedDict

from django.conf import settings
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Max, Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import aura, seo
from .models import Municipality, Prefecture, SupportProgram, Target
from .prefectures import PREF_CODES, REGIONS

COMPARE_KEY = "compare_codes"

# 市区町村に付く制度のうち、件数に数えるもの（SupportProgram.objects.not_closed() と同じ条件）
COUNTED = Q(programs__is_published=True, programs__closed_on__isnull=True)
CLOSED = Q(programs__is_published=True, programs__closed_on__isnull=False)


def _compare_codes(request):
    return list(request.session.get(COMPARE_KEY, []))


def _pref_aura_path(pref_code):
    """AURA の都道府県ページ。県の slug は自治体の slug から取る。"""
    slug = Municipality.objects.filter(prefecture__code=pref_code).exclude(aura_slug="").values_list("aura_slug", flat=True).first()
    pref = aura.pref_slug(slug or "")
    return f"/pref/{pref}/" if pref else ""


def _towns_of_day():
    """トップで紹介する町。独自の制度があり、AURA に物語がある自治体から日替わりで選ぶ。"""
    codes = (
        SupportProgram.objects.not_closed()
        .filter(scope=SupportProgram.Scope.MUNICIPALITY)
        .exclude(municipality__aura_slug="")
        .order_by().values_list("municipality__code", flat=True).distinct()
    )
    picked = aura.pick_of_day(codes, today=timezone.localdate())
    return Municipality.objects.filter(code__in=picked).select_related("prefecture").annotate(
        program_count=Count("programs", filter=COUNTED)
    ).order_by("code")


def home(request):
    prefectures = list(Prefecture.objects.order_by("code"))
    counts = dict(
        SupportProgram.objects.not_closed().order_by().values_list("category").annotate(n=Count("id"))
    )
    return render(
        request,
        "places/home.html",
        {
            "prefectures": prefectures,
            "regions": [(name, [p for p in prefectures if first <= p.code <= last]) for name, first, last in REGIONS],
            "categories": SupportProgram.Category.choices,
            "category_counts": [(v, label, counts.get(v, 0)) for v, label in SupportProgram.Category.choices],
            "targets": Target.objects.all(),
            "municipality_count": Municipality.objects.count(),
            "program_count": sum(counts.values()),
            "recent_programs": SupportProgram.objects.not_closed()
            .select_related("prefecture", "municipality")
            .order_by("-updated_at")[:3],
            "towns_of_day": _towns_of_day(),
            "website_ld": seo.website(request),
        },
    )


def municipality_list(request):
    qs = Municipality.objects.select_related("prefecture").annotate(
        program_count=Count("programs", filter=COUNTED)
    ).order_by("code")
    pref = request.GET.get("pref", "")
    q = request.GET.get("q", "").strip()
    if pref:
        qs = qs.filter(prefecture__code=pref)
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(short_name__icontains=q))
    page = Paginator(qs, 60).get_page(request.GET.get("page"))
    return render(
        request,
        "places/municipality_list.html",
        {
            "page": page,
            "prefectures": Prefecture.objects.all(),
            "pref": pref,
            "q": q,
            "aura_pref": Prefecture.objects.filter(code=pref).first() if pref else None,
            "aura_pref_path": _pref_aura_path(pref) if pref else "",
        },
    )


def municipality_detail(request, code):
    muni = get_object_or_404(Municipality.objects.select_related("prefecture"), code=code)
    grouped = OrderedDict((label, []) for _, label in SupportProgram.Category.choices)
    programs = list(muni.applicable_programs().select_related("prefecture", "municipality"))
    active = [p for p in programs if not p.closed_on]
    for p in active:
        grouped[p.get_category_display()].append(p)
    return render(
        request,
        "places/municipality_detail.html",
        {
            "muni": muni,
            "grouped": [(k, v) for k, v in grouped.items() if v],
            "program_total": len(active),
            "closed_programs": [p for p in programs if p.closed_on],
            "in_compare": muni.code in _compare_codes(request),
            "seo_title": seo.municipality_title(muni, active),
            "seo_description": seo.municipality_description(muni, active),
            "breadcrumbs": seo.breadcrumbs(request, [
                (muni.prefecture.name, muni.prefecture.get_absolute_url()),
                (muni.short_name, muni.get_absolute_url()),
            ]),
            "aura_nearby": aura.nearby(muni.code, "detail_nearby") if muni.aura_slug else [],
        },
    )


def prefecture_detail(request, slug):
    """都道府県ページ。県内の市区町村の制度を、件数と上限額で一覧する。"""
    if slug not in PREF_CODES:
        raise Http404
    pref = get_object_or_404(Prefecture, code=PREF_CODES[slug])
    munis = list(
        Municipality.objects.filter(prefecture=pref)
        .annotate(
            program_count=Count("programs", filter=COUNTED),
            closed_count=Count("programs", filter=CLOSED),
            max_amount=Max("programs__max_amount_yen", filter=COUNTED),
        )
        .order_by("code")
    )
    counts = dict(
        SupportProgram.objects.not_closed()
        .filter(Q(prefecture=pref) | Q(municipality__prefecture=pref))
        .order_by().values_list("category").annotate(n=Count("id"))
    )
    categories = [(v, label, counts[v]) for v, label in SupportProgram.Category.choices if counts.get(v)]
    return render(
        request,
        "places/prefecture_detail.html",
        {
            "pref": pref,
            "munis": munis,
            "categories": categories,
            "program_total": sum(counts.values()),
            "seo_title": seo.prefecture_title(pref, counts),
            "seo_description": seo.prefecture_description(pref, munis, categories),
            "breadcrumbs": seo.breadcrumbs(request, [(pref.name, pref.get_absolute_url())]),
            "aura_pref": pref,
            "aura_pref_path": _pref_aura_path(pref.code),
        },
    )


def robots_txt(request):
    lines = ["User-agent: *", "Disallow: /admin/", "", f"Sitemap: {seo.origin(request)}{reverse('sitemap')}", ""]
    return HttpResponse("\n".join(lines), content_type="text/plain; charset=utf-8")


def program_search(request):
    qs = SupportProgram.objects.published().select_related("prefecture", "municipality").prefetch_related("targets")
    pref = request.GET.get("pref", "")
    category = request.GET.get("category", "")
    target = request.GET.get("target", "")
    q = request.GET.get("q", "").strip()
    if pref:
        # 国の制度はどの県でも使える可能性があるので含める
        qs = qs.filter(Q(scope=SupportProgram.Scope.NATIONAL) | Q(prefecture__code=pref))
    if category:
        qs = qs.filter(category=category)
    if target:
        qs = qs.filter(targets__slug=target)
    if q:
        qs = qs.filter(
            Q(title__icontains=q) | Q(summary__icontains=q) | Q(municipality__name__icontains=q)
        )
    qs = qs.distinct()
    page = Paginator(qs.closed_last(), 30).get_page(request.GET.get("page"))
    closed_count = qs.filter(closed_on__isnull=False).count()
    prefectures = list(Prefecture.objects.all())
    targets = list(Target.objects.all())
    conditions = [
        {p.code: p.name for p in prefectures}.get(pref),
        seo.SHORT_LABELS.get(category),
        {t.slug: t.label for t in targets}.get(target),
        f"「{q}」" if q else None,
    ]
    return render(
        request,
        "places/program_search.html",
        {
            "page": page,
            "active_count": page.paginator.count - closed_count,
            "closed_count": closed_count,
            # 検索したあとは、携帯で条件の欄をたたんで結果を先に見せる
            "searched": any(k in request.GET for k in (*seo.FILTER_PARAMS, "page")),
            "conditions": "・".join(c for c in conditions if c),
            "prefectures": prefectures,
            "categories": SupportProgram.Category.choices,
            "targets": targets,
            "aura_pref": Prefecture.objects.filter(code=pref).first() if pref else None,
            "aura_pref_path": _pref_aura_path(pref) if pref else "",
            "f": {"pref": pref, "category": category, "target": target, "q": q},
        },
    )


@require_POST
def compare_toggle(request, code):
    muni = get_object_or_404(Municipality, code=code)
    codes = _compare_codes(request)
    if code in codes:
        codes.remove(code)
        messages.info(request, f"{muni.short_name}を比較から外しました")
    elif len(codes) >= settings.COMPARE_LIMIT:
        messages.warning(request, f"比較できるのは{settings.COMPARE_LIMIT}件までです")
    else:
        codes.append(code)
        messages.success(request, f"{muni.short_name}を比較に追加しました")
    request.session[COMPARE_KEY] = codes
    nxt = request.POST.get("next", "")
    if nxt.startswith("/") and not nxt.startswith("//"):
        return redirect(nxt)
    return redirect("places:compare")


def compare(request):
    codes = _compare_codes(request)
    munis = {m.code: m for m in Municipality.objects.select_related("prefecture").filter(code__in=codes)}
    ordered = [munis[c] for c in codes if c in munis]
    categories = SupportProgram.Category.choices
    rows = []
    for value, label in categories:
        cells = []
        for m in ordered:
            progs = [p for p in m.applicable_programs() if p.category == value]
            active = [p for p in progs if not p.closed_on]
            amounts = [p.max_amount_yen for p in active if p.max_amount_yen]
            cells.append({
                "count": len(active),
                "closed": len(progs) - len(active),
                "max_amount": max(amounts) if amounts else None,
            })
        rows.append({"label": label, "cells": cells})
    return render(request, "places/compare.html", {"munis": ordered, "rows": rows})


def map_view(request):
    return render(
        request,
        "places/map.html",
        {
            "categories": SupportProgram.Category.choices,
            "targets": Target.objects.all(),
            "tile_url": settings.MAP_TILE_URL,
            "tile_attribution": settings.MAP_TILE_ATTRIBUTION,
        },
    )


def map_items(category="", target=""):
    """地図用: 全市区町村の代表点と、県・市区町村の独自制度の件数・上限額。

    国の制度はどこでも同じなので件数に入れない（地図の色が全国一律になってしまう）。
    受付が終わった制度も入れない。
    """
    qs = SupportProgram.objects.not_closed().exclude(scope=SupportProgram.Scope.NATIONAL)
    if category:
        qs = qs.filter(category=category)
    if target:
        qs = qs.filter(targets__slug=target)
    qs = qs.distinct()

    def agg(rows, key):
        return {r[key]: (r["n"], r["mx"]) for r in rows}

    by_muni = agg(
        qs.filter(scope=SupportProgram.Scope.MUNICIPALITY)
        .order_by().values("municipality_id").annotate(n=Count("id", distinct=True), mx=Max("max_amount_yen")),
        "municipality_id",
    )
    by_pref = agg(
        qs.filter(scope=SupportProgram.Scope.PREFECTURE)
        .order_by().values("prefecture_id").annotate(n=Count("id", distinct=True), mx=Max("max_amount_yen")),
        "prefecture_id",
    )
    items = []
    for m in Municipality.objects.filter(lat__isnull=False, lng__isnull=False).values(
        "id", "code", "name", "lat", "lng", "prefecture_id", "akiya_bank_url", "aura_slug"
    ):
        mn, mmx = by_muni.get(m["id"], (0, None))
        pn, pmx = by_pref.get(m["prefecture_id"], (0, None))
        amounts = [a for a in (mmx, pmx) if a]
        items.append({
            "code": m["code"],
            "name": m["name"],
            "lat": round(m["lat"], 5),
            "lng": round(m["lng"], 5),
            "count": mn + pn,
            "local": mn,
            "max": max(amounts) if amounts else None,
            "akiya": bool(m["akiya_bank_url"]),
            "aura": m["aura_slug"],
        })
    return items


def map_points(request):
    items = map_items(request.GET.get("category", ""), request.GET.get("target", ""))
    return JsonResponse({"items": items, "aura_link": aura.link("/area/SLUG/", "map_popup")}, json_dumps_params={"ensure_ascii": False})
