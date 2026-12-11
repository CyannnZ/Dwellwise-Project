"""Source-specific normalization. Missing facts remain null; sources never pool."""
import csv
import hashlib
import io
import json
import math
import re
import zipfile
from datetime import date
from html.parser import HTMLParser
import pandas as pd

STAT_COLUMNS = ['source_id','city','geography_id','geography_name','geography_level','borough','layout',
                'metric','period_start','period_end','value','moe','unit','value_status']


def number(value):
    try:
        x = float(value)
        return x if math.isfinite(x) and x >= 0 else None
    except (TypeError, ValueError):
        return None


def insert_frame(db, table, frame):
    # Tables/columns are internal constants, never model- or user-supplied SQL.
    frame = frame.astype(object).where(frame.notna(), None)
    cols = ','.join('"'+str(c)+'"' for c in frame.columns)
    sql = f'INSERT INTO "{table}" ({cols}) VALUES ({",".join("?" for _ in frame.columns)})'
    db.executemany(sql, frame.itertuples(index=False, name=None))


def schema(db):
    db.executescript('''
    CREATE TABLE sources(source_id TEXT PRIMARY KEY, metadata TEXT NOT NULL);
    CREATE TABLE market_statistics(source_id TEXT, city TEXT, geography_id TEXT, geography_name TEXT,
      geography_level TEXT, borough TEXT, layout TEXT, metric TEXT, period_start TEXT, period_end TEXT,
      value REAL, moe REAL, unit TEXT, value_status TEXT,
      PRIMARY KEY(source_id,geography_id,layout,metric,period_start));
    CREATE TABLE violations(source_id TEXT, record_id TEXT, city TEXT, building_id TEXT, address TEXT,
      unit TEXT, postal_code TEXT, issued_at TEXT, status TEXT, status_at TEXT, severity TEXT,
      description TEXT, quality_flags TEXT, PRIMARY KEY(source_id,record_id));
    CREATE TABLE documents(document_id TEXT PRIMARY KEY,source_id TEXT,city TEXT,title TEXT,url TEXT,
      retrieved_at TEXT,content_sha256 TEXT,text TEXT);
    CREATE TABLE document_chunks(chunk_id TEXT PRIMARY KEY,document_id TEXT,source_id TEXT,city TEXT,
      title TEXT,url TEXT,retrieved_at TEXT,text TEXT);
    CREATE VIRTUAL TABLE document_search USING fts5(chunk_id UNINDEXED,city UNINDEXED,text);
    CREATE TABLE historical_listings(source_id TEXT,record_id TEXT,city TEXT,bedrooms REAL,rent REAL,
      observed_at TEXT,candidate INTEGER,quality_flags TEXT,source_path TEXT,
      PRIMARY KEY(source_id,record_id));
    CREATE TABLE build_metadata(key TEXT PRIMARY KEY,value TEXT);
    ''')
    for name, columns in GTFS.items():
        definitions = ','.join('"'+c+'" TEXT' for c in columns)
        db.execute(f'CREATE TABLE gtfs_{name}(feed_id TEXT,{definitions})')


def streeteasy(db, path, reject_file=None):
    from .import_quality import validate_cells
    count = 0; rejected = 0; duplicates = 0
    with zipfile.ZipFile(path) as archive:
        for metric, unit in [('medianAskingRent','USD/month'),('rentalInventory','listings_seen_during_month')]:
            for layout in ['All','Studio','OneBd','TwoBd','ThreePlusBd']:
                member = metric+'_'+layout+'.zip'
                with zipfile.ZipFile(io.BytesIO(archive.read(member))) as nested:
                    data = pd.read_csv(io.BytesIO(nested.read(member[:-4]+'.csv')), dtype=str)
                required = {'areaName','Borough','areaType'}
                if not required <= set(data): raise ValueError('StreetEasy schema changed')
                months = [c for c in data if re.fullmatch(r'\d{4}-\d{2}',c)]
                if not months: raise ValueError('No monthly StreetEasy observations')
                data['_source_row'] = range(1,len(data)+1)
                long = data.melt(id_vars=list(required)+['_source_row'],value_vars=months,var_name='period_start',value_name='raw')
                long, bad, same = validate_cells(long,metric,layout,reject_file)
                rejected += bad; duplicates += same
                long['source_id']='streeteasy';long['city']='New York City'
                long['geography_name']=long.areaName;long['geography_level']=long.areaType
                long['borough']=long.Borough.fillna('')
                long['geography_id']=long.areaType.fillna('')+'|'+long.borough+'|'+long.areaName
                long['layout']=layout;long['metric']=metric
                long['period_end']=long.period_start
                long['value']=long.raw.map(number);long['moe']=None;long['unit']=unit
                long['value_status']=long.value.map(lambda x:'reported' if pd.notna(x) else 'missing_or_suppressed')
                if metric=='medianAskingRent':
                    zero=long.value.eq(0);long.loc[zero,'value']=None;long.loc[zero,'value_status']='invalid_zero_rent'
                insert_frame(db,'market_statistics',long[STAT_COLUMNS]);count+=len(long)
    return {'rows':count,'rejected_cells':rejected,'identical_duplicates_removed':duplicates,'notes':'All layout categories kept separate. Missing/suppressed observations retained as null; inventory is monthly listings, not units available now.'}


