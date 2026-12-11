"""Projection shared by the chat history, synchronous response and stream."""
from .contracts import AdvisorEvidence, AdvisorReply, AdvisorResult, AgentTask
from .feedback import with_live_place_evidence


def pick(value, fields):
    return {key:value[key] for key in fields if key in value}


def market_card(evidence):
    if evidence is None:
        return None
    market = evidence.get('market',{})
    fields = ('area_id','borough','unit_type','layout','metric','value','unit','currency','period')
    source_urls = {source['id']: source.get('url') for source in evidence.get('sources',[]) if source.get('id')}
    rows = []
    for row in market.get('rows',[]):
        fact = pick(row,fields)
        url = row.get('source_url') or source_urls.get(row.get('citation_id'))
        if url:
            fact['source_url'] = url
        rows.append(fact)
    return {'market':{'rows':rows,
                      'query_scope':pick(market.get('query_scope') or {},('area_id','unit_type'))},
            'sources':[pick(source,('url','title')) for source in evidence.get('sources',[])]}


def market_cards(payload):
    return {'items':[{'query_index':item['query_index'],'evidence':market_card(item.get('evidence'))}
                     for item in payload['items']]}


def advisor_task(task, session=None):
    if session is not None:
        task = with_live_place_evidence(task,session)
    result = task.get('result')
    view = None
    if result:
        reply = result['reply']
        evidence = []
        for packet in result['evidence']:
            payload = packet.get('payload')
            if packet['tool_name'] == 'travel_find_destination' and payload is not None:
                if payload.get('endpoint') == 'confirmed_destination':
                    continue  # The original confirmation stays in history. No second map or action.
                # background_retry: the UI hides "unavailable" when a background watch took the search over.
                fields = ('status','city','purpose','provider','places','simulated','alternate_name_searched','address_checked','areas_only','detail_dropped',
                          'background_retry','confirmed_query','previewed_refs','matched_query','match_numbers')
                payload = {key:payload[key] for key in fields if key in payload}
            elif packet['tool_name'] in ('query_market_comparison','get_market_evidence_batch') and payload is not None:
                payload = market_cards(payload)
            elif packet['tool_name'] == 'get_market_evidence' and payload is not None:
                payload = market_card(payload)
            evidence.append(AdvisorEvidence(tool_name=packet['tool_name'],result_ref=packet['result_ref'],
                                            data_mode=packet['data_mode'],payload=payload))
        view = AdvisorResult(reply=AdvisorReply(**{key:reply[key] for key in AdvisorReply.model_fields if key in reply}),
                             evidence=evidence,proposals=result['proposals'],saved_memories=result.get('saved_memories',[]),
                             saved_proposals=[item['proposal_ref'] for item in result.get('saved_requirements',[])
                                              if item.get('status') in ('applied','noop','duplicate')])
    return AgentTask(id=task['id'],kind=task.get('kind','advisor_turn'),status=task['status'],result=view).model_dump(mode='json')


def advisor_event(event):
    if event['type'] in ('tool_started','tool_finished'):
        return {'type':event['type'],'message':event['message']}
    return event


def preview_event(packet):
    """Project only the public, read-only card fields used before the answer finishes."""
    name = packet['tool_name']
    payload = packet.get('payload')
    if not payload or packet['execution_status'] != 'success':
        return None
    if name == 'travel_find_destination':
        places = [p for p in payload.get('places', []) if p.get('precise') and not p.get('simulated')]
        if len(places) == 1 and places[0].get('provider') == 'Google Maps' and not places[0].get('confirmed'):
            return {'type':'destination_preview', 'place':pick(places[0], ('ref','label','provider','input_postcode','attributions'))}
        return None
    if name in ('get_market_evidence_batch', 'query_market_comparison'):
        view = market_cards(payload)
    elif name == 'get_market_evidence':
        view = market_card(payload)
    else:
        return None
    return {'type':'market_preview', 'packet':{**pick(packet, ('tool_name','result_ref','data_mode')), 'payload':view}}
