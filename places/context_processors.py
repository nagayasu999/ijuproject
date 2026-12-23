from django.conf import settings

from . import seo as seo_helpers


def compare_count(request):
    return {"compare_count": len(request.session.get("compare_codes", []))} if hasattr(request, "session") else {}


def seo(request):
    return {
        "site_origin": seo_helpers.origin(request),
        "canonical_url": seo_helpers.canonical_url(request),
        "noindex": seo_helpers.is_noindex(request),
        "google_site_verification": settings.GOOGLE_SITE_VERIFICATION,
    }