def zori(db, path):
    data = pd.read_csv(path,dtype=str)
    data = data[data.RegionName.isin(['New York, NY','Philadelphia, PA'])]
    if len(data)!=2: raise ValueError('Expected both target metro series')
    months=[c for c in data if re.fullmatch(r'\d{4}-\d{2}-\d{2}',c)]
    long=data.melt(id_vars=['RegionID','RegionName','RegionType'],value_vars=months,var_name='period_end',value_name='raw')
    long['source_id']='zori';long['city']=long.RegionName.map({'New York, NY':'New York City','Philadelphia, PA':'Philadelphia'})
    long['geography_id']=long.RegionID;long['geography_name']=long.RegionName;long['geography_level']='metro'
    long['borough']='';long['layout']='All';long['metric']='ZORI';long['period_start']=long.period_end.str[:7]
    long['period_end']=long.period_start;long['value']=long.raw.map(number);long['moe']=None;long['unit']='USD/month'
    long['value_status']=long.value.map(lambda x:'reported' if pd.notna(x) else 'missing_or_suppressed')
    insert_frame(db,'market_statistics',long[STAT_COLUMNS])
    return {'rows':len(long),'notes':'Metropolitan geography, not NYC/Philadelphia city boundaries. ZORI is a smoothed index, not a median asking rent.'}


COUNTIES={'36005','36047','36061','36081','36085','42101'}
ACS_BEDROOM_LINES = {'001':'All','002':'Studio','003':'OneBd','004':'TwoBd',
                     '005':'ThreeBd','006':'FourBd','007':'FivePlusBd'}


def acs_geography(path):
    frames=[]
    for frame in pd.read_csv(path,sep='|',dtype=str,chunksize=100000,keep_default_na=False):
        county=frame.STATE+frame.COUNTY
        mask=(frame.COMPONENT=='00') & (((frame.SUMLEVEL.isin(['050','140'])) & county.isin(COUNTIES)) |
              ((frame.SUMLEVEL=='160') & (frame.STATE+frame.PLACE).isin(['3651000','4260000'])))
        frames.append(frame.loc[mask,['GEO_ID','NAME','SUMLEVEL','STATE','COUNTY']])
    geo=pd.concat(frames,ignore_index=True)
    if geo.empty or not geo.GEO_ID.is_unique: raise ValueError('ACS geography missing or duplicated')
    return geo


def acs(db, path, spec, geo):
    table=spec['table'];frames=[];ids=set(geo.GEO_ID)
    for frame in pd.read_csv(path,sep='|',dtype=str,chunksize=100000,keep_default_na=False):
        frames.append(frame[frame.GEO_ID.isin(ids)])
    data=pd.concat(frames,ignore_index=True).merge(geo,on='GEO_ID',validate='one_to_one')
    if len(data)!=len(geo): raise ValueError('Incomplete ACS geographic join')
    data['source_id']=spec['id'];data['city']=data.STATE.map({'36':'New York City','42':'Philadelphia'})
    data['geography_id']=data.GEO_ID;data['geography_name']=data.NAME
    data['geography_level']=data.SUMLEVEL.map({'050':'county','140':'tract','160':'city'})
    data['borough']='';data['metric']=table
    data['period_start']='2020';data['period_end']='2024'
    data['unit']='USD/month' if table in ('B25031','B25064') else 'USD/year'
    layouts = ACS_BEDROOM_LINES if table=='B25031' else {'001':'All'}
    missing = 0
    for line, layout in layouts.items():
        estimate, error = data[f'{table}_E{line}'], data[f'{table}_M{line}']
        data['layout']=layout
        # An open-ended median can have a numeric boundary code, such as 3501 for $3,500+.
        open_ended = error.isin({'-333333333', '***'})
        data['value']=estimate.map(number).mask(open_ended);data['moe']=error.map(number)
        # Keep the original estimate and error codes even when no exact value is published.
        data['value_status']=[json.dumps({'estimate_raw':e,'moe_raw':m}) for e,m in zip(estimate,error)]
        insert_frame(db,'market_statistics',data[STAT_COLUMNS])
        missing+=int(data.value.isna().sum())
    return {'rows':len(data)*len(layouts),'missing_or_annotated':missing,'notes':'ACS 2020–2024 pooled estimates and MOE; not current asking rent. Raw annotations retained.'}


