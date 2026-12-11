"""Trusted UI workflow tools; generated ids never grant model confirmation."""
import re
import time
from datetime import datetime, timedelta, timezone
from ..core.errors import ApiError
from ..domain.market.commute import destination_key
from ..domain.market.contracts import ConfirmedDestination, GeoCandidate
from ..domain.market.geocoding import preserve_address_from_source, requested_address
from ..domain.market.travel_contracts import AdvisorPlaceView, NYC_SEARCH_CITY, TravelView
from ..domain.market.traveltime import TravelTime
from ..domain.market.google_places import GooglePlaces, google_view
from ..workflow.advisor_intake import has_confirmed_destination, saved_destination_ref

PLACE_TTL_SECONDS = 1800
NYC_SEARCH_BOUNDS = '40.47,-74.27,40.93,-73.68'
# Busy or failing provider: worth trying again later. Not here, and never retried: the local daily
# quota (local_limit_reached), rejected credentials (provider_auth) and missing configuration.
RETRYABLE_PLACE_ERRORS = frozenset({'provider_rate_limit', 'provider_paused', 'local_rate_limit',
                                    'provider_http_error', 'provider_response_error', 'provider_timeout',
                                    'invalid_provider_payload'})


def place_retryable(view):
    return view is not None and view.status in ('limit_reached', 'error', 'unavailable') and view.error_code in RETRYABLE_PLACE_ERRORS


def search_phrase(query, hint):
    return f'{query}, {hint}' if hint and hint not in query else query


def _non_latin(text):
    return any(ord(char) > 0x24F and char.isalpha() for char in text)


def alternate_phrase(query, alternate, hint, source_text):
    """One generic retry with another written form of the same place name.

    The alternate name is model-supplied knowledge (an English/romanized/official
    name), so it may not add facts the user never gave: no digits absent from the
    user's message (street numbers, ZIPs, unit numbers). A hint written in another
    script than the alternate is dropped instead of being translated by the host.
    """
    if not alternate:
        return None
    alternate = ' '.join(alternate.split())
    if alternate.casefold() == query.casefold():
        return None
    if any(char.isdigit() and char not in source_text for char in alternate):
        raise ApiError(422, 'alternate_name_adds_details', 'An alternate name cannot add a street number or ID that the original text does not contain.')
    if hint and _non_latin(hint) != _non_latin(alternate):
        hint = None
    return search_phrase(alternate, hint)


def provider(runtime):
    value=runtime.context.session.tools.provider
    if not isinstance(value,TravelTime):raise ApiError(503,'travel_not_configured','TravelTime is not configured.')
    return value


def travel_search_places(runtime,args,_approval):
    if args.purpose == 'google_places':
        maps = GooglePlaces(runtime.context.settings)
    elif args.purpose == 'commute':
        maps = provider(runtime)
    else:
        maps = search_provider(runtime)
    view = maps.search(args.query, args.city, args.language)
    for candidate in view.places:
        candidate._user_query = args.query
    remember_places(runtime.context.session, view.places)
    return view


def search_provider(runtime):
    settings = runtime.context.settings
    return GooglePlaces(settings) if settings.google_maps_proxy_key else provider(runtime)


def travel_nearby(runtime, args, _approval):
    center = place(runtime, args.center_ref)
    return GooglePlaces(runtime.context.settings).nearby(center, args)


def compact(text):
    return re.sub(r'\s+', '', text or '').casefold()


def destination_search_terms(runtime, args):
    session = runtime.context.session
    if args.source_ref == saved_destination_ref(session):
        value = session.document.requirements.destination.value
        if args.area_hint or args.detail_hint or args.alternate_query or args.query not in (None, value.address):
            raise ApiError(422, 'saved_destination_mismatch', 'Use the full address confirmed in the current project.')
        return value.address, None, value.address, value.purpose
    segments = {item['source_ref']: item['text'] for item in runtime.context.source_segments}
    query = (args.query or '').strip()
    hint = args.area_hint.strip() if args.area_hint else None
    source_text = segments.get(args.source_ref, '')
    # The query must still be the user's own words from this message, but a place name may span
    # two segments ("就按 Court Square 地铁站" is split before the Chinese "地铁站"), and spacing
    # may differ ("Court Square地铁站"). Compare against the whole message without whitespace.
    whole = ' '.join(segments.values())
    if len(query) < 2 or compact(query) not in compact(whole):
        raise ApiError(422, 'place_query_not_in_message', 'The place query must use text from this turn of the conversation.')
    if compact(query) not in compact(source_text):
        source_text = whole
    if args.area_hint and (len(hint) < 2 or compact(hint) not in compact(whole)):
        raise ApiError(422, 'place_query_not_in_message', 'The neighborhood hint must use text from this turn of the conversation.')
    if args.detail_hint and (len(args.detail_hint.strip()) < 2 or compact(args.detail_hint) not in compact(whole)):
        raise ApiError(422, 'place_query_not_in_message', 'The school or department detail must use text from this turn of the conversation.')
    return preserve_address_from_source(query, source_text), hint, source_text, args.purpose


