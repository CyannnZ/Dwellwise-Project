"""Listing search orchestration: parallel areas, bounded recovery, honest match levels and the
host-built comparison. Offline: a fake hosted search, a patched area catalog, no network."""
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from backend.app.core.config import Settings
from backend.app.core.errors import ApiError
from backend.app.domain.market import CommuteTools, GoogleMaps
from backend.app.domain.requirements.updates import Change, UpdateRequest, apply_updates
from backend.app.llm.client import ModelReply
from backend.app.sessions.store import Session
from backend.app.tools import ToolContext, ToolRuntime
from backend.tests.search_fixture import lead
from data_pipeline.demo import create_fixture

AREAS = ('Astoria', 'Long Island City', 'Sunnyside', 'Woodside', 'Queens')


def fake_catalog(_settings, area_id):
    for name in AREAS:
        if name.casefold() == area_id.replace('_', ' ').casefold():
            return name
    raise ApiError(422, 'unknown_area', 'not in catalog')


def unit(area, n, focus='default', **extra):
    slug = area.lower().replace(' ', '-')
    site = 'streeteasy.com' if focus == 'default' else 'leasing-office.example.org'
    return lead(f'https://{site}/rental/{slug}-{n}', address_text=f'{n} {area} Ave', **extra)


class AreaSearch:
    """Answers each hosted search with the leads planned for (area, focus); thread-safe."""
    def __init__(self, plan, barrier=None):
        self.plan, self.barrier, self.calls, self.lock = plan, barrier, [], threading.Lock()

    def web_search(self, **kwargs):
        body = json.loads(kwargs['message'])
        with self.lock:
            self.calls.append(body)
        if self.barrier is not None:
            self.barrier.wait()  # proves the area searches run at the same time
        focus = body.get('source_focus', 'default')
        rows = self.plan.get((body['area'], focus), [])
        urls = [row['url'] for row in rows]
        output = [{'type': 'web_search_call', 'status': 'completed',
                   'action': {'type': 'search', 'query': 'q', 'sources': [{'type': 'url', 'url': url} for url in urls]}}]
        output += [{'type': 'web_search_call', 'status': 'completed', 'action': {'type': 'open_page', 'url': url}} for url in urls]
        return ModelReply(output=output, text=json.dumps({'leads': rows, 'notes': ''}), status='completed',
                          input_tokens=500, output_tokens=100, cached_input_tokens=0, model='test-model')


class SearchRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch('requests.sessions.Session.request', side_effect=AssertionError('Remote requests forbidden')))
        self.enterContext(patch('backend.app.tools.runtime.samples_approved', return_value=True))
        self.enterContext(patch('backend.app.tools.web_search.area_in_catalog', side_effect=fake_catalog))
        self.db = create_fixture(self.root / 'fixture.sqlite3')

    def settings(self, **extra):
        values = dict(database=self.db, trace_dir=self.root / 'traces', private_database=self.root / 'private.sqlite3',
                      openai_api_key='test-key', openai_model='test-model', web_search_enabled=True,
                      web_search_max_calls_per_turn=3, web_search_daily_call_limit=60)
        values.update(extra)
        return Settings(**values)

    def session(self, *changes):
        session = Session(tools=CommuteTools(provider=GoogleMaps(None)))
        if changes:
            rows = [Change(**change, source='user_quote', confirmed=True, explicit_change=True, evidence_ref='user:1') for change in changes]
            outcome = apply_updates(session.document, UpdateRequest(request_id='r1', expected_version=0, changes=rows))
            self.assertEqual(outcome.status, 'applied', outcome.issues)
            session.document = outcome.state
        return session

    def search(self, client, arguments, *, session=None, **settings):
        session = session or self.session()
        runtime = ToolRuntime(ToolContext(session, self.settings(**settings), advisor_turn=True, search_client=client))
        result = runtime.invoke({'tool_name': 'search_listing_pages', 'expected_state_version': session.document.version,
                                 'arguments': arguments})
        self.assertEqual(result.execution_status, 'success', result.error_code)
        return result.payload

    def test_first_checked_page_does_not_wait_for_slow_first_url(self):
        from concurrent.futures import ThreadPoolExecutor
        from backend.app.tools.page_reader import PageReader
        release, received = threading.Event(), threading.Event()
        frames = []
        class Reader(PageReader):
            def read_static(self, item):
                if item['url'].endswith('-1'):
                    release.wait(5)
                return self.matched('static', [], {'rent_confirmed': True})
        def preview(event):
            frames.append(event['listings'])
            received.set()
        client = AreaSearch({('Astoria','default'): [unit('Astoria', 1), unit('Astoria', 2)]})
        runtime = ToolRuntime(ToolContext(self.session(), self.settings(web_search_recovery_rounds=0),
            advisor_turn=True, search_client=client, page_reader=Reader(renderer=None), on_listing_preview=preview))
        with ThreadPoolExecutor(max_workers=1) as pool:
            task = pool.submit(runtime.invoke, {'tool_name':'search_listing_pages','expected_state_version':0,
                                               'arguments':{'area_ids':['Astoria']}})
            try:
                self.assertTrue(received.wait(3))
                self.assertFalse(task.done())
                self.assertEqual([row['url'] for row in frames[0]], [unit('Astoria', 2)['url']])
            finally:
                release.set()
            result = task.result(timeout=5)
        self.assertEqual(result.execution_status, 'success')
        self.assertEqual([len(frame) for frame in frames], [1, 2])
        self.assertEqual([lead.url for lead in result.payload.leads], [unit('Astoria', n)['url'] for n in (1, 2)])
        self.assertEqual(len(client.calls), 1)

    def test_recovery_can_supply_first_preview_without_leaking_unchecked_or_risky_units(self):
        from backend.app.tools.page_reader import PageReader
        class Reader(PageReader):
            def read_static(self, item):
                if item['url'].endswith('-1'):
                    return {'status': 'unread', 'attempts': [{'status': 'blocked'}]}
                return self.matched('static', [], {'rent_confirmed': True})
        frames = []
        client = AreaSearch({('Astoria','default'): [unit('Astoria', 1)],
            ('Astoria','other_sources'): [unit('Astoria', 2, 'other_sources', risk_signals=['upfront_payment']),
                                           unit('Astoria', 3, 'other_sources')]})
        runtime = ToolRuntime(ToolContext(self.session(), self.settings(), advisor_turn=True,
            search_client=client, page_reader=Reader(renderer=None), link_checker=lambda url: 'unverified',
            on_listing_preview=frames.append))
        result = runtime.invoke({'tool_name':'search_listing_pages','expected_state_version':0,
                                 'arguments':{'area_ids':['Astoria']}})
        self.assertEqual(result.execution_status, 'success')
        self.assertEqual(len(client.calls), 2)
        self.assertEqual([(event['round'], [row['url'] for row in event['listings']]) for event in frames],
                         [(2, [unit('Astoria', 3, 'other_sources')['url']])])

    def test_preview_arrives_while_recovery_is_blocked_and_only_includes_checked_links(self):
        from concurrent.futures import ThreadPoolExecutor
        waiting, release = threading.Event(), threading.Event()
        frames = []
        class SlowSearch(AreaSearch):
            def web_search(self, **kwargs):
                if self.calls:
                    waiting.set()
                    release.wait(8)
                return super().web_search(**kwargs)
        client = SlowSearch({('Astoria','default'): [unit('Astoria', 1), unit('Astoria', 2)],
                             ('Astoria','other_sources'): [unit('Astoria', 3, 'other_sources')]})
        runtime = ToolRuntime(ToolContext(self.session(), self.settings(), advisor_turn=True, search_client=client,
            link_checker=lambda url: 'unverified' if url.endswith('-2') else 'ok', on_listing_preview=frames.append))
        with ThreadPoolExecutor(max_workers=1) as pool:
            task = pool.submit(runtime.invoke, {'tool_name':'search_listing_pages', 'expected_state_version':0,
                                               'arguments':{'area_ids':['Astoria']}})
            try:
                self.assertTrue(waiting.wait(5))
                self.assertFalse(task.done())
                self.assertEqual(len(frames), 1)
                self.assertEqual(len(frames[0]['listings']), 1)
                self.assertEqual(set(frames[0]['listings'][0]), {'title','domain','url','listed_rent','bedrooms','observed_at'})
            finally:
                release.set()
            result = task.result(timeout=5)
        self.assertEqual(len(result.payload.leads), 3)
        self.assertEqual([len(f['listings']) for f in frames], [1, 2])
        self.assertIsNotNone(result.payload.candidate_reference)

    def test_stop_after_preview_skips_recovery_and_commute(self):
        stop = threading.Event()
        client = AreaSearch({('Astoria','default'): [unit('Astoria', 1)]})
        runtime = ToolRuntime(ToolContext(self.session(), self.settings(), advisor_turn=True, search_client=client,
            link_checker=lambda url: 'ok', on_listing_preview=lambda event: stop.set(), cancelled=stop.is_set))
        with patch('backend.app.tools.web_search.listing_commutes') as commute:
            runtime.invoke({'tool_name':'search_listing_pages','expected_state_version':0,'arguments':{'area_ids':['Astoria']}})
        self.assertTrue(stop.is_set())
        self.assertEqual(len(client.calls), 1)
        commute.assert_not_called()

    def test_several_areas_are_searched_in_parallel_and_merged_into_one_candidate_set(self):
        client = AreaSearch({('Astoria', 'default'): [unit('Astoria', 1), unit('Astoria', 2)],
                             ('Long Island City', 'default'): [unit('Long Island City', 1), unit('Long Island City', 2)],
                             ('Sunnyside', 'default'): [unit('Sunnyside', 1)]}, barrier=threading.Barrier(3, timeout=10))
        payload = self.search(client, {'area_ids': ['Astoria', 'long_island_city', 'Sunnyside']})
        self.assertEqual(sorted(call['area'] for call in client.calls), ['Astoria', 'Long Island City', 'Sunnyside'])
        self.assertEqual(len(payload.leads), 5)
        # Interleaved: the first three leads come from three different areas.
        self.assertEqual([item.search_area for item in payload.leads[:3]], ['Astoria', 'Long Island City', 'Sunnyside'])
        self.assertIsNotNone(payload.candidate_reference)
        self.assertEqual(payload.coverage['stop_reason'], 'target_met')
        self.assertEqual((payload.coverage['rounds'], payload.coverage['area_searches']), (1, 3))
        self.assertEqual(len({item.lead_ref for item in payload.leads}), 5)

    def test_too_few_listings_broaden_once_to_the_named_nearby_areas(self):
        client = AreaSearch({('Astoria', 'default'): [unit('Astoria', 1)],
                             ('Long Island City', 'default'): [unit('Long Island City', 1)],
                             ('Sunnyside', 'default'): [unit('Sunnyside', 1)]})
        payload = self.search(client, {'area_ids': ['Astoria'], 'fallback_area_ids': ['Long Island City', 'Sunnyside', 'Nowhere']})
        self.assertEqual([call['area'] for call in client.calls][0], 'Astoria')
        self.assertEqual(sorted(call['area'] for call in client.calls[1:]), ['Long Island City', 'Sunnyside'])
        coverage = payload.coverage
        self.assertEqual((coverage['rounds'], coverage['broadened'], coverage['stop_reason'], coverage['viable']), (2, True, 'target_met', 3))
        self.assertEqual(coverage['relaxed_preferences'], [])  # no area preference was set, nothing relaxed
        self.assertEqual([row['round'] for row in payload.areas_searched], [1, 2, 2])

    def test_unverified_inventory_cannot_stop_recovery_before_any_preview(self):
        rows = [lead('https://streeteasy.com/building/example', unit_label=str(n), page_type='unit_on_availability_page')
                for n in (1, 2, 3, 4)]
        client = AreaSearch({('Astoria', 'default'): rows,
                             ('Astoria', 'other_sources'): [unit('Astoria', 5, focus='other')]})
        frames = []
        runtime = ToolRuntime(ToolContext(self.session(), self.settings(), advisor_turn=True, search_client=client,
            link_checker=lambda url: 'unverified' if 'streeteasy.com' in url else 'ok', on_listing_preview=frames.append))
        result = runtime.invoke({'tool_name': 'search_listing_pages', 'expected_state_version': 0,
                                 'arguments': {'area_ids': ['Astoria']}})
        self.assertEqual(result.payload.coverage['rounds'], 2)
        self.assertEqual([len(f['listings']) for f in frames], [1])
        self.assertEqual(frames[0]['round'], 2)
        self.assertEqual(len(result.payload.leads), 5)

    def test_recovery_remembers_opened_sites_even_if_every_unit_was_rejected(self):
        from backend.app.tools.web_search import search_instructions
        prompts = []
        class CaptureSearch(AreaSearch):
            def web_search(self, **kwargs):
                prompts.append(kwargs['instructions'])
                return super().web_search(**kwargs)
        client = CaptureSearch({('Astoria', 'default'): [unit('Astoria', 1, page_status='unavailable')],
                                ('Astoria', 'other_sources'): [unit('Astoria', 2, focus='other')]})
        payload = self.search(client, {'area_ids': ['Astoria']})
        self.assertEqual(prompts[0], search_instructions()[0])
        self.assertIn('exact table URL', prompts[1])
        self.assertEqual(client.calls[1]['already_found_domains'], ['streeteasy.com'])
        self.assertEqual([lead.domain for lead in payload.leads], ['leasing-office.example.org'])

    def test_a_firm_area_list_is_never_widened_other_sources_are_tried_instead(self):
        session = self.session({'field': 'preferred_areas', 'value': ['Astoria'], 'kind': 'hard'})
        client = AreaSearch({('Astoria', 'default'): [unit('Astoria', 1)],
                             ('Astoria', 'other_sources'): [unit('Astoria', 2, focus='other')],
                             ('Long Island City', 'default'): [unit('Long Island City', 1)]})
        payload = self.search(client, {'area_ids': ['Astoria'], 'fallback_area_ids': ['Long Island City']}, session=session)
        self.assertEqual([(call['area'], call.get('source_focus', 'default')) for call in client.calls],
                         [('Astoria', 'default'), ('Astoria', 'other_sources')])
        self.assertEqual(client.calls[1]['already_found_domains'], ['streeteasy.com'])
        self.assertEqual(payload.coverage['held_by_hard_area_limit'], ['Long Island City'])
        self.assertEqual(payload.coverage['stop_reason'], 'recovery_rounds_used')
        self.assertEqual(len(payload.leads), 2)  # partial results are still delivered

    def test_widening_a_flexible_area_preference_is_reported_as_a_trade_off(self):
        session = self.session({'field': 'preferred_areas', 'value': ['Astoria'], 'kind': 'soft'})
        client = AreaSearch({('Astoria', 'default'): [unit('Astoria', 1)],
                             ('Woodside', 'default'): [unit('Woodside', 1), unit('Woodside', 2)]})
        payload = self.search(client, {'area_ids': ['Astoria'], 'fallback_area_ids': ['Woodside']}, session=session)
        self.assertEqual(payload.coverage['relaxed_preferences'], [{'field': 'preferred_areas', 'added_areas': ['Woodside']}])

    def test_recovery_respects_the_per_turn_search_count_and_can_be_switched_off(self):
        plan = {('Astoria', 'default'): [unit('Astoria', 1)], ('Woodside', 'default'): [unit('Woodside', 1)]}
        payload = self.search(AreaSearch(plan), {'area_ids': ['Astoria'], 'fallback_area_ids': ['Woodside']},
                              web_search_max_searches_per_turn=1)
        self.assertEqual((payload.coverage['stop_reason'], payload.coverage['area_searches']), ('search_budget', 1))
        payload = self.search(AreaSearch(plan), {'area_ids': ['Astoria'], 'fallback_area_ids': ['Woodside']},
                              web_search_recovery_rounds=0)
        self.assertEqual(payload.coverage['stop_reason'], 'recovery_disabled')

    def test_one_area_over_quota_does_not_lose_the_other_areas(self):
        client = AreaSearch({('Astoria', 'default'): [unit('Astoria', 1)], ('Woodside', 'default'): [unit('Woodside', 1)]})
        # Room for one reservation of 3 calls only: the second area is refused locally, never sent.
        payload = self.search(client, {'area_ids': ['Astoria', 'Woodside']}, web_search_daily_call_limit=3)
        self.assertEqual(len(client.calls), 1)
        errors = [row['error_code'] for row in payload.areas_searched]
        self.assertEqual(sorted(errors, key=str), sorted([None, 'web_search_daily_call_limit'], key=str))
        self.assertEqual((payload.coverage['failed_searches'], payload.coverage['stop_reason']), (1, 'quota'))
        self.assertEqual(len(payload.leads), 1)

    def test_hard_failures_are_counted_by_field_and_never_relaxed(self):
        session = self.session({'field': 'budget_cap', 'value': {'amount': 2000, 'currency': 'USD', 'basis': 'monthly_rent'}, 'kind': 'hard'})
        client = AreaSearch({('Astoria', 'default'): [unit('Astoria', n, listed_rent=3000) for n in range(3)] + [unit('Astoria', 9, listed_rent=1900)]})
        payload = self.search(client, {'area_ids': ['Astoria']}, session=session, web_search_recovery_rounds=0)
        self.assertEqual(payload.coverage['hard_failures_by_field'], {'budget_cap': 3})
        self.assertEqual([item.listed_rent for item in payload.leads], [1900.0])
        self.assertEqual(payload.conditions_used[0].value['amount'], 2000)  # the cap the user set, unchanged

    def test_at_most_ten_listings_are_kept_and_the_rest_counted(self):
        plan = {(area, 'default'): [unit(area, n) for n in range(6)] for area in ('Astoria', 'Woodside', 'Sunnyside')}
        payload = self.search(AreaSearch(plan), {'area_ids': ['Astoria', 'Woodside', 'Sunnyside']})
        self.assertEqual(len(payload.leads), 10)
        # Three areas share the ten slots: at most four each (two over per area), then two more over the total.
        self.assertEqual((payload.dropped_reasons['over_limit'], payload.dropped_reasons['over_total_limit']), (6, 2))
        self.assertIsNotNone(payload.shortlist)
        self.assertEqual(len(payload.shortlist['rows']), 5)