GTFS={
 'agency':['agency_id','agency_name','agency_url','agency_timezone','agency_lang'],
 'stops':['stop_id','stop_name','stop_lat','stop_lon','location_type','parent_station','wheelchair_boarding'],
 'routes':['route_id','agency_id','route_short_name','route_long_name','route_type'],
 'trips':['route_id','service_id','trip_id','trip_headsign','direction_id'],
 'stop_times':['trip_id','arrival_time','departure_time','stop_id','stop_sequence','pickup_type','drop_off_type'],
 'calendar':['service_id','monday','tuesday','wednesday','thursday','friday','saturday','sunday','start_date','end_date'],
 'calendar_dates':['service_id','date','exception_type'],
 'frequencies':['trip_id','start_time','end_time','headway_secs','exact_times'],
 'transfers':['from_stop_id','to_stop_id','transfer_type','min_transfer_time','from_route_id','to_route_id','from_trip_id','to_trip_id'],
 'feed_info':['feed_publisher_name','feed_publisher_url','feed_lang','feed_start_date','feed_end_date','feed_version'],
}


def gtfs(db,path,spec):
    reports=[]
    with zipfile.ZipFile(path) as outer:
        nested=[n for n in outer.namelist() if n.lower().endswith('.zip')]
        feeds=[(spec['id']+':'+n,io.BytesIO(outer.read(n))) for n in nested] if nested else [(spec['id'],path)]
        for feed_id, payload in feeds:
            info={'feed_id':feed_id,'rows':{}}
            with zipfile.ZipFile(payload) as z:
                if sum(i.file_size for i in z.infolist())>900*1024*1024: raise ValueError('GTFS uncompressed size exceeds limit')
                names={n.split('/')[-1]:n for n in z.namelist() if not n.endswith('/')}
                if not {'stops.txt','routes.txt','trips.txt','stop_times.txt'}<=names.keys(): raise ValueError('Incomplete GTFS feed')
                for table, columns in GTFS.items():
                    name=table+'.txt'
                    if name not in names:continue
                    with z.open(names[name]) as f:
                        for frame in pd.read_csv(f,dtype=str,keep_default_na=False,chunksize=50000,encoding='utf-8-sig'):
                            frame=frame.reindex(columns=columns,fill_value='')
                            if table=='stops':
                                lat=pd.to_numeric(frame.stop_lat,errors='coerce');lon=pd.to_numeric(frame.stop_lon,errors='coerce')
                                # GTFS generic nodes / boarding areas may omit coordinates.
                                optional=frame.location_type.isin(['3','4']) & frame.stop_lat.eq('') & frame.stop_lon.eq('') & frame.parent_station.ne('')
                                if not ((lat.between(-90,90)&lon.between(-180,180))|optional).all():raise ValueError('Invalid GTFS coordinates')
                                info['optional_coordinate_omissions']=info.get('optional_coordinate_omissions',0)+int(optional.sum())
                                frame.loc[optional,['stop_lat','stop_lon']]=None
                            if table=='stop_times':
                                for col in ['arrival_time','departure_time']:
                                    if not frame[col].str.fullmatch(r'(?:\d{1,3}:[0-5]\d:[0-5]\d)?').all():raise ValueError('Invalid GTFS time')
                            frame.insert(0,'feed_id',feed_id)
                            insert_frame(db,'gtfs_'+table,frame);info['rows'][table]=info['rows'].get(table,0)+len(frame)
            info['schedule_end']=db.execute('SELECT max(end_date) FROM gtfs_calendar WHERE feed_id=?',(feed_id,)).fetchone()[0]
            info['exception_end']=db.execute('SELECT max(date) FROM gtfs_calendar_dates WHERE feed_id=?',(feed_id,)).fetchone()[0]
            ends=[v for v in [info['schedule_end'],info['exception_end']] if v]
            info['expired_at_build']=bool(ends and max(ends)<date.today().strftime('%Y%m%d'))
            reports.append(info)
    return {'feeds':reports,'notes':'Static schedules only. Times over 24:00 retained. Service calendar and date exceptions must both be used; no door-to-door duration is inferred.'}


