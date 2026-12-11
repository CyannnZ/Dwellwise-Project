"""Provider availability and the legacy injected-transport fixture adapter.

Live relay lookups use GooglePlaces; the legacy adapter has no default transport.
"""
import os
import math
from datetime import datetime, timezone, timedelta
from pathlib import Path
import requests
from dotenv import dotenv_values
from .contracts import GeoCandidate, Point


def configuration(root=None):
    root = Path(root) if root else Path(__file__).resolve().parents[4]
    path = root/'.env'
    local = dotenv_values(path) if path.exists() else {}
    def get(key):
        return os.environ.get(key,local.get(key))
    return {'relay_configured':bool(get('GOOGLE_MAPS_PROXY_KEY')), 'inventory_path':get('DWELLWISE_INVENTORY_PATH')}


def availability(root=None):
    config = configuration(root)
    path = config['inventory_path']
    return {'google_maps_configured':config['relay_configured'],
            'authorized_inventory_path_configured':bool(path),
            'inventory_file_exists':bool(path and Path(path).is_file()),
            'credentials_verified':False, 'external_calls_made':False}


class GoogleMaps:
    name = 'Google Maps'
    cache_ttl_seconds = 0
    cache_permission_ref = None
    attribution = 'Google Maps attribution required; map display must use a Google Map'

    def __init__(self, api_key=None, *, transport=None):
        self._key = api_key
        self._transport = transport
        self.simulated = transport is not None
        self.available = bool(api_key and transport is not None)  # Legacy fixture adapter only.

    def geocode(self, address):
        if not self.available:
            return {'status':'unavailable','candidates':[]}
        try:
            response = self._transport.get('https://maps.googleapis.com/maps/api/geocode/json',
                params={'address':address,'key':self._key},timeout=10)
            response.raise_for_status()
            body = response.json()
            if body.get('status')=='ZERO_RESULTS':
                return {'status':'not_found','candidates':[]}
            if body.get('status')!='OK':
                return {'status':'error','candidates':[]}
            candidates = []
            for raw in body.get('results',[]):
                geometry=raw['geometry'];position=geometry['location']
                candidates.append(GeoCandidate(candidate_id=raw['place_id'],formatted_address=raw['formatted_address'],
                    point=Point(latitude=position['lat'],longitude=position['lng']),
                    partial_match=bool(raw.get('partial_match',False)),precision=geometry.get('location_type','UNKNOWN'),
                    provider=self.name,simulated=self.simulated))
            return {'status':'ok' if candidates else 'not_found','candidates':candidates}
        except (requests.RequestException, ValueError, KeyError, TypeError):
            return {'status':'error','candidates':[]}

    def supports(self, mode, scenario, now):
        if scenario.kind=='arrival' and mode!='transit':
            return False  # API ignores arrivalTime outside transit; never silently ignore it.
        if mode=='transit':
            return now-timedelta(days=7)<=scenario.at<=now+timedelta(days=100)
        return scenario.at>=now

    def route(self, origin, destination, mode, scenario):
        if not self.available:
            return {'status':'unavailable'}
        if not self.supports(mode,scenario,datetime.now(timezone.utc)):
            return {'status':'unsupported'}
        def waypoint(p):
            return {'location':{'latLng':{'latitude':p.latitude,'longitude':p.longitude}}}
        body = {'origin':waypoint(origin),'destination':waypoint(destination),
                'travelMode':{'transit':'TRANSIT','walk':'WALK','bicycle':'BICYCLE','drive':'DRIVE'}[mode],
                'arrivalTime' if scenario.kind=='arrival' else 'departureTime':scenario.at.isoformat()}
        if mode=='drive':
            body['routingPreference']='TRAFFIC_AWARE'
        try:
            response=self._transport.post('https://routes.googleapis.com/directions/v2:computeRoutes',
                headers={'X-Goog-Api-Key':self._key,'X-Goog-FieldMask':'routes.duration,routes.distanceMeters'},
                json=body,timeout=15)
            response.raise_for_status()
            routes=response.json().get('routes',[])
            if not routes:
                return {'status':'no_route'}
            route=routes[0]
            duration=route['duration']
            if not isinstance(duration,str) or not duration.endswith('s'):
                return {'status':'error'}
            minutes=float(duration[:-1])/60
            distance=route.get('distanceMeters')
            if not math.isfinite(minutes) or minutes<0 or (distance is not None and (not isinstance(distance,(int,float)) or not math.isfinite(distance) or distance<0)):
                return {'status':'error'}
            return {'status':'ok','minutes':minutes,'distance_meters':distance,
                    'time_sensitive':mode in ('transit','drive')}
        except (requests.RequestException, ValueError, KeyError, TypeError):
            return {'status':'error'}
