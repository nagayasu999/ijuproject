from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "移住ナビ 管理"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("places.urls")),
]
