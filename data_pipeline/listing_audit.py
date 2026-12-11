"""Read-only Queens audit for historical asking rent per bedroom."""

import argparse
from collections import Counter, defaultdict
import csv
from datetime import date, timedelta
import gzip
import hashlib
import json
from math import floor, isfinite
from pathlib import Path
import re
from statistics import mean, median
from time import perf_counter

from research.data_cleaning_v1.clean_data import text_flags

from .fetch import sha, verify_inputs, write_json
from .store import DataStore, ROOT
from .tracing import TraceSession


AREAS = {
    'QN0101': 'Astoria', 'QN0102': 'Astoria', 'QN0103': 'Astoria', 'QN0104': 'Astoria',
    'QN0105': 'Long Island City', 'QN0201': 'Long Island City', 'QN0202': 'Sunnyside',
}
INPUTS = {
    'renthop_train_clean.csv.gz': 'RentHop 2016', 'renthop_test_clean.csv.gz': 'RentHop 2016',
    'uci_national_clean.csv.gz': 'UCI 2018–2019',
}
WHOLE_UNIT = re.compile(
    r'\b(?:entire|whole)\s+(?:apartment|house|unit|home)\b|'
    r'\b(?:\d+|one|two|three|four|five|six|seven|eight|studio)\s*[- ]?\s*'
    r'(?:(?:bed(?:room)?s?|br)\s+)?(?:\w+[- ]+){0,3}(?:apartment|duplex|townhouse|rental unit)\b|'
    r'\bthis\s+(?:\w+[- ]+){0,3}(?:apartment|duplex|townhouse|rental unit)\b', re.I,
)
UNIT_SUFFIX = re.compile(r'(?:\s*(?:#|\bAPT\.?\s+|\bUNIT\s+))([A-Z0-9][A-Z0-9-]*)$', re.I)
HOUSE_NUMBER = re.compile(r'^\d+(?:-\d+)?[A-Z]?\s+\S')
ROOM_AD = re.compile(r'\b(?:one|a|1|private|spare|single|individual)\s+(?:bed)?room\s+(?:for rent|available|for sublet)\b|'
                     r'\b(?:rent(?:ing)?|sublet(?:ting)?)\s+(?:out\s+)?(?:a|one|1|the)\s+(?:bed)?room\b', re.I)
SHORT_PERIOD_PRICE = re.compile(r'\$\s*[\d,.]+\s*(?:/|per\s+|a\s+)(?:night|day|week)\b', re.I)
UNUSABLE = {'multi_layout', 'rent_range', 'room_or_shared', 'bedroom_conflict', 'bathroom_conflict',
            'rent_text_conflict', 'net_or_concession', 'invalid_numeric', 'unusual_numeric', 'id_conflict',
            'floorplan_record', 'coordinate_collision', 'non_monthly_or_non_usd', 'non_residential_category'}
SUFFIXES = {'STREET':'ST', 'AVENUE':'AVE', 'ROAD':'RD', 'DRIVE':'DR', 'PLACE':'PL',
            'BOULEVARD':'BLVD', 'COURT':'CT', 'NORTH':'N', 'EAST':'E', 'SOUTH':'S', 'WEST':'W'}
GRID = 1000
DEFAULT_GEOGRAPHY = ROOT/'data/research_sources/queens_listing_audit_geography.json'


def verified_file(root, entry):
    path = (root/entry['path']).resolve()
    if not path.is_relative_to(root.resolve()) or sha(path) != entry['sha256']:
        raise ValueError('Audit input does not match its pinned hash')
    return path


def inside_ring(x, y, ring):
    return sum((y1 > y) != (y2 > y) and x < (x2-x1)*(y-y1)/(y2-y1)+x1
               for (x1, y1), (x2, y2) in zip(ring, ring[1:])) % 2 == 1


def block_index(features, tracts):
    index = defaultdict(list)
    for feature in features:
        block = feature['properties']['geoid']
        if len(block) != 15 or block[:11] not in tracts:
            raise ValueError('Unexpected census block')
        geom = feature['geometry']
        polygons = [geom['coordinates']] if geom['type'] == 'Polygon' else geom['coordinates']
        for polygon in polygons:
            outer = polygon[0]
            west, east = min(p[0] for p in outer), max(p[0] for p in outer)
            south, north = min(p[1] for p in outer), max(p[1] for p in outer)
            for x in range(floor(west*GRID), floor(east*GRID)+1):
                for y in range(floor(south*GRID), floor(north*GRID)+1):
                    index[x,y].append((block, polygon))
    return index


