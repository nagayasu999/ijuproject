from urllib.parse import urlsplit

from django.conf import settings
from django.http import HttpResponsePermanentRedirect


class CanonicalHostMiddleware:
    """SITE_URL を設定したら、ほかのホストで開いたページを同じパスの正規 URL へ 301 で送る。

    フォームの送信（POST）は転送すると中身が失われるので、そのまま受ける。
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if settings.SITE_URL and request.method in ("GET", "HEAD"):
            if request.get_host().lower() != urlsplit(settings.SITE_URL).netloc.lower():
                return HttpResponsePermanentRedirect(settings.SITE_URL + request.get_full_path())
        return self.get_response(request)
