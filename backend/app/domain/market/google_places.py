"""Bounded Google location lookups and static previews through the configured relay."""
from io import BytesIO
from datetime import datetime, timedelta, timezone
import json
import logging
import secrets
import time

import requests
from PIL import Image

from .contracts import Point
from .geocoding import requested_address, matches_address, candidate_address, street_query
from .travel_contracts import Journey, Place, PlaceAttribution, RoutePart, TravelView
from .traveltime import UsageGate


BASE = 'https://gmapapi.jsonutil.online'
# The relay requires `key` in the query string. urllib3 logs full request paths
# (key and address included) at DEBUG, so pin it to WARNING whatever the app level.
logging.getLogger('urllib3').setLevel(logging.WARNING)
FIELDS = 'places.id,places.displayName,places.formattedAddress,places.location,places.types,places.attributions'
SOURCE = 'https://developers.google.com/maps/documentation/places/web-service'
ROUTES_ENDPOINT = '/directions/v2:computeRoutes'
ROUTES_SOURCE = 'https://developers.google.com/maps/documentation/routes'
# No polyline: Google route geometry may only be drawn on a Google map, which the relay cannot serve yet.
ROUTE_FIELDS = ','.join(['routes.duration', 'routes.distanceMeters', 'routes.legs.steps.travelMode',
                         'routes.legs.steps.staticDuration', 'routes.legs.steps.distanceMeters',
                         'routes.legs.steps.navigationInstruction.instructions', 'routes.legs.steps.transitDetails'])
ROUTE_MODES = {'drive': 'DRIVE', 'walk': 'WALK', 'transit': 'TRANSIT'}
ROUTE_LIMITATIONS = [
    'Google estimates for the chosen time: transit uses schedules and driving uses a traffic model, so temporary suspensions or live congestion may be missed. An unknown route does not count as meeting the limit.',
    'Routes are described in text only: the relay does not support Google base maps yet, so Google routes are not drawn on the OSM map. Conditions on this page are for exploration and are not saved as requirements.',
]
AREA_TYPES = {'political', 'locality', 'sublocality', 'neighborhood', 'country', 'postal_code',
              'route', 'intersection', 'geocode', 'postal_town'}


def google_view(endpoint, **kwargs):
    kwargs.setdefault('source_url', SOURCE)
    return TravelView(provider='Google Maps', attribution='Google Maps',
                      checked_at=datetime.now(timezone.utc), endpoint=endpoint, **kwargs)


def _with_place_id(place, place_id, seen):
    """Attach the Google place ID; return None for a repeat of an earlier result."""
    if place_id is not None and not isinstance(place_id, str):
        raise ValueError('Invalid place id')
    if place_id:
        if place_id in seen:
            return None
        seen.add(place_id)
        place._provider_place_id = place_id
    return place


def places_from_response(data):
    places, seen = [], set()
    rows = data.get('places', [])  # Google omits empty repeated fields.
    if not isinstance(rows, list):
        raise ValueError('Invalid places')
    for row in rows[:6]:
        types = row['types']
        if not isinstance(types, list) or not all(isinstance(t, str) for t in types):
            raise ValueError('Invalid place types')
        specific = bool({'point_of_interest', 'establishment', 'premise', 'street_address',
                         'subpremise'}.intersection(types))
        area = any(t in AREA_TYPES or t.startswith(('administrative_area_', 'sublocality_level_')) for t in types)
        names = [row['displayName']['text'], row.get('formattedAddress')]
        credits = [PlaceAttribution(name=a['provider'], uri=a.get('providerUri')) for a in row.get('attributions', [])
                   if a.get('provider')]
        place = Place(ref=secrets.token_hex(16), label=' · '.join(dict.fromkeys(n for n in names if n)),
                      point=Point(**row['location']), provider='Google Maps', attributions=credits,
                      source_type=types[0] if types else 'unknown', precise=specific and not area)
        if _with_place_id(place, row.get('id'), seen):
            places.append(place)
    return places


