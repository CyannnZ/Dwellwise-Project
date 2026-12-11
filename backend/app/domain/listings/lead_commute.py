"""Commute from each web listing to the user's confirmed destination, via TravelTime only.

Flow (docs/TRAVELTIME.md, "Commutes for web listings"):
1. Destination point: a TravelTime-confirmed destination is used as is. A Google-confirmed one is
   never sent to TravelTime (Google content stays in Google services); the destination text the
   user saved is geocoded again with TravelTime and used only when exactly one precise point comes
   back.
2. Listing points: only a numbered street address from the page is geocoded (unit/apartment parts
   removed), and only an exact street match is accepted. Building names and areas are not guessed.
3. One TravelTime /time-filter matrix request per travel mode, all listings in that request,
   arriving at the destination at a fixed, labelled scenario (next weekday 09:00 New York time).

Every geocode and matrix request goes through the TravelTime adapter's local quota and trace.
Nothing here retries, caches across turns, or falls back to another provider. A failure leaves the
commute unknown with a reason; it never fails the listing search.
"""
import hashlib
import math
import re
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time as clock, timedelta
from zoneinfo import ZoneInfo

from ..market.geocoding import requested_address
from ..market.travel_contracts import NYC_SEARCH_CITY, Place, TravelSearch
from ..market.contracts import TimeScenario
from ..requirements.state import accepted_modes

NEW_YORK = ZoneInfo('America/New_York')
NYC_BOUNDS = '40.47,-74.27,40.93,-73.68'
# Listings geocoded per search call: each one is a TravelTime request against the local quota.
MAX_GEOCODED = 12
# TravelTime /time-filter returns travel times up to this limit; longer trips come back unreachable.
SEARCH_RANGE_MINUTES = 240
TRAVELTIME_MODES = ('transit', 'walk', 'drive')
COMMUTE_MODE_FIELDS = {'commute_transit': 'transit', 'commute_walk': 'walk', 'commute_drive': 'drive',
                       'commute_bicycle': 'bicycle'}
SCENARIO_LABEL = 'Arriving 09:00 on the next weekday (New York time); a fixed assumption, not your schedule'
# "Apt 5B", ", Unit 3", "#12": a keyword followed by a dot or a space (so "Flatbush" is not "fl").
_UNIT = re.compile(r'(?:,\s*|\s+)(?:(?:apt|apartment|unit|suite|ste|room|rm|fl|floor)(?:\.|\s)\s*#?|#)\s*[\w-]+(?=\s*(?:,|$))', re.I)
_BARE_UNIT = re.compile(r'^([^,]+),\s*\d{1,3}-?[a-z](?=\s*(?:,|$))', re.I)


def scenario(now=None):
    """Next weekday 09:00 New York time, as an arrival time. Fixed and public, never personalised."""
    now = (now or datetime.now(NEW_YORK)).astimezone(NEW_YORK)
    day = now.date() + timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return TimeScenario(kind='arrival', at=datetime.combine(day, clock(9, 0), tzinfo=NEW_YORK))


def scenario_key(value):
    return f'{value.kind}:{value.at.isoformat()}'


def destination_key(slot):
    """Same identity the recommendation engine checks (engine.destination_key)."""
    return hashlib.sha256(slot.value.model_dump_json().encode()).hexdigest()


def requested_modes(document):
    """Modes the user's confirmed requirements name; transit for display when none is chosen yet."""
    req = document.requirements
    modes = []
    slot = req.commute_mode
    if slot.status == 'active' and slot.confirmed:
        modes += accepted_modes(slot.value)
    for field, mode in COMMUTE_MODE_FIELDS.items():
        target = getattr(req, field)
        if target.status == 'active' and target.confirmed and mode not in modes:
            modes.append(mode)
    if modes:
        return modes[:3], 'requirements'
    return ['transit'], 'default_transit'


def street_address(text):
    """The page's numbered street address without the unit part, or None."""
    if not isinstance(text, str) or not text.strip():
        return None
    cleaned = _UNIT.sub('', ' '.join(text.split()))
    # A trailing unit such as ", 2-A" can change the geocoder's result format and hide the neighborhood.
    cleaned = _BARE_UNIT.sub(r'\1', cleaned)
    return cleaned if requested_address(cleaned) else None


