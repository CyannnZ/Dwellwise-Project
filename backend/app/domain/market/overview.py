"""Evidence-linked sample overview and exploration schemes, never recommendations."""
import math
from collections import Counter
from statistics import median
from .contracts import TimeScenario
from .query import fee_facts, quote_usable, stratum, summarize_rents


def commute_band(minutes, bins):
    lower=0
    for upper in bins:
        if minutes<=upper:
            return f'{lower:g}–{upper:g} min'
        lower=upper
    return f'>{lower:g} min'


def example(r):
    return {'record_id':r.record_id,'address_as_published':r.address,'granularity':r.granularity,
            'property_type':r.property_type,
            'rental_scope':r.rental_scope,'bedrooms':r.bedrooms,'currency':r.currency,
            'rent_period':r.rent_period,'rent_basis':r.rent_basis,**fee_facts(r),
            'observed_at':r.observed_at.isoformat(),'historical':r.historical,
            'source_id':r.source_id,'source_url':r.source_url,'evidence_refs':r.evidence_refs,
            'current_available':r.available,'coordinate_verified':r.coordinate_verified,
            'fact_scope':r.granularity,'quality_flags':r.quality_flags}


def build_overview(query_result, route_batch=None):
    config=query_result['config'];query=query_result['query'];rows=query_result['rows']
    if any(r.simulated for r in rows):
        raise ValueError('Simulated listing records cannot generate factual overviews')
    routes={};modes=[None];blocked_simulated=0
    if route_batch:
        if route_batch['query_id']!=query_result['query_id']:
            raise ValueError('Route batch belongs to a different spatial/attribute query')
        modes=route_batch['modes'] or [None]
        known={r.record_id:r for r in rows}
        expected_scenario=TimeScenario.model_validate(route_batch['scenario']) if route_batch.get('scenario') else None
        destination_identities=set()
        for route in route_batch['routes']:
            row=known.get(route.record_id)
            if row is None or route.origin!=row.point or route.destination_point!=query.center or route.mode not in modes or route.scenario!=expected_scenario or route.historical_listing!=row.historical:
                raise ValueError('Route facts do not match the query, record or time scenario')
            destination_identities.add((route.destination_key,route.destination_version))
            if (route.record_id,route.mode) in routes:
                raise ValueError('Duplicate route evidence')
            if route.simulated:
                blocked_simulated+=1
                continue
            routes[(route.record_id,route.mode)]=route
        if len(destination_identities)>1:
            raise ValueError('Mixed destination versions in route evidence')
    groups={}
    for r in rows:
        if not quote_usable(r):
            continue
        distance=query_result['distances_km'][r.record_id]
        spatial_bin=math.floor(distance/config.distance_band_km)
        for mode in modes:
            route=routes.get((r.record_id,mode))
            band=commute_band(route.minutes,config.commute_bands_minutes) if route and route.status=='ok' else 'unknown'
            key=(spatial_bin,*stratum(r),mode,band)
            groups.setdefault(key,[]).append((r,route))
    candidates=[]
    for key,pairs in sorted(groups.items(),key=lambda item:str(item[0])):
        members=[r for r,_ in pairs]
        stats=summarize_rents(members,minimum=config.min_sample_size)['groups'][0]
        valid=[route for _,route in pairs if route and route.status=='ok']
        values=[r.advertised_rent for r in members]
        middle=median(values)
        ordered=sorted(members,key=lambda r:(abs(r.advertised_rent-middle),r.record_id))
        low=min(members,key=lambda r:(r.advertised_rent,r.record_id))
        high=max(members,key=lambda r:(r.advertised_rent,r.record_id))
        chosen={r.record_id:r for r in [ordered[0],low,high]}
        gaps=['Not representative of the whole market; the number of distinct physical units is not proven.','Asking rents are not signed rents, and full fees may be missing.']
        if stats['small_sample']:
            gaps.append(f'Fewer samples than the engineering threshold of {config.min_sample_size}; sample reference only.')
        if any(not r.coordinate_verified for r in members):
            gaps.append('The spatial range uses source coordinates; street numbers / entrances have not been verified unit by unit.')
        if any(r.granularity!='unit' for r in members):
            gaps.append('Listing / layout / building-level information cannot be treated as verified facts about a specific unit.')
        if any(r.rental_scope=='unknown' for r in members):
            gaps.append('Whether the price is for a whole unit, room or bed is unverified; sharing is not assumed acceptable.')
        if stats['property_type']=='unknown':
            gaps.append('Property type unknown; listing level does not equal apartment, house or a specific unit type.')
        if not valid:
            gaps.append('Commute unknown; straight-line distance cannot show reachability or quantify the rent-commute trade-off.')
        if valid:
            gaps.append('Routes are estimates for the listed current time scenario, not commutes at the time of the historical ads.')
            if any(not route.origin_verified or not route.destination_precise for route in valid):
                gaps.append('Route endpoint precision has gaps, so meeting a hard commute limit cannot be confirmed.')
        if query.mode=='historical_demo':
            gaps.append('Historical demo; does not represent the current rental market or current availability.')
        elif query.mode=='saved_preview':
            gaps.append('Saved preview snapshot; current availability and prices are not verified.')
        if blocked_simulated:
            gaps.append('Test-double routes are excluded; simulated times are not counted as facts.')
        lower=key[0]*config.distance_band_km
        candidates.append({'purpose':'exploration_only','area':{'kind':'radial_distance_band',
                'center_reference':query.center_reference,'min_km':lower,'max_km':min(lower+config.distance_band_km,query.radius_km),
                'meaning':'Engineering spatial grouping, not an administrative area, neighborhood boundary or commute band'},
            'bedrooms':stats['bedrooms'],'housing_type':stats['property_type'],'granularity':stats['granularity'],'rental_scope':stats['rental_scope'],
            'rent_distribution':stats,'mode':key[-2],
            'commute':{'band':key[-1],'n':len(valid),'median_minutes':median([v.minutes for v in valid]) if valid else None,
                'min_minutes':min(v.minutes for v in valid) if valid else None,'max_minutes':max(v.minutes for v in valid) if valid else None,
                'scenario':route_batch.get('scenario') if route_batch else None,
                'temporal_scope':'current_scenario_not_historical',
                'source':sorted({v.provider for v in valid}),
                'computed_at':sorted({v.computed_at.isoformat() for v in valid}),
                'source_record_ids':[v.record_id for v in valid]},
            'examples':[example(r) for r in chosen.values()],
            'tradeoffs':[f'Median comparable asking rent in this group: {middle:g} {stats["currency"]}; range {min(values):g}–{max(values):g}.',
                        'A lower price does not automatically mean the same layout, fees, amenities or current availability.'],
            'information_gaps':gaps})
    # Prefer coverage across spatial band/layout, then additional mode/time variants.
    candidates.sort(key=lambda x:(-x['rent_distribution']['n'],str((x['area']['min_km'],x['bedrooms'],x['mode'],x['commute']['band']))))
    selected=[];seen=set()
    for option in candidates:
        diversity=(option['area']['min_km'],option['bedrooms'],option['housing_type'],option['granularity'],option['rental_scope'])
        if diversity not in seen:
            selected.append(option);seen.add(diversity)
        if len(selected)>=config.max_schemes:
            break
    for option in candidates:
        if len(selected)>=config.max_schemes:
            break
        if option not in selected:
            selected.append(option)
    for i,option in enumerate(selected):
        option['scheme_id']=f'{query_result["query_id"][:16]}:scheme:{i+1}'
    return {'schema_version':'dwellwise.market_overview.v1','mode':query.mode,
        'title':'Historical demo overview' if query.mode=='historical_demo' else 'Current sample reference (not a whole-market conclusion)',
        'query_id':query_result['query_id'],'query':query.model_dump(mode='json'),'as_of':query_result['as_of'].isoformat(),
        'sources':[s.model_dump(mode='json') for s in query_result['sources']],
        'engineering_config':config.model_dump(mode='json'),
        'matched_before_limit':query_result['matched_before_limit'],'returned_records':len(rows),'truncated':query_result['truncated'],
        'deduplication':query_result['deduplication'],'query_exclusions':query_result['exclusions'],
        'rent_statistics':summarize_rents(rows,minimum=config.min_sample_size),'schemes':selected,
        'route_request_count':route_batch.get('request_count',0) if route_batch else 0,
        'simulated_routes_excluded':blocked_simulated,
        'availability':'sample_available' if selected else 'no_comparable_eligible_sample',
        'selection_method':'largest observed groups, diversified across spatial bands and layouts; descriptive exploration, not preference optimization',
        'limits':['Conditions were not relaxed automatically and no options were padded.','Choosing an option does not change the P1 requirements.',
                  'Statistics describe only the comparable samples returned by the query; no source is shown to be a representative sample of the whole market.',
                  'Fixed fees are kept apart from asking rent; signed rent, total cost and personal fit are not computed.'],
        'scope_note':query_result['scope_note']}
