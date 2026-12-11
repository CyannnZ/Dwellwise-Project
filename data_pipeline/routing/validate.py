"""Explicit bounded local R5 experiment. Not imported by FastAPI or the agent.

Use the isolated requirements-routing environment. No provider calls/fallbacks.
"""
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

from .acquire import ROOT, DATA, CACHE
from .policy import active_services, classify
from data_pipeline.tracing import TraceSession, digest


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False), encoding='utf-8')


def worker(output):
    # Explicit local JAR: missing dependencies must fail, never auto-download.
    jar = CACHE / 'r5.jar'
    if digest(jar) != 'd50be106cadd7b636cfc0e209052767d7df570629f79fdf98ecd5cf5d2d89be7':
        raise ValueError('r5_checksum_mismatch')
    java = next((CACHE/'java').glob('*/bin/java.exe'))
    os.environ['JAVA_HOME'] = str(java.parent.parent)
    os.environ['JAVA_TOOL_OPTIONS'] = '-XX:ActiveProcessorCount=2 -Djava.util.concurrent.ForkJoinPool.common.parallelism=2'
    # Scope cache/config redirection to this child process only.
    os.environ['LOCALAPPDATA'] = str(CACHE/'runtime')
    os.environ['APPDATA'] = str(CACHE/'config')
    (CACHE/'tmp').mkdir(parents=True, exist_ok=True)
    sys.argv.extend(['--max-memory=3G', '--r5-classpath='+str(jar),
                     '--temporary-directory='+str(CACHE/'tmp')])
    import geopandas as gpd
    import pandas as pd
    from shapely.geometry import Point, box
    import r5py
    from r5py.r5.base_travel_time_matrix import BaseTravelTimeMatrix
    BaseTravelTimeMatrix.NUM_THREADS = 2
    fixture = json.loads((ROOT/'evals/local_routing/nyc.json').read_text())
    departure = datetime.fromisoformat(fixture['departure'])
    feeds = [DATA/name for name in ('subway.gtfs.zip','manhattan_bus.gtfs.zip')]
    if any(not feed.exists() or not active_services(feed, departure) for feed in feeds):
        raise ValueError('missing_or_inactive_gtfs')
    sources = json.loads((DATA/'sources.json').read_text())
    if any(digest(feed) != sources[feed.name]['sha256'] for feed in feeds):
        raise ValueError('gtfs_checksum_mismatch')
    trace = TraceSession(output/'trace.jsonl')
    trace.versions['routing'] = {'r5py':'1.1.7','r5':'7.5.1-r5py',
                                'feed_sha256':{f.name:sources[f.name]['sha256'] for f in feeds}}
    timings = {}

    def step(name, fn):
        print(name, 'started', flush=True)
        start = time.monotonic()
        try:
            result = fn()
        except Exception:
            trace.record_tool(tool_name=name, audience='developer', execution_status='error',
                              business_status='unknown', state_version=0, data_mode='synthetic_fixture',
                              error_code='local_routing_failed', elapsed_ms=(time.monotonic()-start)*1000,
                              boundary_sha256=digest(Path(__file__)))
            raise
        timings[name] = round(time.monotonic()-start, 3)
        trace.record_tool(tool_name=name, audience='developer', execution_status='success',
                          business_status='computed', state_version=0, data_mode='synthetic_fixture',
                          error_code=None, elapsed_ms=timings[name]*1000, boundary_sha256=digest(Path(__file__)))
        print(name, timings[name], 'seconds', flush=True)
        return result

    network = step('build_network', lambda: r5py.TransportNetwork(DATA/'newyork.roads.osm.pbf', feeds))
    def points(rows):
        return gpd.GeoDataFrame({'id':[r['id'] for r in rows]},
                               geometry=[Point(r['lon'],r['lat']) for r in rows], crs=4326)
    origins = points(fixture['origins'])
    destinations = points([fixture['destination']])
    common = dict(departure=departure, departure_time_window=timedelta(minutes=fixture['window_minutes']),
                  max_time=timedelta(minutes=120))
    modes = {'walk':[r5py.TransportMode.WALK], 'car':[r5py.TransportMode.CAR],
             'transit':[r5py.TransportMode.WALK, r5py.TransportMode.TRANSIT]}
    matrices = {}
    routes = {}
    for mode, transport in modes.items():
        options = dict(common, transport_modes=transport)
        matrix = step('matrix_'+mode, lambda: r5py.TravelTimeMatrix(network, origins=origins,
                      destinations=destinations, **options))
        records = []
        for _, row in matrix.iterrows():
            minutes = None if pd.isna(row.travel_time) else float(row.travel_time)
            records.append(dict(origin_id=row.from_id, minutes=minutes,
                                **classify(minutes, fixture['limit_minutes'])))
        matrices[mode] = records
        write_json(output/'matrix.json', matrices)
        # One public OD per mode; detailed routing is not run for every grid point.
        details = step('segments_'+mode, lambda: r5py.DetailedItineraries(network,
                       origins=origins.iloc[[2]], destinations=destinations, **options))
        for col in details.columns:
            if col != 'geometry':
                details[col] = details[col].map(lambda v: None if pd.isna(v) else str(v))
        (output/f'route_{mode}.geojson').write_text(details.to_json(), encoding='utf-8')
        routes[mode] = {'segments':len(details), 'options':details.option.nunique()}

    bounds = fixture['grid']['bounds']
    extent = gpd.GeoSeries([box(*bounds)], crs=4326).to_crs(32618).total_bounds
    spacing = fixture['grid']['spacing_m']
    grid_points, cells = [], []
    for x in range(int(extent[0]), int(extent[2]), spacing):
        for y in range(int(extent[1]), int(extent[3]), spacing):
            grid_points.append(Point(x+spacing/2,y+spacing/2))
            cells.append(box(x,y,x+spacing,y+spacing))
    grid = gpd.GeoDataFrame({'id':[f'grid_{i}' for i in range(len(cells))]}, geometry=grid_points, crs=32618).to_crs(4326)
    if len(grid) > 256:
        raise ValueError('grid_limit')
    inbound = step('inbound_grid', lambda: r5py.TravelTimeMatrix(network, origins=grid,
                   destinations=destinations, **dict(common, transport_modes=modes['transit'])))
    grid = grid.merge(inbound[['from_id','travel_time']], left_on='id', right_on='from_id', how='left')
    grid['status'] = grid.travel_time.map(lambda v: classify(v, fixture['limit_minutes'])['status'])
    (output/'inbound_points.geojson').write_text(grid.to_json(), encoding='utf-8')
    # Cell union is an indicative sampling surface, not a guarantee for every address.
    selected = [cell for cell, val in zip(cells,grid.travel_time) if pd.notna(val) and val <= fixture['limit_minutes']]
    surface = gpd.GeoDataFrame({'kind':['approximate_inbound_cells']*len(selected)}, geometry=selected, crs=32618).to_crs(4326)
    (output/'inbound_cells.geojson').write_text(surface.to_json(), encoding='utf-8')
    write_json(output/'result.json', {'status':'completed', 'r5py_version':r5py.__version__,
        'r5_version':'7.5.1-r5py', 'departure':fixture['departure'], 'timezone':fixture['timezone'],
        'data_mode':'synthetic_fixture', 'sources':sources, 'active_feeds':[f.name for f in feeds],
        'roads_sha256':digest(DATA/'newyork.roads.osm.pbf'), 'timings_seconds':timings,
        'matrices':matrices, 'routes':routes, 'grid_points':len(grid), 'within_limit_cells':len(selected),
        'grid_spacing_m':spacing, 'api_calls':0, 'model_calls':0, 'external_routing_cost_usd':0,
        'limitations':['schedule_based_not_realtime','inbound_grid_approximation','no_arrive_by',
                       'no_live_traffic','no_geocoding','no_real_listings','subway_and_manhattan_bus_only']})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--worker', type=Path)
    args = parser.parse_args()
    if args.worker:
        worker(args.worker)
        return
    import psutil
    available = psutil.virtual_memory().available
    if available < 5 * 1024**3:
        raise SystemExit('At least 5 GiB available memory required; no process started.')
    output = ROOT/'runs/local_routing'/uuid.uuid4().hex
    output.mkdir(parents=True)
    print('Output:', output, flush=True)
    start = time.monotonic()
    peak = 0
    reason = None
    with (output/'worker.log').open('w', encoding='utf-8') as log:
        process = subprocess.Popen([sys.executable,'-u','-m',__spec__.name,'--worker',str(output)],
                                   stdout=log, stderr=subprocess.STDOUT, cwd=ROOT)
        child = psutil.Process(process.pid)
        while process.poll() is None:
            try:
                processes = [child] + child.children(recursive=True)
                peak = max(peak,sum(p.memory_info().rss for p in processes if p.is_running()))
            except psutil.NoSuchProcess:
                break
            if time.monotonic()-start > 900:
                reason = 'time_limit'
            elif psutil.virtual_memory().available < 1024**3:
                reason = 'system_memory_limit'
            elif peak > 5*1024**3:
                reason = 'process_memory_limit'
            if reason:
                for descendant in reversed(child.children(recursive=True)):
                    descendant.kill()
                process.kill()
                break
            time.sleep(1)
        code = process.wait()
    write_json(output/'resources.json', {'exit_code':code, 'error':reason,
        'initial_available_gib':round(available/1024**3,3), 'peak_rss_gib':round(peak/1024**3,3),
        'wall_seconds':round(time.monotonic()-start,3), 'heap_limit_gib':3,
        'time_limit_seconds':900, 'created_at':datetime.now(timezone.utc).isoformat()})
    print((output/'worker.log').read_text(encoding='utf-8')[-8000:], flush=True)
    print('Exit:',code,'reason:',reason,'peak GiB:',round(peak/1024**3,3),flush=True)
    raise SystemExit(0 if code == 0 and not reason else 1)


if __name__ == '__main__':
    main()
