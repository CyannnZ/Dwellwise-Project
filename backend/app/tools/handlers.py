"""Thin adapters to existing business services. No HTTP requests or model calls."""
from backend.app.domain.market import build_overview, permitted_modes
from ..core.errors import ApiError
from ..schemas import (VersionRequest, ListingRequest, CompareRequest,
                       DestinationConfirm, RoutesRequest)
from ..services import product
from .contracts import ProposalView, OverviewView


def candidate_page(runtime,arguments,_approval):
    session=runtime.context.session
    result=product.inventory_result(session,arguments.reference,session.document.version)
    rows=result['rows']
    if arguments.listing_ids:
        by_id={str(row['listing_id']):row for row in rows}
        if not set(arguments.listing_ids)<=set(by_id):
            raise ApiError(422,'unknown_listing','Candidates must come from the current query.')
        selected=[by_id[key] for key in arguments.listing_ids]
        next_offset=None
    else:
        selected=rows[arguments.offset:arguments.offset+arguments.limit]
        next_offset=arguments.offset+len(selected) if arguments.offset+len(selected)<len(rows) else None
    return {'reference':arguments.reference,'mode':result['query']['query'].mode,
            'rows':[product.public_row(row,session.document).model_dump(mode='json') for row in selected],
            'total_count':len(rows),'next_offset':next_offset,'selection_method':'requested_ids' if arguments.listing_ids else 'existing_query_order_not_personal_ranking'}


def search_listings(runtime, arguments, _approval):
    from .web_search import search_listing_pages
    return search_listing_pages(runtime, arguments)


def requirements(runtime, arguments, _approval):
    context = runtime.context
    return product.session_view(context.session, context.settings)


def propose(runtime, arguments, _approval):
    if arguments.user_event_ref not in runtime.context.user_event_refs:
        raise ApiError(422, 'unknown_user_event', 'This proposal is not bound to a user event registered by the host.')
    from ..domain.requirements.understanding import validate_understanding
    validate_understanding(arguments.understanding,runtime.context.source_segments)
    from ..domain.requirements.updates import Change, UpdateRequest, apply_updates
    # Contract-only dry run on a copy. Simulated confirmation here is NEVER
    # committed, registered as consent, or reused by the approval endpoint.
    preview=UpdateRequest(request_id=runtime.new_reference(),expected_version=runtime.context.session.document.version,
        changes=[Change(**change.model_dump(mode='json'),source='user_quote',
            evidence_ref=arguments.user_event_ref,confirmed=change.operation in ('set','explore'),explicit_change=True)
            for change in arguments.changes])
    checked=apply_updates(runtime.context.session.document,preview)
    if checked.issues:
        error=ApiError(422,'invalid_requirement_proposal','The proposal does not match the requirement field types or cross-field rules. Check it and propose again.')
        error.issues=[{'code':item.code,'field':item.field,'message':item.message} for item in checked.issues[:4]]
        raise error
    if runtime.context.source_segments:
        for change in arguments.changes:
            matches=[item for item in arguments.understanding if item.field==change.field]
            if change.operation in ('set','explore') and (not matches or any(item.status in ('unresolved','unsupported','undecided') for item in matches)):
                error=ApiError(422,'proposal_requires_clarification','Each proposal item must be bound to understood source text; clarify undecided or ambiguous fields first.')
                error.issues=[{'code':'unbound' if not matches else 'unresolved','field':change.field}]
                raise error
    proposal = ProposalView(**arguments.model_dump(), proposal_ref=runtime.new_reference(),
                            state_version=runtime.context.session.document.version)
    runtime.proposals[proposal.proposal_ref] = proposal
    while len(runtime.proposals) > 32:
        runtime.proposals.popitem(last=False)
    return proposal


LIVING_LAYOUTS = (('solo_whole_unit', 'Studio', 1), ('solo_whole_unit', 'OneBd', 1), ('solo_whole_unit', 'TwoBd', 1),
                  ('co_lease_whole_unit', 'TwoBd', 2), ('co_lease_whole_unit', 'ThreePlusBd', 3))


