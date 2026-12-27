"""閲覧数の記録と、変化を見るための集計ページ（/admin/stats/、管理者だけ）。

ブラウザの static/js/hit.js が、ページを開いたときと AURA へのリンクを押したときに知らせてくる。
日付・ページ・どこから来たかごとの回数だけを足し、IP アドレスや Cookie は保存しない。
"""
import datetime as dt
import re
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib import admin
from django.contrib.admin.views.decorators import staff_member_required
from django.db.models import F, Min, Sum
from django.http import HttpResponse
from django.shortcuts import render
from django.urls import Resolver404, resolve
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .models import Municipality, PageHit, Prefecture, SiteEvent
from .prefectures import PREF_CODES

BOT_RE = re.compile(r"bot|crawl|spider|slurp|headless|lighthouse|preview|python|curl", re.I)
SEARCH_RE = re.compile(r"(^|\.)(google|bing|yahoo|duckduckgo|ecosia|baidu|yandex|naver)\.[a-z.]+$")
PAGES = {
    "home": "トップ", "municipality_list": "自治体一覧", "program_search": "支援制度を探す",
    "compare": "比較", "map": "地図", "business": "法人向け", "business_compare": "法人向けの比較",
}
CHART_DAYS = 90
COMPARE_DAYS = 14


def _known_path(path):
    """このサイトの実在するページだけを数える（でたらめなパスで表を膨らませない）。"""
    try:
        match = resolve(path)
    except Resolver404:
        return False
    if match.url_name == "municipality_detail":
        return Municipality.objects.filter(code=match.kwargs["code"]).exists()
    if match.url_name == "prefecture_detail":
        return match.kwargs["slug"] in PREF_CODES
    return match.namespace == "places" and match.url_name in PAGES


def classify_source(referrer, own_host):
    try:
        host = (urlsplit(referrer).hostname or "").lower()
    except ValueError:
        host = ""
    aura_host = urlsplit(settings.AURA_BASE_URL).hostname
    if not host:
        return PageHit.Source.DIRECT
    if host in (own_host, urlsplit(settings.SITE_URL).hostname):
        return PageHit.Source.INTERNAL
    if host in (aura_host, f"www.{aura_host}"):
        return PageHit.Source.AURA
    return PageHit.Source.SEARCH if SEARCH_RE.search(host) else PageHit.Source.OTHER


@csrf_exempt
@require_POST
def hit(request):
    done = HttpResponse(status=204)
    kind, path = request.POST.get("kind", ""), request.POST.get("path", "")
    if kind not in PageHit.Kind.values or BOT_RE.search(request.headers.get("User-Agent", "")):
        return done
    if not _known_path(path):
        return done
    own_host = request.get_host().split(":")[0].lower()
    row, _ = PageHit.objects.get_or_create(
        date=timezone.localdate(), kind=kind, path=path,
        source=classify_source(request.POST.get("ref", ""), own_host),
    )
    PageHit.objects.filter(pk=row.pk).update(count=F("count") + 1)
    return done


def _total(rows, start, end):
    return sum(n for d, n in rows.items() if start <= d <= end)


def _change(now, before):
    return round((now - before) * 100 / before) if before else None


def _daily(**filters):
    return dict(PageHit.objects.filter(**filters).order_by().values_list("date").annotate(n=Sum("count")))


def _page_names(paths):
    munis = dict(Municipality.objects.values_list("code", "name"))
    prefs = dict(Prefecture.objects.values_list("code", "name"))
    names = {}
    for path in paths:
        match = resolve(path)
        if match.url_name == "municipality_detail":
            names[path] = munis.get(match.kwargs["code"], path)
        elif match.url_name == "prefecture_detail":
            names[path] = prefs.get(PREF_CODES[match.kwargs["slug"]], path)
        else:
            names[path] = PAGES.get(match.url_name, path)
    return names


@staff_member_required
def stats_view(request):
    today = timezone.localdate()
    yesterday = today - dt.timedelta(days=1)  # 今日は途中なので、比較には昨日までを使う
    views = _daily(kind="view")
    search = _daily(kind="view", source="search")
    clicks = _daily(kind="aura")
    first = PageHit.objects.aggregate(d=Min("date"))["d"]

    def period(rows, days):
        """直近 days 日と、その前の同じ日数。計測前の日にかかるときは比べない。"""
        start = yesterday - dt.timedelta(days=days - 1)
        prev_start = start - dt.timedelta(days=days)
        now = _total(rows, start, yesterday)
        comparable = bool(first and first <= prev_start)
        before = _total(rows, prev_start, start - dt.timedelta(days=1)) if comparable else None
        return {"days": days, "now": now, "before": before, "change": _change(now, before)}

    tiles = [
        {"label": label, "periods": [period(rows, 7), period(rows, 28)]}
        for label, rows in (("閲覧数（PV）", views), ("検索から来た数", search), ("AURAへのクリック", clicks))
    ]

    # グラフ（幅 900 × 高さ 200 の座標で描く）
    start = max(first or today, today - dt.timedelta(days=CHART_DAYS - 1))
    start = min(start, today - dt.timedelta(days=27))
    days = [start + dt.timedelta(days=i) for i in range((today - start).days + 1)]
    top = max([views.get(d, 0) for d in days] + [4])
    slot = 900 / len(days)
    events = list(SiteEvent.objects.all()[:20])
    event_days = {}
    for e in events:
        event_days.setdefault(e.date, []).append(e.label)
    bars = [
        {"date": d, "n": views.get(d, 0), "x": round(i * slot, 2), "w": round(max(slot - 2, 1), 2),
         "h": round(views.get(d, 0) * 180 / top, 2), "y": round(200 - views.get(d, 0) * 180 / top, 2),
         "slot": round(slot, 2), "mid": round(i * slot + slot / 2, 2), "events": "、".join(event_days.get(d, []))}
        for i, d in enumerate(days)
    ]

    # 施策の前後（当日は含めず、前後の同じ日数の1日平均を比べる）
    effects = []
    for e in events:
        n = min(COMPARE_DAYS, (yesterday - e.date).days, (e.date - first).days if first else 0)
        row = {"event": e, "days": max(n, 0)}
        if n >= 3:
            span = dt.timedelta(days=n)
            one = dt.timedelta(days=1)
            for key, rows in (("views", views), ("search", search)):
                before = _total(rows, e.date - span, e.date - one)
                after = _total(rows, e.date + one, e.date + span)
                row[key] = {"before": before / n, "after": after / n, "change": _change(after, before)}
        effects.append(row)

    since = yesterday - dt.timedelta(days=27)
    recent = PageHit.objects.filter(date__gte=since, date__lte=today).order_by()
    labels = dict(PageHit.Source.choices)
    sources = [
        {"label": labels[r["source"]], "n": r["n"]}
        for r in recent.filter(kind="view").values("source").annotate(n=Sum("count")).order_by("-n")
    ]
    pages = list(recent.filter(kind="view").values("path").annotate(n=Sum("count")).order_by("-n", "path")[:20])
    from_search = dict(recent.filter(kind="view", source="search").values_list("path").annotate(n=Sum("count")))
    names = _page_names([p["path"] for p in pages])
    for p in pages:
        p["name"], p["search"] = names[p["path"]], from_search.get(p["path"], 0)

    return render(request, "places/stats.html", {
        **admin.site.each_context(request), "title": "閲覧数の変化", "first": first, "tiles": tiles, "bars": bars, "top": top,
        "effects": effects, "sources": sources, "pages": pages,
    })
