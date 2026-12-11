"""Validated area statistics from the one production warehouse; no external calls."""
import calendar
from datetime import date
from functools import lru_cache
from types import MappingProxyType
import hashlib
import json
import math
import sqlite3
from .market_rules import BOROUGHS, LAYOUTS, normalize_scope, validate_request
from .store import DataStore

AREAS = {name: ('borough', name) for name in BOROUGHS}
AREAS.update({name: ('neighborhood', 'Queens') for name in ('Astoria', 'Long Island City', 'Sunnyside')})
# AREAS is the static floor. supported_areas() adds every StreetEasy neighborhood present in the
# queried warehouse (neighborhood is the finest published rent level); names in two boroughs are skipped.
NEIGHBORHOOD_SQL = '''SELECT geography_name, min(borough) borough, count(DISTINCT borough) boroughs
    FROM market_statistics WHERE city='New York City' AND source_id='streeteasy' AND geography_level='neighborhood'
    GROUP BY geography_name'''
# Chinese and short aliases accepted from multilingual input.
ALIASES = {'阿斯托里亚': 'Astoria', '长岛市': 'Long Island City', '桑尼赛德': 'Sunnyside', 'lic': 'Long Island City'}


@lru_cache(maxsize=8)
def _warehouse_areas(path, mtime, size):
    with DataStore(path).connect() as db:
        rows = db.execute(NEIGHBORHOOD_SQL).fetchall()
    found = {row['geography_name']: ('neighborhood', row['borough']) for row in rows
             if row['boroughs'] == 1 and row['borough'] in BOROUGHS and row['geography_name'] not in AREAS}
    return MappingProxyType({**AREAS, **found})


def supported_areas(store=None):
    """Static areas plus the warehouse's own neighborhoods; the static set if the warehouse is unreadable."""
    try:
        store = store or DataStore()
        stat = store.path.stat()
        return _warehouse_areas(str(store.path), stat.st_mtime_ns, stat.st_size)
    except (OSError, sqlite3.Error):
        return MappingProxyType(dict(AREAS))
METRICS = {'median_asking_rent': ('medianAskingRent', 'USD/month', 'USD'),
           'rental_inventory': ('rentalInventory', 'listings_seen_during_month', None)}
SQL = '''SELECT * FROM market_statistics WHERE city=? AND geography_level=?
         AND geography_name=? AND borough=? AND period_start=? AND layout=? AND metric=?
         ORDER BY source_id,geography_id'''


def canonical_area(value, areas=None):
    value = ALIASES.get(value.strip().casefold(), ALIASES.get(value.strip(), value.strip()))
    value, _ = normalize_scope(value, 'All')
    return {x.casefold(): x for x in (areas if areas is not None else supported_areas())}.get(value.casefold(), value)


def query_area_stats(area_id, period, unit_type, metric='median_asking_rent', *, store=None, as_of=None):
    """store/as_of are trusted backend dependencies, not exposed tool arguments.

    Each requested metric is independently checked. No arbitrary source is picked
    when multiple sources/identities match. Provider revision is the raw hash.
    """
    answer = {'status': 'invalid_input', 'reason': None, 'query_scope': {}, 'records': [],
              'missing_fields': [], 'evidence_ids': [], 'data_version': None}
    def stop(status, reason, missing=()):
        answer.update(status=status, reason=reason, missing_fields=list(missing))
        return answer
    try:
        if any(not isinstance(v, str) or len(v) > 100 for v in (area_id, period, unit_type, metric)):
            return stop('invalid_input', 'string_arguments_required')
        today = validate_request(period, as_of, 90)
        store = store or DataStore()
        areas = supported_areas(store)
        area = canonical_area(area_id, areas)
        _, layout = normalize_scope('', unit_type)
        if area not in areas or layout not in set(LAYOUTS.values()) or metric not in METRICS:
            return stop('unsupported_scope', 'unsupported_area_layout_or_metric')
        level, borough = areas[area]
        raw_metric, unit, currency = METRICS[metric]
        answer['query_scope'] = {'city': 'New York City', 'area_id': area, 'geography_level': level,
                                 'borough': borough, 'period': period, 'unit_type': layout, 'metric': metric}
        params = ('New York City', level, area, borough, period, layout, raw_metric)
        with store.connect() as db:
            rows = [dict(x) for x in db.execute(SQL, params)]
            report_row = db.execute("SELECT value FROM build_metadata WHERE key='report'").fetchone()
            if report_row:
                answer['data_version'] = json.loads(report_row[0]).get('lock_sha256')
            if not rows: return stop('no_results', 'no_matching_record')
            if len(rows) != 1: return stop('source_conflict', 'multiple_records_require_source_resolution')
            row = rows[0]
            if row['source_id'] != 'streeteasy': return stop('unsupported_scope', 'source_definition_not_supported')
            src = db.execute('SELECT metadata FROM sources WHERE source_id=?', (row['source_id'],)).fetchone()
        if not src or not answer['data_version']:
            return stop('evidence_gap', 'missing_source_or_build_version', ['source_metadata', 'data_version'])
        metadata = json.loads(src[0]); files = metadata.get('files', [])
        if len(files) != 1 or not all(files[0].get(k) for k in ('path', 'sha256')) or not metadata.get('reference'):
            return stop('evidence_gap', 'missing_source_provenance', ['raw_file', 'raw_sha256', 'source_url'])
        value = row['value']
        if value is None: return stop('evidence_gap', 'missing_or_suppressed_value', ['value'])
        if (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
                or value < 0 or (metric == 'median_asking_rent' and value == 0)
                or (metric == 'rental_inventory' and not float(value).is_integer())):
            return stop('evidence_gap', 'invalid_value', ['valid_value'])
        if row['period_end'] != period or row['unit'] != unit or row['value_status'] != 'reported':
            return stop('evidence_gap', 'incompatible_definition_or_quality')
        year, month = map(int, period.split('-'))
        age = (today - date(year, month, calendar.monthrange(year, month)[1])).days
        if not 0 <= age <= 90: return stop('stale_evidence', 'future_or_expired_period')
        stem = raw_metric + '_' + layout
        locator = {'zip_member': stem + '.zip', 'csv_member': stem + '.csv', 'column': period,
                   'areaName': area, 'areaType': level, 'Borough': borough}
        identity = {'source_id': row['source_id'], 'revision': files[0]['sha256'], 'locator': locator}
        evidence_id = 'stat:' + hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        record = dict(answer['query_scope'], value=value, currency=currency, unit=unit,
                      source_id=row['source_id'], source_revision=files[0]['sha256'],
                      source_url=metadata['reference'], raw_file=files[0]['path'], raw_locator=locator,
                      downloaded_at=metadata.get('retrieved_at'), evidence_id=evidence_id,
                      use_scope='regional_market_statistics', is_current_unit_inventory=False)
        answer['records'] = [record]; answer['evidence_ids'] = [evidence_id]
        return stop('ok', 'validated_same_scope_statistic')
    except (ValueError, TypeError) as exc:
        # Malformed DB JSON is an unavailable data store, not user input failure.
        return stop('unavailable' if isinstance(exc, json.JSONDecodeError) else 'invalid_input', type(exc).__name__)
    except (OSError, sqlite3.Error) as exc:
        return stop('unavailable', type(exc).__name__)