def living_options(runtime, arguments, _approval):
    """Solo vs co-lease cost scenarios from the same month's whole-unit statistics.

    Per-person figures are an explicitly labelled equal-split assumption, never a
    room-market price. Room-in-shared-unit prices need live listings (not connected).
    """
    from data_pipeline.area_query import canonical_area, query_area_stats
    from ..services.metadata import latest_period
    from .contracts import LivingOption, LivingOptionsView
    period = arguments.period
    if period is None:
        latest = latest_period(runtime.context.settings.database)
        if not latest:
            raise ApiError(503, 'market_period_unavailable', 'No month is available in the main database.')
        period = latest[:7]
    store = runtime.public_store()
    area = canonical_area(arguments.area_id)
    cache, options, sources = {}, [], {}
    for arrangement, layout, people in LIVING_LAYOUTS:
        if layout not in cache:
            rent = query_area_stats(area, period, layout, 'median_asking_rent', store=store)
            seen = query_area_stats(area, period, layout, 'rental_inventory', store=store)
            cache[layout] = (rent, seen)
        rent, seen = cache[layout]
        record = rent['records'][0] if rent['status'] == 'ok' else None
        count = seen['records'][0]['value'] if seen['status'] == 'ok' else None
        if record:
            sources[record['source_url']] = {'title': f"StreetEasy {area} {layout} {period}", 'url': record['source_url']}
        value = record['value'] if record else None
        co_lease = arrangement == 'co_lease_whole_unit'
        options.append(LivingOption(
            arrangement=arrangement, layout=layout, people=people, status=rent['status'],
            whole_unit_median=value, per_person_equal_split=round(value / people) if value and co_lease else None,
            split_basis='equal_split_assumption' if co_lease else 'whole_unit_price', listings_seen=count, period=period,
            source_url=record['source_url'] if record else None, evidence_id=record['evidence_id'] if record else None,
            note=('Whole unit shared by %d people; per-person value assumes an equal split and changes with room sizes.' % people
                  if co_lease else 'Whole unit for one household.') + ('' if record else ' No statistic for this scope: ' + str(rent['reason']))))
    options.append(LivingOption(arrangement='room_in_shared_unit', layout=None, people=1, status='not_available',
        split_basis='not_available', note='No current room-in-shared-apartment price data; requires live listing search (not connected). Do not derive it from whole-unit medians.'))
    return LivingOptionsView(area_id=area, period=period, options=options, sources=list(sources.values()), limitations=[
        'Median asking rents for listings seen during the month; not units available now and not total monthly cost.',
        'ThreePlusBd groups three or more bedrooms; bathroom counts are not separated.',
        'Equal splits are assumptions. Unequal splits (e.g. a larger room paying more) need explicit agreement or evidence.'])


def evidence(runtime, arguments, _approval):
    context = runtime.context
    if arguments.period is None and (arguments.area_id is not None or arguments.borough is not None):
        from ..services.metadata import latest_period
        period=latest_period(context.settings.database)
        if not period:raise ApiError(503,'market_period_unavailable','No month is available in the main database.')
        arguments=arguments.model_copy(update={'period':period[:7]})
    key=arguments.model_dump_json(exclude_none=True)
    if key in runtime.evidence_cache:
        return runtime.evidence_cache[key].model_copy(deep=True)
    result = runtime.trace.call_evidence(arguments.model_dump(exclude_none=True),
        store=context.evidence_store or runtime.public_store(), data_mode=context.evidence_data_mode)
    if result['status'] != 'success':
        raise ApiError(422 if result['terminal_state'] == 'clarification_required' else 503,
                       'invalid_input' if result['terminal_state'] == 'clarification_required' else 'evidence_unavailable',
                       'The evidence query did not finish.')
    from .contracts import EvidencePacket
    packet=EvidencePacket.model_validate(result['evidence'])
    runtime.evidence_cache[key]=packet.model_copy(deep=True)
    return packet


def evidence_batch(runtime,arguments,_approval):
    items=[]
    for index,query in enumerate(arguments.queries):
        try:
            packet=evidence(runtime,query,None)
            items.append({'query_index':index,'status':'success','error_code':None,'evidence':packet})
        except ApiError as error:
            items.append({'query_index':index,'status':'unavailable' if error.status==503 else 'rejected','error_code':error.code,'evidence':None})
    return {'items':items,'external_calls_made':False}


def market_comparison(runtime,arguments,_approval):
    from .contracts import EvidenceInput,EvidenceBatchInput
    queries=[EvidenceInput(area_id=area,layout=layout,period=arguments.period,locale=arguments.locale)
             for area in arguments.areas for layout in arguments.layouts]
    # Keep the existing per-item evidence builder, provenance and in-turn cache.
    items=[]
    for offset in range(0,len(queries),6):
        result=evidence_batch(runtime,EvidenceBatchInput(queries=queries[offset:offset+6]),None)
        for item in result['items']:
            item['query_index']+=offset
            items.append(item)
    return {'items':items,'external_calls_made':False}


