"""トップの「点の日本地図」。登録済みの制度の件数から、その場で SVG を描く。

制度を取り込むと、次に描き直したとき（CACHE_SECONDS 以内）に点の色と大きさが変わる。
"""

from django.core.cache import cache
from django.http import HttpResponse
from django.views.decorators.cache import cache_control
from django.views.decorators.gzip import gzip_page

from .views import map_items

CACHE_KEY = "map-dots-svg"
CACHE_SECONDS = 600

# (この件数以上, 色, 点の直径)。下の行ほど上に重ねて描く。色は地図ページの円と同じ
LEVELS = [(0, "#C2CCC3", 2.6), (1, "#E3A23B", 4), (3, "#C8562D", 6), (6, "#7A1F3D", 8.5)]
SCALE = 38  # 緯度1度あたりの長さ
LNG_RATIO = 0.81  # 日本の中ほどの緯度で、経度1度が緯度1度の何倍の長さか


def _position(lat, lng):
    """緯度経度を図の中の位置にする。沖縄と奄美は左上の枠に移し、小笠原は図の外なので None。"""
    if lat < 30 and lng > 140.9:
        return None
    if lat < 29.2:
        return (lng - 122.6) * LNG_RATIO * SCALE + 4, (29.2 - lat) * SCALE + 30
    return (lng - 129.3) * LNG_RATIO * SCALE, (45.7 - lat) * SCALE


def draw(points):
    """points は (緯度, 経度, 件数) の並び。"""
    paths = [[] for _ in LEVELS]
    for lat, lng, count in points:
        position = _position(lat, lng)
        if position is None:
            continue
        level = max(i for i, (least, _, _) in enumerate(LEVELS) if count >= least)
        paths[level].append("M{:.0f} {:.0f}h0".format(*position))
    body = "".join(
        f'<path stroke="{color}" stroke-width="{size}" d="{"".join(d)}" fill="none" stroke-linecap="round"/>'
        for (_, color, size), d in zip(LEVELS, paths)
    )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="-8 -6 520 580" width="520" height="580">'
        f'<path stroke="#D5DED5" d="M0 190H168V20" fill="none"/>{body}</svg>'
    )


@gzip_page
@cache_control(public=True, max_age=CACHE_SECONDS)
def map_dots(request):
    svg = cache.get(CACHE_KEY)
    if svg is None:
        svg = draw((d["lat"], d["lng"], d["count"]) for d in map_items())
        cache.set(CACHE_KEY, svg, CACHE_SECONDS)
    return HttpResponse(svg, content_type="image/svg+xml")
