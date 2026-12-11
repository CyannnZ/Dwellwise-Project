"""Atomic offline rebuild. A failed build leaves the previous database intact."""
import gzip
import json
import os
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import pandas as pd
from . import clean
from .fetch import sha, verify_inputs, write_json

ROOT=Path(__file__).resolve().parents[1]
DATABASE=ROOT/'data/warehouse/dwellwise.sqlite3'


def create_listing_table(db):
    from .listings import COLUMNS, NUMERIC
    fields=','.join('"'+c+'" '+('REAL' if c in NUMERIC else 'INTEGER' if c=='historical' else 'TEXT') for c in COLUMNS)
    db.execute('CREATE TABLE listings ('+fields+')')


def import_legacy(db,root,report):
    from .listings import COLUMNS
    seed=root/'data/seeds/manhattan_advertising_20261104.json.gz'
    seed_manifest=json.loads((seed.parent/'manifest.json').read_text(encoding='utf-8'))
    if sha(seed)!=seed_manifest['sha256']:raise ValueError('Legacy seed hash mismatch')
    with gzip.open(seed,'rt',encoding='utf-8') as f: payload=json.load(f)
    rows=payload['rows']
    if len({r['listing_id'] for r in rows})!=len(rows):raise ValueError('Duplicate seed IDs')
    create_listing_table(db)
    db.executemany('INSERT INTO listings VALUES ('+','.join('?' for _ in COLUMNS)+')', [tuple(r.get(c) for c in COLUMNS) for r in rows])
    report['legacy_sample']={'rows':len(rows),'sha256':sha(seed),'limitations':payload['limitations']}


def import_historical(db,root,report):
    base=root/'research/data_cleaning_v1/output/data'
    # Read already-audited compressed canonical sources. No raw data is silently re-cleaned.
    inputs=[('renthop_train',base/'renthop_train_clean.csv.gz'),('renthop_test',base/'renthop_test_clean.csv.gz'),('uci',base/'uci_national_clean.csv.gz')]
    report['historical']={}
    manifest=json.loads((root/'research/data_cleaning_v1/storage_manifest.json').read_text(encoding='utf-8'))
    hashes={x['stored_path']:x['stored_sha256'] for x in manifest['gzip_files']}
    for source,path in inputs:
        relative=path.relative_to(root).as_posix()
        digest=sha(path)
        if hashes.get(relative)!=digest:raise ValueError('Historical data hash mismatch: '+relative)
        count=0
        for df in pd.read_csv(path,low_memory=False,chunksize=20000):
            frame=pd.DataFrame({'record_id':df.record_id})
            frame['source_id']=source
            frame['city']='New York City' if source.startswith('renthop') else df['city']
            frame['bedrooms']=pd.to_numeric(df['bedrooms'],errors='coerce')
            frame['rent']=pd.to_numeric(df['price'] if source.startswith('renthop') else df['monthly_rent_usd'],errors='coerce')
            frame['observed_at']=df['created'] if source.startswith('renthop') else df['source_date_utc']
            frame['candidate']=df['geo_training_candidate' if source.startswith('renthop') else 'structured_candidate'].astype(int)
            frame['quality_flags']=df['quality_flags'];frame['source_path']=relative
            clean.insert_frame(db,'historical_listings',frame);count+=len(frame)
        report['historical'][source]={'rows':count,'sha256':digest,'source_path':relative}


def validate(db):
    issues=[]
    if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':issues.append('SQLite integrity check failed')
    for name,id in [('stops','stop_id'),('routes','route_id'),('trips','trip_id'),('calendar','service_id')]:
        count=db.execute(f'SELECT count(*) FROM (SELECT feed_id,{id} FROM gtfs_{name} GROUP BY feed_id,{id} HAVING count(*)>1)').fetchone()[0]
        if count:issues.append(f'Duplicate GTFS {name}: {count}')
    # Calendar exceptions are allowed without a weekly calendar.
    for left,key,right,rkey in [('trips','route_id','routes','route_id'),('stop_times','stop_id','stops','stop_id'),('stop_times','trip_id','trips','trip_id')]:
        count=db.execute(f'SELECT count(*) FROM gtfs_{left} a LEFT JOIN gtfs_{right} b ON a.feed_id=b.feed_id AND a.{key}=b.{rkey} WHERE b.{rkey} IS NULL').fetchone()[0]
        if count:issues.append(f'Orphan GTFS {left}.{key}: {count}')
    count=db.execute('''SELECT count(*) FROM gtfs_stops s LEFT JOIN gtfs_stops p
        ON s.feed_id=p.feed_id AND s.parent_station=p.stop_id
        WHERE s.parent_station IS NOT NULL AND s.parent_station<>'' AND p.stop_id IS NULL''').fetchone()[0]
    if count:issues.append(f'Orphan GTFS parent stations: {count}')
    count=db.execute('''SELECT count(*) FROM gtfs_trips t WHERE NOT EXISTS
        (SELECT 1 FROM gtfs_calendar c WHERE c.feed_id=t.feed_id AND c.service_id=t.service_id)
        AND NOT EXISTS (SELECT 1 FROM gtfs_calendar_dates c WHERE c.feed_id=t.feed_id AND c.service_id=t.service_id)''').fetchone()[0]
    if count:issues.append(f'GTFS trips without service calendar: {count}')
    if issues:raise ValueError('; '.join(issues))
    return {'sqlite_integrity':'ok','gtfs_ids_unique':True,'gtfs_foreign_keys_valid':True}