def resolve(runtime, arguments, _approval):
    context = runtime.context
    return product.resolve_destination(context.session, VersionRequest(state_version=context.session.document.version), context.settings)


def confirm(runtime, arguments, _approval):
    context = runtime.context
    body = DestinationConfirm(**arguments.model_dump(), state_version=context.session.document.version)
    return product.confirm_destination(context.session, body, context.settings)


def commutes(runtime, arguments, _approval):
    context = runtime.context
    result = product.inventory_result(context.session, arguments.reference, context.session.document.version)
    query = result['query']['query']
    actual_modes = permitted_modes(context.session.document, list(context.maps.allowed_modes),
                                   market_ref=query.market, scenario_ref=query.scenario_ref)
    if not set(actual_modes) <= set(context.maps.allowed_modes):
        raise ApiError(403, 'route_mode_not_authorized', 'The required travel mode does not match the mode authorized for sending endpoints.')
    body = RoutesRequest(reference=arguments.reference, state_version=context.session.document.version,
                         scenario=context.maps.route_scenario, allowed_modes=list(context.maps.allowed_modes), user_consent=True)
    return product.commute_routes(context.session, body, context.settings)


def inventory(runtime, arguments, _approval):
    context = runtime.context
    body = ListingRequest(**arguments.model_dump(), mode=context.inventory_mode,
                          state_version=context.session.document.version)
    if context.advisor_turn:
        body.center_kind = 'destination'
    return product.query_inventory(context.session, body, context.settings)


def recommendations(runtime, arguments, _approval):
    context = runtime.context
    result = product.get_result(context.session, arguments.reference, context.session.document.version)
    if any(change.kind=='hard' for proposal in runtime.proposals.values() if proposal.state_version==context.session.document.version for change in proposal.changes):
        raise ApiError(409,'draft_requirements_pending','Review the hard-condition proposal from this turn before recommending qualifying candidates.')
    ranked = product.get_recommendation(context.session, result)
    if ranked is None:
        if context.session.pending:
            raise ApiError(409, 'clarification_pending', 'Resolve or withdraw the pending clarification first.')
        raise ApiError(503, 'recommendation_unavailable', 'Unit recommendations are not available for this mode.')
    return ranked


def comparison(runtime, arguments, _approval):
    context = runtime.context
    product.get_result(context.session,arguments.reference,context.session.document.version)
    if any(change.kind=='hard' for proposal in runtime.proposals.values() if proposal.state_version==context.session.document.version for change in proposal.changes):
        raise ApiError(409,'draft_requirements_pending','The hard-condition proposal from this turn is unconfirmed, so samples cannot be compared as qualifying candidates.')
    body = CompareRequest(**arguments.model_dump(), state_version=context.session.document.version)
    return product.compare(context.session, body)


def overview(runtime, arguments, _approval):
    context = runtime.context
    result = product.inventory_result(context.session, arguments.reference, context.session.document.version)
    return OverviewView(reference=arguments.reference, overview=build_overview(result['query']))


def apply_proposal(runtime, arguments, approval):
    context = runtime.context
    proposal = runtime.proposals.get(arguments.proposal_ref)
    if proposal is None:
        raise ApiError(409, 'proposal_expired', 'The proposal has expired. Re-read the requirements.')
    if approval is None:
        raise ApiError(403, 'approval_required', 'An approval object checked by the trusted host is required.')
    expected = [change.model_dump(mode='json') for change in proposal.changes]
    actual = [{key: change.model_dump(mode='json')[key] for key in expected[0]}
              for change in approval.changes]
    if (approval.expected_version != proposal.state_version or actual != expected or
            any(change.evidence_ref != proposal.user_event_ref or change.source != 'user_quote' for change in approval.changes)):
        raise ApiError(403, 'approval_mismatch', 'The approval object must match the user event and the proposal exactly.')
    if proposal.state_version != context.session.document.version and approval.request_id not in context.session.document.receipts:
        raise ApiError(409, 'proposal_expired', 'The proposal has expired. Re-read the requirements.')
    return product.apply_approved_requirements(context.session, approval, context.settings)

from .travel import travel_find_destination, travel_nearby, travel_search_places, travel_confirm_place, travel_isochrone, travel_matrix, travel_route, listing_commute
from .home_decision import compare_homes
