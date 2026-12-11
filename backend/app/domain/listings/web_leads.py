"""Web-search listing leads as candidates for the existing deterministic recommendation.

A lead only reaches here after the host kept it: its own unit page was opened and showed
explicit current availability. That is page evidence at `observed_at`, not a landlord's
confirmation. Facts the page did not state stay None, so the engine's three-state checks
put them in "needs checking" instead of passing or failing them.

Grouping reuses `recommend()` unchanged: confirmed hard conditions exclude or hold, stated
precedence orders, then the public default order v1. High-risk leads are never presented
as recommended; they are held for the user's own review.
"""
from datetime import datetime, timezone
from backend.app.domain.recommendations.engine import BUDGET_TOLERANCE, active, recommend

MARKET_REF = 'nyc'
SCENARIO_REF = 'web_search'
LAYOUT = {0: 'studio', 1: 'one_bedroom', 2: 'two_bedroom'}
GROUPS = ('recommended', 'near_budget', 'needs_check')
ASK_PUBLISHER = ('move_in',)
OPEN_END = '9999-12-31'
NEAR_FIELDS = ('budget_cap', 'ideal_budget')


def candidate_row(lead):
    """Engine row from a reviewed lead. Room and unknown-kind leads get no unit layout."""
    bedrooms = lead.get('bedrooms')
    whole = lead.get('unit_kind') == 'whole_unit'
    layout = (LAYOUT.get(bedrooms, 'three_plus') if whole and bedrooms is not None else None)
    return {'listing_id': lead['lead_ref'], 'market_ref': MARKET_REF, 'scenario_ref': SCENARIO_REF,
            'rent': lead.get('listed_rent'), 'currency': lead.get('currency'),
            'bedrooms': bedrooms if whole else None, 'bathrooms': lead.get('bathrooms') if whole else None,
            'layout': layout,
            'rental_scope': {'whole_unit': 'whole_unit', 'room': 'shared'}.get(lead.get('unit_kind')),
            'address': lead.get('address_text'), 'latitude': None, 'longitude': None,
            # Unstated private availability stays unknown, so the engine holds it as "needs checking".
            'historical': False,
            'current_available': None if lead.get('availability_basis') == 'unstated_private' else True,
            'availability_verified_at': lead.get('observed_at'), 'observed_at': lead.get('observed_at'),
            'created': lead.get('observed_at') or '', 'source_url': lead['url'], 'remote_photos': list(lead.get('photos') or []),
            'monthly_total': None, 'monthly_total_complete': False,
            # Available from the stated date onward. Only a host-seen date decides fit: a date later
            # than the user's latest move-in fails; no date stays unknown (kept to ask the publisher).
            **({'move_in_range': {'earliest': lead['available_on']['date'], 'latest': OPEN_END}}
               if (lead.get('available_on') or {}).get('seen_by') == 'host' and (lead.get('available_on') or {}).get('date') else {}),
            'risk_level': lead.get('risk_level', 'low'), 'title': lead.get('title'), 'domain': lead.get('domain'),
            'unit_kind': lead.get('unit_kind')}


def net_floor(row, lead, document):
    """A net-effective price is a lower bound of the contract rent. Only when it already exceeds
    the hard rent limit plus tolerance is the unit certainly over budget; otherwise the contract
    rent stays unknown. Never an estimate of the contract rent."""
    net = lead.get('net_effective_rent')
    cap = document.requirements.budget_cap
    if lead.get('listed_rent') is not None or net is None or not active(cap) or cap.kind != 'hard':
        return
    if (cap.value.currency, cap.value.basis) == ('USD', 'monthly_rent') and net > cap.value.amount + BUDGET_TOLERANCE['USD']:
        row['rent'] = net


def solo_capacity(row, lead, document):
    """Pages never state a unit's maximum occupancy. A whole apartment always houses one person,
    so a one-person requirement is met; for two or more it stays unknown (2026-11-27 live run:
    every lead was "needs checking" only because of this)."""
    slot = document.requirements.occupants
    if active(slot) and slot.value is not None and slot.value <= 1 and lead.get('unit_kind') == 'whole_unit':
        row['max_occupants'] = 1


def _fields(checks, state):
    return sorted(field for field, check in checks.items() if check['state'] == state and not field.startswith('_'))


HOST_READ_TIERS = ('static', 'rendered')


def match_level(lead, group, unknown, ask, near):
    """Three honest levels (never "meets all must-haves" while one is unverified):
    verified_match  - recommended, nothing to ask, and the host itself read the unit's page and price;
    potential_match - nothing fails, but the rent is only within the tolerance band, a must-have is
                      left to ask the publisher (move-in), or only the hosted search saw the page;
    missing_info    - a must-have is unknown, or a risk/availability review is pending.
    Returns (level, unverified must-have list)."""
    # A host-read lead never carries a price the host did not see on the page (review_leads clears it).
    host_read = (lead.get('verification') or {}).get('tier') in HOST_READ_TIERS
    unverified = list(dict.fromkeys(list(ask) + [field for field in unknown]))
    if group == 'needs_check':
        return 'missing_info', unverified
    if not host_read:
        unverified.append('page_facts_not_host_checked')
    if group == 'recommended' and not ask and not near and host_read:
        return 'verified_match', unverified
    return 'potential_match', unverified


