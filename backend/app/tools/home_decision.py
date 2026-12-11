"""A bounded comparison of homes the renter has seen, without changing their requirements."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from itertools import combinations
import re
import time

from ..core.errors import ApiError
from ..domain.listings import lead_commute, city_signals, errands
from ..domain.market.google_places import GooglePlaces
from ..domain.market.travel_contracts import TravelSearch
from .travel import compact


def budget_context(requirements, base):
    """Signed room before extras. Never infer a split, affordability or an increase in a cap."""
    if (base is None or requirements.living_arrangement.value not in (None, 'alone')
            or requirements.rent_split.value or requirements.rental_scope.value in ('shared', 'either')
            or (requirements.__pydantic_extra__ or {}).get('custom:personal_monthly_cap')):
        return {}
    result = {}
    for name in ('ideal_budget', 'budget_cap'):
        slot = getattr(requirements, name)
        if slot.status == 'active' and slot.confirmed and slot.value and slot.value.currency == 'USD':
            result[name] = dict(basis=slot.value.basis, kind=slot.kind, amount=slot.value.amount,
                                remaining_before_fees_usd=round(slot.value.amount-base, 2))
    return result


def differences(homes, trips):
    results = []
    for left, right in combinations(homes, 2):
        diff = {'left': left['home'], 'right': right['home']}
        if left['base_usd'] is not None and right['base_usd'] is not None:
            gap = round(left['base_usd'] - right['base_usd'], 2)
            diff.update(left_minus_right_usd_per_month=gap, same_rent_12_month_difference_usd=round(12*gap, 2))
        if ('walk_home_min' in left and 'walk_home_min' in right and left.get('departure')
                and left['departure'] == right.get('departure') and left.get('source') == right.get('source') == 'TravelTime'
                and left.get('default_time') == right.get('default_time')):
            delta = round(left['walk_home_min'] - right['walk_home_min'], 1)
            diff['left_minus_right_walk_min'] = delta
            if trips:
                diff.update(one_way_trips_per_month=trips, monthly_minutes_difference=round(trips*delta, 1))
        if len(diff) > 2:
            results.append(diff)
    return results


def _check_walk(row, provider, start, home, when, default_time):
    args = TravelSearch(destination_ref=home.ref, origin_refs=[start.ref], modes=['walk'],
                        scenario=when, threshold_minutes=lead_commute.SEARCH_RANGE_MINUTES)
    view = provider.calculate('route', home, [start], args)
    journey = next((j for j in view.journeys if j.status=='ok' and j.mode=='walk'), None)
    if view.status != 'ok' or journey is None:
        row['walk_error'] = view.error_code or ('no_route' if journey is None else view.status)
        return
    row.update(walk_home_min=round(journey.minutes,1), departure=when.at.isoformat(), source='TravelTime',
               direction='from_destination', default_time=default_time)
    return journey


def compare_homes(runtime, args, _approval):
    context = runtime.context
    session, settings = context.session, context.settings
    if getattr(runtime, 'compared_homes', False):
        raise ApiError(429, 'already_compared', 'Use the previous comparison this turn.')
    shown = {item['url']: item for item in session.shown_listings if item.get('url')}
    if any(url not in shown for url in args.listing_urls):
        raise ApiError(422, 'listing_not_shown', 'Choose only homes already shown in this project.')
    current = compact(' '.join(s['text'] for s in context.source_segments))
    for quote in (args.walk_home_quote, args.grocery_quote, args.environment_quote):
        if quote and (len(compact(quote)) < 2 or compact(quote) not in current):
            raise ApiError(422, 'request_not_in_message', 'Use a phrase from this question or omit the check.')
    trips = args.one_way_trips_per_month
    user_words = ' '.join([*(m.get('text','') for m in session.messages[-10:] if m.get('role')=='user'),
                           *(s['text'] for s in context.source_segments)])
    if trips and not re.search(rf'(?i)(?:\b{trips}\s+(?:one-way |return )?(?:trips|walks|commutes|shifts?)'
                               rf'(?: home)?\s+(?:per month|a month|monthly)\b|'
                               rf'每个?月\s*(?:步行|走路|下班|通勤|回家|上班|走)*\s*{trips}\s*(?:次|趟|天|班))', user_words):
        trips = None
    runtime.compared_homes = True
    now = datetime.now(lead_commute.NEW_YORK)
    homes, notes = [], []
    for i, url in enumerate(args.listing_urls, 1):
        item = shown[url]
        base = item.get('listed_rent') if item.get('currency') == 'USD' and item.get('rent_basis') == 'base' else None
        homes.append({'home': i, 'url': url, 'address': item.get('address_text') or item.get('title'),
                      'observed_at': item.get('observed_at'), 'base_usd': base,
                      'budget': budget_context(session.document.requirements, base),
                      'net_effective_usd': item.get('net_effective_rent'), 'bedrooms': item.get('bedrooms')})
    notes.append('Compare base rents only. Twelve months assumes unchanged rent, excluding fees and concessions. '
                 'Remaining budget is before extras. A positive margin does not establish total cost or affordability.')
    walking = bool(args.grocery_quote or args.walk_home_quote)
    if not walking:
        for row in homes:
            prior = shown[row['url']].get('previous_walk_home')
            if prior and (not args.leave_at or prior['departure'][11:16] == args.leave_at):
                row.update(walk_home_min=prior['minutes'], departure=prior['departure'],
                           source=prior['source'], previous_estimate_at=prior['checked_at'],
                           direction='from_destination', default_time=prior.get('default_time'))
    provider = getattr(session.tools, 'provider', None)
    simulated = False
    partial = False
    if walking or args.environment_quote:
        if getattr(provider, 'name', None) != 'TravelTime' or not provider.available:
            notes.append('Location checks unavailable.')
            partial = True
        else:
            simulated = bool(provider.simulated)
            start, reason = lead_commute.destination_place(provider, session) if walking else (None,None)
            if reason:
                notes.append('Homeward trip unavailable: '+reason)
                partial = True
            if walking and not args.leave_at:
                notes.append('Walking time is a next-weekday reference only. No shift time supplied.')
            when = lead_commute.requested_time('from_destination', None, args.leave_at, now=now)
            google = GooglePlaces(settings)
            deadline = time.monotonic()+min(50, settings.agent_timeout_seconds/2)
            def stopped():
                return time.monotonic() >= deadline or (context.cancelled and context.cancelled())

            def detour(home, journey):
                if stopped():
                    return {'status': 'check_budget'}
                return errands.grocery_stop(google, start, home, journey)

            # Pipeline across providers. A single Google worker keeps requests ordered
            # and lets an auth/quota pause take effect before the next home.
            with ThreadPoolExecutor(max_workers=2) as pool, ThreadPoolExecutor(max_workers=1) as shops:
                pending, stops = [], []
                for row in homes:
                    if stopped():
                        row['check_error'] = 'check_budget'
                        partial = True
                        continue
                    if not start and not args.environment_quote:
                        break
                    item = shown[row['url']]
                    home, why = lead_commute.listing_place(provider, item.get('address_text'), neighborhood=item.get('neighborhood'))
                    if not home:
                        row['check_error'] = why
                        partial = True
                        continue
                    if args.environment_quote:
                        pending.append((row,pool.submit(city_signals.environment,settings,home.point,now,args.sleep_hours)))
                    if start and not stopped():
                        journey = _check_walk(row,provider,start,home,when,not args.leave_at)
                        if journey is None:
                            partial = True
                        elif args.grocery_quote:
                            stops.append((row, shops.submit(detour, home, journey)))
                    elif start:
                        row['check_error'] = 'check_budget'
                        partial = True
                for row, job in stops:
                    row['grocery'] = job.result()
                    if row['grocery']['status'] != 'ok':
                        partial = True
                for row, job in pending:
                    row['outdoors'] = job.result()
                    if any(row['outdoors'][k]['status'] != 'ok' for k in city_signals.DATASETS):
                        partial = True
    if args.grocery_quote:
        notes.append('Google Maps sample near the walking route, not exhaustive. Compare Google direct vs via only. '
                     'Shopping time and opening hours excluded. Offset is geometric, not walking distance.')
    if args.environment_quote:
        notes.append('NYC 311 report time differs from incident time. Permits do not prove active work. '
                     'Lane counts are not traffic volumes. These are outdoor indicators, never bedroom noise or safety.')
    return dict(status='partial' if partial else 'ok', checked_at=now.isoformat(), homes=homes,
                differences=differences(homes,trips), limitations=notes, simulated=simulated)
