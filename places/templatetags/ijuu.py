from django import template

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
