"""姉妹サイト AURA への導線（リンク先の URL と、町の紹介に使う一文・見どころ）。

どの場所のリンクから AURA へ来たかを AURA 側の Google アナリティクスで見分けられるよう、
リンクには必ず link() で utm を付ける（utm_content が場所の名前）。
AURA は言語の指定が無いと前回選んだ言語（cookie）で開き、一度 EN にした人には英語で出る。
このサイトは日本語なので、link() は lang=ja も付ける。
"""
import datetime as dt
import json
from functools import lru_cache
from urllib.parse import urlencode

from django.conf import settings

TEASERS_PATH = settings.BASE_DIR / "data" / "aura_teasers_v1.json"
UTM_SOURCE = "ijuproject"

# AURA の URL の先頭 → 画面に出す分類名
KINDS = {"aji": "名物", "machi": "町並み", "events": "催し", "onsen": "温泉"}


def link(path, place, fragment=""):
    """AURA の path への URL。place は画面上の場所（detail_side など）。

    fragment は開いた先の位置や入り口（# の後ろ）。町診断なら sumu（住む町）か shima（離島）。
    """
    query = urlencode({"lang": "ja", "utm_source": UTM_SOURCE, "utm_medium": "referral", "utm_content": place})
    url = f"{settings.AURA_BASE_URL.rstrip('/')}{path}?{query}"
    return f"{url}#{fragment}" if fragment else url


@lru_cache(maxsize=1)
def teaser_data():
    if not TEASERS_PATH.exists():
        return {}
    return json.loads(TEASERS_PATH.read_text(encoding="utf-8"))["towns"]


def lead(code):
    """AURA の物語の書き出し。無ければ空文字。"""
    return teaser_data().get(code, {}).get("lead", "")


def nearby(code, place):
    """AURA に個別ページがある、町の近くの名物・町並み・催し・温泉。"""
    return [
        {
            "kind": item["path"].split("/")[1],
            "label": KINDS[item["path"].split("/")[1]],
            "title": item["title"],
            "km": item.get("km"),
            "url": link(item["path"], place),
        }
        for item in teaser_data().get(code, {}).get("near", [])
    ]


def pref_slug(area_slug):
    """muni-nagano-matsumoto → nagano（AURA の /pref/<slug>/）。"""
    parts = area_slug.split("-")
    return parts[1] if len(parts) >= 3 and parts[0] == "muni" else ""


def pick_of_day(codes, n=3, today=None):
    """書き出しのある自治体から、日替わりで n 件選ぶ（同じ日は同じ町）。"""
    codes = sorted(c for c in codes if lead(c))
    if len(codes) <= n:
        return codes
    day = (today or dt.date.today()).toordinal()
    step = len(codes) // n
    return [codes[(day * 7 + i * step) % len(codes)] for i in range(n)]
