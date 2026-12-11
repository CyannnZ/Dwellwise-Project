"""Listing commutes via TravelTime: destination source rules, address strictness, one matrix
request per mode, and engine use of the minutes. Offline: a fake TravelTime adapter, no network."""
from datetime import datetime, timezone
import secrets
import unittest
from backend.app.domain.listings import lead_commute
from backend.app.domain.listings.shortlist import commute_cell
from backend.app.domain.listings.web_leads import assess_leads
from backend.app.domain.market import CommuteTools, GoogleMaps
from backend.app.domain.market.commute import destination_key
from backend.app.domain.market.contracts import ConfirmedDestination, GeoCandidate, Point
from backend.app.domain.market.travel_contracts import Journey, Place, RoutePart, TravelView
from backend.app.domain.requirements.updates import Change, UpdateRequest, apply_updates
from backend.app.sessions.store import Session

NYU = Point(latitude=40.7295, longitude=-73.9965)
ADDRESSES = {'123 W 4th St, New York, NY 10012': Point(latitude=40.7310, longitude=-74.0010),
             '45-10 Court Sq, Queens, NY 11101': Point(latitude=40.7470, longitude=-73.9440)}
MINUTES = {'transit': {'123 W 4th St, New York, NY 10012': 9.0, '45-10 Court Sq, Queens, NY 11101': 41.0},
           'walk': {'123 W 4th St, New York, NY 10012': 6.0}}


class FakeTravelTime:
    name = 'TravelTime'
    available = True
    simulated = False

    def __init__(self, destination_hits=1):
        self.searches, self.matrices, self.routes, self.destination_hits = [], [], [], destination_hits

    def search(self, query, city='', language='en', *, bounds=None):
        self.searches.append(query)
        view = TravelView(status='ok', checked_at=datetime.now(timezone.utc), endpoint='/geocoding/search', request_count=1)
        if query in ADDRESSES:
            view.places = [Place(ref=secrets.token_hex(16), label=query, point=ADDRESSES[query], precise=True)]
        elif query == '509 East 81st Street':
            view.places = [Place(ref=secrets.token_hex(16), label=f'{query}, {area}', point=NYU, precise=True)
                           for area in ('Paerdegat, Brooklyn, 11236', 'Upper East Side, Manhattan, 10028')]
        elif query == 'NYU Tandon':
            view.places = [Place(ref=secrets.token_hex(16), label=f'NYU {n}', point=NYU, precise=True)
                           for n in range(self.destination_hits)]
        view.status = 'ok' if view.places else 'not_found'
        return view

    def calculate(self, operation, dest, origins, args):
        if operation == 'route':
            start, = origins
            self.routes.append((args.scenario.kind, args.scenario.at, start.label, dest.label, list(args.modes)))
            view = TravelView(status='ok', checked_at=datetime.now(timezone.utc), endpoint='/routes', request_count=1,
                              request_id='r' * 32)
            for mode in args.modes:
                parts = [RoutePart(mode='walk', instructions='Walk to the station', seconds=300, distance_meters=400),
                         RoutePart(mode='walk', instructions='Turn left', seconds=60, distance_meters=80),
                         RoutePart(mode='public_transport', instructions='Take the 7', seconds=900, line='7',
                                   departure_stop='Court Sq', arrival_stop='Grand Central')] if mode == 'transit' else []
                view.journeys.append(Journey(origin_ref=start.ref, destination_ref=dest.ref, mode=mode, status='ok',
                                             minutes=21.0 if mode == 'transit' else 48.0, parts=parts))
            return view
        assert operation == 'matrix' and args.scenario.kind == 'arrival'
        mode, = args.modes
        self.matrices.append((mode, dest.point, [origin.label for origin in origins]))
        view = TravelView(status='ok', checked_at=datetime.now(timezone.utc), endpoint='/time-filter', request_count=1)
        for origin in origins:
            minutes = MINUTES.get(mode, {}).get(origin.label)
            view.journeys.append(Journey(origin_ref=origin.ref, destination_ref=dest.ref, mode=mode,
                                         status='ok' if minutes is not None else 'outside_search_range', minutes=minutes))
        return view


