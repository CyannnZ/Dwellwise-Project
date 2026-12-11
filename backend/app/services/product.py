"""Pure product adapters; all facts and constraint decisions come from existing code."""
from collections import OrderedDict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import secrets
from fastapi.encoders import jsonable_encoder
from backend.app.repositories.catalog import CATALOG
from backend.app.domain.requirements import submit_card, submit_message
from backend.app.domain.requirements.actions import dispatch_action
from backend.app.domain.requirements.updates import UpdateResult, Issue
from backend.app.domain.listings.presentation import FACILITIES, difference, local_photos, map_link, readable_requirements, route_link
from backend.app.domain.market import build_overview, load_authorized_snapshot, query_listings
from backend.app.domain.market.page_bridge import catalog_inventory, make_query, destination_is_current, route_table
from backend.app.domain.market.presentation import range_prices
from backend.app.domain.recommendations.engine import recommend
from backend.app.repositories.market import DataStore
from data_pipeline.tracing import TraceSession
from ..core.config import ROOT
from ..core.errors import ApiError
from .metadata import latest_period
from ..schemas import (AreaEvidence, ListingView, MarketRecord, MarketView, QueryView,
                       RecommendationView, SessionView, UpdateView, ComparisonView, DestinationView, RoutesView)


def session_view(session, settings):
    from ..workflow.advisor_intake import destination_needs_reconfirm, intake_step, recommendation_ready, samples_approved
    tools = session.tools
    step = intake_step(session)
    from .market_metadata import current_city
    return SessionView(city=current_city(settings.database), advisor_step=step, advisor_place_ref=session.destination.candidate.candidate_id if destination_is_current(session.destination,session.document) else None,
                       recommendation_ready=recommendation_ready(session), recommendation_approved=samples_approved(session),
                       destination_needs_reconfirm=destination_needs_reconfirm(session),
                       document=session.document, pending_issues=session.pending,
                       summary=readable_requirements(session.document), expires_in_seconds=settings.session_ttl_seconds,
                       geocode_calls=tools.geocode_calls, route_calls=tools.route_calls,
                       geocode_limit=tools.config.max_geocode_calls, route_limit=tools.config.max_route_calls,
                       project_id=session.project_id, project_title=session.project_title)


def check_version(session, version):
    if version != session.document.version:
        raise ApiError(409, 'version_conflict', 'The requirements changed. Reload the requirements and candidates.')


def edit_requirements(session, body, settings, message=False):
    previous = session.document
    if body.request_id not in previous.receipts and body.expected_version != previous.version:
        result = UpdateResult(status='version_conflict', state=previous,
                              issues=[Issue(code='stale_version', message='Reload the latest requirements before editing.')])
    elif message:
        event = hashlib.sha256(((session.project_id or session.task_id) + ':' + body.request_id).encode()).hexdigest()[:32]
        result = submit_message(previous, body.text, request_id=body.request_id,
                                evidence_ref='user-event:' + event, focus_field=body.focus_field)
    else:
        result = submit_card(previous, **body.model_dump(exclude={'resolves_pending'}))
    if message and result.status not in ("duplicate", "version_conflict"):
        if not any(item["request_id"] == body.request_id for item in session.messages):
            session.messages.append({"request_id":body.request_id,"role":"user","text":body.text,"created_at":datetime.now(timezone.utc).isoformat()})
    return accept_requirement_update(session, previous, result, settings, resolves_pending=body.resolves_pending)


def accept_requirement_update(session, previous, result, settings, *, resolves_pending=False):
    if result.status in ('applied', 'noop', 'duplicate'):
        session.document = result.state
        session.invalidate(previous)
        if resolves_pending:
            session.pending.clear()
    elif result.status == 'clarification_required':
        existing = {issue.model_dump_json() for issue in session.pending}
        session.pending.extend(issue for issue in result.issues if issue.model_dump_json() not in existing)
    return UpdateView(status=result.status, session=session_view(session, settings), issues=result.issues)