def straight_line_km(a, b):
    lat1, lat2 = math.radians(a.latitude), math.radians(b.latitude)
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin(math.radians(b.longitude - a.longitude) / 2) ** 2)
    return round(6371 * 2 * math.asin(min(1, math.sqrt(h))), 2)


# New York City ZIP codes start with these (Manhattan, Staten Island, Bronx, Queens, Brooklyn).
NYC_ZIP = re.compile(r'(?<!\d)(10[0-4]\d\d|11[0-4]\d\d|116\d\d)(?!\d)')
_ZIP = re.compile(r'(?<!\d)\d{5}(?!\d)')


def in_city(place):
    """False only for a candidate whose own ZIP code is outside New York City. The search box around
    the city also covers Westchester and New Jersey towns with the same street names (live 2026-12-01:
    31 East 1st Street matched Manhattan 10003 and Mount Vernon 10550). No ZIP: kept."""
    return all(NYC_ZIP.fullmatch(code) for code in _ZIP.findall(place.label))


def _single_precise(view, *, neighborhood=None):
    """The one precise place in New York City a search returned, else (None, reason)."""
    if view.status in ('limit_reached', 'unavailable', 'error'):
        return None, view.error_code or view.status
    precise = [place for place in view.places if place.precise and in_city(place)]
    if len(precise) > 1 and neighborhood:
        # Only a listing's own locality can resolve a tie. Never use the search area or nearest point.
        locality = ' '.join(neighborhood.casefold().split())
        matches = [place for place in precise if locality in {
            ' '.join(part.casefold().split()) for part in place.label.split(',')[1:]}]
        if locality and len(matches) == 1:
            return matches[0], None
    if len(precise) != 1:
        return None, 'not_found' if not precise else 'ambiguous'
    return precise[0], None


def destination_place(provider, session):
    """(Place, None) for a TravelTime point of the confirmed destination, else (None, reason).
    The requirement destination must be active and confirmed. A current TravelTime confirmation of
    it is reused; otherwise (Google-confirmed, expired, or restored without a point) its saved text
    is geocoded with TravelTime."""
    from ..market.page_bridge import destination_is_current
    slot = session.document.requirements.destination
    if slot.status != 'active' or not slot.confirmed or slot.value is None:
        return None, 'no_destination'
    confirmed = session.destination
    candidate = confirmed.candidate if confirmed is not None else None
    if (candidate is not None and candidate.provider == provider.name and not candidate.partial_match
            and destination_is_current(confirmed, session.document)):
        return Place(ref=secrets.token_hex(16), label=candidate.formatted_address, point=candidate.point,
                     confirmed=True, precise=True, simulated=bool(candidate.simulated)), None
    # A Google point is never sent to TravelTime: geocode the user's own saved text instead.
    text = slot.value.address
    language = 'zh-CN' if any('一' <= char <= '鿿' for char in text) else 'en'
    view = provider.search(text, NYC_SEARCH_CITY, language, bounds=NYC_BOUNDS)
    place, reason = _single_precise(view)
    if place is None:
        return None, 'destination_' + ('not_located' if reason == 'not_found' else reason)
    place.confirmed = True
    return place, None


def _listing_match(view, neighborhood):
    place, reason = _single_precise(view, neighborhood=neighborhood)
    if place is None:
        return None, {'not_found': 'address_not_located', 'ambiguous': 'address_ambiguous'}.get(reason, reason)
    place.confirmed = True
    return place, None


def listing_place(provider, text, *, neighborhood=None):
    address = street_address(text)
    if address is None:
        return None, 'address_not_specific'
    return _listing_match(provider.search(address, NYC_SEARCH_CITY, 'en', bounds=NYC_BOUNDS), neighborhood)


