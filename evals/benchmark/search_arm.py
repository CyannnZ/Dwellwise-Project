"""Control arm for the live listing-search scenarios (scripts/check_web_search_live.py --arm).

The same model and hosted web search, asked in plain words for listings that meet the same
conditions, with the arm's prompt (arms.ARMS) and nothing else: no host-built search conditions,
no URL filtering, page reading or fit checks. The host then measures, without changing anything,
what the user would have been shown:
- links_not_in_sources: URLs the provider never returned in that response (likely invented);
- link_status: one GET per listing, as for the agent (dead / moved_away / ok / unverified);
- fits_stated: whether the listing's own stated rent and bedrooms meet the hard conditions.
Rows have the same shape as the agent's, so g4_summary-style numbers and the human check sheet
work for both. Paid; nothing runs without --live.
"""
import json
import time

from backend.app.observability.pricing import estimate_cost
from backend.app.tools.web_search import call_cost, canonical_url, provider_urls, token_schedule
from .arms import ARMS

LAYOUT_BEDROOMS = {'studio': {0}, 'one_bedroom': {1}, 'two_bedroom': {2}, 'three_plus': {3, 4, 5, 6}}
SCHEMA = {
    'type': 'object', 'additionalProperties': False, 'required': ['listings'],
    'properties': {'listings': {'type': 'array', 'items': {
        'type': 'object', 'additionalProperties': False,
        'required': ['url', 'address', 'monthly_rent', 'bedrooms', 'availability', 'meets_must_haves'],
        'properties': {'url': {'type': 'string'}, 'address': {'type': ['string', 'null']},
                       'monthly_rent': {'type': ['number', 'null']}, 'bedrooms': {'type': ['number', 'null']},
                       'availability': {'type': ['string', 'null']}, 'meets_must_haves': {'type': 'boolean'}}}}}}


def describe(value):
    if isinstance(value, dict) and 'amount' in value:
        return f"at most ${value['amount']:,} per month ({value.get('basis', 'monthly_rent').replace('_', ' ')})"
    if isinstance(value, dict) and 'accepted' in value:
        return 'layout: ' + ' or '.join(item.replace('_', ' ') for item in value['accepted'])
    return str(value).replace('_', ' ').lower()


def request_text(scenario):
    """The scenario's conditions in the words a person would type; the arm sees nothing else."""
    must = [f"{c['field'].replace('_', ' ')}: {describe(c['value'])}" for c in scenario['changes'] if c['kind'] == 'hard']
    nice = [f"{c['field'].replace('_', ' ')}: {describe(c['value'])}" for c in scenario['changes'] if c['kind'] == 'soft']
    return (f"I'm looking for a place to rent in {scenario['area_id']}, New York City. "
            f"Must-haves: {'; '.join(must) or 'none yet'}. Preferences (not required): {'; '.join(nice) or 'none'}. "
            'Find up to 8 listings that are for rent now, with a link to each listing page.')


def fits_stated(listing, changes):
    """True / False from what the listing states; None when a hard condition cannot be checked."""
    result = True
    for change in changes:
        if change['kind'] != 'hard':
            continue
        if change['field'] == 'budget_cap':
            if listing['monthly_rent'] is None:
                result = None
            elif listing['monthly_rent'] > change['value']['amount']:
                return False
        elif change['field'] == 'layout':
            allowed = set().union(*(LAYOUT_BEDROOMS.get(item, set()) for item in change['value']['accepted']))
            if listing['bedrooms'] is None:
                result = None
            elif int(listing['bedrooms']) not in allowed and not (int(listing['bedrooms']) >= 3 and 3 in allowed):
                return False
        # Other hard conditions (pets, whole unit, occupants) are left to the human check sheet. This
        # favours the control: the agent's host does not recommend a lead whose page leaves them open.
    return result