def apply_approved_requirements(session, request, settings, *, resolves_pending=False):
    """Trusted workflow only; the caller must independently establish user approval."""
    previous = session.document
    result = dispatch_action(previous, {'action':'update_requirements', 'request':request.model_dump(mode='json')},
                             approved_request=request)
    return accept_requirement_update(session, previous, result, settings, resolves_pending=resolves_pending)


def resolve_destination(session, body, settings):
    check_version(session, body.state_version)
    session.resolution = session.tools.resolve_destination(session.document)
    session.destination = None
    session.results.clear()
    return DestinationView(resolution=session.resolution, confirmed=None, session=session_view(session, settings))


def confirm_destination(session, body, settings):
    check_version(session, body.state_version)
    resolution = session.resolution
    if resolution is None or any(c.simulated for c in resolution.candidates):
        raise ApiError(422, 'destination_unverified', 'Get real address candidates and check the location first.')
    session.destination = session.tools.confirm_destination(session.document, resolution, body.candidate_id,
        user_confirmed=body.user_confirmed, acknowledge_ambiguity=body.acknowledge_ambiguity)
    session.results.clear()
    return DestinationView(resolution=resolution, confirmed=session.destination, session=session_view(session, settings))


def commute_routes(session, body, settings):
    result = inventory_result(session, body.reference, body.state_version)
    if not body.user_consent:
        raise ApiError(422, 'route_consent_required', 'Routes are computed only after you explicitly allow sending the endpoints.')
    if not destination_is_current(session.destination, session.document):
        raise ApiError(422, 'destination_required', 'Confirm the destination first and query again with it.')
    if session.destination.candidate.provider == 'Google Maps':
        raise ApiError(422, 'commute_source_required', 'Search for and confirm the location separately in the commute map.')
    if result['query']['query'].center_reference != session.destination.candidate.candidate_id:
        raise ApiError(422, 'query_destination_mismatch', 'Regenerate candidates with the confirmed destination; a statistical reference point cannot be used.')
    batch = session.tools.query_commutes(result['query'], session.document, session.destination,
                                         body.scenario, allowed_modes=body.allowed_modes)
    return RoutesView(routes=route_table(batch), overview=build_overview(result['query'], batch),
                      session=session_view(session, settings))


def catalog():
    return json.loads(CATALOG.read_text(encoding='utf-8'))


def public_row(row, document):
    return ListingView(id=str(row['listing_id']), address=row.get('address'), rent=row.get('rent'),
                       currency=row.get('currency', 'USD'), bedrooms=row.get('bedrooms'), bathrooms=row.get('bathrooms'),
                       layout=row.get('layout'), latitude=row.get('latitude'), longitude=row.get('longitude'),
                       photos=list(row.get('remote_photos') or []) or
                              [f'/api/v1/media/{row["listing_id"]}/{i}' for i, _ in enumerate(local_photos(row))],
                       facilities={key: row.get(key) for key in FACILITIES}, historical=row.get('historical') is True,
                       rental_scope=row.get('rental_scope'), current_available=row.get('current_available'),
                       total_monthly_cost=row.get('monthly_total') if row.get('monthly_total_complete') is True else None,
                       source_url=row.get('source_url') or ('https://www.kaggle.com/competitions/two-sigma-connect-rental-listing-inquiries' if row.get('historical') else ''),
                       map_url=map_link(row), route_url=route_link(row, document), observed_at=row.get('created', ''))


def register_web_candidates(session, rows):
    """A web-search batch as a current-mode candidate set bound to this requirement version.
    It has no inventory query, so map/overview/page tools refuse it explicitly."""
    from ..domain.listings.web_leads import MARKET_REF, SCENARIO_REF
    reference = secrets.token_hex(16)
    session.results[reference] = {'version': session.document.version, 'query': None, 'rows': rows, 'source': 'web_search',
                                  'context': {'mode': 'current', 'market_ref': MARKET_REF, 'scenario_ref': SCENARIO_REF,
                                              'as_of': datetime.now(timezone.utc).isoformat()},
                                  'comparison_supported': True}
    while len(session.results) > 12:
        session.results.popitem(last=False)
    return reference