def addresses_from_response(data, expected, *, review_zip=False, review_building=False):
    places, alternatives, seen, seen_alternatives = [], [], set(), set()
    for row in data['results']:
        label = row['formatted_address']
        parts = {kind: c['long_name'] for c in row['address_components'] for kind in c['types']}
        actual = candidate_address({'house_number': parts.get('street_number'), 'street': parts.get('route'),
                                    'postcode': parts.get('postal_code')}, label)
        if row.get('partial_match'):
            continue
        geometry = row['geometry']
        exact = matches_address(expected, actual)
        # Only interactive NYC destination confirmation can offer a ZIP discrepancy.
        # Never pass one to automated commute checks or accept a partial/approximate result.
        if not exact and not (review_zip and expected.postcode and actual and actual.postcode and
                parts.get('street_number') and parts.get('route') and parts.get('postal_code') and
                expected.number == actual.number and expected.street == actual.street and
                geometry['location_type'] == 'ROOFTOP'):
            continue
        # A numbered building can have a footprint center instead of a rooftop point.
        # Offer only the exact building in interactive lookup, never a road or area center.
        building = (review_building and exact and geometry['location_type'] == 'GEOMETRIC_CENTER'
                    and bool(parts.get('street_number') and parts.get('route'))
                    and {'premise', 'street_address'}.issubset(row.get('types') or []))
        location = geometry['location']
        place = Place(ref=secrets.token_hex(16), label=label, provider='Google Maps',
                      point=Point(latitude=location['lat'], longitude=location['lng']),
                      source_type=geometry['location_type'], precise=geometry['location_type'] == 'ROOFTOP' or building,
                      input_postcode=None if exact else expected.postcode)
        if _with_place_id(place, row.get('place_id'), seen if exact else seen_alternatives):
            (places if exact else alternatives).append(place)
    return places[:6] or (alternatives if len(alternatives) == 1 else [])


def _seconds(value):
    """Google durations are strings like '754s'. Missing stays unknown, never zero."""
    if value is None:
        return None
    if not isinstance(value, str) or not value.endswith('s'):
        raise ValueError('Invalid duration')
    seconds = float(value[:-1])
    if not 0 <= seconds < 10**7:
        raise ValueError('Invalid duration')
    return seconds


