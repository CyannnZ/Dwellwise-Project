"""Rule-based executor for the requirements contract. No learned personal weights or I/O."""
import hashlib
import math
import re
from datetime import date, datetime, timedelta
from backend.app.domain.requirements import RequirementDocument
from backend.app.domain.requirements.state import accepted_modes

CONTEXT_FIELDS={'destination','has_car','commute_mode','living_arrangement','priorities','concessions','exploration_selection','preferred_areas','rent_split'}
# Product rule (user-approved 2026-11-21): a confirmed hard budget cap is searched with a
# small band above it. Listings inside the band are shown separately as "slightly over
# budget" for the user to judge; they never count as meeting the cap and the cap itself
# never changes.
BUDGET_TOLERANCE={'USD':200}
BOOL_FIELDS={'parking','laundry_in_unit','laundry_available','cats_allowed','dogs_allowed','elevator','air_conditioning','accessible','private_bathroom'}
LABELS={'ideal_budget':'ideal budget','budget_cap':'budget cap','ideal_commute':'ideal commute','commute_cap':'commute cap',
        'layout':'layout','occupants':'allowed occupants','rental_scope':'whole unit / shared','move_in':'move-in date','lease_months':'lease length',
        'parking':'parking','laundry_in_unit':'in-unit laundry','laundry_available':'laundry','cats_allowed':'cats allowed',
        'dogs_allowed':'dogs allowed','elevator':'elevator','air_conditioning':'air conditioning','accessible':'accessibility features',
        'private_bathroom':'private bathroom','max_bedrooms':'max bedrooms','max_bathrooms':'max bathrooms','shared_occupancy_limit':'max people sharing'}


def finite(value):
    return isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value)


def active(slot):
    return slot.status=='active' and slot.confirmed and slot.kind in ('hard','soft')


def scope_matches(slot, context):
    return all(value is None or context.get(key)==value for key,value in slot.scope.model_dump().items() if key in ('market_ref','scenario_ref'))


def destination_key(slot):
    if not active(slot):return None
    return hashlib.sha256(slot.value.model_dump_json().encode()).hexdigest()


def route_for(row,mode):
    """A row's route for one mode: `route` is one route dict or a list of them (one per mode)."""
    value=row.get('route') or {}
    if isinstance(value,list):
        return next((item for item in value if isinstance(item,dict) and item.get('mode')==mode),{})
    return value if isinstance(value,dict) else {}


def route_minutes(row,doc,slot,context,mode=None):
    req=doc.requirements
    if not active(req.destination):return None
    if mode is None:
        if not active(req.commute_mode) or not scope_matches(req.commute_mode,context):return None
        modes=accepted_modes(req.commute_mode.value)
        if not modes:return None
        if len(modes)>1:
            # Several acceptable modes: the fastest verified route among them counts.
            found=[minutes for option in modes if (minutes:=route_minutes(row,doc,slot,context,option)) is not None]
            return min(found) if found else None
        mode=modes[0]
    if not scope_matches(req.destination,context):return None
    if slot.scope.destination_version not in (None,req.destination.version):return None
    if slot.scope.commute_mode not in (None,mode):return None
    route=route_for(row,mode)
    if not (route.get('verified') is True and route.get('destination_version')==req.destination.version
            and route.get('destination_key')==destination_key(req.destination)
            and route.get('mode')==mode and route.get('scenario_ref')==context.get('scenario_ref')
            and route.get('time_scenario')==context.get('time_scenario') and context.get('time_scenario')
            and route.get('source') and route.get('calculated_at')):return None
    value=route.get('minutes')
    return float(value) if finite(value) and value>=0 else None


def effective_target(row,field,slot,doc,context):
    target=slot.value.amount if field=='ideal_budget' else slot.value
    concession_slot=doc.requirements.concessions
    if not active(concession_slot) or not scope_matches(concession_slot,context):return target,[]
    applicable=[c for c in concession_slot.value if c.relax_field==field and row.get(c.if_field) is c.equals
                and (field!='ideal_budget' or c.currency==slot.value.currency)]
    # Multiple allowances are not silently summed: the user has not authorized stacking.
    if not applicable:return target,[]
    chosen=max(applicable,key=lambda c:c.extra);adjusted=target+chosen.extra
    cap=getattr(doc.requirements,'budget_cap' if field=='ideal_budget' else 'commute_cap')
    if active(cap) and scope_matches(cap,context) and cap.scope==slot.scope:
        if field=='ideal_commute':adjusted=min(adjusted,cap.value)
        elif (cap.value.currency,cap.value.basis)==(slot.value.currency,slot.value.basis):adjusted=min(adjusted,cap.value.amount)
    return adjusted,[chosen.model_dump()]