def attach(leads, provider, session, *, now=None):
    """Set lead['commute'] on every lead. Returns a usage summary (request counts, statuses)."""
    document = session.document
    when = scenario(now)
    modes, mode_basis = requested_modes(document)
    base = {'source': getattr(provider, 'name', None), 'scenario': {'kind': when.kind, 'at': when.at.isoformat(),
            'key': scenario_key(when), 'label': SCENARIO_LABEL}, 'mode_basis': mode_basis, 'modes': [],
            'straight_line_km': None, 'destination': None, 'verified': False}
    summary = {'status': 'skipped', 'geocode_requests': 0, 'matrix_requests': 0, 'computed': 0}

    def mark(lead, status, **extra):
        lead['commute'] = {**base, 'status': status, **extra}

    if not leads:
        return summary
    if provider is None or not getattr(provider, 'available', False) or getattr(provider, 'name', None) != 'TravelTime':
        for lead in leads:
            mark(lead, 'unavailable')
        summary['status'] = 'unavailable'
        return summary
    dest, reason = destination_place(provider, session)
    if reason != 'no_destination' and not (dest is not None and session.destination is not None
                                          and session.destination.candidate.provider == provider.name):
        summary['geocode_requests'] += 1
    if dest is None:
        for lead in leads:
            if reason == 'destination_ambiguous':
                mark(lead, 'destination_not_located', destination_match='ambiguous')
            else:
                mark(lead, reason)
        summary['status'] = reason
        return summary
    base['destination'] = dest.label
    # Geocode distinct addresses of the first MAX_GEOCODED listings, a few at a time.
    texts = []
    for lead in leads:
        address = street_address(lead.get('address_text'))
        if address and address not in texts:
            texts.append(address)
    texts = texts[:MAX_GEOCODED]
    with ThreadPoolExecutor(max_workers=4) as pool:
        found = dict(zip(texts, pool.map(lambda text: provider.search(text, NYC_SEARCH_CITY, 'en', bounds=NYC_BOUNDS), texts)))
    summary['geocode_requests'] += len(texts)
    origins, by_lead = [], {}
    for lead in leads:
        address = street_address(lead.get('address_text'))
        if address is None:
            mark(lead, 'address_not_specific')
            continue
        if address not in found:
            mark(lead, 'not_computed')
            continue
        place, why = _listing_match(found[address], lead.get('neighborhood'))
        if place is None:
            mark(lead, 'address_not_located' if why == 'address_ambiguous' else why)
            continue
        if place not in origins:
            origins.append(place)
        by_lead[lead['lead_ref']] = place
    if not origins:
        summary['status'] = 'no_listing_located'
        return summary
    results = {}
    supported = [mode for mode in modes if mode in TRAVELTIME_MODES]
    for mode in supported:
        args = TravelSearch(destination_ref=dest.ref, origin_refs=[], modes=[mode], scenario=when,
                            threshold_minutes=SEARCH_RANGE_MINUTES)
        try:
            view = provider.calculate('matrix', dest, origins, args)
        except (ValueError, TypeError):
            view = None
        summary['matrix_requests'] += 1 if view is not None and view.request_count else 0
        journeys = {journey.origin_ref: journey for journey in (view.journeys if view is not None else [])}
        for origin in origins:
            journey = journeys.get(origin.ref)
            if journey is None:
                status = 'error' if view is None else (view.error_code or view.status if view.status != 'ok' else 'unknown')
                results[(origin.ref, mode)] = {'mode': mode, 'status': status, 'minutes': None}
            else:
                status = 'over_search_range' if journey.status == 'outside_search_range' else journey.status
                results[(origin.ref, mode)] = {'mode': mode, 'status': status,
                                               'minutes': round(journey.minutes, 1) if journey.minutes is not None else None}
    calculated = datetime.now(NEW_YORK).isoformat()
    for lead in leads:
        place = by_lead.get(lead['lead_ref'])
        if place is None:
            continue
        rows = [results.get((place.ref, mode)) or {'mode': mode, 'status': 'unsupported_mode', 'minutes': None}
                for mode in modes]
        verified = place.precise and dest.precise and not (place.simulated or dest.simulated
                                                           or getattr(provider, 'simulated', False))
        ok = any(row['status'] == 'ok' for row in rows)
        mark(lead, 'ok' if ok else 'no_result', modes=rows, straight_line_km=straight_line_km(place.point, dest.point),
             verified=verified, calculated_at=calculated)
        summary['computed'] += ok
    summary['status'] = 'ok' if summary['computed'] else 'no_result'
    return summary


MAX_PARTS = 12


