from django.contrib.sitemaps import Sitemap
from django.urls import reverse

from .models import Municipality, Prefecture


class PageSitemap(Sitemap):
    def items(self):
        return ["home", "program_search", "municipality_list", "map", "business"]

    def location(self, name):
        return reverse(f"places:{name}")


class PrefectureSitemap(Sitemap):
    def items(self):
        return Prefecture.objects.order_by("code")


class MunicipalitySitemap(Sitemap):
    """独自の制度を載せている市区町村だけ。国の制度しか無いページは、制度を登録すると自動で入る。"""

    def items(self):
        return Municipality.objects.filter(programs__is_published=True).distinct().order_by("code")


SITEMAPS = {"pages": PageSitemap, "prefectures": PrefectureSitemap, "municipalities": MunicipalitySitemap}
