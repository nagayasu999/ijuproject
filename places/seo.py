"""検索エンジンに伝える情報（正規 URL、ページごとの題名と説明文、構造化データ）。"""
import json
from collections import Counter

from django.conf import settings
from django.urls import reverse
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from .models import SupportProgram
from .templatetags.ijuu import man_yen

SITE_NAME = "AURA移住・多拠点まとめ情報"

# 絞り込んだ結果は組み合わせが多く中身も重なるので、検索結果に出すのは都道府県ページと自治体ページに絞る
FILTER_PARAMS = ("pref", "category", "target", "q")

BUSINESS_PARAMS = ("goal", "jobs", "inv", "form", "sme", "sort")

SHORT_LABELS = {
    "moving": "移住支援金", "housing": "住まい", "childcare": "子育て",
    "work": "仕事・起業", "trial": "お試し移住", "other": "その他",
}


def origin(request):
    return settings.SITE_URL or f"{request.scheme}://{request.get_host()}"


def canonical_url(request):
    """utm などを除いた URL。2ページ目以降は別のページとして扱う。"""
    page = request.GET.get("page", "")
    query = f"?page={int(page)}" if page.isdecimal() and int(page) > 1 else ""
    return f"{origin(request)}{request.path}{query}"


def is_noindex(request):
    match = request.resolver_match
    if match and match.url_name in ("compare", "business_compare"):
        return True
    return any(request.GET.get(p) for p in (*FILTER_PARAMS, *BUSINESS_PARAMS))


def _counts_text(counts):
    return "、".join(f"{SHORT_LABELS[v]}{counts[v]}件" for v in SupportProgram.Category.values if counts.get(v))


def municipality_title(muni, programs):
    own = {p.category for p in programs if p.scope == SupportProgram.Scope.MUNICIPALITY}
    if "moving" in own:
        return f"{muni.name}の移住支援金・補助金"
    return f"{muni.name}の移住支援・補助金" if own else f"{muni.name}の移住支援"


def municipality_description(muni, programs):
    own = [p for p in programs if p.scope == SupportProgram.Scope.MUNICIPALITY]
    if not own:
        return f"{muni.name}へ移住するときに確認したい国や県の支援制度と、自治体の公式サイトへのリンクをまとめています。"
    text = f"{muni.name}の移住支援制度{len(own)}件（{_counts_text(Counter(p.category for p in own))}）を出典つきで掲載。"
    moving = [p.max_amount_yen for p in own if p.category == "moving" and p.max_amount_yen]
    if moving:
        text += f"移住支援金は最大{man_yen(max(moving))}。"
    return text + "対象や金額、公式の窓口を確認できます。"


def prefecture_title(pref, counts):
    kind = "移住支援金・補助金" if counts.get("moving") else "移住支援・補助金"
    return f"{pref.name}の{kind}を市区町村別に比較"


def prefecture_description(pref, munis, categories):
    text = f"{pref.name}の{len(munis)}市区町村の移住支援を一覧で比較。"
    if categories:
        text += f"{_counts_text({v: n for v, _, n in categories})}を、制度の数と上限額つきで掲載しています。"
    return text


def _json_ld(data):
    # </script> で閉じられないよう < を逃がす
    body = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    return format_html('<script type="application/ld+json">{}</script>', mark_safe(body))


def breadcrumbs(request, items):
    items = [("トップ", reverse("places:home")), *items]
    return _json_ld({
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": i, "name": name, "item": origin(request) + path}
            for i, (name, path) in enumerate(items, 1)
        ],
    })


def website(request):
    return _json_ld({
        "@context": "https://schema.org",
        "@type": "WebSite",
        "name": SITE_NAME,
        "url": origin(request) + reverse("places:home"),
    })
