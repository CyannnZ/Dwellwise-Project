"""Spatial/attribute prefilter, conservative deduplication and quote statistics."""
import hashlib
import json
import math
from collections import Counter
from datetime import datetime, timezone
from statistics import median
from .contracts import EngineeringConfig, Inventory, Query


def distance_km(a, b):
    """Great-circle distance ONLY for spatial narrowing; never a commute estimate."""
    lat1, lat2 = math.radians(a.latitude), math.radians(b.latitude)
    dlat = lat2-lat1
    dlon = math.radians(b.longitude-a.longitude)
    h = math.sin(dlat/2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin(dlon/2)**2
    return 6371.0088*2*math.asin(min(1,math.sqrt(h)))


def deduplicate(rows):
    """Collapse source IDs, verified unit IDs, conservative repeated-content groups.

    Building/address identity alone is NEVER a deduplication key.
    Equal-date contradictions are quarantined, not arbitrarily selected.
    """
    parent = list(range(len(rows)))
    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    seen = {}
    for i,r in enumerate(rows):
        keys = [('source',r.source_id,r.source_listing_id)]
        if r.verified_unit_key:
            keys.append(('unit',r.market,r.verified_unit_key))
        if r.content_group:
            keys.append(('content',r.source_id,r.content_group))
        for key in keys:
            if key in seen:
                parent[find(i)] = find(seen[key])
            else:
                seen[key] = i
    groups = {}
    for i,r in enumerate(rows):
        groups.setdefault(find(i),[]).append(r)
    kept, conflicts, merged = [], [], []
    for group in groups.values():
        latest = max(r.observed_at for r in group)
        winners = [r for r in group if r.observed_at==latest]
        signatures = {(r.advertised_rent,r.advertised_range,r.currency,r.rent_period,r.rent_basis,r.bedrooms,r.granularity,r.property_type,r.rental_scope,r.available,r.historical,
                       r.point.model_dump_json() if r.point else None,r.coordinate_verified,r.fees_complete,
                       json.dumps([f.model_dump(mode='json') for f in r.fixed_fees],sort_keys=True)) for r in winners}
        if len(signatures)>1:
            conflicts.extend(r.record_id for r in group)
            continue
        chosen = min(winners,key=lambda r:(r.record_id,r.model_dump_json())).model_copy(deep=True)
        chosen.evidence_refs = sorted({ref for r in group for ref in r.evidence_refs})
        kept.append(chosen)
        if len(group)>1:
            merged.append({'retained':chosen.record_id,'members':sorted(r.record_id for r in group)})
    if len({r.record_id for r in kept}) != len(kept):
        raise ValueError('Distinct surviving records require unique namespaced record IDs')
    return kept, {'input_rows':len(rows),'deduplicated_rows':len(kept),'collapsed_rows':len(rows)-len(kept)-len(conflicts),
                  'conflicting_records':conflicts,'groups':merged,
                  'count_unit':'conservatively deduplicated advertisement records, not verified independent homes'}


def query_listings(inventory: Inventory, query: Query, config=None, *, now=None):
    config = config or EngineeringConfig()
    now = now or datetime.now(timezone.utc)
    sources = {s.source_id:s for s in inventory.sources}
    rows, audit = deduplicate(inventory.rows)
    selected, reasons = [], Counter()
    for r in rows:
        reason = None
        if r.simulated or sources[r.source_id].access == 'test_only':
            reason = 'simulated_inventory'
        elif r.market != query.market:
            reason = 'different_market'
        elif query.mode == 'historical_demo' and not r.historical:
            reason = 'not_historical'
        elif query.mode != 'historical_demo' and r.historical:
            reason = 'historical_not_current'
        elif query.mode == 'current_sample':
            source = sources[r.source_id]
            age = (now-r.availability_verified_at).total_seconds()/3600 if r.availability_verified_at else None
            quote_age = (now-r.observed_at).total_seconds()/3600
            if source.access != 'authorized_current' or not source.permission_ref:
                reason = 'current_inventory_not_authorized'
            elif r.granularity != 'unit' or r.available is not True or age is None or not 0<=age<=config.current_freshness_hours or not 0<=quote_age<=config.current_freshness_hours:
                reason = 'current_availability_or_quote_not_verified_fresh'
        if reason is None and query.bedrooms is not None and r.bedrooms not in query.bedrooms:
            reason = 'bedroom_filter'
        if reason is None and query.rental_scopes is not None and r.rental_scope not in query.rental_scopes:
            reason = 'rental_scope_filter'
        if reason is None and query.granularities is not None and r.granularity not in query.granularities:
            reason = 'granularity_filter'
        if reason is None and r.point is None:
            reason = 'location_unknown'
        if reason:
            reasons[reason]+=1
            continue
        distance = distance_km(query.center,r.point)
        if distance>query.radius_km:
            reasons['outside_radius']+=1
        else:
            selected.append((distance,r))
    selected.sort(key=lambda pair:(pair[0],pair[1].record_id))
    total = len(selected)
    selected = selected[:config.max_query_rows]
    rows = [r for _,r in selected]
    fingerprint = hashlib.sha256(json.dumps({'query':query.model_dump(mode='json'),'config':config.model_dump(mode='json'),
        'sources':[s.model_dump(mode='json') for s in inventory.sources], 'rows':[r.model_dump(mode='json') for r in rows]},sort_keys=True).encode()).hexdigest()
    return {'rows':rows,'distances_km':{r.record_id:d for d,r in selected},'query':query,'query_id':fingerprint,
            'sources':inventory.sources,'config':config,'as_of':now,'deduplication':audit,'exclusions':dict(reasons),
            'matched_before_limit':total,'truncated':total>len(rows),
            'scope_note':'Spatial radius based on source coordinates, not commute reachability. Not a recommendation or all-hard-conditions check.'}


def quote_usable(r):
    incompatible={'multi_layout','rent_range','rent_text_conflict','bedroom_conflict','unusual_numeric','unknown_rent_period'}
    return not incompatible.intersection(r.quality_flags) and r.advertised_rent is not None and r.advertised_range is None and r.rent_period=='month' and r.rent_basis in ('advertised','net_effective') and r.bedrooms is not None


def stratum(r):
    return (r.market,r.bedrooms,r.granularity,r.rental_scope,r.currency,r.rent_basis,r.observed_at.year if r.historical else 'recent',r.property_type)


def quantile(values, q):
    x = sorted(values)
    pos = (len(x)-1)*q
    lo,hi = math.floor(pos),math.ceil(pos)
    return x[lo]+(x[hi]-x[lo])*(pos-lo)


def summarize_rents(rows, *, minimum=5):
    rows, dedup = deduplicate(rows)
    groups = {}
    for r in rows:
        if not r.simulated and quote_usable(r):
            groups.setdefault(stratum(r),[]).append(r)
    stats = []
    for key, items in sorted(groups.items(),key=lambda pair:str(pair[0])):
        values = [r.advertised_rent for r in items]
        stats.append({'market':key[0],'bedrooms':key[1],'granularity':key[2],'rental_scope':key[3],
            'currency':key[4],'rent_basis':key[5],'vintage':key[6],'property_type':key[7],'period':'month',
            'n':len(items),'median':median(values),'p25':quantile(values,.25),'p75':quantile(values,.75),
            'min':min(values),'max':max(values),'small_sample':len(items)<minimum,
            'label':'Historical demo sample reference' if items[0].historical else 'Current sample reference (not current availability or the whole market)',
            'price_meaning':'Asking / advertised rent, not signed rent; not the full total cost',
            'observed_from':min(r.observed_at for r in items).isoformat(),'observed_to':max(r.observed_at for r in items).isoformat(),
            'source_ids':sorted({r.source_id for r in items}),'record_ids':[r.record_id for r in items]})
    return {'groups':stats,'excluded_quote_records':len(rows)-sum(g['n'] for g in stats),'deduplication':dedup,
            'quantile_method':'linear interpolation at (n-1)*q; median of exact, comparable monthly advertised amounts'}


def fee_facts(r):
    usable = [f for f in r.fixed_fees if f.verified and f.applies_to==r.granularity and f.currency==r.currency]
    monthly = [f for f in usable if f.cadence=='monthly']
    return {'advertised_rent':r.advertised_rent,'fixed_fee_items':[f.model_dump(mode='json') for f in r.fixed_fees],
            'verified_monthly_fixed_fees':sum(f.amount for f in monthly) if monthly else None,
            'fees_complete':r.fees_complete,'total_cost':None,
            'note':'Fees are listed separately; unknown fees are not filled with zero, building fees are not presented as unit fees, and the full total cost is not computed.'}
