"""Destination confirmation and bounded routing after spatial/attribute narrowing."""
import hashlib
import json
from functools import wraps
from threading import RLock
from collections import defaultdict
from datetime import datetime, timezone
from pydantic import ValidationError
from .contracts import ConfirmedDestination, DestinationResolution, EngineeringConfig, GeoCandidate, RouteResult
from .providers import GoogleMaps


def destination_key(doc):
    slot=doc.requirements.destination
    return hashlib.sha256(slot.value.model_dump_json().encode()).hexdigest() if slot.value else None


def scope_matches(slot, market_ref=None, scenario_ref=None):
    scope=slot.scope
    return (scope.market_ref is None or (market_ref is not None and scope.market_ref.casefold()==market_ref.casefold())) and (scope.scenario_ref is None or scope.scenario_ref==scenario_ref)


def permitted_modes(doc, allowed_modes=None, *, market_ref=None, scenario_ref=None):
    """Car ownership is deliberately not consulted."""
    from ..requirements.state import accepted_modes
    slot=doc.requirements.commute_mode
    modes=accepted_modes(slot.value) if slot.status=='active' else []
    if modes and slot.confirmed and slot.kind in ('hard','soft') and scope_matches(slot,market_ref,scenario_ref):
        return modes
    if not allowed_modes:
        return []
    if any(mode not in ('transit','walk','bicycle','drive') for mode in allowed_modes):
        raise ValueError('Unknown travel mode')
    return list(dict.fromkeys(allowed_modes))


def serialized(method):
    @wraps(method)
    def invoke(self,*args,**kwargs):
        with self._lock:
            return method(self,*args,**kwargs)
    return invoke