def inventory_result(session, reference, version):
    """A stored result that came from an inventory query (not a web-search batch)."""
    result = get_result(session, reference, version)
    if result.get('query') is None:
        raise ApiError(422, 'web_candidates_not_supported', 'Web search candidates only support recommendation and comparison, not this operation.')
    return result


def get_recommendation(session, result):
    if session.pending or result.get('comparison_supported') is False:
        return None
    checked = recommend(result['rows'], session.document, result['context'],
                        expected_version=session.document.version)
    return RecommendationView(**{key: checked[key] for key in RecommendationView.model_fields})


def get_result(session, reference, version):
    check_version(session, version)
    result = session.results.get(reference)
    if result is None or result['version'] != version:
        raise ApiError(409, 'result_expired', 'This candidate set has expired. Generate it again.')
    return result


def query_inventory(session, body, settings):
    check_version(session, body.state_version)
    if body.mode == 'historical_demo':
        data = catalog()
        inventory = catalog_inventory(data)
    else:
        if not settings.inventory_path or not settings.inventory_path.is_file():
            raise ApiError(503, 'inventory_unavailable', 'Verifiable current listings are not connected yet; historical samples will not be used to fill the gap.')
        inventory = load_authorized_snapshot(settings.inventory_path)
        data = {'context':{'mode':'current', 'market_ref':'nyc', 'scenario_ref':'authorized-snapshot'}}
    query = make_query(inventory, session.document, mode=body.mode, center_kind=body.center_kind,
                       destination=session.destination, radius=body.radius_km, bedrooms=body.bedrooms,
                       scenario_ref=data['context']['scenario_ref'])
    config = session.tools.config.model_copy(update={'max_schemes':body.max_schemes,
               'distance_band_km':body.distance_band_km, 'min_sample_size':body.min_sample_size})
    queried = query_listings(inventory, query, config)
    ids = {item.source_listing_id for item in queried['rows']}
    if body.mode == 'historical_demo':
        rows = [row for row in data['rows'] if str(row['listing_id']) in ids]
    else:
        # Preserve the previous authorized-snapshot exploration capability. A sparse
        # export is not silently promoted to the complete recommendation fact contract.
        rows = [{'listing_id':item.record_id, 'address':item.address, 'rent':item.advertised_rent,
                 'currency':item.currency, 'bedrooms':item.bedrooms, 'bathrooms':None, 'layout':None,
                 'latitude':item.point.latitude if item.point else None,
                 'longitude':item.point.longitude if item.point else None,
                 'historical':item.historical, 'rental_scope':item.rental_scope,
                 'source_url':item.source_url, 'created':item.observed_at.isoformat(),
                 'current_available':item.available} for item in queried['rows']]
    reference = secrets.token_hex(16)
    result = {'version':session.document.version, 'query':queried, 'rows':rows, 'context':data['context'],
              'comparison_supported':body.mode == 'historical_demo'}
    session.last_query = body.model_dump(mode="json")
    session.selected_ids = []
    session.comparison = None
    session.results[reference] = result
    while len(session.results) > 12:
        session.results.popitem(last=False)
    overview = build_overview(queried)
    overview["distance_price_ranges"] = range_prices(queried)
    if body.mode != 'historical_demo':
        overview['sources'] = [{key: value for key, value in source.items() if key not in ('path','permission_ref')}
                               for source in overview['sources']]
    return QueryView(reference=reference, state_version=session.document.version, mode=body.mode,
                     query_id=queried['query_id'], rows=[public_row(row, session.document) for row in rows],
                     overview=overview, recommendation=get_recommendation(session, result),
                     pending_issues=session.pending, matched_before_limit=queried['matched_before_limit'],
                     truncated=queried['truncated'], download_allowed=body.mode=='historical_demo' and body.center_kind=='statistical',
                     recommendation_notice=None if body.mode=='historical_demo' else 'The licensed snapshot can be used to explore samples. Full unit recommendation and comparison are not connected yet, so the results below are only leads to check.')


