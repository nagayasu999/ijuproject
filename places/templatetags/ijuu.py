import re

from django import template
from django.utils.html import escape
from django.utils.safestring import mark_safe

from places import aura

register = template.Library()


@register.filter
def man_yen(value):
    """1000000 → '100万円'、150000 → '15万円'、12345 → '12,345円'。"""
    if value in (None, ""):
        return ""
    value = int(value)
    if value >= 10000 and value % 10000 == 0:
        return f"{value // 10000:,}万円"
    if value >= 10000 and value % 1000 == 0:
        return f"{value / 10000:,.1f}万円"
    return f"{value:,}円"


@register.filter
def oku_yen(value):
    """150000000 → '1億5,000万円'。会社向けの大きな金額に使う。"""
    oku, rest = divmod(int(value), 100_000_000)
    return f"{oku}億{man_yen(rest) if rest else '円'}" if oku else man_yen(rest)


@register.filter
def big_number(text):
    """'1億5,000万円' → 数字だけを <b> で囲む。大きく見せる金額に使う。"""
    return mark_safe(re.sub(r"[\d,.]+", r"<b>\g<0></b>", escape(text)))


@register.simple_tag
def aura_link(path, place, fragment=""):
    """姉妹サイト AURA へのリンク。place は計測用の場所の名前（places/aura.py）。"""
    return aura.link(path, place, fragment)