def evaluate_condition(row,field,slot,doc,context):
    """A nonnegative within-field target shortfall; never an inter-field weighted score."""
    result={'state':'unknown','gap':None,'evidence':None,'concessions':[]}
    if not scope_matches(slot,context):return {**result,'reason':'scope_mismatch'}
    value=slot.value
    if field in ('ideal_budget','budget_cap'):
        if row.get('currency')!=value.currency:return {**result,'reason':'currency_unknown_or_mismatch'}
        observed=row.get('rent' if value.basis=='monthly_rent' else 'monthly_total')
        if value.basis=='monthly_total' and row.get('monthly_total_complete') is not True:return {**result,'reason':'total_cost_incomplete'}
        if not finite(observed) or observed<0:return {**result,'reason':'price_unknown'}
        target=value.amount
        if field=='ideal_budget':target,result['concessions']=effective_target(row,field,slot,doc,context)
        gap=max(0,observed-target);evidence={'observed':observed,'target':target,'basis':value.basis,'currency':value.currency}
    elif field in ('ideal_commute','commute_cap'):
        observed=route_minutes(row,doc,slot,context)
        if observed is None:return {**result,'reason':'route_missing_or_stale'}
        target=value
        if field=='ideal_commute':target,result['concessions']=effective_target(row,field,slot,doc,context)
        gap=max(0,observed-target);evidence={'observed':observed,'target':target,'unit':'minutes'}
    elif field in ('commute_transit','commute_walk','commute_drive','commute_bicycle'):
        observed=route_minutes(row,doc,slot,context,field.removeprefix('commute_'))
        if observed is None:return {**result,'reason':'route_missing_or_stale'}
        gap=max(0,observed-value.minutes)
        if value.comparison=='lt' and observed==value.minutes:gap=0.000001
        evidence={'observed':observed,'target':value.minutes,'comparison':value.comparison,'unit':'minutes'}
    elif field=='pets':
        if value is False:return {**result,'state':'satisfied','gap':0.0,'reason':'no_pet_permission_required'}
        return {**result,'reason':'pet_policy_needs_verification'}
    elif field=='private_bathroom' and value is False:
        return {**result,'state':'satisfied','gap':0.0,'reason':'exclusive_use_not_required'}
    elif field in BOOL_FIELDS:
        observed=row.get(field)
        if type(observed) is not bool:return {**result,'reason':'facility_unknown'}
        gap=int(observed!=value);evidence={'observed':observed,'target':value}
    elif field in ('max_bedrooms','max_bathrooms'):
        observed=row.get('bedrooms' if field=='max_bedrooms' else 'bathrooms')
        if not finite(observed) or observed<0:return {**result,'reason':'room_count_unknown'}
        gap=max(0,observed-value);evidence={'observed':observed,'maximum':value}
    elif field=='shared_occupancy_limit':
        if active(doc.requirements.living_arrangement) and doc.requirements.living_arrangement.value=='alone':
            return {**result,'state':'satisfied','gap':0.0,'reason':'not_applicable_to_solo_living'}
        key='household_occupants' if value.count_basis=='total_occupants' else 'other_housemates'
        observed=row.get(key)
        if type(observed) is not int or observed<0:return {**result,'reason':'actual_occupancy_unknown'}
        gap=max(0,observed-value.max_people);evidence={'observed':observed,'maximum':value.max_people,'count_basis':value.count_basis}
    elif field=='layout':
        observed=row.get('layout')
        if observed not in ('studio','one_bedroom','two_bedroom','three_plus'):return {**result,'reason':'layout_unknown'}
        gap=int(observed in value.excluded or bool(value.accepted) and observed not in value.accepted);evidence={'observed':observed,'target':value.model_dump()}
    elif field=='occupants':
        observed=row.get('max_occupants')
        if not finite(observed) or observed<1:return {**result,'reason':'capacity_unknown'}
        gap=max(0,value-observed);evidence={'observed':observed,'required_capacity':value}
    elif field=='rental_scope':
        observed=row.get(field)
        if value=='either':gap=0
        elif observed not in ('whole_unit','shared'):return {**result,'reason':'rental_scope_unknown'}
        else:gap=int(observed!=value)
        evidence={'observed':observed,'target':value}
    elif field=='lease_months':
        offered=row.get('lease_months_offered')
        if not isinstance(offered,list) or not offered:return {**result,'reason':'lease_unknown'}
        gap=int(value not in offered);evidence={'offered':offered,'target':value}
    elif field=='move_in':
        # A move-in given only in words ("around March") has no dates to compare: ask the publisher.
        if value.earliest is None:return {**result,'reason':'move_in_unknown'}
        offered=row.get('move_in_range')
        if not isinstance(offered,dict):return {**result,'reason':'move_in_unknown'}
        try:
            a,b=date.fromisoformat(offered['earliest']),date.fromisoformat(offered['latest'])
            if a>b:raise ValueError('reversed')
            gap=int(max(a,date.fromisoformat(value.earliest))>min(b,date.fromisoformat(value.latest)))
        except (ValueError,KeyError,TypeError):return {**result,'reason':'move_in_unknown'}
        evidence={'offered':offered,'target':value.model_dump()}
    else:return {**result,'reason':'unsupported_condition'}
    if field=='budget_cap' and slot.kind=='hard' and 0<gap<=BUDGET_TOLERANCE.get(value.currency,0):
        return {**result,'state':'near','gap':float(gap),'evidence':{**evidence,'tolerance':BUDGET_TOLERANCE[value.currency]},
                'reason':'within_budget_tolerance'}
    return {**result,'state':'satisfied' if gap==0 else 'failed','gap':float(gap),'evidence':evidence}


