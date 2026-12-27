"""法人向けの移転支援ページ。data/business/ のファイルを直接読み、個人向けの制度（DB）とは混ぜない。"""
import datetime as dt
import json
from collections import Counter
from functools import lru_cache
from urllib.parse import urlencode

from django.conf import settings
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone

from . import seo
from .models import Municipality, Prefecture
from .prefectures import PREFECTURES
from .templatetags.ijuu import oku_yen

DATA = settings.BASE_DIR / "data" / "business" / "programs_v1.json"
COMPARE_LIMIT = 3
PREF_NAMES = dict(PREFECTURES)

GOALS = [("", "すべて"), ("hq", "本社を移す"), ("office", "オフィスを置く"), ("plant", "工場・研究所も置く")]
GOAL_KINDS = {"hq": {"hq"}, "office": {"office"}, "plant": {"factory", "research"}}
KIND_LABELS = {"hq": "本社機能", "office": "オフィス", "factory": "工場・設備", "research": "研究所", "jobs": "雇用"}
FORMS = [("", "すべて"), ("subsidy", "補助金・助成金"), ("tax", "税の優遇")]
JOBS = [("", "指定しない"), *((str(n), f"{n}人") for n in (1, 2, 3, 5, 10, 20)), ("50", "50人以上")]
INVESTMENTS = [
    ("", "指定しない"), ("0", "投資しない（借りる）"), ("10000000", "1,000万円"), ("35000000", "3,500万円"),
    ("50000000", "5,000万円"), ("100000000", "1億円"), ("200000000", "2億円以上"),
]
SORTS = [("", "上限額の高い順"), ("jobs", "人数の条件が少ない順"), ("inv", "投資額の条件が少ない順"), ("area", "北から順")]
SORT_NOTES = {
    "": "「年」「初年度」とあるものは、1年分の額で並べています。上限額のない制度は最後です。",
    "area": "国の制度を先に並べています。",
}


@lru_cache(maxsize=1)
def _load():
    """本社移転とオフィスの制度。(確認が済んだ制度, 都道府県ごとの確認中の件数) を返す。"""
    rows = json.loads(DATA.read_text(encoding="utf-8"))["programs"]
    rows = [p for p in rows if {"hq", "office"} & set(p["kinds"])]
    pending = Counter((p["area"] or "")[:2] for p in rows if p["needs_check"])
    return [p for p in rows if not p["needs_check"]], pending


def _condition(text, value, sme_value, fmt, none_text):
    if text:
        return text
    if not value:
        return none_text
    return f"{fmt(value)}以上" + (f"（中小企業は{fmt(sme_value)}以上）" if sme_value else "")


def _view(p, city_names, today):
    """画面に出す形にする。読み込んだ元のデータは書き換えない。"""
    area = p["area"] or ""
    dates = {k: dt.date.fromisoformat(p[k]) if p[k] else None for k in ("verified_on", "valid_until", "closed_on")}
    owner = PREF_NAMES.get(area[:2], "国")
    return {
        **p, **dates,
        "pref": area[:2],
        "owner": city_names.get(area, owner) if len(area) > 2 else owner,
        "form_label": dict(FORMS).get(p["form"], "支援"),
        "kind_labels": [KIND_LABELS[k] for k in p["kinds"] if k in KIND_LABELS],
        "jobs_label": _condition(
            p["jobs_text"], p["min_new_jobs"], p["sme_min_new_jobs"], lambda n: f"{n}人", "人数の条件は登録なし"),
        "investment_label": _condition(
            p["investment_text"], p["min_investment_yen"], p["sme_min_investment_yen"], oku_yen, "金額の条件は登録なし"),
        "ended": bool(dates["closed_on"] or (dates["valid_until"] and dates["valid_until"] < today)),
    }


def _programs():
    confirmed, pending = _load()
    codes = {p["area"] for p in confirmed if p["scope"] == "municipality"}
    names = dict(Municipality.objects.filter(code__in=codes).values_list("code", "short_name"))
    today = timezone.localdate()
    return [_view(p, names, today) for p in confirmed], pending


def _choice(request, name, choices):
    value = request.GET.get(name, "")
    return value if value in dict(choices) else ""


def _min_jobs(p, sme):
    return (sme and p["sme_min_new_jobs"]) or p["min_new_jobs"]


