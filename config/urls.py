from django.contrib import admin
from django.contrib.sitemaps.views import sitemap
from django.urls import include, path

from places.sitemaps import SITEMAPS
from places.stats import stats_view

admin.site.site_header = "AURA移住・多拠点まとめ情報 管理"
admin.site.site_title = "AURA移住・多拠点まとめ情報 管理"

urlpatterns = [
    path("admin/stats/", stats_view, name="stats"),
    path("admin/", admin.site.urls),
    path("sitemap.xml", sitemap, {"sitemaps": SITEMAPS}, name="sitemap"),
    path("", include("places.urls")),
]
