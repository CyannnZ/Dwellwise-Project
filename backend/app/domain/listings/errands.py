"""Transient walking corridor. Google POI coordinates never enter TravelTime, storage or a map."""
import math
import secrets

from ..market.contracts import Point
from ..market.travel_contracts import NearbySearch, Place


def corridor(points):
    """Return a distance-along-path midpoint and point-to-polyline distance in metres."""
    origin = points[0]
    east = 111320 * math.cos(math.radians(origin.latitude))

    def xy(p):
        return ((p.longitude-origin.longitude)*east, (p.latitude-origin.latitude)*111320)

    line = list(map(xy, points))
    segments = [(a, b, math.dist(a, b)) for a, b in zip(line, line[1:]) if a != b]
    length = sum(seg[2] for seg in segments)
    if not segments:
        return None
    remaining = length / 2
    for (x,y),(u,v),size in segments:
        if remaining <= size:
            midpoint = Point(latitude=origin.latitude+(y+(v-y)*remaining/size)/111320,
                             longitude=origin.longitude+(x+(u-x)*remaining/size)/east)
            break
        remaining -= size

    def distance(point):
        a,b = xy(point)
        best = math.inf
        for (x,y),(u,v),size in segments:
            t = min(1, max(0, ((a-x)*(u-x)+(b-y)*(v-y))/(size*size)))
            best = min(best, math.hypot(a-x-t*(u-x), b-y-t*(v-y)))
        return best
    return midpoint, length, distance


def grocery_stop(google, start, home, journey):
    points = [pt for part in journey.parts for pt in part.points]
    path = corridor(points) if len(points) >= 2 else None
    if path is None:
        return {'status': 'route_geometry_missing'}
    midpoint, length, distance = path
    center = Place(ref=secrets.token_hex(16), label='Midpoint', point=midpoint, precise=True)
    args = NearbySearch(center_ref=center.ref, category='supermarket', language='en',
                        radius_meters=min(1500, math.ceil(length/2)+200))
    nearby = google.nearby(center, args)
    if nearby.status != 'ok':
        return {'status': nearby.error_code or nearby.status}
    candidates = [(distance(place.point), place) for place in nearby.places if place.precise]
    offset, shop = min(candidates, key=lambda pair: pair[0], default=(math.inf, None))
    if offset > 200:
        return {'status': 'no_candidate_in_sample'}
    result = {'source': 'Google Maps', 'store': shop.label[:180], 'offset_m': round(offset),
              'attributions': [a.name for a in shop.attributions]}
    direct, status = google.walking_duration(start.point, home.point)
    if direct is None:
        return dict(result, status=status)
    via, status = google.walking_duration(start.point, home.point, shop.point)
    if via is None or via < direct-1:
        return dict(result, status=status if via is None else 'inconsistent_route')
    return dict(result, status='ok', direct_min=round(direct,1), via_min=round(via,1),
                extra_walking_min=round(max(0, via-direct),1))