def journey_row(journey):
    """A route as text: total minutes and the legs (mode, line, stops, minutes). No geometry."""
    parts = []
    for part in journey.parts:
        row = {'mode': part.mode, 'instructions': part.instructions[:160],
               'minutes': round(part.seconds / 60, 1) if part.seconds is not None else None,
               'distance_meters': round(part.distance_meters) if part.distance_meters is not None else None,
               'line': part.line, 'departure_stop': part.departure_stop, 'arrival_stop': part.arrival_stop}
        previous = parts[-1] if parts else None
        if part.mode == 'walk' and previous is not None and previous['mode'] == 'walk':
            # TravelTime splits a walk into street-by-street steps (live 2026-12-01: up to 9 in a row);
            # one walking leg keeps the rides visible within MAX_PARTS.
            for key in ('minutes', 'distance_meters'):
                previous[key] = None if previous[key] is None or row[key] is None else round(previous[key] + row[key], 1)
            previous['instructions'] = 'Walk'
            continue
        parts.append(row)
    status = 'over_search_range' if journey.status == 'outside_search_range' else journey.status
    return {'mode': journey.mode, 'status': status,
            'minutes': round(journey.minutes, 1) if journey.minutes is not None else None,
            'parts': parts[:MAX_PARTS], 'parts_omitted': max(0, len(parts) - MAX_PARTS)}


def listing_route(provider, session, address, modes, direction, when, *, destination=None, neighborhood=None):
    """Step-by-step TravelTime route between one shown listing and the confirmed destination.
    `destination` reuses a Place already located this turn. Returns (result dict, destination Place)."""
    result = {'status': 'error', 'error_code': None, 'journeys': [], 'straight_line_km': None, 'destination': None,
              'request_ids': [], 'request_count': 0, 'simulated': bool(getattr(provider, 'simulated', False))}
    if destination is None:
        destination, reason = destination_place(provider, session)
        if destination is None:
            status = {'no_destination': 'destination_required', 'destination_not_located': 'destination_not_located',
                      'destination_ambiguous': 'destination_not_located'}.get(reason)
            result.update(status=status or 'error', error_code=reason)
            return result, None
    result['destination'] = destination.label
    origin, reason = listing_place(provider, address, neighborhood=neighborhood) if address else (None, 'address_not_specific')
    if origin is None:
        result.update(status='listing_not_located' if reason in ('address_not_specific', 'address_not_located', 'address_ambiguous') else 'error',
                      error_code=reason)
        return result, destination
    supported = [mode for mode in modes if mode in TRAVELTIME_MODES]
    start, end = (origin, destination) if direction == 'to_destination' else (destination, origin)
    args = TravelSearch(destination_ref=end.ref, origin_refs=[start.ref], modes=supported, scenario=when,
                        threshold_minutes=SEARCH_RANGE_MINUTES)
    view = provider.calculate('route', end, [start], args)
    result.update(request_count=view.request_count, request_ids=[view.request_id] if view.request_id else [],
                  straight_line_km=straight_line_km(origin.point, destination.point),
                  simulated=result['simulated'] or view.simulated)
    if view.status != 'ok':
        result.update(status='limit_reached' if view.status == 'limit_reached' else
                      'unavailable' if view.status in ('unavailable', 'unsupported') else 'error',
                      error_code=view.error_code or view.status)
        return result, destination
    result['journeys'] = [journey_row(journey) for journey in view.journeys]
    result['status'] = 'ok' if any(row['status'] == 'ok' for row in result['journeys']) else 'no_result'
    return result, destination


def requested_time(direction, day=None, at=None, now=None):
    """The scenario for a listing route: the user's day/time when given (New York time), else the
    next weekday; 09:00 arriving at the destination, or 18:00 leaving it."""
    kind = 'arrival' if direction == 'to_destination' else 'departure'
    if day is None:
        day = scenario(now).at.date()
    hour, minute = (int(part) for part in (at or ('09:00' if kind == 'arrival' else '18:00')).split(':'))
    return TimeScenario(kind=kind, at=datetime.combine(day, clock(hour, minute), tzinfo=NEW_YORK))


def engine_routes(lead, document):
    """Rows for engine.route_minutes: one per mode with a TravelTime duration, bound to the current
    destination version, its key and this scenario. Unverified or missing durations are left out."""
    commute = lead.get('commute') or {}
    slot = document.requirements.destination
    if commute.get('status') != 'ok' or commute.get('verified') is not True or slot.value is None:
        return None
    routes = [{'verified': True, 'mode': row['mode'], 'minutes': row['minutes'],
               'destination_version': slot.version, 'destination_key': destination_key(slot),
               'scenario_ref': 'web_search', 'time_scenario': commute['scenario']['key'],
               'source': commute['source'], 'calculated_at': commute['calculated_at']}
              for row in commute.get('modes', []) if row.get('status') == 'ok' and row.get('minutes') is not None]
    return routes or None
