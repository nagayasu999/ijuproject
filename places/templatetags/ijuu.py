from django import template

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


@register.simple_tag
def aura_link(path, place, fragment=""):
    """姉妹サイト AURA へのリンク。place は計測用の場所の名前（places/aura.py）。"""
    return aura.link(path, place, fragment)
