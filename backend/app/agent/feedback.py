"""Explicit model feedback projection. Full domain tool results stay registered."""
from copy import deepcopy
from ..tools.travel import live_place


def project_packet(packet):
    result=deepcopy(packet)
    if result['execution_status']=='success' and result['tool_name']=='query_candidate_inventory':
        payload=result['payload']
        count=len(payload['rows'])
        payload['rows']=payload['rows'][:8]
        payload['model_page']={'returned':len(payload['rows']),'total':count,
            'next_offset':8 if count>8 else None,
            'selection_method':'existing_query_order_not_personal_ranking',
            'next_tool':'get_candidate_page'}
        payload['overview']={key:value for key,value in payload['overview'].items() if key in (
            'title','mode','as_of','sources','matched_before_limit','returned_records','truncated',
            'rent_statistics','availability','limits','scope_note','selection_method')}
        payload['recommendation']=None
        payload['recommendation_notice']='Call request_recommendations for host-evaluated recommendations; this page is not a ranking.'
        result['limitations'].append('Model receives the first page only; use get_candidate_page to inspect more rows. Full results stay in the host registry.')
    return result


def place_record(places):
    # Keep only user-supplied search text and stable identifiers. No provider label,
    # coordinates, static map or reusable confirmation token in this record.
    if not places or not places[0] or not places[0]._user_query:
        return {}
    return {'matched_query': places[0]._user_query,
            'matched_ids': [p._provider_place_id if p and p.provider == 'Google Maps' and not p.simulated
                            else None for p in places]}


def storable_evidence(packet, session=None):
    if packet['tool_name'] == 'compare_homes':
        # Preserve the answer and its sources without caching a Google POI response.
        result = deepcopy(packet)
        for row in result['payload']['homes']:
            stop = row.pop('grocery', None)
            if stop:
                row['grocery_check'] = {'status': stop['status'], 'source': 'Google Maps'}
        return result
    if packet['tool_name'] != 'travel_find_destination':
        return packet
    payload = packet['payload']
    return {**packet, 'payload': {
        **{key: value for key, value in payload.items() if key != 'places'},
        'place_refs': [place['ref'] for place in payload['places']],
        **(place_record([live_place(session, p['ref']) for p in payload['places']]) if session else {}),
    }}


def with_live_place_evidence(task, session):
    result = task.get('result')
    if not result or task['project_id'] != session.project_id:
        return task
    packets = result.get('evidence', [])
    if not any(packet['tool_name'] == 'travel_find_destination' for packet in packets):
        return task
    with session.lock:
        evidence = []
        for packet in packets:
            if packet['tool_name'] != 'travel_find_destination':
                evidence.append(packet)
                continue
            payload = packet['payload']
            places = [live_place(session, ref) for ref in payload.get('place_refs', [])]
            # Once live candidates expire, link only the user's own current destination to its
            # original confirmation turn. Never store a Google response or revive a place reference.
            saved = {}
            # Only a live hint. Do not persist a map or replay a one-shot preview after reload.
            requested = [place.ref for place in places if place is not None and place._map_requested]
            if requested:
                saved['previewed_refs'] = requested
            if not any(places) and payload.get('matched_query'):
                saved['match_numbers'] = [i for i, value in enumerate(payload.get('matched_ids', []), 1) if value]
            if not any(places) and payload.get('provider') == 'Google Maps':
                slot = session.document.requirements.destination
                event = next((e for e in reversed(session.document.history) if 'destination' in e.fields), None)
                if (slot.status == 'active' and slot.confirmed and slot.value and event
                        and event.request_id.startswith('advisor-place:')
                        and event.request_id.rsplit(':', 1)[-1] in payload.get('place_refs', [])):
                    saved['confirmed_query'] = slot.value.address
                    chosen = payload['place_refs'].index(event.request_id.rsplit(':', 1)[-1]) + 1
                    saved['match_numbers'] = [chosen] if chosen in saved.get('match_numbers', []) else []
            evidence.append({**packet, 'payload': {
                **saved,
                **{key: value for key, value in payload.items() if key not in ('place_refs','matched_ids')},
                'places': [place.model_dump(mode='json') for place in places if place is not None],
            }})
        return {**task, 'result': {**result, 'evidence': evidence}}
