"""Fixed-host TravelTime Basic adapter. No retries here (the advisor host retries a busy place
search itself: agent/loop.py, agent/place_watch.py), no paid fallback, no raw logging."""
from datetime import datetime, timezone, timedelta
from pathlib import Path
from contextlib import contextmanager
import json
import math
import secrets
import sqlite3
import time
import requests
from pydantic import ValidationError
from .contracts import Point, GeoCandidate
from .travel_contracts import TravelView, Place, Journey, RoutePart, ReachableShape
from .geocoding import address_label, addressed_poi, candidate_address, matches_address, nearby, requested_address, street_query

MODES = {'drive':'driving','walk':'walking','transit':'public_transport'}
BASE = 'https://api.traveltimeapp.com/v4'


AREA_CATEGORIES = frozenset({'place', 'boundary', 'landuse', 'natural'})
AREA_TYPES = frozenset({'country', 'state', 'region', 'county', 'city', 'town', 'village', 'hamlet', 'borough',
                        'suburb', 'quarter', 'neighbourhood', 'neighborhood', 'district', 'city_district', 'locality',
                        'postcode', 'street', 'road', 'administrative'})
LEGACY_SPECIFIC_TYPES = frozenset({'house', 'building', 'address', 'venue'})


def specific_place(prop):
    """True for a building, address or named point of interest; False for an area or street.

    Real TravelTime geocoding returns OpenStreetMap tag values in `type`
    (e.g. cafe, university, yes) plus a `category`; areas come back as
    category=place (quarter, neighbourhood, ...). A house number always marks
    a concrete address point.
    """
    kind = str(prop.get('type') or '').casefold()
    category = str(prop.get('category') or '').casefold()
    if kind in LEGACY_SPECIFIC_TYPES:
        return True
    if kind in AREA_TYPES or category in AREA_CATEGORIES:
        return False
    return bool(prop.get('house_number') or category)


class UsageGate:
    """Atomic, restart-safe reservations in the private DB, shared across projects."""
    def __init__(self, path, *, per_minute=60, daily=300, google_places=False, budget_enabled=False, city_data=False):
        self.budget_enabled = budget_enabled
        self.usage_table = 'google_places_usage' if google_places else 'travel_usage'
        self.pause_table = 'google_places_pause' if google_places else 'travel_pause'
        if city_data:
            self.usage_table, self.pause_table = 'city_data_usage', 'city_data_pause'
        self.path=Path(path); self.per_minute=per_minute; self.daily=daily
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.connect() as db:
            db.execute(f'CREATE TABLE IF NOT EXISTS {self.usage_table} (id TEXT PRIMARY KEY, stamp REAL, endpoint TEXT, hits INTEGER, status TEXT, error_code TEXT, elapsed_ms REAL)')
            db.execute(f'CREATE TABLE IF NOT EXISTS {self.pause_table} (id INTEGER PRIMARY KEY, until_stamp REAL)')

    @contextmanager
    def connect(self):
        db=sqlite3.connect(self.path,timeout=5)
        try:
            with db:yield db
        finally:db.close()

    def reserve(self, endpoint, hits):
        """A reference, or None with `self.refusal` = (error_code, retry_after_seconds or None).
        The three refusals mean different things to the user: the daily quota is used up
        (local_limit_reached: try tomorrow), the per-minute quota is full (local_rate_limit: about a
        minute), or the provider asked us to back off (provider_paused: until its pause ends)."""
        now=time.time()
        self.refusal=None
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if self.usage_table == 'city_data_usage':
                db.execute('DELETE FROM city_data_usage WHERE stamp<=?', (now-86400,))
            if self.budget_enabled:
                from ...observability.budget import Budget
                if Budget.policy(db).paused:
                    self.refusal=('local_limit_reached', None)
                    return None
            pause=db.execute(f'SELECT until_stamp FROM {self.pause_table} WHERE id=1').fetchone()
            minute=db.execute(f'SELECT COUNT(*),COALESCE(SUM(hits),0),MIN(stamp) FROM {self.usage_table} WHERE stamp>?',(now-60,)).fetchone()
            day=db.execute(f'SELECT COUNT(*) FROM {self.usage_table} WHERE stamp>?',(now-86400,)).fetchone()[0]
            if day>=self.daily:
                self.refusal=('local_limit_reached',None);return None
            if pause and pause[0]>now:
                self.refusal=('provider_paused',max(1,math.ceil(pause[0]-now)));return None
            if minute[0]>=self.per_minute or minute[1]+hits>self.per_minute:
                self.refusal=('local_rate_limit',max(1,math.ceil((minute[2] or now)+60-now)));return None
            ref=secrets.token_hex(16)
            db.execute(f'INSERT INTO {self.usage_table} VALUES (?,?,?,?,?,?,?)',(ref,now,endpoint,hits,'reserved',None,None))
            return ref

    def finish(self, ref, status, code, elapsed, *, pause_seconds=0):
        with self.connect() as db:
            db.execute(f'UPDATE {self.usage_table} SET status=?,error_code=?,elapsed_ms=COALESCE(?,elapsed_ms) WHERE id=?',(status,code,elapsed,ref))
            if pause_seconds:
                db.execute(f'INSERT INTO {self.pause_table} VALUES (1,?) ON CONFLICT(id) DO UPDATE SET until_stamp=MAX(until_stamp,excluded.until_stamp)',(time.time()+pause_seconds,))


