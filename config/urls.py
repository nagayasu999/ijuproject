from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "AURA移住・多拠点まとめ情報 管理"
admin.site.site_title = "AURA移住・多拠点まとめ情報 管理"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("places.urls")),
]