def detail_phrase(search, detail):
    """The place searched together with the department or programme the user named with it."""
    detail = ' '.join((detail or '').split())
    return f'{search} {detail}' if detail and compact(detail) not in compact(search) else None


def repeated_street(saved, query):
    """Allow street abbreviations without discarding a changed building, borough or ZIP."""
    def key(value):
        street, _, locality = value.replace('，', ',').partition(',')
        address = requested_address(street)
        if address:
            return address, ' '.join(locality.casefold().split())
        return None
    previous = key(saved)
    return previous is not None and previous == key(query)


def travel_find_destination(runtime, args, _approval):
    if runtime.advisor_place_search_started:
        raise ApiError(429, 'advisor_place_search_limit', 'A place search was already requested this turn.')
    query, hint, source_text, purpose = destination_search_terms(runtime, args)
    address_checked = requested_address(query) is not None
    session = runtime.context.session
    saved_lookup = args.source_ref == saved_destination_ref(session)
    slot = session.document.requirements.destination
    same_purpose = has_confirmed_destination(session) and (not purpose or purpose == slot.value.purpose)
    # A repeated street is context for the existing project. Listing routes use the saved
    # address directly, even after the transient Google reference expires.
    if (not saved_lookup and same_purpose and session.destination_place_id and address_checked
            and not (hint or args.detail_hint or args.broad_place or args.alternate_query)
            and repeated_street(slot.value.address, query)):
        runtime.advisor_place_search_started = True
        existing = google_view('confirmed_destination', status='ok')
        return AdvisorPlaceView(**existing.model_dump(), address_checked=True, purpose=slot.value.purpose)

    maps = search_provider(runtime)
    alternate_text = None if address_checked or isinstance(maps, GooglePlaces) else alternate_phrase(query, args.alternate_query, hint, source_text)
    runtime.advisor_place_search_started = True
    plain = query if address_checked else search_phrase(query, hint)
    detailed = None if address_checked else detail_phrase(plain, args.detail_hint)
    search = detailed or plain
    # What a background watch repeats if the provider stays busy (the same search, nothing added).
    runtime.place_search_plan = {'search': search, 'language': language_of(search), 'query': query,
                                 'purpose': purpose, 'address_checked': address_checked}
    broad = args.broad_place and not address_checked
    runtime.place_search_plan['broad_place'] = broad
    first = search_specific_places(maps, search, language_of(search), broad=broad)
    if detailed and first.status == 'not_found':
        # Nothing for the department or programme: show the place name's own matches instead.
        second = search_specific_places(maps, plain, language_of(plain), broad=broad)
        view = AdvisorPlaceView(**second.model_dump(exclude={'places'}), places=second.places,
                                detail_dropped=bool(second.request_count), earlier_request_id=first.request_id)
        view.request_count += first.request_count
    elif alternate_text and first.status == 'not_found':
        second = search_specific_places(maps, alternate_text, language_of(alternate_text), broad=broad)
        view = AdvisorPlaceView(**second.model_dump(exclude={'places'}), places=second.places, alternate_name_searched=bool(second.request_count),
                                earlier_request_id=first.request_id)
        view.request_count += first.request_count
    else:
        view = AdvisorPlaceView(**first.model_dump(exclude={'places'}), places=first.places, address_checked=address_checked)
    for candidate in view.places:
        candidate._user_query = query
    view.areas_only = bool(view.places) and not any(candidate.precise for candidate in view.places)
    view.purpose = purpose
    remember_places(session, view.places)
    # Different wording may still identify exactly the same Google place. Never infer
    # identity from a single search hit when a user supplies a new destination.
    same_id = (same_purpose and session.destination_place_id and len(view.places) == 1
               and view.places[0].provider == 'Google Maps'
               and view.places[0]._provider_place_id == session.destination_place_id)
    if (saved_lookup or same_id) and view.status == 'ok':
        # Renew only an identifiable previous choice, never the first search hit.
        matches = [p for p in view.places if not p.simulated and p.precise and not p.input_postcode
                   and (p.source_type != 'GEOMETRIC_CENTER' or session.destination_place_id)
                   and 40.47 <= p.point.latitude <= 40.93 and -74.27 <= p.point.longitude <= -73.68
                   and (p._provider_place_id == session.destination_place_id if session.destination_place_id else
                        p.label.casefold() == query.casefold() or (address_checked and len(view.places) == 1))]
        if len(matches) == 1:
            bind_confirmed_destination(session, matches[0])
            view.places = matches
    return view