def compare(session, body):
    result = get_result(session, body.reference, body.state_version)
    if session.pending:
        raise ApiError(409, 'clarification_pending', 'Resolve or explicitly withdraw the pending clarification first.')
    if len(set(body.listing_ids)) != len(body.listing_ids):
        raise ApiError(422, 'duplicate_listing', 'The comparison list cannot contain duplicate candidates.')
    by_id = {str(row['listing_id']): row for row in result['rows']}
    if any(identifier not in by_id for identifier in body.listing_ids):
        raise ApiError(422, 'unknown_listing', 'Candidates must come from the query results of this session.')
    ranked = get_recommendation(session, result)
    if ranked is None:
        raise ApiError(503, 'comparison_unavailable', 'Full unit comparison is not available for this data mode, so these cannot be treated as qualifying candidates.')
    if any(identifier not in ranked.eligible_ids for identifier in body.listing_ids):
        raise ApiError(422, 'unverified_hard_conditions', 'Candidates that are unverified or fail a hard condition cannot be compared as qualifying candidates.')
    rows = [by_id[identifier] for identifier in body.listing_ids]
    first = rows[0]
    compared = ComparisonView(state_version=session.document.version,
                          rows=[public_row(row, session.document) for row in rows],
                          differences={str(row['listing_id']): difference(row, first) for row in rows[1:]},
                          price_differences={str(row['listing_id']):row['rent']-first['rent']
                                             if row.get('rent') is not None and first.get('rent') is not None else None for row in rows},
                          limitations=['The order is the order you selected them in; it is not a personal fit ranking.',
                                       'Listed as available when the page was observed, which is not the publisher confirming availability; fees, move-in dates and commutes not stated on the page still need checking.'
                                       if result.get('source') == 'web_search' else
                                       'A historical ad does not prove current availability; full fees, move-in dates and commutes still need checking.'])
    session.selected_ids = list(body.listing_ids)
    session.comparison = compared.model_dump(mode='json')
    return compared


def market_evidence(body, settings):
    store = DataStore(settings.database)
    period = body.period or latest_period(settings.database)
    if not period:
        raise ApiError(503, 'market_unavailable', 'No statistics month is available in the main database.')
    areas, sources = [], []
    traced = TraceSession(settings.trace_dir / (secrets.token_hex(16) + '.jsonl'))
    from ..workflow.execution import current_execution
    execution = current_execution.get()
    if execution:
        traced.run_id, traced.task_id = execution['run_id'],execution['task_id']
    for area in dict.fromkeys(body.areas):
        records, statuses, limits = [], {}, []
        for metric in ('median_asking_rent', 'rental_inventory'):
            result = traced.call_evidence({'area_id':area, 'layout':body.layout, 'period':period,
                                           'period_metric':metric, 'locale':body.locale}, store=store)
            if result['status'] != 'success':
                raise ApiError(503, 'evidence_unavailable', 'Evidence queries are unavailable. Check the parameters or the data restore status.')
            packet = result['evidence']; statuses[metric] = packet['market']['status']
            limits = packet['limitations']
            for row in packet['market']['rows']:
                records.append(MarketRecord(value=row['value'], metric=metric, unit=row['unit'], period=row['period'],
                    source_id=row['source_id'], source_url=row.get('source_url'), evidence_id=row['evidence_id'],
                    citation_ref=packet['snapshot_id'] + ':' + row['citation_id']))
            sources.extend({**item, 'id':packet['snapshot_id'] + ':' + item['id']} for item in packet['sources'])
        areas.append(AreaEvidence(area=area, statuses=statuses, records=records, limitations=limits))
    knowledge_status, passages = 'not_requested', []
    if body.question.strip():
        result = traced.call_evidence(
            {'question':body.question, 'locale':body.locale}, store=store)
        if result['status'] == 'success':
            packet = result['evidence']; knowledge_status = packet['knowledge']['status']
            passages = [{**item, 'citation_id':packet['snapshot_id'] + ':' + item['citation_id']}
                        for item in packet['knowledge']['rows']]
            sources.extend({**item, 'id':packet['snapshot_id'] + ':' + item['id']} for item in packet['sources'])
        else:
            knowledge_status = 'unavailable'
    return MarketView(areas=areas, period=period, layout=body.layout, knowledge_status=knowledge_status,
                      passages=passages, sources=sources)