def _meters(value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise ValueError('Invalid distance')
    return float(value)


def _moment(value):
    if value is None:
        return None
    moment = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if moment.utcoffset() is None:
        raise ValueError('Transit times require a timezone')
    return moment


def _text(value, limit=200):
    return value[:limit] if isinstance(value, str) and value.strip() else None


def route_parts(route):
    """Steps in riding order. Consecutive walking steps merge into one walk;
    each transit step keeps the line, direction, boarding/alighting stop and stop count."""
    parts = []
    for leg in route.get('legs', []):
        for step in leg.get('steps', []):
            seconds = _seconds(step.get('staticDuration'))
            meters = _meters(step.get('distanceMeters'))
            instructions = _text((step.get('navigationInstruction') or {}).get('instructions'), 500) or ''
            details = step.get('transitDetails')
            if step.get('travelMode') == 'TRANSIT' and details:
                stops = details.get('stopDetails') or {}
                line = details.get('transitLine') or {}
                count = details.get('stopCount')
                if count is not None and (isinstance(count, bool) or not isinstance(count, int)):
                    raise ValueError('Invalid stop count')
                parts.append(RoutePart(mode='transit', instructions=instructions, seconds=seconds, distance_meters=meters,
                    line=_text(line.get('nameShort')) or _text(line.get('name')),
                    vehicle=_text((line.get('vehicle') or {}).get('type'), 40),
                    headsign=_text(details.get('headsign')),
                    departure_stop=_text((stops.get('departureStop') or {}).get('name')),
                    arrival_stop=_text((stops.get('arrivalStop') or {}).get('name')),
                    stop_count=count, departs_at=_moment(stops.get('departureTime')),
                    arrives_at=_moment(stops.get('arrivalTime'))))
                continue
            mode = {'WALK': 'walk', 'DRIVE': 'drive'}.get(step.get('travelMode'), 'walk')
            last = parts[-1] if parts else None
            if mode == 'walk' and last is not None and last.mode == 'walk':
                last.seconds = None if last.seconds is None or seconds is None else last.seconds + seconds
                last.distance_meters = None if last.distance_meters is None or meters is None else last.distance_meters + meters
                last.instructions = ''
                continue
            parts.append(RoutePart(mode=mode, instructions=instructions if mode == 'drive' else '',
                                   seconds=seconds, distance_meters=meters))
    return parts


def route_supported(mode, scenario, now):
    if scenario.kind == 'arrival' and mode != 'transit':
        return False  # Routes accepts arrivalTime only for transit; never silently ignore it.
    if mode == 'transit':
        return now - timedelta(days=7) <= scenario.at <= now + timedelta(days=100)
    return scenario.at >= now


class GooglePlaces:
    def __init__(self, settings, transport=None):
        self.settings = settings
        self.transport = transport or requests
        self.simulated = transport is not None

    def search(self, query, city, language, *, bounds=None, review_address=False):
        street = street_query(query)
        review_zip = review_address and street != query.replace('，', ',')
        query = street
        expected = requested_address(query)
        text = f'{query}, {city}' if city and not (expected and expected.postcode) else query
        if expected:
            # Match house number/street/ZIP against English components: a localized
            # route name (e.g. zh-CN) would never equal the user's typed street.
            return self._lookup('/maps/api/geocode/json', params={'address': text, 'language': 'en'},
                                expected=expected, bounds=bounds, review_zip=review_zip and bool(bounds),
                                review_building=review_address and bool(bounds))
        body = {'textQuery': text, 'languageCode': language, 'pageSize': 6}
        if bounds:
            south, west, north, east = map(float, bounds.split(','))
            body['locationRestriction'] = {'rectangle': {'low': {'latitude': south, 'longitude': west},
                                                          'high': {'latitude': north, 'longitude': east}}}
        return self._lookup('/v1/places:searchText', body=body, bounds=bounds)

    def nearby(self, center, args):
        circle = {'center': center.point.model_dump(), 'radius': args.radius_meters}
        return self._lookup('/v1/places:searchNearby', body={'locationRestriction': {'circle': circle},
                            'includedTypes': [args.category], 'rankPreference': 'DISTANCE',
                            'languageCode': args.language, 'maxResultCount': 6})

    def walking_duration(self, start, home, stop=None):
        """Compare direct and supermarket walks on the same network without exporting Google places."""
        def waypoint(point):
            return {'location': {'latLng': point.model_dump()}}
        body = {'origin': waypoint(start), 'destination': waypoint(home), 'travelMode': 'WALK'}
        if stop is not None:
            body['intermediates'] = [waypoint(stop)]
        durations = []

        def parse(data, view):
            routes = data.get('routes') or []
            if not routes:
                view.status = 'no_route'
                return
            legs = routes[0].get('legs') or []
            if len(legs) != (2 if stop is not None else 1):
                raise ValueError('Incomplete walking route')
            durations.append(sum(_seconds(leg['duration']) for leg in legs) / 60)
            view.status = 'ok'

        view = self._lookup(ROUTES_ENDPOINT, body=body, fields='routes.legs.duration', parse=parse)
        return (durations[0] if view.status == 'ok' else None), view.error_code or view.status

    def route(self, origin, dest, args):
        """One Google Routes request per mode; text-only journeys, no geometry."""
        now = datetime.now(timezone.utc)
        view = google_view(ROUTES_ENDPOINT, status='unsupported', simulated=self.simulated, source_url=ROUTES_SOURCE,
                           scenario=args.scenario, threshold_minutes=args.threshold_minutes,
                           condition_kind=args.condition_kind, limitations=list(ROUTE_LIMITATIONS))
        failure = None
        for mode in args.modes:
            if not route_supported(mode, args.scenario, now):
                view.journeys.append(Journey(origin_ref=origin.ref, destination_ref=dest.ref, mode=mode, status='unsupported'))
                continue
            stamp = args.scenario.at.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')
            body = {'origin': {'location': {'latLng': origin.point.model_dump()}},
                    'destination': {'location': {'latLng': dest.point.model_dump()}},
                    'travelMode': ROUTE_MODES[mode], 'languageCode': args.language, 'units': 'METRIC',
                    ('arrivalTime' if args.scenario.kind == 'arrival' else 'departureTime'): stamp}
            if mode == 'drive':
                body['routingPreference'] = 'TRAFFIC_AWARE'

            def parse(data, sub, mode=mode):
                routes = data.get('routes', [])  # An empty body means no route for this scenario.
                if not isinstance(routes, list):
                    raise ValueError('Invalid routes')
                if not routes:
                    sub.journeys = [Journey(origin_ref=origin.ref, destination_ref=dest.ref, mode=mode, status='no_route')]
                else:
                    seconds = _seconds(routes[0].get('duration'))
                    if seconds is None:
                        raise ValueError('Route without duration')
                    minutes = seconds / 60
                    within = minutes <= args.threshold_minutes
                    verified = origin.precise and dest.precise and not (origin.simulated or dest.simulated or self.simulated)
                    assessment = ('meets' if within else 'exceeds') if verified else 'unknown'
                    sub.journeys = [Journey(origin_ref=origin.ref, destination_ref=dest.ref, mode=mode, status='ok',
                        minutes=minutes, parts=route_parts(routes[0]), within_target=within, assessment=assessment,
                        excluded=args.condition_kind == 'hard' and assessment == 'exceeds')]
                sub.status = 'ok'

            sub = self._lookup(ROUTES_ENDPOINT, body=body, fields=ROUTE_FIELDS, parse=parse)
            view.request_count += sub.request_count
            view.reserved_hits += sub.reserved_hits
            view.request_id = view.request_id or sub.request_id
            if sub.status == 'ok':
                view.journeys.extend(sub.journeys)
                continue
            failure = sub
            view.journeys.append(Journey(origin_ref=origin.ref, destination_ref=dest.ref, mode=mode, status='unknown'))
            if sub.status == 'limit_reached' or sub.error_code in ('provider_auth', 'google_places_not_configured'):
                break  # Stop: no further paid requests after a limit or credential failure.
        if any(j.status in ('ok', 'no_route') for j in view.journeys):
            view.status = 'ok'
        elif failure is not None:
            view.status, view.error_code = failure.status, failure.error_code
        else:
            view.error_code = 'unsupported_time_or_mode'
        return view

    def static_map(self, point, *, compact, language):
        width, height, zoom = (340, 220, 17) if compact else (640, 300, 16)
        coords = f'{point.latitude},{point.longitude}'
        image = None

        def read_png(response, view):
            nonlocal image
            if (response.headers.get('Content-Type', '').split(';')[0].lower() != 'image/png'
                    or response.headers.get('X-Staticmap-API-Warning')):
                raise ValueError('Unexpected map response')
            data = bytearray()
            for chunk in response.iter_content(65536):
                if len(data) + len(chunk) > 2_000_000:
                    raise ValueError('Oversized map')
                data.extend(chunk)
            with Image.open(BytesIO(data), formats=['PNG']) as png:
                if png.size != (width * 2, height * 2):
                    raise ValueError('Unexpected map size')
                png.verify()
            image = bytes(data)
            view.status = 'ok'

        view = self._lookup('/maps/api/staticmap', params={
            'center':coords, 'markers':'color:red|' + coords, 'zoom':zoom, 'size':f'{width}x{height}',
            'scale':2, 'maptype':'roadmap', 'format':'png', 'language':language,
        }, parse=read_png, binary=True)
        return view, image

    def _lookup(self, endpoint, *, params=None, body=None, expected=None, bounds=None, fields=FIELDS, parse=None,
                review_zip=False, review_building=False, binary=False):
        settings = self.settings
        view = google_view(endpoint, status='unavailable', simulated=self.simulated)
        if not settings.google_maps_proxy_key:
            view.error_code = 'google_places_not_configured'
            return view
        if settings.private_database.resolve() == settings.database.resolve():
            raise ValueError('Usage must not be stored in public warehouse')
        gate = UsageGate(settings.private_database, per_minute=settings.google_places_per_minute,
                         daily=settings.google_places_daily_requests, google_places=True, budget_enabled=settings.budget_enabled)
        ref = gate.reserve(endpoint, 1)
        if not ref:
            view.status = 'limit_reached'
            view.error_code, view.retry_after_seconds = gate.refusal
            return view
        view.request_id, view.request_count, view.reserved_hits = ref, 1, 1
        start = time.perf_counter()
        pause, http, upstream = 0, None, None
        response = None
        try:
            options = dict(params={**(params or {}), 'key': settings.google_maps_proxy_key},
                           timeout=(5, 15), allow_redirects=False)
            if body is None:
                if binary:
                    options['stream'] = True
                response = self.transport.get(BASE + endpoint, **options)
            else:
                response = self.transport.post(BASE + endpoint, json=body, headers={'X-Goog-FieldMask': fields}, **options)
            http = response.status_code
            data = response.json() if http == 200 and not binary else {}
            if not isinstance(data, dict):
                raise ValueError('Invalid payload')
            status = (data.get('error') or {}).get('status') or data.get('status')
            # Never copy an arbitrary upstream string into diagnostics.
            upstream = status if status in {'OK', 'ZERO_RESULTS', 'REQUEST_DENIED', 'PERMISSION_DENIED',
                'OVER_QUERY_LIMIT', 'OVER_DAILY_LIMIT', 'RESOURCE_EXHAUSTED'} else 'other' if status else None
            if http == 429 or upstream in ('OVER_QUERY_LIMIT', 'OVER_DAILY_LIMIT', 'RESOURCE_EXHAUSTED'):
                view.status, view.error_code, pause = 'limit_reached', 'provider_rate_limit', 60
                retry = response.headers.get('Retry-After', '')
                if retry.isdigit() and len(retry) <= 6:
                    pause = max(pause, min(int(retry), 86400))
                view.retry_after_seconds = pause
            elif http in (401, 403) or upstream in ('REQUEST_DENIED', 'PERMISSION_DENIED'):
                view.error_code, pause = 'provider_auth', 300
            elif http != 200 or 'error' in data or (status is not None and status not in ('OK', 'ZERO_RESULTS')) or (expected and status is None):
                view.status, view.error_code = 'error', 'provider_response_error'
            elif parse is not None:
                parse(response if binary else data, view)
            else:
                candidates = addresses_from_response(data, expected, review_zip=review_zip,
                                                     review_building=review_building) if expected else places_from_response(data)
                if bounds:
                    south, west, north, east = map(float, bounds.split(','))
                    candidates = [p for p in candidates if south <= p.point.latitude <= north and west <= p.point.longitude <= east]
                for candidate in candidates:
                    candidate.simulated = self.simulated
                view.places = candidates
                view.status = 'ok' if candidates else 'not_found'
        except requests.Timeout:
            view.status, view.error_code = 'error', 'provider_timeout'
        except (requests.RequestException, ValueError, TypeError, KeyError, AttributeError, OSError, SyntaxError, Image.DecompressionBombError):
            view.status, view.error_code = 'error', 'invalid_provider_payload'
        finally:
            if binary and response is not None:
                response.close()
            elapsed = (time.perf_counter() - start) * 1000
            gate.finish(ref, view.status, view.error_code, elapsed, pause_seconds=pause)
            path = settings.trace_dir / 'travel' / 'requests.jsonl'
            path.parent.mkdir(parents=True, exist_ok=True)
            event = dict(schema_version='dwellwise.google_places.v1', provider=view.provider, endpoint=endpoint,
                         timestamp=view.checked_at.isoformat(), request_id=ref, request_count=1, reserved_hits=1,
                         elapsed_ms=elapsed, http_status=http, provider_status=upstream, status=view.status,
                         error_code=view.error_code, simulated=self.simulated, cost=None, cost_basis='unknown')
            with path.open('a', encoding='utf-8') as stream:
                stream.write(json.dumps(event) + '\n')
        return view