def bind_confirmed_destination(session, place):
    session.destination = ConfirmedDestination(
        candidate=GeoCandidate(candidate_id=place.ref, formatted_address=place.label, point=place.point,
            partial_match=False, precision='ADDRESS_POINT', provider=place.provider),
        destination_version=session.document.requirements.destination.version,
        destination_key=destination_key(session.document), confirmed_at=datetime.now(timezone.utc), ambiguity_acknowledged=True)
    if place.provider == 'Google Maps':
        session.destination._expires_at = session.travel_places[place.ref][1] + PLACE_TTL_SECONDS
    session.destination_place_id = place._provider_place_id
    place.confirmed = True


def language_of(text):
    return 'zh-CN' if any('一' <= char <= '鿿' for char in text) else 'en'


def search_specific_places(maps, query, language, broad=False):
    options = {'review_address': True} if isinstance(maps, GooglePlaces) else {}
    view = maps.search(query, NYC_SEARCH_CITY, language, bounds=NYC_SEARCH_BOUNDS, **options)
    # A city or neighbourhood fallback is not a branch or a specific destination. Only when the
    # user named a broad place, and nothing specific matched, are those places kept so the user
    # can say which one they mean; they are never confirmable as the destination.
    exact = [candidate for candidate in view.places if candidate.precise]
    if not exact and broad:
        exact = list(view.places)
    view.places = exact[:6]
    if view.status == 'ok' and not view.places:
        view.status = 'not_found'
    return view


def remember_places(session, candidates):
    now = time.monotonic()
    session.travel_places = {ref: item for ref, item in session.travel_places.items()
                             if now - item[1] < PLACE_TTL_SECONDS}
    for candidate in candidates:
        session.travel_places[candidate.ref] = (candidate, now)
    while len(session.travel_places) > 60:
        session.travel_places.pop(next(iter(session.travel_places)))


def live_place(session, ref):
    item = session.travel_places.get(ref)
    return item[0] if item and time.monotonic() - item[1] < PLACE_TTL_SECONDS else None


def place(runtime,ref,confirmed=True):
    candidate = live_place(runtime.context.session, ref)
    if candidate is None:raise ApiError(409,'place_expired','The location candidate has expired. Search and confirm again.')
    if confirmed and not candidate.confirmed:raise ApiError(409,'place_confirmation_required','Check and confirm the location first.')
    return candidate


def travel_confirm_place(runtime,args,_approval):
    selected=place(runtime,args.ref,False)
    selected.confirmed=True
    if selected.provider == 'Google Maps':
        return google_view('local_confirmation', status='ok', places=[selected], simulated=selected.simulated)
    return TravelView(status='ok',checked_at=datetime.now(timezone.utc),endpoint='local_confirmation',places=[selected],simulated=selected.simulated)


def calculate(runtime,args,operation):
    dest=place(runtime,args.destination_ref)
    origins=[place(runtime,ref) for ref in args.origin_refs]
    if dest.ref in args.origin_refs:raise ApiError(422,'same_endpoint','The origin and destination cannot be the same.')
    google = [p.provider == 'Google Maps' for p in [dest, *origins]]
    if any(google):
        # Google content stays within Google services: Google points never go to TravelTime,
        # and Google routes are text only until a Google basemap is available.
        if not all(google):
            raise ApiError(422, 'commute_source_mixed', 'The origin and destination must come from the same map service. Use Google place search to choose another origin.')
        if operation != 'route' or len(origins) != 1:
            raise ApiError(422, 'google_route_only', 'Google places currently support only a text route from one origin to the destination.')
        return GooglePlaces(runtime.context.settings).route(origins[0], dest, args)
    if operation=='isochrone' and origins:raise ApiError(422,'unexpected_origins','A commute range only needs the center location.')
    if operation=='route' and len(origins)!=1:raise ApiError(422,'one_origin_required','A detailed route needs exactly one origin.')
    if operation=='matrix' and (not origins or len(args.modes)!=1):raise ApiError(422,'matrix_scope','A travel-time matrix needs origins and exactly one travel mode.')
    return provider(runtime).calculate(operation,dest,origins,args)


LISTING_COMMUTE_PER_TURN = 3