class CommuteTools:
    """One instance per user session; cumulative limits include failed requests.

    Memory caches are enabled only by a provider with explicit permission metadata.
    Google defaults to no cache. This class never writes API content to disk.
    """
    def __init__(self, provider=None, config=None):
        self.provider=provider if provider is not None else GoogleMaps(None)
        self.config=config or EngineeringConfig()
        self.geocode_calls=0
        self.route_calls=0
        self._cache={}
        self._lock=RLock()

    @serialized
    def resolve_destination(self, doc, *, now=None):
        now=now or datetime.now(timezone.utc)
        slot=doc.requirements.destination
        base=dict(destination_version=slot.version,destination_key=destination_key(doc),checked_at=now)
        if not (slot.status=='active' and slot.confirmed and slot.kind in ('soft','hard')):
            return DestinationResolution(status='needs_input',**base)
        if not self.provider.available:
            return DestinationResolution(status='unavailable',**base,warnings=['Geocoding is not configured; no location was guessed.'])
        if self.geocode_calls>=self.config.max_geocode_calls:
            return DestinationResolution(status='limit_reached',**base)
        self.geocode_calls+=1
        try:
            result=self.provider.geocode(slot.value.address)
        except Exception:
            result={'status':'error','candidates':[]}
        try:
            candidates=[GeoCandidate.model_validate(c) for c in result.get('candidates',[])]
            for candidate in candidates:
                candidate.simulated=bool(candidate.simulated or getattr(self.provider,'simulated',True))
        except ValidationError:
            return DestinationResolution(status='error',**base)
        if result['status']!='ok':
            return DestinationResolution(status=result['status'],**base)
        ambiguous=len(candidates)!=1 or any(c.partial_match or c.precision not in ('ROOFTOP','USER_VERIFIED') for c in candidates)
        return DestinationResolution(status='ambiguous' if ambiguous else 'needs_confirmation',candidates=candidates,**base,
            warnings=['Candidate choice requires explicit confirmation; partial/approximate geometry remains labelled.'] if ambiguous else [])

    @staticmethod
    def confirm_destination(doc, resolution, candidate_id, *, user_confirmed, acknowledge_ambiguity=False, now=None):
        if not user_confirmed or resolution.status not in ('ambiguous','needs_confirmation'):
            raise ValueError('An explicit user choice of an available candidate is required')
        if destination_key(doc)!=resolution.destination_key or doc.requirements.destination.version!=resolution.destination_version:
            raise ValueError('Destination changed; geocode and confirm again')
        if resolution.status=='ambiguous' and not acknowledge_ambiguity:
            raise ValueError('Ambiguity must be acknowledged, not silently discarded')
        choices=[c for c in resolution.candidates if c.candidate_id==candidate_id]
        if len(choices)!=1:
            raise ValueError('Candidate ID must identify one returned candidate')
        return ConfirmedDestination(candidate=choices[0],destination_key=resolution.destination_key,
            destination_version=resolution.destination_version,confirmed_at=now or datetime.now(timezone.utc),
            ambiguity_acknowledged=acknowledge_ambiguity)

    @serialized
    def query_commutes(self, query_result, doc, destination, scenario, *, allowed_modes=None, now=None):
        now=now or datetime.now(timezone.utc)
        if destination.destination_key!=destination_key(doc) or destination.destination_version!=doc.requirements.destination.version:
            raise ValueError('Stale destination confirmation')
        if query_result['query'].center != destination.candidate.point:
            raise ValueError('Spatial prefilter must be centered on the confirmed destination')
        query=query_result['query']
        if not scope_matches(doc.requirements.destination,query.market,query.scenario_ref):
            raise ValueError('Destination scope does not match the query')
        modes=permitted_modes(doc,allowed_modes,market_ref=query.market,scenario_ref=query.scenario_ref)
        if not modes:
            return {'status':'needs_mode_choice','routes':[],'query_id':query_result['query_id'],
                    'request_count':0,'session_request_count':self.route_calls,'modes':[]}
        # Round robin across bedroom groups avoids routing only one layout first.
        streams=defaultdict(list)
        for r in query_result['rows']:
            streams[r.bedrooms].append(r)
        selected=[]
        keys=sorted(streams,key=str)
        while len(selected)<self.config.max_route_candidates and any(streams.values()):
            for key in keys:
                if streams[key] and len(selected)<self.config.max_route_candidates:
                    selected.append(streams[key].pop(0))
        selected_ids={r.record_id for r in selected}
        routes=[];before=self.route_calls
        # Alternate modes per origin, never consume the whole allowance on one mode.
        ordered=selected+[r for r in query_result['rows'] if r.record_id not in selected_ids]
        for r in ordered:
            for mode in modes:
                precise=not destination.candidate.partial_match and destination.candidate.precision in ('ROOFTOP','USER_VERIFIED')
                base=dict(record_id=r.record_id,origin=r.point,destination_key=destination.destination_key,
                    destination_version=destination.destination_version,destination_point=destination.candidate.point,
                    mode=mode,scenario=scenario,computed_at=now,provider=self.provider.name,
                    simulated=bool(getattr(self.provider,'simulated',True) or destination.candidate.simulated or r.simulated),
                    origin_verified=r.coordinate_verified,destination_precise=precise,historical_listing=r.historical,
                    cache_policy='disabled',attribution=self.provider.attribution)
                status=None
                if r.record_id not in selected_ids:
                    status='not_selected'
                elif r.point is None:
                    status='unknown_origin'
                elif not self.provider.supports(mode,scenario,now):
                    status='unsupported'
                elif not self.provider.available:
                    status='unavailable'
                key=hashlib.sha256(json.dumps({**base,'computed_at':None,'cache_policy':None},sort_keys=True,default=lambda x:x.model_dump(mode='json') if hasattr(x,'model_dump') else x.isoformat()).encode()).hexdigest()
                ttl=getattr(self.provider,'cache_ttl_seconds',0)
                permission=getattr(self.provider,'cache_permission_ref',None)
                if not status and ttl>0 and permission and key in self._cache:
                    cached=self._cache[key]
                    if 0<=(now-cached.computed_at).total_seconds()<=ttl:
                        routes.append(cached.model_copy(deep=True));continue
                if not status and self.route_calls>=self.config.max_route_calls:
                    status='limit_reached'
                if status:
                    routes.append(RouteResult(status=status,**base));continue
                self.route_calls+=1
                try:
                    result=self.provider.route(r.point,destination.candidate.point,mode,scenario)
                    if ttl>0 and permission:
                        base['cache_policy']=f'memory_only:{ttl}s;permission={permission}'
                    response=RouteResult(**base,**result)
                except Exception:
                    response=RouteResult(status='error',**base)
                if response.status=='ok' and ttl>0 and permission:
                    self._cache[key]=response.model_copy(deep=True)
                routes.append(response)
        return {'status':'complete','routes':routes,'query_id':query_result['query_id'],
                'request_count':self.route_calls-before,'session_request_count':self.route_calls,
                'modes':modes,'scenario':scenario.model_dump(mode='json'),
                'candidate_count':len(selected),'eligible_count':len(query_result['rows']),
                'note':'Current scenario estimates only, never historical-period commute. Not-selected/failed routes have null minutes.'}