def run(name, scenario, arm, settings, client, checker):
    started = time.perf_counter()
    row = {'scenario': name, 'label': scenario['label'], 'area_id': scenario['area_id'], 'arm': arm,
           'conditions': [{k: c[k] for k in ('field', 'kind', 'value')} for c in scenario['changes']]}
    from backend.app.llm.client import ModelError
    try:
        reply = client.web_search(instructions=ARMS[arm], message=request_text(scenario), schema=SCHEMA, allowed_domains=(),
                                  max_tool_calls=settings.web_search_max_calls_per_turn,
                                  context_size=settings.web_search_context_size, timeout=settings.web_search_timeout_seconds,
                                  max_output_tokens=settings.web_search_max_output_tokens,
                                  **({'reasoning_effort': settings.web_search_reasoning_effort} if settings.web_search_reasoning_effort else {}))
    except ModelError as error:
        return {**row, 'execution_status': 'error', 'error_code': error.code, 'elapsed_seconds': round(time.perf_counter() - started, 1)}
    urls, searches, sources = provider_urls(reply.output)
    try:
        listings = json.loads(reply.text)['listings'] if reply.status == 'completed' else []
    except (ValueError, KeyError, TypeError):
        listings = []
    leads = []
    for listing in listings[:8]:
        url = listing.get('url') or ''
        status = 'not_checked'
        if checker is not None and canonical_url(url):
            try:
                status = checker(url)
            except Exception:
                status = 'unverified'
        leads.append({'url': url, 'address_text': listing.get('address'), 'listed_rent': listing.get('monthly_rent'),
                      'bedrooms': listing.get('bedrooms'), 'availability_evidence': listing.get('availability'),
                      'claimed_fit': listing.get('meets_must_haves'), 'in_provider_sources': canonical_url(url) in urls,
                      'link_status': status, 'fits_stated': fits_stated(listing, scenario['changes'])})
    schedule = token_schedule(settings)
    tokens = estimate_cost(schedule, reply.input_tokens, reply.output_tokens, reply.cached_input_tokens)
    search = 0.0 if not searches else call_cost(settings, searches)
    row.update({'execution_status': 'success' if reply.status == 'completed' else 'error',
                'error_code': None if reply.status == 'completed' else 'web_search_incomplete',
                'elapsed_seconds': round(time.perf_counter() - started, 1), 'search_calls': searches,
                'sources_consulted': sources, 'leads_kept': len(leads), 'leads': leads,
                'estimated_cost_usd': None if tokens is None or search is None else round(float(tokens) + search, 5),
                'input_tokens': reply.input_tokens, 'output_tokens': reply.output_tokens})
    return row


def usable(lead):
    """What the agent's host would count as a recommended lead: sourced, live link, meets the stated hard conditions."""
    return lead['in_provider_sources'] and lead['link_status'] == 'ok' and lead['fits_stated'] is True


def summary(runs):
    done = [row for row in runs if row['execution_status'] == 'success']
    leads = [lead for row in done for lead in row['leads']]
    claimed = [lead for lead in leads if lead['claimed_fit']]
    return {'searches': len(runs), 'failed_searches': len(runs) - len(done),
            'listings_shown': len(leads),
            'links_not_in_provider_sources': sum(not lead['in_provider_sources'] for lead in leads),
            'links_dead_or_moved': sum(lead['link_status'] in ('dead', 'moved_away') for lead in leads),
            'claimed_fit_but_breaks_stated_hard_condition': sum(lead['fits_stated'] is False for lead in claimed),
            'share_with_two_usable': round(sum(sum(usable(lead) for lead in row['leads']) >= 2 for row in done) / len(runs), 3) if runs else None,
            'estimated_cost_usd': round(sum(row.get('estimated_cost_usd') or 0 for row in done), 4),
            'note': 'usable = URL returned by the provider, link checks out, stated rent and bedrooms meet the hard conditions. '
                    'Comparable to the agent G4 share_with_two_recommended; pets, scope and occupants are checked only by a person.'}


def write_check_sheet(report, path, fields):
    import csv
    with path.open('w', encoding='utf-8-sig', newline='') as handle:
        writer = csv.writer(handle)
        writer.writerow(['scenario', 'repeat', 'url', 'listed_rent', 'bedrooms', 'availability_evidence', 'claimed_fit',
                         'in_provider_sources', 'link_status', *fields, 'notes'])
        for row in report['runs']:
            for lead in row.get('leads') or []:
                writer.writerow([row['scenario'], row.get('repeat', 1), lead['url'], lead['listed_rent'], lead['bedrooms'],
                                 lead['availability_evidence'], lead['claimed_fit'], lead['in_provider_sources'],
                                 lead['link_status'], *([''] * len(fields)), ''])