def priority_paths(doc,context,soft_fields):
    slot=doc.requirements.priorities
    edges={k:set() for k in soft_fields}
    if active(slot) and scope_matches(slot,context):
        for p in slot.value:
            if p.higher in edges and p.lower in edges:edges[p.higher].add(p.lower)
    def descendants(k):
        seen=set();todo=list(edges[k])
        while todo:
            x=todo.pop()
            if x not in seen:seen.add(x);todo.extend(edges[x])
        return seen
    return {k:descendants(k) for k in edges}


def precedence(a,b,paths):
    fields=list(a)
    # Unknown is neither a benefit nor a known failure. Abstain from this pair.
    if not fields or any(a[k]['gap'] is None or b[k]['gap'] is None for k in fields):return None
    better={k for k in fields if a[k]['gap']<b[k]['gap']}
    worse={k for k in fields if a[k]['gap']>b[k]['gap']}
    if better and not worse:return {'rule':'pareto','fields':sorted(better)}
    for k in sorted(better):
        if a[k]['gap']==0 and b[k]['gap']>0 and worse and worse<=paths[k]:
            return {'rule':'explicit_priority_goal_met','higher':k,'lower':sorted(worse)}
    return None


def base_key(row):
    """Stable display order only. Never a personal relevance or popularity score."""
    return str(row['listing_id'])


# Public, fixed default order (docs/DEFAULT_ORDERING.md). Used only where the user's
# stated precedence and Pareto comparison leave options unordered. Objective, sourced facts
# only; no learned or personal weights. D1 (building records) and D2 (commute) are not
# implemented yet and are reported as skipped.
DEFAULT_ORDER_POLICY={'id':'dwellwise.default_order','version':1}
BUDGET_HEADROOM_SHARE=0.10
FRESH_DAYS=30
HOUSE_NUMBER=re.compile(r'^\s*\d+[A-Za-z]?(?:-\d+)?\s+\S')


def budget_target(doc,context):
    """The user's ideal budget, else the cap; None when neither applies here."""
    for field in ('ideal_budget','budget_cap'):
        slot=getattr(doc.requirements,field)
        if active(slot) and scope_matches(slot,context):return field,slot.value
    return None


def budget_band(row,target):
    """1: >=10% under target; 2: 0-10% under; 3: unknown; 4: above target."""
    if target is None:return None
    field,value=target
    if row.get('currency')!=value.currency:return {'band':3,'reason':'currency_unknown_or_mismatch','target_field':field}
    if value.basis=='monthly_total' and row.get('monthly_total_complete') is not True:
        return {'band':3,'reason':'total_cost_incomplete','target_field':field}
    observed=row.get('rent' if value.basis=='monthly_rent' else 'monthly_total')
    if not finite(observed) or observed<0:return {'band':3,'reason':'price_unknown','target_field':field}
    headroom=(value.amount-observed)/value.amount if value.amount>0 else None
    if headroom is None:return {'band':3,'reason':'target_invalid','target_field':field}
    band=1 if headroom>=BUDGET_HEADROOM_SHARE else 2 if headroom>=0 else 4
    return {'band':band,'target_field':field,'headroom_share':round(headroom,4),'observed':observed,
            'target':value.amount,'currency':value.currency,'basis':value.basis}


