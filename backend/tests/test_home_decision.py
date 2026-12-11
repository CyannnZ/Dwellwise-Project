"""Offline evidence boundaries for decisions. All listed homes and responses are synthetic."""
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from backend.app.agent.feedback import storable_evidence
from backend.app.core.config import Settings
from backend.app.domain.listings import city_signals, errands
from backend.app.domain.market.contracts import Point
from backend.app.tools import ToolContext, ToolRuntime
from backend.app.tools.home_decision import budget_context, differences
from backend.tests.test_lead_commute import make_session, FakeTravelTime, ADDRESSES


class HomeDecisionTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.settings = Settings(private_database=root/'usage.sqlite3', trace_dir=root/'trace')
        self.session = make_session()
        self.provider = self.session.tools.provider = FakeTravelTime()
        self.urls = ['https://example.com/a','https://example.com/b','https://example.com/c']
        self.session.shown_listings = [
            dict(url=url,address_text=address,currency='USD',listed_rent=rent,rent_basis='base' if rent else 'net_effective',
                 net_effective_rent=2150 if not rent else None)
            for url,address,rent in zip(self.urls,[*ADDRESSES,'Unknown'],[2300,2700,None])]
        self.runtime = ToolRuntime(ToolContext(self.session,self.settings,advisor_turn=True,
            source_segments=[{'text':'walk home, groceries, construction, 20 walks per month, leave at 07:30'}]))
        self.enterContext(patch('requests.sessions.Session.request',side_effect=AssertionError('offline only')))

    def run_tool(self, **args):
        return self.runtime.invoke({'tool_name':'compare_homes','expected_state_version':self.session.document.version,
            'arguments':{'listing_urls':self.urls,**args}})

    def test_rent_only_never_calls_maps_or_treats_a_concession_as_savings(self):
        result = self.run_tool()
        self.assertEqual(result.execution_status, 'success')
        self.assertEqual(self.provider.searches, [])
        self.assertEqual(result.payload.differences, [dict(left=1,right=2,left_minus_right_usd_per_month=-400,
                                                            same_rent_12_month_difference_usd=-4800)])
        self.assertIsNone(result.payload.homes[2]['base_usd'])
        self.assertEqual(self.run_tool().error_code,'already_compared')

    def test_unknown_price_basis_is_not_a_verified_saving(self):
        self.session.shown_listings[0]['rent_basis'] = 'unknown'
        self.assertEqual(self.run_tool().payload.differences, [])

    def test_a_monthly_fee_is_not_a_trip_count(self):
        self.runtime.context.source_segments[0]['text'] = 'I pay $20 per month. How long is the walk home?'
        result = self.run_tool(listing_urls=self.urls[:2],walk_home_quote='walk home',one_way_trips_per_month=20)
        self.assertIn('left_minus_right_walk_min', result.payload.differences[0])
        self.assertNotIn('monthly_minutes_difference', result.payload.differences[0])

    def test_unseen_urls_and_unquoted_checks_are_rejected_before_calls(self):
        self.assertEqual(self.run_tool(listing_urls=['https://example.com/alien']).error_code,'listing_not_shown')
        self.assertEqual(self.run_tool(environment_quote='guess noise').error_code,'request_not_in_message')
        self.assertEqual(self.provider.searches, [])

    def test_trip_back_uses_shift_end_and_retains_unknowns(self):
        result = self.run_tool(walk_home_quote='walk home',leave_at='07:30',one_way_trips_per_month=20)
        self.assertEqual(result.payload.status,'partial')
        self.assertEqual(self.provider.routes[0][0],'departure')
        self.assertEqual(self.provider.routes[0][1].strftime('%H:%M'),'07:30')
        self.assertEqual(self.provider.routes[0][2],'NYU 0')
        self.assertIn('check_error',result.payload.homes[2])
        self.assertNotIn('walk_home_min',result.payload.homes[2])

    def test_monthly_time_needs_frequency(self):
        homes = [dict(home=i,base_usd=None,walk_home_min=minutes,source='TravelTime',departure='2026-12-11T07:30:00-05:00')
                 for i,minutes in enumerate([12,15],1)]
        self.assertEqual(differences(homes,20)[0]['monthly_minutes_difference'],-60)
        self.assertNotIn('monthly_minutes_difference', differences(homes,None)[0])
        for other in [dict(departure=None),dict(departure='2026-12-11T09:00:00-05:00'),dict(source='Google Maps')]:
            self.assertEqual(differences([homes[0],dict(homes[1],**other)],20),[])

    def test_price_margin_distinguishes_target_total_and_shared_budget(self):
        target = make_session(dict(field='ideal_budget',kind='soft',value=dict(amount=2250,currency='USD',basis='monthly_rent'))).document.requirements
        self.assertEqual(budget_context(target,2300)['ideal_budget']['remaining_before_fees_usd'],-50)
        req = make_session(dict(field='budget_cap',kind='hard',value=dict(amount=2600,currency='USD',basis='monthly_total'))).document.requirements
        margins = budget_context(req,2300)
        self.assertEqual(margins['budget_cap']['remaining_before_fees_usd'],300)
        self.assertEqual(margins['budget_cap']['basis'],'monthly_total')
        self.assertFalse(budget_context(req,None))
        req = make_session(dict(field='living_arrangement',kind='soft',value='roommates'),
                           dict(field='budget_cap',kind='hard',value=dict(amount=2600,currency='USD',basis='monthly_total'))).document.requirements
        self.assertFalse(budget_context(req,2300))

    def test_walk_followup_keeps_identity_direction_and_observation(self):
        from backend.app.agent.loop import remember_return_walk, remember_shown
        from backend.app.agent.packing import compact_commute
        item = self.session.shown_listings[0]
        item['commute'] = dict(source='TravelTime',scenario=dict(kind='arrival',at='09:00'),modes=[dict(mode='walk',minutes=26)])
        card = compact_commute(item['commute'])
        self.assertEqual((card['direction'],card['scenario']['kind']),('to_destination','arrival'))
        packet = dict(tool_name='compare_homes',payload=dict(checked_at='2026-12-10',homes=[
            dict(url=item['url'],walk_home_min=28,departure='2026-12-11T07:30:00-05:00',
                 default_time=False,grocery=dict(status='ok',direct_min=29.3,store='sample'))]))
        remember_return_walk(self.session,packet)
        remember_shown(self.session,{'leads':[item]})
        result = self.run_tool(listing_urls=self.urls[:1]).payload.homes[0]
        self.assertEqual((result['walk_home_min'],result['direction'],result['previous_estimate_at']),(28,'from_destination','2026-12-10'))
        self.assertFalse(self.provider.routes)
        self.assertNotIn('sample',str(self.session.shown_listings))
        remember_shown(self.session,{'leads':[dict(item,address_text='A different address')]})
        self.assertNotIn('previous_walk_home',self.session.shown_listings[-1])

    def test_grocery_overlaps_next_route_with_only_one_google_worker(self):
        from threading import Event
        started, second_route = Event(), Event()
        calculate = self.provider.calculate
        def route(*args):
            if self.provider.routes:
                self.assertTrue(started.wait(2))
                second_route.set()
            return calculate(*args)
        def shop(*args):
            started.set()
            self.assertTrue(second_route.wait(2))
            return {'status':'ok'}
        with patch.object(self.provider,'calculate',side_effect=route), patch.object(errands,'grocery_stop',side_effect=shop):
            r = self.run_tool(listing_urls=self.urls[:2],grocery_quote='groceries',leave_at='07:30')
        self.assertEqual([h['url'] for h in r.payload.homes],self.urls[:2])
        self.assertEqual(r.payload.status,'ok')

    def test_new_preference_uses_prior_walk_without_replaying_paid_tools(self):
        from backend.app.agent.loop import remember_return_walk
        from backend.app.domain.requirements import RequirementDocument
        packet = {'tool_name':'compare_homes','payload':{'checked_at':'2026-12-01','homes':[
            dict(url=url,walk_home_min=minutes,departure='2026-12-02T07:30:00-05:00')
            for url,minutes in zip(self.urls,[12,15])]}}
        remember_return_walk(self.session,packet)
        result = self.run_tool(listing_urls=self.urls[:2],one_way_trips_per_month=20)
        self.assertEqual(result.payload.differences[0]['monthly_minutes_difference'],-60)
        self.assertFalse(self.provider.searches)
        remember_return_walk(self.session,{'tool_name':'compare_homes','payload':result.payload.model_dump()})
        self.assertEqual(self.session.shown_listings[0]['previous_walk_home']['checked_at'],'2026-12-01')
        previous = self.session.document
        self.session.document = RequirementDocument()
        self.session.invalidate(previous)
        self.assertNotIn('previous_walk_home',self.session.shown_listings[0])

    def test_auth_failure_stops_google_calls_and_preserves_other_evidence(self):
        from backend.app.domain.market.google_places import GooglePlaces
        from dataclasses import replace
        transport = Mock()
        transport.post.return_value.status_code = 403
        adapter = GooglePlaces(replace(self.settings,google_maps_proxy_key='fixture'),transport=transport)
        start,home = list(ADDRESSES.values())
        self.assertEqual(adapter.walking_duration(start,home),(None,'provider_auth'))
        self.assertEqual(adapter.walking_duration(start,home),(None,'provider_paused'))
        transport.post.assert_called_once()

    def test_noise_does_not_require_a_commute_or_workplace(self):
        with patch('backend.app.tools.home_decision.city_signals.environment',
                   return_value={k:{'status':'ok'} for k in city_signals.DATASETS}) as env:
            result = self.run_tool(listing_urls=self.urls[:1],environment_quote='construction')
        self.assertEqual(result.payload.status,'ok')
        env.assert_called_once()
        self.assertNotIn('NYU Tandon', self.provider.searches)
        self.assertFalse(self.provider.routes)

    def test_public_records_use_local_hours_and_exact_radius(self):
        point = Point(latitude=40.78,longitude=-73.94)
        queries = city_signals.queries(point,date(2026,12,10),[9,16])
        self.assertIn('2026-09-11',queries['noise']['$where'])
        self.assertIn('>=9 and date_extract_hh(created_date)<16',queries['noise']['$where'])
        self.assertIn('>=22 or date_extract_hh(created_date)<6',
                      city_signals.queries(point,date(2026,12,10),[22,6])['noise']['$where'])
        self.assertIn("permit_status='Permit Issued'",queries['permits']['$where'])
        rows = [dict(latitude=lat,longitude=-73.94,work_type='Structural',bin='123') for lat in [40.78,40.78,40.79]]
        result = city_signals.summarize('permits',rows,point)
        self.assertEqual((result['issued_unexpired_permits'],result['buildings']),(2,1))

    def test_missing_or_malformed_feed_is_not_zero_reports(self):
        with patch('backend.app.domain.listings.city_signals.requests.get') as get:
            response = get.return_value.__enter__.return_value
            response.status_code = 200
            response.iter_content.side_effect = lambda _: iter([b'{"error":1}'])
            result = city_signals.environment(self.settings,Point(latitude=40.78,longitude=-73.94),
                                              datetime(2026,12,10,9),[9,16])
        self.assertEqual(result['noise'],{'status':'unavailable'})

    def test_store_near_path_gets_paired_walk_estimate_and_never_persists_place_record(self):
        start, home = [SimpleNamespace(point=Point(latitude=lat,longitude=-73.94)) for lat in (40.78,40.79)]
        shops = [SimpleNamespace(point=Point(latitude=40.785,longitude=lon),label=label,precise=True,attributions=[])
                 for lon,label in [(-73.944,'off route'),(-73.9401,'on route')]]
        google = Mock()
        google.nearby.return_value = SimpleNamespace(status='ok',places=shops)
        google.walking_duration.side_effect = [(13,'ok'),(17,'ok')]
        journey = SimpleNamespace(parts=[SimpleNamespace(points=[start.point,home.point])])
        result = errands.grocery_stop(google,start,home,journey)
        self.assertEqual((result['store'],result['extra_walking_min']),('on route',4))
        packet = {'tool_name':'compare_homes','payload':{'homes':[{'grocery':result}]}}
        self.assertNotIn('on route',str(storable_evidence(packet)))
        self.assertIn('on route',str(packet))
        self.assertEqual(errands.grocery_stop(google,start,home,SimpleNamespace(parts=[]))['status'],'route_geometry_missing')
        google.nearby.assert_called_once()