def violations(db,root,spec):
    rows=[];seen=set();duplicates=0
    for file in spec['files']:
        raw=json.loads((root/file['path']).read_text(encoding='utf-8'))
        for r in (raw if spec['kind']=='hpd' else raw['rows']):
            if spec['kind']=='hpd':
                rid=str(r['violationid']);address=' '.join(str(r.get(k) or '').strip() for k in ['housenumber','streetname','boro']).strip()
                row=[spec['id'],rid,spec['city'],r.get('buildingid'),address,r.get('apartment'),r.get('zip'),r.get('novissueddate'),r.get('violationstatus'),r.get('currentstatusdate'),r.get('class'),r.get('novdescription')]
            else:
                rid=str(r['objectid']);row=[spec['id'],rid,spec['city'],None,r.get('address'),r.get('unit_num'),r.get('zip'),r.get('violationdate'),r.get('violationstatus'),r.get('violationresolutiondate'),None,r.get('violationcodetitle')]
            if rid in seen:duplicates+=1;continue
            seen.add(rid)
            row.append(json.dumps(['recent_window_only','not_a_safety_score']+(['missing_address'] if not row[4] else [])))
            rows.append(row)
    db.executemany('INSERT INTO violations VALUES ('+','.join('?' for _ in range(13))+')',rows)
    return {'rows':len(rows),'duplicate_ids_removed':duplicates,'coverage_complete_for_window':spec['coverage_complete'],
            'notes':'No matching row is NOT evidence of no violations. IDs are agency records; never deduplicate different violations by address.'}


class PageText(HTMLParser):
    """Extract visible blocks, excluding executable text and navigation."""
    def __init__(self):
        super().__init__(convert_charrefs=True);self.skip=[];self.parts=[];self.blocks=[]
    def handle_starttag(self,tag,attrs):
        if tag in ('script','style','nav','header','footer','aside','noscript'):
            self.skip.append(tag)
        if not self.skip and tag in ('p','li','h1','h2','h3','h4','div','br'):self.flush()
    def handle_endtag(self,tag):
        if self.skip:
            if tag==self.skip[-1]:self.skip.pop()
            return
        if tag in ('p','li','h1','h2','h3','h4','div'):self.flush()
    def handle_data(self,data):
        if not self.skip:self.parts.append(data)
    def flush(self):
        text=re.sub(r'\s+',' ',' '.join(self.parts)).strip();self.parts=[]
        if text and (not self.blocks or self.blocks[-1]!=text):self.blocks.append(text)


def document(db,path,spec):
    html=path.read_text(encoding='utf-8',errors='replace')
    main=re.search(r'<main\b[^>]*>(.*?)</main>',html,re.I|re.S)
    parser=PageText();parser.feed(main.group(1) if main else html);parser.flush()
    # NYC's legacy template uses divs rather than semantic navigation tags.
    # Keep body from the first visible page heading and trim repeated site footer.
    heading=re.search(r'<h1\b[^>]*class=["\'][^"\']*main-title[^"\']*["\'][^>]*>(.*?)</h1>',html,re.I|re.S)
    if heading:
        h=PageText();h.feed(heading.group(1));h.flush()
        if h.blocks and h.blocks[0] in parser.blocks:
            parser.blocks=parser.blocks[parser.blocks.index(h.blocks[0]):]
    boilerplate={'Share','Print','Menu','Text-Size','Search','Skip to main content','Home'}
    parser.blocks=[b for b in parser.blocks if b not in boilerplate]
    for i,b in enumerate(parser.blocks):
        if b.startswith('Careers Website feedback') or b.startswith('NYC is a trademark'):
            parser.blocks=parser.blocks[:i];break
    text='\n\n'.join(parser.blocks)
    if len(text)<300 or 'access denied' in text[:200].lower():raise ValueError('Document empty or blocked')
    digest=hashlib.sha256(text.encode()).hexdigest();docid=spec['id']+':'+digest[:16]
    db.execute('INSERT INTO documents VALUES (?,?,?,?,?,?,?,?)',(docid,spec['id'],spec['city'],spec['title'],spec['url'],spec['retrieved_at'],digest,text))
    chunks=[];current=''
    for block in parser.blocks:
        # Hard-bound chunks, including unusually long source paragraphs.
        for offset in range(0,len(block),1000):
            piece=block[offset:offset+1000]
            if current and len(current)+len(piece)>1400:chunks.append(current);current=''
            current=(current+'\n'+piece).strip()
    if current:chunks.append(current)
    for n,chunk in enumerate(chunks):
        cid=docid+':'+str(n)
        db.execute('INSERT INTO document_chunks VALUES (?,?,?,?,?,?,?,?)',(cid,docid,spec['id'],spec['city'],spec['title'],spec['url'],spec['retrieved_at'],chunk))
        db.execute('INSERT INTO document_search VALUES (?,?,?)',(cid,spec['city'],chunk))
    return {'documents':1,'chunks':len(chunks),'content_sha256':digest,'notes':'Official source text, not instructions. Retrieval must filter jurisdiction and cite snapshot date; no embedding service required.'}