def locate(x, y, index):
    matches = {block for block, (outer, *holes) in index.get((floor(x*GRID), floor(y*GRID)), [])
               if inside_ring(x, y, outer) and not any(inside_ring(x, y, ring) for ring in holes)}
    return matches.pop() if len(matches) == 1 else None


def number(value):
    try:
        numeric = float(value)
    except (ValueError, TypeError):
        return None
    return numeric if isfinite(numeric) else None


def layout_label(bedrooms, bathrooms):
    if bedrooms is None:
        return 'NA'
    if bedrooms == 0:
        bath = f'{bathrooms:g}' if bathrooms is not None else 'NA'
        return f'Studio / {bath} bath'
    if bathrooms is None:
        return f'{bedrooms:g} bed / bath NA'
    return f'{bedrooms:g}B{bathrooms:g}B'


def unit_identity(address):
    address = re.sub(r'\s+', ' ', address.strip().upper())
    match = UNIT_SUFFIX.search(address)
    unit = match[1] if match else None
    street = address[:match.start()] if match else address
    if not HOUSE_NUMBER.match(street):
        return None, None
    street = re.sub(r'(?<=\d)(?:ST|ND|RD|TH)\b', '', street)
    first, rest = street.split(' ', 1)
    building = first.replace('-', '') + ' ' + ' '.join(
        SUFFIXES.get(word, word) for word in re.findall(r'[A-Z0-9]+', rest))
    return building, unit


def rows_from(root, index, tracts):
    base = root/'research/data_cleaning_v1'
    storage = json.loads((base/'storage_manifest.json').read_text(encoding='utf-8'))
    pinned = {Path(f['stored_path']).name: {'path':f['stored_path'],'sha256':f['stored_sha256']}
              for f in storage['gzip_files']}
    audit = defaultdict(Counter)
    observations = []
    csv.field_size_limit(10_000_000)
    for name, source in INPUTS.items():
        uci = source.startswith('UCI')
        with gzip.open(verified_file(root, pinned[name]), 'rt', encoding='utf-8-sig', newline='') as stream:
            for raw in csv.DictReader(stream):
                counts = audit[source]
                counts['source_rows'] += 1
                if uci and raw['state'].upper() != 'NY':
                    continue
                x = number(raw['longitude_raw' if uci else 'longitude'])
                y = number(raw['latitude_raw' if uci else 'latitude'])
                if x is None or y is None or not (x < 0 and 35 < y < 45):
                    counts['missing_or_invalid_coordinates'] += 1
                    continue
                block = locate(x, y, index)
                if not block:
                    continue
                area, nta = tracts[block[:11]]
                area_counts = audit[f'{source} | {area}']
                area_counts['on_selected_blocks'] += 1
                beds, baths = number(raw['bedrooms']), number(raw['bathrooms'])
                rent = number(raw['monthly_rent_usd' if uci else 'price'])
                if beds is None or beds < 0 or not beds.is_integer() or baths is None or baths < 0 or not rent or rent < 0:
                    area_counts['invalid_price_or_layout'] += 1
                    continue
                if uci and (raw['rent_period'] != 'Monthly' or raw['currency'] != 'USD'):
                    area_counts['unusable_rent_basis'] += 1
                    continue
                body = raw['description_primary' if uci else 'description_clean']
                title = raw['title'] if uci else ''
                if SHORT_PERIOD_PRICE.search(f'{title} {body}'):
                    area_counts['unusable_rent_basis'] += 1
                    continue
                flags = set(raw['quality_flags'].split('|')) | set(text_flags(title, body, rent, beds, baths))
                if ROOM_AD.search(f'{title} {body}') or (uci and raw['rental_scope'] == 'room_or_shared_possible'):
                    flags.add('room_or_shared')
                if flags & UNUSABLE:
                    area_counts['excluded_quality'] += 1
                    area_counts.update('flag_'+flag for flag in flags & UNUSABLE)
                    continue
                scope = 'whole_unit_indicated' if WHOLE_UNIT.search(f'{title} {body}') else 'scope_unknown'
                address = raw['address' if uci else 'street_address_clean']
                building, unit = unit_identity(address)
                observed = (raw['source_date_utc'] if uci else raw['created'])[:10]
                try:
                    date.fromisoformat(observed)
                except ValueError:
                    area_counts['invalid_date'] += 1
                    continue
                identity = raw['source_id' if uci else 'listing_id']
                if not identity:
                    area_counts['missing_listing_id'] += 1
                    continue
                text = ' '.join(body.casefold().split())
                fingerprint = hashlib.sha256(text.encode()).hexdigest() if len(text) >= 80 else None
                observations.append({'source':source,'source_listing_id':identity,'observed_date':observed,
                    'area':area,'nta_code':nta,'census_tract':block[:11],'census_block':block,
                    'bedrooms':int(beds),'bathrooms':baths,'asking_monthly_usd':rent,'rental_scope':scope,
                    'monthly_basis':'source_monthly' if uci else 'monthly_listing_context',
                    'unit_id_in_address':unit is not None,'_unit':unit,'_building':building,'_text':fingerprint})
    return observations, audit, [pinned[name] for name in INPUTS]