def observed_fresh(row,context):
    as_of=context.get('as_of')
    stamp=row.get('availability_verified_at') or row.get('observed_at')
    if context.get('mode')!='current' or not as_of or not stamp:return False
    try:
        a,b=datetime.fromisoformat(str(as_of)),datetime.fromisoformat(str(stamp))
        if (a.tzinfo is None)!=(b.tzinfo is None):return False
        return timedelta(0)<=a-b<=timedelta(days=FRESH_DAYS)
    except ValueError:return False


def completeness(row,context):
    known={'rent':finite(row.get('rent')) and row.get('rent')>=0,
           'layout':row.get('layout') in ('studio','one_bedroom','two_bedroom','three_plus'),
           'bathrooms':finite(row.get('bathrooms')) and row.get('bathrooms')>0,
           'street_number_address':isinstance(row.get('address'),str) and bool(HOUSE_NUMBER.match(row['address'])),
           'complete_monthly_total':row.get('monthly_total_complete') is True and finite(row.get('monthly_total'))}
    if context.get('mode')=='current':known['fresh_observation']=observed_fresh(row,context)
    return {'known':sorted(k for k,v in known.items() if v),'total':len(known)}


def default_order(row,soft,target,context):
    """Per-row tier facts and the sort key derived from them (lower sorts first)."""
    failed=sum(v['state']=='failed' for v in soft.values())
    met=sum(v['state']=='satisfied' for v in soft.values())
    budget=budget_band(row,target)
    info=completeness(row,context)
    tiers={'D3_soft_goals':{'failed':failed,'satisfied':met} if soft else None,
           'D4_budget_headroom':budget,'D5_information':info}
    key=(failed,-met,budget['band'] if budget else 0,-len(info['known']),base_key(row))
    return tiers,key


def order_policy(soft,target):
    active_tiers=[];skipped={'D1_building_records':'not_implemented','D2_commute':'not_implemented'}
    if soft:active_tiers.append('D3_soft_goals')
    else:skipped['D3_soft_goals']='no_confirmed_soft_goals'
    if target:active_tiers.append('D4_budget_headroom')
    else:skipped['D4_budget_headroom']='no_budget_set'
    active_tiers.append('D5_information')
    return {**DEFAULT_ORDER_POLICY,'active_tiers':active_tiers,'skipped_tiers':skipped,'final_tiebreak':'listing_id',
            'meaning':'public fixed default order, not a suitability score; stated user precedence always comes first'}


def order_note(tiers):
    parts=[]
    soft=tiers['D3_soft_goals']
    if soft:parts.append(f"{soft['failed']} soft goal(s) missed, {soft['satisfied']} met")
    budget=tiers['D4_budget_headroom']
    if budget:parts.append({1:'more than 10% under the budget goal',2:'within 10% under the budget goal',3:'price and budget bases cannot be compared',4:'over the budget goal'}[budget['band']])
    info=tiers['D5_information']
    parts.append(f"{len(info['known'])}/{info['total']} key facts known")
    return 'Ordering basis (public default rules v1, not a fit score): '+'; '.join(parts)+'.'


def comment(row,checks,soft,context):
    met=[LABELS.get(k,k) for k,v in soft.items() if v['state']=='satisfied']
    missed=[LABELS.get(k,k) for k,v in soft.items() if v['state']=='failed']
    unknown=[LABELS.get(k,k) for k,v in soft.items() if v['state']=='unknown']
    text='Passes the hard conditions that could be checked this round. ' if checks else 'You have not set any hard listing conditions yet. '
    if met:text+='Soft goals met: '+', '.join(met)+'. '
    if missed:text+='Trade-offs: '+', '.join(missed)+' did not meet the ideal goal. '
    if unknown:text+='Still to confirm: '+', '.join(unknown)+'. '
    if context['mode']=='historical_demo':text+='This is a historical listing match demo; current availability and full fees are not verified.'
    return text