def make_session(*changes, provider='Google Maps', partial=False):
    session = Session(tools=CommuteTools(provider=GoogleMaps(None)))
    rows = [Change(**change, source='user_quote', confirmed=True, explicit_change=True, evidence_ref='user:1')
            for change in ({'field': 'destination', 'value': {'address': 'NYU Tandon', 'purpose': 'school'}, 'kind': 'soft'}, *changes)]
    outcome = apply_updates(session.document, UpdateRequest(request_id='r1', expected_version=0, changes=rows))
    assert outcome.status == 'applied', outcome.issues
    session.document = outcome.state
    session.destination = ConfirmedDestination(
        candidate=GeoCandidate(candidate_id='g' * 32, formatted_address='NYU Tandon School of Engineering',
                               point=Point(latitude=40.6942, longitude=-73.9866), partial_match=partial,
                               precision='ADDRESS_POINT', provider=provider),
        destination_key=destination_key(session.document),
        destination_version=session.document.requirements.destination.version,
        confirmed_at=datetime.now(timezone.utc), ambiguity_acknowledged=True)
    return session


def lead(ref, address, rent=2800):
    return {'lead_ref': ref * 32, 'url': f'https://example.com/{ref}', 'listed_rent': rent, 'currency': 'USD',
            'unit_kind': 'whole_unit', 'bedrooms': 1, 'observed_at': '2026-12-01T00:00:00+00:00',
            'verification': {'tier': 'static', 'rent_confirmed': True}, 'search_area': 'Astoria', 'address_text': address}