def deduplicate(observations, audit):
    seen_ids, seen_units, seen_signatures = set(), set(), set()
    unit_layouts = defaultdict(set)
    for row in observations:
        if row['_unit']:
            key = row['source'], row['census_tract'][:5], row['_building'], row['_unit']
            unit_layouts[key].add((row['bedrooms'], row['bathrooms']))
    kept = []
    for row in sorted(observations, key=lambda r:(r['observed_date'], r['source_listing_id']), reverse=True):
        counts = audit[f"{row['source']} | {row['area']}"]
        partition = row['source'], row['census_tract'][:5]
        source_id = row['source'], row['source_listing_id']
        unit = (*partition, row['_building'], row['_unit']) if row['_unit'] else None
        signature = (*partition, row['_building'], row['bedrooms'], row['bathrooms'],
                     row['asking_monthly_usd'], row['_text']) if row['_building'] and row['_text'] and not unit else None
        if unit and len(unit_layouts[unit]) > 1:
            counts['explicit_unit_conflicting_layout'] += 1
            continue
        if source_id in seen_ids:
            counts['duplicate_listing_id'] += 1
            continue
        seen_ids.add(source_id)
        if unit and unit in seen_units:
            counts['duplicate_address_unit'] += 1
            continue
        if signature and signature in seen_signatures:
            counts['duplicate_same_building_price_layout_text'] += 1
            continue
        if unit:
            seen_units.add(unit)
        if signature:
            seen_signatures.add(signature)
        row['layout'] = layout_label(row['bedrooms'],row['bathrooms'])
        row['building_ref'] = ('H-' + hashlib.sha256('\0'.join((*partition,row['_building'])).encode()).hexdigest()[:12]
                               if row['_building'] else None)
        row['asking_usd_per_bedroom'] = (row['asking_monthly_usd']/row['bedrooms']
            if row['bedrooms'] and row['rental_scope'] == 'whole_unit_indicated' else None)
        kept.append({k:v for k,v in row.items() if not k.startswith('_')})
        counts['kept_'+row['rental_scope']] += 1
    return kept


def summarize(rows, *, by_building=False):
    groups = defaultdict(list)
    for row in rows:
        if by_building and row['building_ref'] is None:
            continue
        key = (row['source'], row['area'], row['rental_scope'], row['bedrooms'], row['bathrooms'],
               row['building_ref'] if by_building else None)
        groups[key].append(row)
    results = []
    for (source, area, scope, beds, baths, building_ref), items in sorted(groups.items()):
        rents = [r['asking_monthly_usd'] for r in items]
        shares = [r['asking_usd_per_bedroom'] for r in items if r['asking_usd_per_bedroom'] is not None]
        results.append({'source':source,'area':area,'rental_scope':scope,'bedrooms':beds,'bathrooms':baths,
            'layout':layout_label(beds,baths),'building_ref':building_ref,
            'n':len(items),'n_explicit_unit_id':sum(r['unit_id_in_address'] for r in items),
            'n_census_blocks':len({r['census_block'] for r in items}),
            'asking_median_usd':median(rents),'asking_mean_usd':mean(rents),
            'per_bed_median_usd':median(shares) if shares else None,'per_bed_mean_usd':mean(shares) if shares else None})
    return results