def rebuild(root=ROOT, target=None, fetch_missing=False, *, include_history=True):
    root=Path(root).resolve();target=Path(target) if target else root/'data/warehouse/dwellwise.sqlite3'
    lock=json.loads((root/'data/sources.lock.json').read_text(encoding='utf-8'))
    verify_inputs(root,lock,fetch_missing=fetch_missing)
    from .revisions import archive_lock, populate_revision_index
    lock_revision=archive_lock(root)
    reject_dir=root/'data/rejections'/lock_revision
    reject_dir.mkdir(parents=True,exist_ok=True)
    reject_file=reject_dir/(datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f')+'.jsonl')
    reject_file.touch(exist_ok=False)
    target.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(prefix='build-',suffix='.sqlite3',dir=target.parent);os.close(fd);tmp=Path(name)
    report={'schema_version':1,'built_at':datetime.now(timezone.utc).isoformat(),'sources':{},'unavailable':[]}
    try:
        with closing(sqlite3.connect(tmp)) as db:
            db.execute('PRAGMA journal_mode=DELETE');clean.schema(db)
            populate_revision_index(db,root)
            if include_history:
                import_legacy(db,root,report)
                import_historical(db,root,report)
            else:
                # Railway serves live searches without redistributing research samples.
                create_listing_table(db)
                report['historical'] = {}
                report['legacy_sample'] = {'rows': 0, 'status': 'excluded_from_hosted_build'}
            geo_spec=next((s for s in lock['sources'] if s['id']=='acs_geography' and s['files']),None)
            geo=clean.acs_geography(root/geo_spec['files'][0]['path']) if geo_spec else None
            for spec in lock['sources']:
                print('Cleaning '+spec['id'],flush=True)
                db.execute('INSERT INTO sources VALUES (?,?)',(spec['id'],json.dumps(spec,ensure_ascii=False)))
                if not spec['files']:
                    report['unavailable'].append(spec['id']);continue
                path=root/spec['files'][0]['path'];kind=spec['kind']
                if kind=='streeteasy':result=clean.streeteasy(db,path,reject_file)
                elif kind=='zori':result=clean.zori(db,path)
                elif kind=='acs_geo':result={'geographies':len(geo)}
                elif kind=='acs':
                    if geo is None:raise ValueError('ACS geography dependency unavailable')
                    result=clean.acs(db,path,spec,geo)
                elif kind=='gtfs':result=clean.gtfs(db,path,spec)
                elif kind in ('hpd','li'):result=clean.violations(db,root,spec)
                elif kind=='document':result=clean.document(db,path,spec)
                else:raise ValueError('Unknown source kind')
                report['sources'][spec['id']]=dict(result,status=spec['status'],retrieved_at=spec['retrieved_at'],scope=spec['scope'])
            db.executescript('''
              CREATE INDEX statistics_query ON market_statistics(city,metric,layout,geography_name,period_start);
              CREATE INDEX violations_address ON violations(city,address);
              CREATE INDEX historical_city ON historical_listings(city,source_id);
              CREATE UNIQUE INDEX gtfs_stop_id ON gtfs_stops(feed_id,stop_id);
              CREATE UNIQUE INDEX gtfs_trip_id ON gtfs_trips(feed_id,trip_id);
              CREATE UNIQUE INDEX gtfs_route_id ON gtfs_routes(feed_id,route_id);
              CREATE INDEX gtfs_stop_times_stop ON gtfs_stop_times(feed_id,stop_id);
              CREATE INDEX gtfs_stop_times_trip ON gtfs_stop_times(feed_id,trip_id);
            ''')
            report['rejection_file']=str(reject_file.relative_to(root)).replace('\\','/')
            report['checks']=validate(db)
            report['table_counts']={r[0]:db.execute('SELECT count(*) FROM "'+r[0]+'"').fetchone()[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'document_search%' ORDER BY name").fetchall()}
            report['table_counts']['build_metadata']=1
            report['lock_sha256']=sha(root/'data/sources.lock.json')
            db.execute('INSERT INTO build_metadata VALUES (?,?)',('report',json.dumps(report,ensure_ascii=False)))
            db.commit()
        os.replace(tmp,target)
        report_path=root/'data/data_quality_report.json' if target.resolve()==(root/'data/warehouse/dwellwise.sqlite3').resolve() else target.with_suffix('.report.json')
        write_json(report_path,report)
        return report
    finally:
        if tmp.exists():tmp.unlink()
