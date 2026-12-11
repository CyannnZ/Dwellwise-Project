"""Small on-demand NYC Open Data aggregates. No raw complaint or permit records are stored."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import json
import time

import requests

from ..market.contracts import Point
from ..market.traveltime import UsageGate
from .lead_commute import straight_line_km

DATASETS = {'roads': 'inkn-q76z', 'permits': 'rbx6-tga4', 'noise': 'erm2-nwe9'}
RADIUS = 200
MAX_BYTES = 64000


def queries(point, today, hours):
    lat, lon = point.latitude, point.longitude
    day = today.isoformat()
    since = (today - timedelta(days=90)).isoformat()
    window = ''
    if hours:
        start, end = hours
        op = 'and' if start < end else 'or'
        window = f' AND (date_extract_hh(created_date)>={start} {op} date_extract_hh(created_date)<{end})'
    return {
        'noise': {'$select': 'complaint_type,count(*) as n', '$group': 'complaint_type',
                  '$where': f"within_circle(location,{lat:.6f},{lon:.6f},{RADIUS}) AND complaint_type like 'Noise%' "
                            f"AND created_date >= '{since}T00:00:00' AND created_date < '{day}T00:00:00'"+window},
        'roads': {'$select': 'full_street_name,max(number_travel_lanes) as lanes',
                  '$where': f'within_circle(the_geom,{lat:.6f},{lon:.6f},{RADIUS}) AND number_travel_lanes >= 3',
                  '$group': 'full_street_name', '$order': 'lanes DESC', '$limit': 6},
        'permits': {'$select': 'bin,work_type,latitude,longitude', '$limit': 201,
                    '$where': f'latitude between {lat-.00185:.6f} and {lat+.00185:.6f} AND '
                              f'longitude between {lon-.00245:.6f} and {lon+.00245:.6f} AND '
                              f"permit_status='Permit Issued' AND issued_date <= '{day}T23:59:59' "
                              f"AND expired_date >= '{day}T00:00:00'"},
    }


def summarize(kind, rows, point):
    if kind == 'noise':
        counts = Counter({str(r['complaint_type'])[:64]: int(r['n']) for r in rows})
        return {'reports': sum(counts.values()), 'top_categories': dict(counts.most_common(3))}
    if kind == 'roads':
        return {'segments_with_3plus_lanes': [{'street': str(r['full_street_name'])[:70], 'lanes': int(r['lanes'])}
                                             for r in rows[:4]]}
    if len(rows) > 200:
        return {'status': 'too_many_to_verify'}
    nearby = [r for r in rows if 1000 * straight_line_km(point, Point(
        latitude=float(r['latitude']), longitude=float(r['longitude']))) <= RADIUS]
    types = Counter(str(r['work_type'])[:60] for r in nearby)
    return {'issued_unexpired_permits': len(nearby), 'buildings': len({r['bin'] for r in nearby}),
            'top_work_types': dict(types.most_common(4))}


def environment(settings, point, now, hours):
    if settings.private_database.resolve() == settings.database.resolve():
        raise ValueError('Private quota database required')
    gate = UsageGate(settings.private_database, per_minute=36, daily=600, city_data=True,
                     budget_enabled=settings.budget_enabled)

    def fetch(item):
        kind, params = item
        source = DATASETS[kind]
        ref = gate.reserve(source, 1)
        if not ref:
            return kind, {'status': 'limit_reached'}
        started = time.monotonic()
        result = {'status': 'unavailable'}
        pause = 0
        try:
            with requests.get(f'https://data.cityofnewyork.us/resource/{source}.json', params=params,
                              timeout=(3, 8), allow_redirects=False, stream=True) as response:
                if response.status_code == 429:
                    pause = 60
                    result = {'status': 'limit_reached'}
                elif response.status_code == 200:
                    body = bytearray()
                    for chunk in response.iter_content(8192):
                        body.extend(chunk)
                        if len(body) > MAX_BYTES:
                            raise ValueError('Response too large')
                    rows = json.loads(body)
                    if not isinstance(rows, list):
                        raise ValueError('Invalid rows')
                    result = {'status': 'ok', **summarize(kind, rows, point)}
        except (requests.RequestException, ValueError, TypeError, KeyError, OverflowError):
            pass
        finally:
            gate.finish(ref, result['status'], None if result['status']=='ok' else result['status'],
                        (time.monotonic()-started)*1000, pause_seconds=pause)
        return kind, result

    with ThreadPoolExecutor(max_workers=3) as pool:
        signals = dict(pool.map(fetch, queries(point, now.date(), hours).items()))
    return {'radius_m': RADIUS, 'days_before_today': 90, 'report_hours_local': hours or 'all day',
            'source': 'NYC Open Data', 'datasets': DATASETS, **signals}