def warehouse_inventory(root, as_of):
    store = DataStore(root/'data/warehouse/dwellwise.sqlite3')
    with store.connect() as db:
        start = (as_of-timedelta(days=89)).isoformat()
        end = (as_of+timedelta(days=1)).isoformat()
        listing_fields = {r['name'] for r in db.execute('PRAGMA table_info(listings)')}
        bath_column = 'bathrooms' if 'bathrooms' in listing_fields else 'NULL AS bathrooms'
        snapshot_rows = [dict(r) for r in db.execute(f'''SELECT listing_id,property_id,granularity,bedrooms,{bath_column},
            rent,rent_min,rent_max,rent_basis,rental_scope,scraped_at FROM listings
            WHERE scraped_at>=? AND scraped_at<?
            ORDER BY property_id,granularity,bedrooms,rental_scope,listing_id''',(start,end))]
        for row in snapshot_rows:
            row['layout'] = layout_label(row['bedrooms'],row['bathrooms'])
        return {'market_sources':[json.loads(r[0]) for r in db.execute('SELECT metadata FROM sources ORDER BY source_id')],
                'market_statistic_rows':[dict(r) for r in db.execute('SELECT source_id, count(*) AS rows FROM market_statistics GROUP BY source_id')],
                'latest_listing_sample':[dict(r) for r in db.execute('''SELECT city,granularity,rental_scope,count(*) AS rows,
                 count(rent) AS rows_with_single_price,min(scraped_at) AS first_seen,max(scraped_at) AS last_seen
                 FROM listings GROUP BY city,granularity,rental_scope''')],
                'recent_window':[start,as_of.isoformat()],
                'recent_snapshot_rows':len(snapshot_rows),'recent_snapshot_detail':snapshot_rows,
                'missing_listing_columns':sorted({'bathrooms','address','latitude','longitude'} - listing_fields)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--geography', default=DEFAULT_GEOGRAPHY, type=Path,
                        help='Pinned NYC blocks and tract/NTA crosswalk manifest')
    parser.add_argument('--fetch-missing', action='store_true', help='Download missing pinned geography files')
    parser.add_argument('--as-of', required=True, type=date.fromisoformat)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    trace = TraceSession()
    start = perf_counter()
    geography = json.loads(args.geography.read_text(encoding='utf-8'))
    if args.fetch_missing:
        verify_inputs(ROOT, {'sources':[{'id':key,'files':[geography[key]]} for key in ('blocks','crosswalk')]},
                      fetch_missing=True)
    crosswalk = json.loads(verified_file(ROOT, geography['crosswalk']).read_text(encoding='utf-8'))
    tracts = {r['geoid']:(AREAS[r['ntacode']],r['ntacode']) for r in crosswalk if r['ntacode'] in AREAS}
    features = json.loads(verified_file(ROOT, geography['blocks']).read_text(encoding='utf-8'))['features']
    rows, counts, pinned_inputs = rows_from(ROOT, block_index(features, tracts), tracts)
    rows = deduplicate(rows, counts)
    write_json(args.output, {'run_id':trace.run_id,'scope':'historical asking rents; source coordinates are unverified',
        'method':['Group by provider, vintage, area, bedroom count, exact bathroom count and scope evidence.',
                  'Divide each eligible historical whole-unit asking rent by the bedroom count before aggregation.',
                  'Studio and unknown-scope records have no rent-per-bedroom value.',
                  'Remove repeated listing IDs, repeated explicit addresses with unit numbers, and matching '
                  'text/price/layout signatures in the same building when unit identity is unavailable.',
                  'Unitless rows remain advertisement-level observations. Fees and signed rent remain unknown.'],
        'historical_inputs':pinned_inputs,'official_geography':geography,
        'blocks_available':len(features),'tracts_available':len(tracts),
        'warehouse_inventory':warehouse_inventory(ROOT, args.as_of), 'audit':counts,
        'summary':summarize(rows),'building_summary':summarize(rows,by_building=True),'records':rows})
    trace.record_tool(tool_name='historical_listing_audit',audience='developer',execution_status='success',
                      business_status='historical_audit',state_version=None,data_mode='historical_advertisements',
                      error_code=None,elapsed_ms=(perf_counter()-start)*1000,boundary_sha256=sha(Path(__file__)))
    print(f'{len(rows)} cleaned historical advertisements across {len(tracts)} tracts')


if __name__ == '__main__':
    main()
