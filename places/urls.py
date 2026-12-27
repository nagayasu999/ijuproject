from django.urls import path

from . import business, dots, stats, views

app_name = "places"

urlpatterns = [
    path("", views.home, name="home"),
    path("municipalities/", views.municipality_list, name="municipality_list"),
    path("municipalities/<str:code>/", views.municipality_detail, name="municipality_detail"),
    path("pref/<slug:slug>/", views.prefecture_detail, name="prefecture_detail"),
    path("programs/", views.program_search, name="program_search"),
    path("compare/", views.compare, name="compare"),
    path("map/", views.map_view, name="map"),
    path("business/", business.search, name="business"),
    path("business/compare/", business.compare, name="business_compare"),
    path("map-dots.svg", dots.map_dots, name="map_dots"),
    path("robots.txt", views.robots_txt, name="robots_txt"),
    path("api/hit/", stats.hit, name="hit"),
    path("api/map-points/", views.map_points, name="map_points"),
    path("compare/<str:code>/toggle/", views.compare_toggle, name="compare_toggle"),
]