def assess_leads(leads, document, *, as_of=None, failures=None):
    """Return (kept_leads_in_order, rows, excluded_count, summary). Mutates each kept lead's `fit`.
    `failures`, when given, receives a count of excluded leads per failed must-have field, so the
    advisor can say which condition blocks most listings (and ask before relaxing it)."""
    from .lead_commute import engine_routes
    rows = [candidate_row(lead) for lead in leads]
    for row, lead in zip(rows, leads):
        net_floor(row, lead, document)
        solo_capacity(row, lead, document)
        # TravelTime durations computed this turn (lead_commute.attach); None leaves commutes unknown.
        row['route'] = engine_routes(lead, document)
    if not rows:
        return [], [], 0, dict.fromkeys(GROUPS, 0)
    context = {'mode': 'current', 'market_ref': MARKET_REF, 'scenario_ref': SCENARIO_REF,
               'as_of': as_of or datetime.now(timezone.utc).isoformat()}
    scenarios = {(lead.get('commute') or {}).get('scenario', {}).get('key') for lead in leads} - {None}
    if len(scenarios) == 1:
        context['time_scenario'] = scenarios.pop()
    checked = recommend(rows, document, context, limit=12)
    group_of = {}
    for rid in checked['eligible_ids']:
        group_of[rid] = 'recommended'
    for rid in checked['near_budget_ids']:
        group_of[rid] = 'near_budget'
    for rid in checked['pending_ids']:
        group_of[rid] = 'needs_check'
    excluded = set(checked['excluded_ids'])
    if failures is not None:
        for rid in excluded:
            for field, check in checked['hard_checks'][rid].items():
                if check['state'] == 'failed':
                    key = 'availability' if field == '_availability' else field
                    if not key.startswith('_'):
                        failures[key] = failures.get(key, 0) + 1
    order =checked['eligible_ids'] + checked['near_budget_ids'] + checked['pending_ids']
    by_id = {lead['lead_ref']: lead for lead in leads}
    rows_by_id = {row['listing_id']: row for row in rows}
    held = []
    kept = []
    for rid in order:
        lead = by_id[rid]
        hard = checked['hard_checks'][rid]
        soft = checked['soft_checks'].get(rid) or {}
        group = group_of[rid]
        unknown = {field: check.get('reason') for field, check in hard.items()
                   if check['state'] == 'unknown' and not field.startswith('_')}
        # Listing pages rarely state a start date. An unstated move-in date does not hold the lead
        # back (user decision 2026-11-26); it is kept to ask the publisher later. A stated date that
        # conflicts still fails in the engine.
        ask = [field for field in ASK_PUBLISHER if unknown.get(field) == 'move_in_unknown']
        for field in ask:
            unknown.pop(field)
        near = _fields(hard, 'near')
        if ask and group == 'needs_check' and not unknown and set(near) <= set(NEAR_FIELDS):
            group = 'near_budget' if near else 'recommended'
        if lead.get('listed_rent') is None and lead.get('net_effective_rent') is not None:
            for field in ('budget_cap', 'ideal_budget'):
                if field in unknown:
                    # Only a net-effective price is shown: the contract rent is higher and not stated.
                    unknown[field] = 'contract_rent_not_stated_net_effective_only'
        if lead.get('risk_level') == 'high' and group in ('recommended', 'near_budget'):
            # Never surfaced as a recommendation: the user reviews the stated risk first.
            group = 'needs_check'
            unknown['risk_review'] = 'high_risk_signal'
        if lead.get('availability_basis') == 'unstated_private':
            # A private landlord's page that does not say it is still for rent: probably not;
            # shown last with advice to confirm with the landlord.
            group = 'needs_check'
            unknown['availability'] = 'confirm_with_landlord'
        level, unverified = match_level(lead, group, unknown, ask, _fields(hard, 'near'))
        lead['fit'] = {'group': group, 'hard_met': _fields(hard, 'satisfied'), 'hard_near': _fields(hard, 'near'),
                       'hard_unknown': unknown, 'soft_met': _fields(soft, 'satisfied'),
                       'soft_missed': _fields(soft, 'failed'), 'soft_unknown': _fields(soft, 'unknown'),
                       'ask_publisher': ask, 'order_basis': 'stated precedence, then public default order v1; not a suitability score',
                       'match_level': level, 'unverified_must_haves': unverified}
        (held if 'risk_review' in unknown or 'availability' in unknown else kept).append(lead)
    # Promoted leads move up to their new group; order within a group is unchanged (stable sort).
    kept.sort(key=lambda lead: GROUPS.index(lead['fit']['group']))
    # Risk reviews first, then unconfirmed private availability last.
    held.sort(key=lambda lead: 'availability' in lead['fit']['hard_unknown'])
    kept.extend(held)
    summary = {group: sum(lead['fit']['group'] == group for lead in kept) for group in GROUPS}
    return kept, [rows_by_id[lead['lead_ref']] for lead in kept], len(excluded), summary