def _min_investment(p, sme):
    if p["investment_optional"]:
        return None
    return (sme and p["sme_min_investment_yen"]) or p["min_investment_yen"]


def _sort_key(sort, sme):
    last = float("inf")
    return {
        "": lambda p: -(p["max_amount_yen"] or 0),
        "jobs": lambda p: _min_jobs(p, sme) or last,
        "inv": lambda p: _min_investment(p, sme) or last,
        "area": lambda p: p["area"] or "",
    }[sort]


def _pref_note(pref, programs, pending):
    if not pref:
        return ""
    name, waiting = PREF_NAMES[pref], pending[pref]
    if any(p["pref"] == pref for p in programs):
        return f"{name}には、ほかに確認中の制度が{waiting}件あります。" if waiting else ""
    if waiting:
        return f"{name}の制度はまだ載せていません。{waiting}件を確認中です。全国で使える国の制度は、下でご覧いただけます。"
    return f"{name}の本社移転・オフィスの制度は、まだ見つかっていません。全国で使える国の制度は、下でご覧いただけます。"


def search(request):
    programs, pending = _programs()
    f = {
        "goal": _choice(request, "goal", GOALS),
        "pref": _choice(request, "pref", PREFECTURES),
        "jobs": _choice(request, "jobs", JOBS),
        "inv": _choice(request, "inv", INVESTMENTS),
        "form": _choice(request, "form", FORMS),
        "sort": _choice(request, "sort", SORTS),
        "sme": request.GET.get("sme") == "1",
    }

    def matches(p):
        return (
            (not f["goal"] or GOAL_KINDS[f["goal"]] & set(p["kinds"]))
            and (not f["pref"] or p["pref"] in ("", f["pref"]))
            and (not f["form"] or p["form"] == f["form"])
        )

    def fits(p):
        return (
            (not f["jobs"] or (_min_jobs(p, f["sme"]) or 0) <= int(f["jobs"]))
            and (not f["inv"] or (_min_investment(p, f["sme"]) or 0) <= int(f["inv"]))
        )

    found = sorted(filter(matches, programs), key=_sort_key(f["sort"], f["sme"]))
    active = [p for p in found if not p["ended"]]
    conditions = [
        dict(GOALS)[f["goal"]] if f["goal"] else "",
        PREF_NAMES.get(f["pref"], ""),
        f"増やす人数 {dict(JOBS)[f['jobs']]}" if f["jobs"] else "",
        f"投資額 {dict(INVESTMENTS)[f['inv']]}" if f["inv"] else "",
        dict(FORMS)[f["form"]] if f["form"] else "",
        "中小企業" if f["sme"] else "",
    ]
    return render(request, "places/business.html", {
        "f": f,
        "goals": GOALS, "jobs": JOBS, "investments": INVESTMENTS, "forms": FORMS, "sorts": SORTS,
        "prefectures": PREFECTURES,
        "searched": any(k in request.GET for k in ("pref", *seo.BUSINESS_PARAMS)),
        "conditions": "・".join(c for c in conditions if c),
        "programs": [p for p in active if fits(p)],
        "short": [p for p in active if not fits(p)],
        "ended": [p for p in found if p["ended"]],
        "sort_note": SORT_NOTES.get(f["sort"], "条件が登録されていない制度は最後です。"),
        "pref_note": _pref_note(f["pref"], programs, pending),
        "confirmed_count": len(programs),
        "pending_count": sum(pending.values()),
        "compare_limit": COMPARE_LIMIT,
        "pref": Prefecture.objects.filter(code=f["pref"]).first() if f["pref"] else None,
        "breadcrumbs": seo.breadcrumbs(request, [("法人の移転に使える支援", reverse("places:business"))]),
    })


def compare(request):
    programs = {p["key"]: p for p in _programs()[0]}
    keys = [k for k in dict.fromkeys(request.GET.getlist("k")) if k in programs][:COMPARE_LIMIT]
    url = reverse("places:business_compare")
    chosen = [
        {**programs[k], "remove_url": f"{url}?{urlencode({'k': [x for x in keys if x != k]}, doseq=True)}"} for k in keys
    ]
    return render(request, "places/business_compare.html", {"programs": chosen, "compare_limit": COMPARE_LIMIT})