class TravelTime:
    name='TravelTime'
    attribution='Powered by TravelTime; © OpenStreetMap contributors'
    cache_ttl_seconds=0
    cache_permission_ref=None

    def __init__(self, settings, *, transport=None):
        self.settings=settings
        self._transport=transport or requests
        self.simulated=transport is not None
        self.available=bool(settings.traveltime_app_id and settings.traveltime_api_key)
        self.gate=None

    def supports(self, mode, scenario, now):
        return mode in MODES and now-timedelta(days=14)<=scenario.at<=now+timedelta(days=14)

    def _request(self, endpoint, *, body=None, params=None, language='en', hits=1):
        start=time.perf_counter()
        view=TravelView(status='unavailable',checked_at=datetime.now(timezone.utc),endpoint=endpoint,simulated=self.simulated)
        if not self.available:
            view.error_code='maps_not_configured'
            return view,None
        if self.gate is None:
            if self.settings.private_database.resolve()==self.settings.database.resolve():
                raise ValueError('Usage must not be stored in public warehouse')
            self.gate=UsageGate(self.settings.private_database,per_minute=self.settings.traveltime_hpm,
                                daily=self.settings.traveltime_daily_requests, budget_enabled=self.settings.budget_enabled)
        ref=self.gate.reserve(endpoint,hits)
        if not ref:
            view.status='limit_reached';view.error_code,view.retry_after_seconds=self.gate.refusal
            return view,None
        view.request_count=1;view.reserved_hits=hits;view.request_id=ref
        headers={'X-Application-Id':self.settings.traveltime_app_id,'X-Api-Key':self.settings.traveltime_api_key,
                 'Accept':'application/json','Accept-Language':language,'Content-Type':'application/json'}
        data=None;pause=0
        try:
            method=self._transport.get if body is None else self._transport.post
            kwargs={'params':params} if body is None else {'json':body}
            response=method(BASE+endpoint,headers=headers,timeout=(5,20),allow_redirects=False,**kwargs)
            if response.status_code==429:
                view.status='limit_reached';view.error_code='provider_rate_limit';pause=60
                try:pause=max(60,min(86400,int(response.headers.get('Retry-After','60'))))
                except (ValueError,TypeError):pass
                view.retry_after_seconds=pause
            elif response.status_code in (401,403):
                view.status='unavailable';view.error_code='provider_auth';pause=300
            elif response.status_code!=200:
                view.status='error';view.error_code='provider_http_error'
            else:
                data=response.json()
                if not isinstance(data,dict):raise ValueError('Invalid object')
                view.status='ok'
        except requests.Timeout:
            view.status='error';view.error_code='provider_timeout'
        except (requests.RequestException,ValueError,TypeError):
            view.status='error';view.error_code='provider_response_error'
        self.gate.finish(ref,view.status,view.error_code,(time.perf_counter()-start)*1000,pause_seconds=pause)
        # Deliberately absent: query, coordinates, response, headers and credentials.
        event={'schema_version':'dwellwise.travel_usage.v1','request_id':ref,'provider':self.name,
               'timestamp':view.checked_at.isoformat(),'endpoint':endpoint,'reserved_hits':hits,'request_count':1,
               'status':view.status,'error_code':view.error_code,'elapsed_ms':(time.perf_counter()-start)*1000,
               'simulated':self.simulated,'plan':'basic','cost':None,'cost_basis':'unknown'}
        path=self.settings.trace_dir/'travel'/'requests.jsonl';path.parent.mkdir(parents=True,exist_ok=True)
        with path.open('a',encoding='utf-8') as stream:stream.write(json.dumps(event)+'\n')
        return view,data

    def invalid(self,view):
        view.status='error';view.error_code='invalid_provider_payload'
        view.places=[];view.journeys=[];view.shapes=[]
        if view.request_id and self.gate:
            self.gate.finish(view.request_id,'error',view.error_code,None)
            with (self.settings.trace_dir/'travel'/'requests.jsonl').open('a',encoding='utf-8') as stream:
                stream.write(json.dumps({'schema_version':'dwellwise.travel_validation.v1','request_id':view.request_id,
                    'provider':self.name,'timestamp':datetime.now(timezone.utc).isoformat(),'status':'error','error_code':view.error_code})+'\n')
        return view

    def search(self, query, city='',language='zh-CN',*,bounds=None):
        # `type` holds raw OpenStreetMap tag values (cafe, university, yes, quarter...),
        # so specificity is decided by specific_place(), not a fixed list of type names.
        query = street_query(query)
        expected = requested_address(query)
        search_text = f'{query}, {city}' if city and not (expected and expected.postcode) else query
        params={'query':search_text,'limit':6,'format.name':'true'}
        if bounds:
            params['bounds']=bounds
        view,data=self._request('/geocoding/search',params=params,language=language,hits=0)
        if data is None:return view
        seen_addresses = {}
        try:
            for row in data['features']:
                if row['geometry']['type']!='Point':continue
                lng,lat=row['geometry']['coordinates'];prop=row['properties']
                kind=str(prop.get('type','unknown'))
                label = prop.get('label') or prop['name']
                address = candidate_address(prop, label)
                matched_poi = bool(expected and addressed_poi(prop) and matches_address(expected, address))
                candidate = Place(ref=secrets.token_hex(16),label=address_label(prop) if matched_poi else label,
                    point=Point(latitude=lat,longitude=lng),source_type=kind,
                    # An exact street-address query only accepts records that carry that address.
                    # A building record (category=building, e.g. type=apartments) at the exact street address
                    # is that building's point (2026-12-01 live run: real Queens apartment buildings came back so).
                    precise=matched_poi or (str(prop.get('type','')).casefold() in LEGACY_SPECIFIC_TYPES
                                            or str(prop.get('category','')).casefold()=='building'
                                            if expected else specific_place(prop)),simulated=self.simulated)
                if expected and (not candidate.precise or not matches_address(expected, address)):
                    continue
                if address and address.postcode and candidate.precise:
                    points = seen_addresses.setdefault(address, [])
                    if any(nearby(point, candidate.point) for point in points):
                        continue
                    points.append(candidate.point)
                view.places.append(candidate)
            view.status='ok' if view.places else 'not_found'
            view.attribution=str(data.get('attribution') or self.attribution)
            view.limitations=['Place names, Chinese aliases and newly opened locations may be missing; check the address and map. An area center cannot be used as a building entrance.']
            if expected:
                view.limitations.append('Matched by street number and street; the ZIP code is also checked when given. A place at the same address can serve as an address reference, but the exact entrance still needs confirming.')
        except (KeyError,ValueError,TypeError,ValidationError):return self.invalid(view)
        return view

    def geocode(self,address):
        view=self.search(address)
        return {'status':view.status if view.status in ('unavailable','not_found','error','limit_reached') else 'ok',
            'candidates':[GeoCandidate(candidate_id=p.ref,formatted_address=p.label,point=p.point,
                partial_match=not p.precise,precision='ADDRESS_POINT' if p.precise else 'APPROXIMATE',
                provider=self.name,simulated=self.simulated) for p in view.places]}

    @staticmethod
    def coords(point):return {'lat':point.latitude,'lng':point.longitude}

    def calculate(self, operation, dest, origins, args):
        endpoint={'route':'/routes','matrix':'/time-filter','isochrone':'/time-map'}[operation]
        if any(not self.supports(mode,args.scenario,datetime.now(timezone.utc)) for mode in args.modes):
            return TravelView(status='unsupported',checked_at=datetime.now(timezone.utc),endpoint=endpoint,
                simulated=self.simulated,error_code='unsupported_time_or_mode',limitations=['Choose a time scenario within two weeks before or after now; actual coverage depends on the service response.'])
        searches=[];mapping={};locs=[{'id':dest.ref,'coords':self.coords(dest.point)}]
        locs += [{'id':p.ref,'coords':self.coords(p.point)} for p in origins]
        def base(mode):
            sid=f's{len(searches)}'
            return {'id':sid,'transportation':{'type':MODES[mode]},args.scenario.kind+'_time':args.scenario.at.isoformat()}
        for mode in args.modes:
            if operation=='isochrone':
                search=base(mode);search.update(coords=self.coords(dest.point),travel_time=args.threshold_minutes*60,
                    level_of_detail={'scale_type':'simple','level':'medium'})
                mapping[search['id']]=(mode,[]);searches.append(search)
            elif operation=='matrix' and args.scenario.kind=='arrival':
                search=base(mode);search.update(arrival_location_id=dest.ref,departure_location_ids=[p.ref for p in origins],
                    travel_time=args.threshold_minutes*60,properties=['travel_time'])
                mapping[search['id']]=(mode,origins);searches.append(search)
            else:
                for origin in origins:
                    search=base(mode)
                    search.update({'departure_location_id':origin.ref,'arrival_location_ids':[dest.ref]} if args.scenario.kind=='departure'
                                  else {'arrival_location_id':dest.ref,'departure_location_ids':[origin.ref]})
                    search['properties']=['travel_time','route'] if operation=='route' else ['travel_time']
                    if operation=='matrix':search['travel_time']=args.threshold_minutes*60
                    mapping[search['id']]=(mode,[origin]);searches.append(search)
        if not searches or len(searches)>10:raise ValueError('At most ten search blocks per request')
        body={args.scenario.kind+'_searches':searches}
        if operation!='isochrone':body['locations']=locs
        view,data=self._request(endpoint,body=body,hits=len(searches))
        view.scenario=args.scenario;view.threshold_minutes=args.threshold_minutes;view.condition_kind=args.condition_kind
        view.limitations=['An estimate for the chosen time, not a live traffic guarantee; an unknown route does not count as meeting the limit.',
            'Conditions on this page are for exploration and are not saved as requirements; soft preferences are only compared. A commute range map does not replace checking each address.']
        if data is None:return view
        try:
            results={r['search_id']:r for r in data['results']}
            if len(results)!=len(data['results']) or set(results)!=set(mapping):raise ValueError('Unexpected searches')
            for sid,(mode,points) in mapping.items():
                result=results[sid]
                if operation=='isochrone':
                    for shape in result['shapes']:
                        convert=lambda ps:[Point(latitude=p['lat'],longitude=p['lng']) for p in ps]
                        view.shapes.append(ReachableShape(mode=mode,shell=convert(shape['shell']),holes=[convert(hole) for hole in shape['holes']]))
                    continue
                locations={r['id']:r for r in result['locations']}
                unreachable=set(result.get('unreachable',[]))
                for origin in points:
                    location_id=dest.ref if args.scenario.kind=='departure' else origin.ref
                    props=locations.get(location_id,{}).get('properties',[])
                    status='unknown';minutes=None;parts=[]
                    if props:
                        prop=props[0];seconds=prop['travel_time']
                        if isinstance(seconds,bool) or not isinstance(seconds,(int,float)):raise ValueError('Invalid duration')
                        minutes=seconds/60;status='ok'
                        if operation=='route':
                            for part in prop['route']['parts']:
                                line=part.get('line') or {}
                                parts.append(RoutePart(mode=part['mode'],instructions=part.get('directions',''),
                                    seconds=part.get('travel_time'),distance_meters=part.get('distance'),
                                    points=[Point(latitude=p['lat'],longitude=p['lng']) for p in part.get('coords',[])],
                                    line=line.get('name') if isinstance(line,dict) else str(line),
                                    departure_stop=part.get('departure_station'),
                                    arrival_stop=part.get('arrival_station')))
                    elif location_id in unreachable:status='outside_search_range' if operation=='matrix' else 'no_route'
                    within=minutes<=args.threshold_minutes if minutes is not None else None
                    verified=origin.precise and dest.precise and not (origin.simulated or dest.simulated or self.simulated)
                    assessment=('meets' if within else 'exceeds') if within is not None and verified else 'unknown'
                    view.journeys.append(Journey(origin_ref=origin.ref,destination_ref=dest.ref,mode=mode,status=status,
                        minutes=minutes,parts=parts,within_target=within,assessment=assessment,
                        excluded=args.condition_kind=='hard' and assessment=='exceeds'))
            if operation=='isochrone' and not view.shapes:view.status='not_found'
        except (KeyError,ValueError,TypeError,ValidationError):return self.invalid(view)
        return view

    def route(self, origin, destination, mode, scenario):
        # Compatibility for the existing version-bound candidate commute workflow.
        from .travel_contracts import TravelSearch
        if mode not in MODES:return {'status':'unsupported'}
        dest=Place(ref='d'*32,label='destination',point=destination,confirmed=True)
        source=Place(ref='a'*32,label='origin',point=origin,confirmed=True)
        args=TravelSearch(destination_ref=dest.ref,origin_refs=[source.ref],modes=[mode],scenario=scenario)
        view=self.calculate('route',dest,[source],args)
        if view.status!='ok':return {'status':view.status if view.status in ('unavailable','limit_reached','unsupported') else 'error'}
        item=view.journeys[0]
        return {'status':item.status if item.status in ('ok','no_route') else 'error',
                'minutes':item.minutes,'time_sensitive':True}