class LeadCommuteTests(unittest.TestCase):
    def test_resolve_same_street_per_listing_without_using_search_area(self):
        provider = FakeTravelTime()
        leads = [lead(key, '509 East 81st Street, 2-A') for key in 'abc']
        leads[0]['neighborhood'] = 'Upper East Side'
        leads[1]['neighborhood'] = 'Paerdegat'
        leads[2]['search_area'] = 'Upper East Side'
        lead_commute.attach(leads, provider, make_session())
        self.assertEqual(provider.searches.count('509 East 81st Street'), 1)
        self.assertEqual(provider.matrices[0][2], ['509 East 81st Street, Upper East Side, Manhattan, 10028',
                                                   '509 East 81st Street, Paerdegat, Brooklyn, 11236'])
        self.assertEqual(leads[2]['commute']['status'], 'address_not_located')
        self.assertEqual(lead_commute.street_address('509 East 81st Street, 2-A, New York, NY 10028'),
                         '509 East 81st Street, New York, NY 10028')

    def test_neighborhood_requires_one_exact_component(self):
        view = FakeTravelTime().search('509 East 81st Street')
        self.assertEqual(lead_commute._single_precise(view, neighborhood='East Side'), (None, 'ambiguous'))
        view.places.append(view.places[-1].model_copy())
        self.assertEqual(lead_commute._single_precise(view, neighborhood='Upper East Side'), (None, 'ambiguous'))

    def test_google_destination_is_geocoded_again_from_the_users_text(self):
        provider = FakeTravelTime()
        session = make_session()
        leads = [lead('a', '123 W 4th St Apt 5B, New York, NY 10012')]
        summary = lead_commute.attach(leads, provider, session)
        # The saved text went to TravelTime, never the Google point.
        self.assertEqual(provider.searches[0], 'NYU Tandon')
        self.assertTrue(all(dest == NYU for _, dest, _ in provider.matrices))
        self.assertEqual(summary['status'], 'ok')
        commute = leads[0]['commute']
        self.assertEqual(commute['modes'], [{'mode': 'transit', 'status': 'ok', 'minutes': 9.0}])
        self.assertEqual(commute['mode_basis'], 'default_transit')
        self.assertTrue(commute['verified'])
        self.assertAlmostEqual(commute['straight_line_km'], 0.4, delta=0.1)

    def test_traveltime_destination_is_used_without_another_search(self):
        provider = FakeTravelTime()
        session = make_session(provider='TravelTime')
        lead_commute.attach([lead('a', '123 W 4th St, New York, NY 10012')], provider, session)
        self.assertEqual(provider.searches, ['123 W 4th St, New York, NY 10012'])
        self.assertEqual(provider.matrices[0][1], session.destination.candidate.point)

    def test_ambiguous_destination_computes_nothing(self):
        provider = FakeTravelTime(destination_hits=2)
        leads = [lead('a', '123 W 4th St, New York, NY 10012')]
        lead_commute.attach(leads, provider, make_session())
        self.assertEqual(leads[0]['commute']['status'], 'destination_not_located')
        self.assertEqual(leads[0]['commute']['destination_match'], 'ambiguous')
        self.assertEqual((provider.searches, provider.matrices), (['NYU Tandon'], []))

    def test_missing_traveltime_match_does_not_invalidate_confirmation(self):
        session = make_session()
        leads = [lead('a', '123 W 4th St, New York, NY 10012')]
        provider = FakeTravelTime(destination_hits=0)
        lead_commute.attach(leads, provider, session)
        self.assertEqual(leads[0]['commute']['status'], 'destination_not_located')
        self.assertNotIn('destination_match', leads[0]['commute'])
        self.assertTrue(session.document.requirements.destination.confirmed)
        self.assertEqual(provider.matrices, [])

    def test_listing_without_a_street_number_is_not_guessed(self):
        provider = FakeTravelTime()
        leads = [lead('a', 'The Eagle, Long Island City'), lead('b', None)]
        lead_commute.attach(leads, provider, make_session())
        self.assertEqual([item['commute']['status'] for item in leads], ['address_not_specific'] * 2)
        self.assertEqual(provider.matrices, [])

    def test_unconnected_provider_is_reported_not_called(self):
        leads = [lead('a', '123 W 4th St, New York, NY 10012')]
        summary = lead_commute.attach(leads, GoogleMaps(None), make_session())
        self.assertEqual((summary['status'], leads[0]['commute']['status']), ('unavailable', 'unavailable'))

    def test_one_matrix_request_per_mode_and_the_cap_uses_the_fastest_mode(self):
        provider = FakeTravelTime()
        session = make_session({'field': 'commute_mode', 'value': ['transit', 'walk'], 'kind': 'soft'},
                               {'field': 'commute_cap', 'value': 30, 'kind': 'hard'})
        leads = [lead('a', '123 W 4th St, New York, NY 10012'), lead('b', '45-10 Court Sq, Queens, NY 11101'),
                 lead('c', 'Somewhere in Astoria')]
        lead_commute.attach(leads, provider, session)
        self.assertEqual([mode for mode, _, _ in provider.matrices], ['transit', 'walk'])
        self.assertEqual(len(provider.matrices[0][2]), 2)  # both located listings in one request
        b = leads[1]['commute']['modes']
        self.assertEqual(b, [{'mode': 'transit', 'status': 'ok', 'minutes': 41.0},
                             {'mode': 'walk', 'status': 'over_search_range', 'minutes': None}])
        failures = {}
        kept, _, excluded, _ = assess_leads(leads, session.document, failures=failures)
        # 41 min by transit exceeds the 30-minute hard cap; no commute stays unknown, never passes.
        self.assertEqual((excluded, failures), (1, {'commute_cap': 1}))
        fits = {item['lead_ref'][0]: item['fit'] for item in kept}
        self.assertIn('commute_cap', fits['a']['hard_met'])
        self.assertIn('commute_cap', fits['c']['hard_unknown'])

    def test_shortlist_cell_shows_minutes_or_the_reason(self):
        provider = FakeTravelTime()
        leads = [lead('a', '123 W 4th St, New York, NY 10012'), lead('c', 'Somewhere in Astoria')]
        lead_commute.attach(leads, provider, make_session())
        cell = commute_cell(leads[0])
        self.assertEqual((cell['status'], cell['minutes']), ('computed', {'transit': 9.0}))
        self.assertEqual(commute_cell(leads[1])['reason'], 'address_not_specific')

    def test_same_street_address_outside_the_city_is_not_a_second_candidate(self):
        def place(label):
            return Place(ref=secrets.token_hex(16), label=label, point=NYU, precise=True)
        view = TravelView(status='ok', checked_at=datetime.now(timezone.utc), endpoint='/geocoding/search', places=[
            place('31, East 1st Street, Manhattan, New York County, New York, 10003, United States'),
            place('31, East 1st Street, City of Mount Vernon, Westchester County, New York, 10550, United States')])
        found, reason = lead_commute._single_precise(view)
        self.assertEqual((found.label[:20], reason), ('31, East 1st Street,', None))
        view.places.append(place('31, East 1st Street, Brooklyn, New York, 11218, United States'))
        self.assertEqual(lead_commute._single_precise(view), (None, 'ambiguous'))  # two in the city: still ambiguous
        self.assertFalse(lead_commute.in_city(place('Main St, Jersey City, NJ 07302')))
        self.assertTrue(lead_commute.in_city(place('Example Campus, Manhattan')))  # no ZIP: not excluded

    def test_scenario_is_next_weekday_nine_new_york_time(self):
        friday = datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc)
        when = lead_commute.scenario(friday)
        self.assertEqual((when.kind, when.at.date().isoformat(), when.at.hour), ('arrival', '2026-12-07', 9))


