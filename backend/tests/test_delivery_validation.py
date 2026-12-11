"""Delivery validation and host recovery after a live listing search (e2e 2026-11-25 findings)."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from backend.app.agent import loop
from backend.app.agent.contracts import AgentReply
from backend.app.agent.loop import validate_answer
from backend.app.agent.recovery import recover


LEAD = 'a1' + 'b' * 30


def search_packet():
    return {'tool_name': 'search_listing_pages', 'execution_status': 'success', 'result_ref': 'res_web',
            'payload': {'area_id': 'long_island_city', 'leads': [{'lead_ref': LEAD, 'url': 'https://example.com/u/1'}],
                        'fit_summary': {'recommended': 0, 'near_budget': 0, 'needs_check': 1}}}


def reply(candidates, refs=('res_web',)):
    return AgentReply(disposition='answer', answer='Here are the current listings.', evidence_refs=list(refs),
                      candidate_ids=candidates, questions=[])


class DeliveryValidationTest(unittest.TestCase):
    def test_web_search_leads_are_known_candidates(self):
        evidence = {'res_web': search_packet()}
        validate_answer(reply([LEAD]), evidence)
        validate_answer(reply(['web:' + LEAD]), evidence)

    def test_ids_not_in_cited_evidence_are_still_rejected(self):
        evidence = {'res_web': search_packet()}
        with self.assertRaisesRegex(ValueError, 'Unknown candidates'):
            validate_answer(reply(['made-up']), evidence)
        with self.assertRaisesRegex(ValueError, 'Unknown candidates'):
            validate_answer(reply([LEAD], refs=()), evidence)

    def test_recommended_ids_are_known_candidates(self):
        evidence = {'res_rec': {'tool_name': 'request_recommendations', 'execution_status': 'success',
                                'payload': {'recommended_ids': ['row-7']}}}
        validate_answer(reply(['row-7'], refs=('res_rec',)), evidence)


class SearchReadinessTest(unittest.TestCase):
    @staticmethod
    def slot(value=None, *, status='active', confirmed=True, kind='soft'):
        return dict(status=status, value=value, source='user_quote', version=1,
                    confirmed=status == 'active' and confirmed, kind=kind if status == 'active' else 'unknown',
                    updated_at='2026-12-01T00:00:00Z')

    def session(self, **fields):
        from backend.app.domain.requirements.state import RequirementDocument
        req = {'destination': self.slot({'address': 'Example office'}), **fields}
        return SimpleNamespace(document=RequirementDocument(requirements=req), pending=[], listing_search_started=False)

    money = dict(amount=3500, currency='USD', basis='monthly_rent')
    layout = dict(accepted=['studio'])

    def test_location_and_living_alone_do_not_start_a_paid_search(self):
        from backend.app.workflow.advisor_intake import missing_search_basics
        from backend.app.domain.requirements.understanding import source_segments
        session = self.session(living_arrangement=self.slot('alone'))
        self.assertEqual(missing_search_basics(session), ['budget', 'layout'])
        for message in ('The location is confirmed. Please continue.', '地点已确认，请继续下一步。',
                        'Noted. Please continue.', '需求已确认，请继续下一步。'):
            segments = source_segments(message)
            runtime = SimpleNamespace(context=SimpleNamespace(session=session, source_segments=segments))
            with patch.object(loop, 'advisor_tools', return_value=[]):
                self.assertNotIn(loop.START_TOOL, [item['name'] for item in loop.available_functions(runtime)])
            for ref in (None, segments[0]['source_ref']):
                self.assertEqual(loop.start_from_words(session, segments, {'source_ref':ref}),
                                 ('rejected', 'start_not_ready'))
        self.assertFalse(session.listing_search_started)

    def test_budget_and_layout_or_explicit_skip_allow_automatic_start(self):
        from backend.app.workflow.advisor_intake import missing_search_basics
        target, layout = self.slot(self.money), self.slot(self.layout)
        self.assertEqual(missing_search_basics(self.session(ideal_budget=target)), ['layout'])
        self.assertEqual(missing_search_basics(self.session(layout=layout)), ['budget'])
        for budget in ({'ideal_budget':target}, {'budget_cap':self.slot(self.money, kind='hard')},
                       {'ideal_budget':self.slot(status='skipped')}):
            for choice in (layout, self.slot(status='skipped')):
                session = self.session(layout=choice, **budget)
                self.assertTrue(loop.recommendation_ready(session))
                self.assertEqual(loop.start_from_words(session, [], {'source_ref': None}), ('success', None))
        for status in ('uncertain', 'withdrawn'):
            self.assertFalse(loop.recommendation_ready(self.session(layout=self.slot(status=status), ideal_budget=target)))
        session = self.session(layout=layout, ideal_budget=target)
        session.pending = ['clarify']
        self.assertFalse(loop.recommendation_ready(session))
        self.assertFalse(loop.recommendation_ready(self.session(layout=layout, ideal_budget=target,
                                                               pets=self.slot(True, confirmed=False))))

    def test_room_uses_personal_budget_without_converting_it_to_whole_rent(self):
        personal = {'custom:personal_monthly_cap': self.slot({'label':'My share', 'description':'$1400/month'})}
        room = self.session(rental_scope=self.slot('shared'), **personal)
        self.assertTrue(loop.recommendation_ready(room))
        self.assertEqual(room.document.requirements.budget_cap.status, 'unset')
        self.assertFalse(loop.recommendation_ready(self.session(rental_scope=self.slot('whole_unit'),
                                                               layout=self.slot(self.layout), **personal)))


class TypedStartTest(unittest.TestCase):
    """User decision 2026-11-26: typing "开始找房" starts the search like the button."""
    segments = [{'source_ref': 'seg_1', 'text': '开始找房吧'}]

    def session(self, started=False):
        return SimpleNamespace(listing_search_started=started)

    def test_explicit_request_in_this_message_starts_even_before_ready(self):
        # Like the Recommend click, typed words override the host's readiness.
        session = self.session()
        self.assertEqual(loop.start_from_words(session, self.segments, {'source_ref': 'seg_1'}), ('success', None))
        self.assertTrue(session.listing_search_started)

    def test_reference_outside_this_message_does_not_start(self):
        session = self.session()
        self.assertEqual(loop.start_from_words(session, self.segments, {'source_ref': 'old'})[1], 'start_source_invalid')
        self.assertFalse(session.listing_search_started)

    def test_advisor_starts_on_its_own_only_when_the_host_finds_the_project_ready(self):
        # User decision 2026-12-01 (progressive elicitation): no start words needed once ready.
        for ready, expected in [(False, ('rejected', 'start_not_ready')), (True, ('success', None))]:
            session = self.session()
            with patch.object(loop, 'recommendation_ready', return_value=ready):
                self.assertEqual(loop.start_from_words(session, self.segments, {'source_ref': None}), expected)
                self.assertEqual(loop.start_from_words(self.session(), self.segments, None)[1], expected[1])
            self.assertIs(session.listing_search_started, ready)

    def test_start_tool_is_offered_only_before_the_search_starts(self):
        def functions(started):
            runtime = SimpleNamespace(context=SimpleNamespace(session=self.session(started)))
            with patch.object(loop, 'advisor_tools', return_value=[]):
                return [item['name'] for item in loop.available_functions(runtime)]
        self.assertIn(loop.START_TOOL, functions(False))
        self.assertNotIn(loop.START_TOOL, functions(True))


class EarlierNotesTest(unittest.TestCase):
    def test_items_repeated_from_earlier_turns_are_dropped_but_invented_refs_still_fail(self):
        from backend.app.domain.requirements.understanding import UnderstandingItem, validate_understanding
        segments = [{'source_ref': 'abc:s1', 'text': '需求已确认，请继续下一步'}]
        notes = [{'source_ref': 'old:s3', 'status': 'unresolved'}]
        item = lambda ref, status='context': UnderstandingItem(source_ref=ref, field=None, status=status,
                                                              interpretation='x', question='哪一年？' if status == 'unresolved' else None)
        kept = loop.current_understanding([item('abc:s1'), item('old:s3', 'unresolved')], segments, notes)
        self.assertEqual([i.source_ref for i in kept], ['abc:s1'])
        validate_understanding(kept, segments, require_all=True)
        invented = loop.current_understanding([item('abc:s1'), item('zzz:s9')], segments, notes)
        with self.assertRaisesRegex(ValueError, 'Unknown input source'):
            validate_understanding(invented, segments, require_all=True)


class PlaceQueryTest(unittest.TestCase):
    def test_place_name_split_across_segments_is_still_the_users_words(self):
        from backend.app.domain.requirements.understanding import source_segments
        from backend.app.tools.travel import destination_search_terms
        from backend.app.core.errors import ApiError
        segments = source_segments('公司具体楼不方便说，就按 Court Square 地铁站算吧。', namespace='e1')
        self.assertGreater(len(segments), 1)  # the split that caused the 2026-11-26 rejection
        runtime = SimpleNamespace(context=SimpleNamespace(source_segments=segments,
            session=SimpleNamespace(document=SimpleNamespace(requirements=SimpleNamespace(
                destination=SimpleNamespace(confirmed=False, value=None, status='unset'))))))
        args = lambda query: SimpleNamespace(source_ref=segments[0]['source_ref'], query=query, area_hint=None, detail_hint=None,
                                             alternate_query=None, purpose='work')
        with patch('backend.app.tools.travel.saved_destination_ref', return_value=None):
            self.assertEqual(destination_search_terms(runtime, args('Court Square 地铁站'))[0][:12], 'Court Square')
            self.assertTrue(destination_search_terms(runtime, args('Court Square地铁站')))
            with self.assertRaises(ApiError):
                destination_search_terms(runtime, args('Hunters Point station'))


class TwoConfirmationsTest(unittest.TestCase):
    """A reply with a place choice and a requirement draft: confirming one must not void the other."""
    def test_proposal_survives_an_unrelated_change_but_not_an_edit_of_its_own_field(self):
        from datetime import datetime, timedelta, timezone
        from backend.app.api.agent import stale_fields
        from backend.app.core.errors import ApiError
        made = datetime(2026, 11, 27, 5, 38, tzinfo=timezone.utc)
        later = made + timedelta(minutes=1)
        slot = lambda updated: SimpleNamespace(updated_at=updated)
        document = SimpleNamespace(requirements=SimpleNamespace(destination=slot(later), move_in=slot(None), __pydantic_extra__={}))
        proposal = SimpleNamespace(changes=[SimpleNamespace(field='move_in')])
        task = {'created_at': made.isoformat(), 'updated_at': made.isoformat()}
        stale_fields(document, proposal, task)  # destination changed after the reply: move-in still valid
        document.requirements.move_in = slot(later)
        with self.assertRaises(ApiError):
            stale_fields(document, proposal, task)


class ShownListingsTest(unittest.TestCase):
    def test_latest_shown_leads_are_kept_with_page_facts_and_observed_time(self):
        session = SimpleNamespace(shown_listings=[{'url': 'https://example.com/a', 'title': 'old A'}])
        payload = {'leads': [{'url': 'https://example.com/a', 'title': 'A', 'move_in_note': 'available 1/1/2027',
                              'observed_at': '2026-11-27T07:05:00+00:00', 'lead_ref': 'x' * 32, 'fit': {'group': 'needs_check'}},
                             {'url': 'https://example.com/b', 'title': 'B', 'net_effective_rent': 3200.0}]}
        loop.remember_shown(session, payload)
        self.assertEqual([item['title'] for item in session.shown_listings], ['A', 'B'])
        self.assertEqual(session.shown_listings[0]['move_in_note'], 'available 1/1/2027')
        self.assertNotIn('lead_ref', session.shown_listings[0])  # not citable, no candidate identity
        loop.remember_shown(session, {'leads': []})
        self.assertEqual(len(session.shown_listings), 2)


class ReplayableOutputTest(unittest.TestCase):
    def test_sdk_only_fields_are_not_sent_back(self):
        # 2026-11-26 live failure: input[1].parsed_arguments -> 400 unknown_parameter.
        from backend.app.llm.client import replayable
        item = SimpleNamespace(model_dump=lambda **_: {'type': 'function_call', 'call_id': 'c1', 'name': 'x',
                                                       'arguments': '{}', 'parsed_arguments': {}})
        self.assertNotIn('parsed_arguments', replayable(item))
        self.assertFalse(loop.START_FUNCTION['strict'])


class SearchRecoveryTest(unittest.TestCase):
    def test_recovered_search_does_not_ask_a_generic_clarification(self):
        segments = [{'source_ref': 'seg_1', 'text': '就从 LIC 开始找房吧'}]
        answer = recover('invalid_model_answer', {'res_web': search_packet()}, [], segments)
        self.assertEqual(answer.questions, [])
        self.assertNotIn('限制', answer.answer)
        self.assertEqual([item.status for item in answer.understanding], ['context'])

    def test_recovery_without_search_asks_no_placeholder_question(self):
        segments = [{'source_ref': 'seg_1', 'text': '预算 3800'}]
        answer = recover('invalid_model_answer', {}, [], segments)
        self.assertEqual(answer.questions, [])
        self.assertNotIn('限制', answer.answer)


if __name__ == '__main__':
    unittest.main()


class MoveInWordsTest(unittest.TestCase):
    """User decision 2026-12-01: move-in is the user's words; dates only when they are clear."""

    def test_words_alone_are_a_valid_move_in_and_dates_stay_paired(self):
        from pydantic import ValidationError
        from backend.app.domain.requirements.state import MoveIn
        self.assertEqual(MoveIn(text='around March').describe(), 'around March')
        self.assertEqual(MoveIn(text='March 2027', earliest='2027-03-01', latest='2027-03-31').describe(), 'March 2027')
        self.assertEqual(MoveIn(earliest='2027-03-01', latest='2027-03-31').describe(), '2027-03-01 to 2027-03-31')
        for bad in [{}, {'text': '  '}, {'text': 'March', 'earliest': '2027-03-01'},
                    {'earliest': '2027-04-01', 'latest': '2027-03-01'}]:
            with self.assertRaises(ValidationError):
                MoveIn(**bad)

    def test_undated_move_in_does_not_filter_listings_by_date(self):
        from backend.app.domain.recommendations.engine import evaluate_condition
        from backend.app.domain.requirements.state import MoveIn
        slot = SimpleNamespace(value=MoveIn(text='around March'), kind='soft', scope=SimpleNamespace(model_dump=lambda: {}))
        row = {'move_in_range': {'earliest': '2027-01-01', 'latest': '2099-12-31'}}
        result = evaluate_condition(row, 'move_in', slot, None, None)
        self.assertEqual((result['state'], result['reason']), ('unknown', 'move_in_unknown'))