def shown_listing(runtime, url):
    """A listing the user has seen: this turn's search results first, then earlier shown_listings."""
    for record in reversed(runtime.records.values()):
        if record.tool_name == 'search_listing_pages' and record.payload is not None:
            for lead in record.payload.leads:
                if lead.url == url:
                    return {'url': lead.url, 'address_text': lead.address_text, 'neighborhood': lead.neighborhood}
    return next((item for item in reversed(runtime.context.session.shown_listings) if item.get('url') == url), None)


def listing_commute(runtime, args, _approval):
    """Model tool: TravelTime route between a shown listing and the confirmed destination."""
    from ..domain.listings import lead_commute
    calls = getattr(runtime, 'listing_commute_calls', 0)
    if calls >= LISTING_COMMUTE_PER_TURN:
        raise ApiError(429, 'listing_commute_turn_limit', f'At most {LISTING_COMMUTE_PER_TURN} listing commutes per turn.')
    runtime.listing_commute_calls = calls + 1
    session = runtime.context.session
    now = datetime.now(lead_commute.NEW_YORK)
    base = {'listing_url': args.listing_url, 'direction': args.direction, 'calculated_at': now.isoformat()}
    default = args.day is None and args.time is None
    try:
        when = lead_commute.requested_time(args.direction, datetime.fromisoformat(args.day).date() if args.day else None, args.time)
    except ValueError:
        raise ApiError(422, 'invalid_time', 'Use a real calendar day (YYYY-MM-DD) and HH:MM.')
    label = ('Arriving 09:00' if when.kind == 'arrival' else 'Leaving 18:00') + ' on the next weekday (New York time); a fixed assumption, not the user\'s schedule' \
        if default else f"{'Arriving' if when.kind == 'arrival' else 'Leaving'} {when.at.strftime('%a %Y-%m-%d %H:%M')} New York time, as asked"
    # Snapshot the comparison context so restored turns keep their own mode order and destination.
    destination = session.document.requirements.destination
    base['scenario'] = {'kind': when.kind, 'at': when.at.isoformat(), 'label': label, 'default_time': default,
                        'mode_order': args.modes,
                        'destination_label': destination.value.address if destination.confirmed and destination.value else None}
    if args.listing_url is not None:
        listing = shown_listing(runtime, args.listing_url)
        if listing is None:
            return {**base, 'status': 'listing_not_shown', 'error_code': 'listing_not_shown'}
        base['listing_source'] = 'shown_listing'
    else:
        # A listing the user found themselves (a shared link or screenshot): its address must be the
        # user's own words, this turn or one of their recent messages, so the model cannot supply an
        # address nobody gave.
        own = [segment['text'] for segment in runtime.context.source_segments]
        own += [message.get('text') or '' for message in runtime.context.session.messages[-40:] if message.get('role') == 'user']
        if compact(args.address) not in compact(' '.join(own)):
            return {**base, 'status': 'address_not_in_message', 'error_code': 'address_not_in_message'}
        listing = {'url': None, 'address_text': args.address}
        base['listing_source'] = 'user_message'
    base['listing_address'] = listing.get('address_text')
    if not (now - timedelta(hours=1) <= when.at <= now + timedelta(days=14)):
        return {**base, 'status': 'time_out_of_range', 'error_code': 'time_out_of_range',
                'limitations': ['TravelTime estimates cover from now to 14 days ahead.']}
    maps = session.tools.provider
    if getattr(maps, 'name', None) != 'TravelTime' or not maps.available:
        return {**base, 'status': 'unavailable', 'error_code': 'maps_not_configured'}
    key = (destination_key(session.document), session.document.requirements.destination.version)
    cached = getattr(runtime, 'commute_destination', None)
    result, place = lead_commute.listing_route(maps, session, listing.get('address_text'), args.modes, args.direction, when,
                                               neighborhood=listing.get('neighborhood'),
                                               destination=cached[1] if cached and cached[0] == key else None)
    if place is not None:
        runtime.commute_destination = (key, place)
    limitations = ['A TravelTime estimate for this time, not a live trip; the distance is a straight line between the two located points.']
    if result['error_code'] == 'address_ambiguous':
        limitations.append('More than one building has this address. Ask for the listing ZIP or borough, not the workplace.')
    elif result['status'] == 'listing_not_located':
        limitations.append('Only a numbered street address on the listing page is located; a building name or area is never guessed.')
    return {**base, **result, 'limitations': limitations}


def travel_isochrone(runtime,args,_approval):return calculate(runtime,args,'isochrone')
def travel_matrix(runtime,args,_approval):return calculate(runtime,args,'matrix')
def travel_route(runtime,args,_approval):return calculate(runtime,args,'route')