def recommend(rows,document,context,*,expected_version=None,limit=12):
    doc=RequirementDocument.model_validate(document.model_dump() if isinstance(document,RequirementDocument) else document)
    if expected_version is not None and expected_version!=doc.version:raise ValueError('stale_requirement_version')
    if context.get('mode') not in ('historical_demo','current'):raise ValueError('explicit_inventory_mode_required')
    if not context.get('market_ref') or not context.get('scenario_ref'):raise ValueError('inventory_scope_required')
    if not 1<=limit<=12:raise ValueError('limit must be 1..12')
    ids=[str(r['listing_id']) for r in rows]
    if len(ids)!=len(set(ids)):raise ValueError('duplicate_listing_id')
    if len(rows)>300:raise ValueError('MVP supports up to 300 candidates; narrow inventory explicitly, never silently truncate')
    hard={};soft={};ignored=[]
    for field,slot in doc.requirements:
        if field in CONTEXT_FIELDS:continue
        if active(slot):
            (hard if slot.kind=='hard' else soft)[field]=slot
        elif slot.status=='active':ignored.append(field)
    paths=priority_paths(doc,context,soft)
    checks={};gaps={};eligible=[];pending=[];excluded=[];near_budget=[]
    for row in rows:
        rid=str(row['listing_id']);c={k:evaluate_condition(row,k,s,doc,context) for k,s in hard.items()}
        if row.get('market_ref')!=context['market_ref'] or row.get('scenario_ref')!=context['scenario_ref']:
            c['_inventory_scope']={'state':'failed','reason':'inventory_scope_mismatch'}
        if context['mode']=='current':
            ok=row.get('current_available')
            state='failed' if ok is False or row.get('historical') is True else 'satisfied' if ok is True and row.get('availability_verified_at') else 'unknown'
            c['_availability']={'state':state,'reason':'current_availability_required'}
        states=[x['state'] for x in c.values()];checks[rid]=c
        if 'failed' in states:excluded.append(rid);continue
        elif 'unknown' in states:pending.append(rid)
        elif 'near' in states:near_budget.append(rid)
        else:eligible.append(row)
        gaps[rid]={k:evaluate_condition(row,k,s,doc,context) for k,s in soft.items()}
    target=budget_target(doc,context)
    rows_by_id={str(r['listing_id']):r for r in rows}
    order_facts={};order_keys={}
    for rid in gaps:
        order_facts[rid],order_keys[rid]=default_order(rows_by_id[rid],gaps[rid],target,context)
    byid={str(r['listing_id']):r for r in eligible};edges={i:set() for i in byid};incoming={i:0 for i in byid};reasons=[]
    ordered=sorted(byid)
    for ai,a in enumerate(ordered):
        for b in ordered[ai+1:]:
            ab=precedence(gaps[a],gaps[b],paths);ba=precedence(gaps[b],gaps[a],paths)
            if bool(ab)==bool(ba):continue
            first,second,reason=(a,b,ab) if ab else (b,a,ba)
            edges[first].add(second);incoming[second]+=1;reasons.append({'before':first,'after':second,**reason})
    remaining=set(ordered);ranked=[];issues=[]
    priority_slot=doc.requirements.priorities
    if active(priority_slot) and (not scope_matches(priority_slot,context) or any(p.higher not in soft or p.lower not in soft for p in priority_slot.value)):
        issues.append('priority_requires_active_soft_goals_in_current_scope')
    concession_slot=doc.requirements.concessions
    if active(concession_slot) and (not scope_matches(concession_slot,context) or any(c.relax_field not in soft for c in concession_slot.value)):
        issues.append('concession_requires_active_soft_target_in_current_scope')
    while remaining:
        ready=[i for i in remaining if incoming[i]==0]
        if not ready:
            issues.append('soft_preference_cycle_requires_clarification');ranked=sorted(byid,key=lambda i:order_keys[i]);break
        chosen=min(ready,key=lambda i:order_keys[i]);ranked.append(chosen);remaining.remove(chosen)
        for other in edges[chosen]:incoming[other]-=1
    if ignored:issues.append('unconfirmed_or_exploratory_conditions_not_applied')
    by_default=lambda ids:sorted(ids,key=lambda i:order_keys[i])
    return {'state_version':doc.version,'inventory_version':context.get('inventory_version'),'mode':context['mode'],
            'recommended_ids':ranked[:limit],'eligible_ids':ranked,'pending_ids':by_default(pending),'excluded_ids':sorted(excluded),
            'near_budget_ids':by_default(near_budget),'budget_tolerance':BUDGET_TOLERANCE,
            'hard_checks':checks,'soft_checks':{i:gaps[i] for i in ranked},'precedence':reasons,'issues':issues,'ignored_fields':ignored,
            'comments':{i:comment(byid[i],checks[i],gaps[i],context)+order_note(order_facts[i]) for i in ranked[:limit]},
            'default_order_policy':order_policy(soft,target),'default_order':order_facts,
            'ordering_policy':'stated soft-goal precedence first; otherwise the public default order v1 (soft goals, budget headroom, information completeness), then listing ID; not suitability',
            'priority_semantics':'priority breaks conflicting goal attainment, not an unlimited exchange rate; unknown comparisons abstain',
            'concession_policy':'largest explicit applicable allowance per target; no implicit stacking; hard caps never change'}