class MatchLevelTests(unittest.TestCase):
    def document(self, *changes):
        session = Session(tools=CommuteTools(provider=GoogleMaps(None)))
        rows = [Change(**change, source='user_quote', confirmed=True, explicit_change=True, evidence_ref='user:1') for change in changes]
        outcome = apply_updates(session.document, UpdateRequest(request_id='r1', expected_version=0, changes=rows))
        self.assertEqual(outcome.status, 'applied', outcome.issues)
        return outcome.state

    @staticmethod
    def row(ref, rent, tier='static', **extra):
        return {'lead_ref': ref * 32, 'url': f'https://example.com/{ref}', 'listed_rent': rent, 'currency': 'USD',
                'unit_kind': 'whole_unit', 'bedrooms': 1, 'observed_at': '2026-12-01T00:00:00+00:00',
                'verification': {'tier': tier, 'rent_confirmed': tier != 'provider'}, 'search_area': 'Astoria', **extra}

    def test_only_host_checked_complete_listings_are_called_verified(self):
        from backend.app.domain.listings.web_leads import assess_leads
        document = self.document(
            {'field': 'budget_cap', 'value': {'amount': 3000, 'currency': 'USD', 'basis': 'monthly_rent'}, 'kind': 'hard'})
        leads = [self.row('a', 2800),                   # host read the page, every must-have met
                 self.row('b', 2800, tier='provider'),  # only the hosted search saw the page
                 self.row('c', 3150)]                   # within the tolerance band above the cap
        kept, _, _, _ = assess_leads(leads, document)
        fits = {lead['lead_ref'][0]: lead['fit'] for lead in kept}
        self.assertEqual((fits['a']['match_level'], fits['a']['unverified_must_haves']), ('verified_match', []))
        self.assertEqual((fits['b']['match_level'], fits['b']['unverified_must_haves']), ('potential_match', ['page_facts_not_host_checked']))
        self.assertEqual((fits['c']['group'], fits['c']['match_level']), ('near_budget', 'potential_match'))
        # A must-have no page can state (capacity for two people) stays missing information.
        two = self.document({'field': 'occupants', 'value': 2, 'kind': 'hard'})
        kept, _, _, _ = assess_leads([self.row('d', 2800)], two)
        self.assertEqual((kept[0]['fit']['match_level'], kept[0]['fit']['unverified_must_haves']), ('missing_info', ['occupants']))

    def test_unstated_move_in_is_a_potential_match_never_verified(self):
        from backend.app.domain.listings.web_leads import assess_leads
        document = self.document({'field': 'move_in', 'value': {'earliest': '2027-02-01', 'latest': '2027-02-15'}, 'kind': 'hard'})
        kept, _, _, _ = assess_leads([self.row('a', 2800)], document)
        self.assertEqual(kept[0]['fit']['group'], 'recommended')
        self.assertEqual((kept[0]['fit']['match_level'], kept[0]['fit']['unverified_must_haves']), ('potential_match', ['move_in']))

    def test_shortlist_compares_rent_commute_workspace_light_and_availability(self):
        from backend.app.domain.listings.shortlist import build_shortlist
        from backend.app.domain.listings.web_leads import assess_leads
        document = self.document(
            {'field': 'budget_cap', 'value': {'amount': 3000, 'currency': 'USD', 'basis': 'monthly_rent'}, 'kind': 'hard'},
            {'field': 'custom:workspace', 'value': {'label': 'Workspace', 'description': 'room for a large desk'}, 'kind': 'soft'})
        leads = [self.row('a', 2800, workspace_note='Home office with built-in desk', light_note='South-facing windows',
                          available_on={'date': None, 'immediate': True, 'text': 'Available now', 'seen_by': 'host'}),
                 self.row('b', 2950, floor_area='650 sq ft')]
        kept, _, _, _ = assess_leads(leads, document)
        self.assertIsNone(build_shortlist(kept[:1], document))  # one viable listing is not a comparison
        shortlist = build_shortlist(kept, document)
        self.assertEqual(shortlist['dimensions'], ['rent', 'commute', 'workspace', 'natural_light', 'availability'])
        self.assertTrue(shortlist['asked_about']['workspace'])
        self.assertFalse(shortlist['asked_about']['natural_light'])
        first, second = shortlist['rows']
        self.assertEqual(first['rent']['vs_limit'], {'limit': 3000, 'kind': 'hard', 'state': 'within', 'difference': 200})
        self.assertEqual(first['commute'], {'status': 'not_computed', 'area': 'Astoria', 'reason': 'no_verified_location'})
        self.assertEqual(first['workspace']['stated'], 'Home office with built-in desk')
        self.assertEqual(first['availability']['from'], 'now')
        self.assertEqual(second['natural_light'], {'stated': None, 'seen_by': None})  # unknown stays unknown
        self.assertEqual(second['workspace'], {'stated': '650 sq ft', 'seen_by': 'page'})


if __name__ == '__main__':
    unittest.main()
