from collections import OrderedDict

from django.conf import settings
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .models import Municipality, Prefecture, SupportProgram, Target

COMPARE_KEY = "compare_codes"


def _compare_codes(request):
    return list(request.session.get(COMPARE_KEY, []))


def home(request):
    return render(
        request,
        "places/home.html",
        {
            "prefectures": Prefecture.objects.all(),
            "categories": SupportProgram.Category.choices,
            "targets": Target.objects.all(),
            "municipality_count": Municipality.objects.count(),
            "program_count": SupportProgram.objects.published().count(),
            "recent_programs": SupportProgram.objects.published()
            .select_related("prefecture", "municipality")
            .order_by("-updated_at")[:6],
        },
    )


def municipality_list(request):
    qs = Municipality.objects.select_related("prefecture").annotate(
        program_count=Count("programs", filter=Q(programs__is_published=True))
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
        {"page": page, "prefectures": Prefecture.objects.all(), "pref": pref, "q": q},
    )


def municipality_detail(request, code):
    muni = get_object_or_404(Municipality.objects.select_related("prefecture"), code=code)
    grouped = OrderedDict((label, []) for _, label in SupportProgram.Category.choices)
    for p in muni.applicable_programs().select_related("prefecture", "municipality"):
        grouped[p.get_category_display()].append(p)
    return render(
        request,
        "places/municipality_detail.html",
        {
            "muni": muni,
            "grouped": [(k, v) for k, v in grouped.items() if v],
            "in_compare": muni.code in _compare_codes(request),
        },
    )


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
    page = Paginator(qs.distinct(), 30).get_page(request.GET.get("page"))
    return render(
        request,
        "places/program_search.html",
        {
            "page": page,
            "prefectures": Prefecture.objects.all(),
            "categories": SupportProgram.Category.choices,
            "targets": Target.objects.all(),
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
            amounts = [p.max_amount_yen for p in progs if p.max_amount_yen]
            cells.append({"count": len(progs), "max_amount": max(amounts) if amounts else None})
        rows.append({"label": label, "cells": cells})
    return render(request, "places/compare.html", {"munis": ordered, "rows": rows})