class ListingCommuteToolTests(unittest.TestCase):
    """The model tool, through the real ToolRuntime boundary."""
    URL = 'https://example.com/a'

    def setUp(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from backend.app.core.config import Settings
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.settings = Settings(private_database=root / 'private.sqlite3', trace_dir=root / 'traces')
        self.provider = FakeTravelTime()
        self.session = make_session()
        self.session.tools.provider = self.provider
        self.session.shown_listings = [{'url': self.URL, 'address_text': '123 W 4th St Apt 2, New York, NY 10012'}]

    def runtime(self):
        from backend.app.tools import ToolContext, ToolRuntime
        return ToolRuntime(ToolContext(self.session, self.settings, advisor_turn=True))

    def call(self, runtime, **arguments):
        return runtime.invoke({'tool_name': 'listing_commute', 'expected_state_version': self.session.document.version,
                               'arguments': {'listing_url': self.URL, 'modes': ['transit'], **arguments}})

    def test_route_for_a_shown_listing_with_legs(self):
        result = self.call(self.runtime(), modes=['transit', 'walk'])
        self.assertEqual((result.execution_status, result.data_mode), ('success', 'current_route_scenario'))
        payload = result.payload
        self.assertEqual(payload.status, 'ok')
        self.assertEqual([(j['mode'], j['minutes']) for j in payload.journeys], [('transit', 21.0), ('walk', 48.0)])
        walk, ride = payload.journeys[0]['parts']  # consecutive walking steps merged into one leg
        self.assertEqual((walk['minutes'], walk['distance_meters'], ride['line']), (6.0, 480, '7'))
        kind, at, start, end, _ = self.provider.routes[0]
        # Listing to destination, arriving 09:00 by default, and the scenario says it is an assumption.
        self.assertEqual((kind, at.hour, start, end), ('arrival', 9, '123 W 4th St, New York, NY 10012', 'NYU 0'))
        self.assertIn('assumption', payload.scenario['label'])
        self.assertEqual(result.evidence_refs, ['traveltime:' + 'r' * 32])
        self.assertTrue(payload.scenario['default_time'])
        self.assertEqual(payload.scenario['destination_label'], 'NYU Tandon')
        self.assertEqual(payload.scenario['mode_order'], ['transit', 'walk'])

    def test_preserves_drive_first_for_an_explicit_departure(self):
        payload = self.call(self.runtime(), modes=['drive', 'transit'], direction='from_destination', time='18:30').payload
        self.assertEqual(payload.scenario['mode_order'], ['drive', 'transit'])
        self.assertFalse(payload.scenario['default_time'])
        self.assertEqual(payload.scenario['kind'], 'departure')

    def test_trip_back_at_the_users_time_and_destination_located_once(self):
        runtime = self.runtime()
        self.call(runtime, direction='from_destination', time='18:30')
        self.call(runtime, modes=['drive'])
        (kind, at, start, end, _), _ = self.provider.routes
        self.assertEqual((kind, at.strftime('%H:%M'), start, end), ('departure', '18:30', 'NYU 0', '123 W 4th St, New York, NY 10012'))
        self.assertEqual(self.provider.searches.count('NYU Tandon'), 1)

    def test_only_listings_the_user_has_seen(self):
        result = self.runtime().invoke({'tool_name': 'listing_commute', 'expected_state_version': self.session.document.version,
                                        'arguments': {'listing_url': 'https://example.com/other', 'modes': ['transit']}})
        self.assertEqual(result.payload.status, 'listing_not_shown')
        self.assertEqual((self.provider.searches, self.provider.routes), ([], []))

    def test_followup_keeps_listing_neighborhood_and_walk_first_comparison(self):
        from backend.app.agent.loop import remember_shown
        item = {'url': self.URL, 'address_text': '509 East 81st Street, 2-A'}
        remember_shown(self.session, {'leads': [item]})
        unresolved = self.call(self.runtime()).payload
        self.assertEqual((unresolved.status, unresolved.error_code), ('listing_not_located', 'address_ambiguous'))
        self.assertFalse(self.provider.routes)
        remember_shown(self.session, {'leads': [{**item, 'neighborhood': 'Upper East Side'}]})
        payload = self.call(self.runtime(), modes=['walk','transit']).payload
        self.assertEqual(payload.status, 'ok')
        self.assertEqual(payload.listing_address, item['address_text'])
        self.assertIn('Manhattan', self.provider.routes[0][2])
        self.assertEqual(payload.scenario['mode_order'], ['walk', 'transit'])

    def test_a_listing_the_user_shared_is_found_by_the_address_they_wrote(self):
        from backend.app.tools import ToolContext, ToolRuntime
        said = 'How long from 123 W 4th St #1A, New York, NY 10012 to school around 11 am?'
        runtime = ToolRuntime(ToolContext(self.session, self.settings, advisor_turn=True,
                                          source_segments=[{'source_ref': 'u:s1', 'text': said}]))
        result = runtime.invoke({'tool_name': 'listing_commute', 'expected_state_version': self.session.document.version,
                                 'arguments': {'address': '123 W 4th St #1A, New York, NY 10012', 'modes': ['transit'], 'time': '11:00'}})
        payload = result.payload
        self.assertEqual((payload.status, payload.listing_source, payload.listing_url), ('ok', 'user_message', None))
        self.assertEqual(self.provider.routes[0][2], '123 W 4th St, New York, NY 10012')  # unit part removed before geocoding

    def test_an_address_the_user_never_wrote_is_refused(self):
        result = self.call(self.runtime(), listing_url=None, address='500 Madeup Ave, New York, NY 10001')
        self.assertEqual(result.payload.status, 'address_not_in_message')
        self.assertEqual((self.provider.searches, self.provider.routes), ([], []))

    def test_an_address_from_an_earlier_user_message_counts(self):
        self.session.messages.append({'request_id': 'm1', 'role': 'user', 'text': 'I also like 45-10 Court Sq, Queens, NY 11101.'})
        self.session.messages.append({'request_id': 'm2', 'role': 'assistant', 'text': 'What about 9 Fake St, New York, NY 10001?'})
        self.assertEqual(self.call(self.runtime(), listing_url=None, address='45-10 Court Sq, Queens, NY 11101').payload.status, 'ok')
        # The advisor's own words are not the user's.
        self.assertEqual(self.call(self.runtime(), listing_url=None, address='9 Fake St, New York, NY 10001').payload.status,
                         'address_not_in_message')

    def test_exactly_one_way_to_name_the_listing(self):
        self.assertEqual(self.call(self.runtime(), address='45-10 Court Sq, Queens, NY 11101').error_code, 'invalid_input')
        self.assertEqual(self.call(self.runtime(), listing_url=None).error_code, 'invalid_input')

    def test_three_calls_per_turn(self):
        runtime = self.runtime()
        for _ in range(3):
            self.assertEqual(self.call(runtime).execution_status, 'success')
        self.assertEqual(self.call(runtime).error_code, 'listing_commute_turn_limit')

    def test_unavailable_without_traveltime_or_a_confirmed_destination(self):
        self.session.tools.provider = GoogleMaps(None)
        self.assertEqual(self.call(self.runtime()).error_code, 'maps_not_configured')
        self.session.tools.provider = self.provider
        self.assertEqual(self.call(self.runtime(), time='25:00').error_code, 'invalid_input')
        self.assertEqual(self.call(self.runtime(), day='2020-01-01').payload.status, 'time_out_of_range')


if __name__ == '__main__':
    unittest.main()
