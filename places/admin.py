from django.contrib import admin

from .models import Municipality, Prefecture, SiteEvent, SupportProgram, Target


@admin.register(Prefecture)
class PrefectureAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "ijuu_portal_url")
    search_fields = ("name",)


@admin.register(Municipality)
class MunicipalityAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "prefecture", "has_ijuu_page", "has_akiya_bank")
    list_filter = ("prefecture",)
    search_fields = ("code", "name", "short_name")
    readonly_fields = ("code", "lat", "lng", "point_source")

    @admin.display(boolean=True, description="移住ページ")
    def has_ijuu_page(self, obj):
        return bool(obj.official_ijuu_url)

    @admin.display(boolean=True, description="空き家バンク")
    def has_akiya_bank(self, obj):
        return bool(obj.akiya_bank_url)


@admin.register(Target)
class TargetAdmin(admin.ModelAdmin):
    list_display = ("slug", "label", "sort_order")


@admin.register(SupportProgram)
class SupportProgramAdmin(admin.ModelAdmin):
    list_display = ("title", "scope", "category", "owner_label", "max_amount_yen", "verified_on", "closed_on", "is_published")
    list_filter = ("scope", "category", "is_published", ("closed_on", admin.EmptyFieldListFilter), "prefecture")
    search_fields = ("title", "summary", "municipality__name")
    autocomplete_fields = ("municipality",)
    filter_horizontal = ("targets",)
    date_hierarchy = "verified_on"


@admin.register(SiteEvent)
class SiteEventAdmin(admin.ModelAdmin):
    list_display = ("date", "label")
