"""Lossless canonical conditions; compact optional context and model feedback."""
from copy import deepcopy


ANNOTATIONS=('title','default','description')


def compact_schema(value):
    """Drop schema annotations. Keys of a `properties` map are field names, not annotations:
    a model field called `description` (e.g. CustomCondition) must survive."""
    if isinstance(value,list):return [compact_schema(item) for item in value]
    if not isinstance(value,dict):return value
    return {key:({name:compact_schema(field) for name,field in item.items()} if key=='properties' and isinstance(item,dict)
                 else compact_schema(item))
            for key,item in value.items() if key not in ANNOTATIONS}


def strict_output_schema(value):
    result=compact_schema(value)
    def visit(item):
        if isinstance(item,dict):
            if item.get('type')=='object' and 'properties' in item:
                item['required']=list(item['properties'])
                item['additionalProperties']=False
            for child in item.values():visit(child)
        elif isinstance(item,list):
            for child in item:visit(child)
    visit(result)
    return result


def compact_commute(commute):
    """The listing card always shows a trip TO the destination. Keep it distinct from return estimates."""
    result = {k: commute[k] for k in ('status', 'source', 'modes', 'verified', 'calculated_at',
              'straight_line_km', 'mode_basis', 'destination_match') if k in commute}
    scenario = commute.get('scenario') or {}
    result.update(direction='to_destination', default_time=True,
                  scenario={k: scenario[k] for k in ('kind', 'at') if k in scenario})
    return result


def pack_context(context):
    result=deepcopy(context)
    conditions=result['requirements']['requirements']
    result['requirements']['requirements']={name:{key:value for key,value in slot.items()
        if key in ('value','kind','confirmed','status','source','version','scope') and
        (key!='scope' or any(v is not None for v in value.values()))}
        for name,slot in conditions.items() if slot['status']!='unset'}
    result['requirements']['omitted_fields']='unset/unknown; omission never grants a default preference'
    result.pop('budget',None);result.pop('evidence',None)
    for item in result.get('shown_listings', {}).get('items', []):
        if item.get('commute'):
            item['commute'] = compact_commute(item['commute'])
    # The builder already keeps the last 10 and shortens long replies.
    result['recent_messages']=[{key:message[key] for key in ('role','text') if key in message}
        for message in result.get('recent_messages',[])]
    result['memories']=[{key:row[key] for key in ('scope','category','content','source','expires_at') if key in row}
                        for row in result.get('memories',[])]
    result['request_notes']=[{key:row[key] for key in ('source_ref','field','status','interpretation','question','original_text') if key in row}
                           for row in result.get('request_notes',[]) if row['status']!='context'][-16:]
    catalog=result.get('market_catalog')
    if catalog:
        result['market_catalog']=compact_catalog(catalog,result.get('latest_market_period'))
    return result


def compact_catalog(catalog, latest):
    """~180 areas: list names once per borough and only spell out layouts/periods that differ from the norm."""
    areas,boroughs={},{}
    for row in catalog['scopes']:
        areas.setdefault(row['area_id'],{})[row['layout']]=row['latest_period']
        boroughs.setdefault(row.get('borough') or 'Other',[])
    for row in catalog['scopes']:
        if row['area_id'] not in boroughs[row.get('borough') or 'Other']:
            boroughs[row.get('borough') or 'Other'].append(row['area_id'])
    counts={}
    for layouts in areas.values():
        key=tuple(sorted(layouts));counts[key]=counts.get(key,0)+1
    common=list(max(counts,key=counts.get)) if counts else []
    return {'city':catalog['city'],'areas_by_borough':{name:sorted(items) for name,items in sorted(boroughs.items())},
        'layouts':common,'layout_exceptions':{name:sorted(layouts) for name,layouts in areas.items() if sorted(layouts)!=common},
        'default_latest_period':latest,'period_overrides':{name:{layout:period for layout,period in layouts.items() if period!=latest}
            for name,layouts in areas.items() if any(period!=latest for period in layouts.values())},
        'note':('Borough names are areas too. Every area has the listed layouts unless layout_exceptions gives its own list. '
                'Explicit historical periods may have gaps. Whole-unit medians are not room prices.')}


ADVISOR_HIDDEN=frozenset({'get_requirements','propose_requirement_update','get_market_evidence_batch'})


def advisor_tools(runtime,*,check_availability=True):
    return runtime.model_tools(include_output_schema=False,exclude=ADVISOR_HIDDEN,check_availability=check_availability)


def _market(packet):
    result=deepcopy(packet)
    market=result['market']
    result['market']={key:value for key,value in market.items() if key in ('status','reason','message','query_scope','borough','layout','period','as_of','max_age_days','rows')}
    keys={'citation_id','stat_id','source_id','area_id','borough','period','layout','unit_type','metric','value','unit','currency','observed_at'}
    result['market']['rows']=[{key:value for key,value in row.items() if key in keys} for row in market.get('rows',[])]
    result['sources']=[{key:value for key,value in row.items() if key in ('id','kind','source_id','url','title','period','area_id','layout','effective_date')}
                       for row in result.get('sources',[])]
    return result


def compact_feedback(packet):
    result=deepcopy(packet)
    if result['execution_status']!='success':return result
    name,payload=result['tool_name'],result['payload']
    if name in ('get_market_evidence_batch','query_market_comparison'):
        common=[]
        for item in payload['items']:
            if item['evidence']:
                item['evidence']=_market(item['evidence'])
                common.extend(item['evidence'].pop('limitations',[]))
        payload['shared_limitations']=list(dict.fromkeys(common))
    elif name=='search_listing_pages':
        for lead in payload.get('leads',[]):
            lead['photo_count']=len(lead.pop('photos',[]))
            if lead.get('commute'):
                lead['commute'] = compact_commute(lead['commute'])
    elif name=='get_market_evidence':result['payload']=_market(payload)
    elif name=='travel_find_destination':
        result['payload'] = {'status': payload['status'], 'city': payload['city'],
            'candidate_count': len(payload['places']), 'confirmation_required': any(not p['confirmed'] for p in payload['places']),
            'already_confirmed': payload.get('endpoint') == 'confirmed_destination' or any(p['confirmed'] for p in payload['places']),
            'alternate_name_searched': payload['alternate_name_searched'], 'detail_dropped': payload.get('detail_dropped', False),'address_checked': payload['address_checked'],
            'areas_only': payload.get('areas_only', False),
            # Why a search failed decides what to tell the user (try tomorrow / temporarily unavailable /
            # still retrying in the background); a fixed code, no provider text.
            'error_code': payload.get('error_code'), 'retry_attempts': payload.get('retry_attempts', 0),
            'background_retry': payload.get('background_retry', False)}
    elif name in ('query_candidate_inventory','get_candidate_page','compare_candidates'):
        for row in payload.get('rows',[]):
            for key in ('photos','map_url','route_url'):row.pop(key,None)
    elif name=='request_recommendations':
        selected=set(payload.get('recommended_ids',[]))
        for key in ('eligible_ids','pending_ids','excluded_ids','near_budget_ids'):
            if key in payload:
                payload[key.removesuffix('_ids')+'_count']=len(payload[key])
                payload[key]=[item for item in payload[key] if item in selected]
        for key in ('hard_checks','soft_checks','comments','default_order'):
            if isinstance(payload.get(key),dict):payload[key]={key_:value for key_,value in payload[key].items() if key_ in selected}
        payload['model_projection']='ID/check lists show recommended rows only; counts cover the full host result.'
    return result
