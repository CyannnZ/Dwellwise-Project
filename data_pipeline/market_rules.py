"""Shared, offline current-market policy; also shipped in portable Task 2 bundles.

No database schema, model, network or response language is assumed here.
"""
import calendar
from datetime import date
import math
import re

BOROUGHS = ('Bronx', 'Brooklyn', 'Manhattan', 'Queens', 'Staten Island')
# Chinese aliases accepted from multilingual input; they map onto the canonical English names.
ALIASES = {'布朗克斯': 'Bronx', '布朗克斯区': 'Bronx', '布鲁克林': 'Brooklyn',
           '布鲁克林区': 'Brooklyn', '曼哈顿': 'Manhattan', '皇后区': 'Queens',
           '史坦顿岛': 'Staten Island', '斯塔滕岛': 'Staten Island'}
LAYOUTS = {'全部户型': 'All', 'all': 'All', 'studio': 'Studio', '开间': 'Studio',
           '一居室': 'OneBd', '1br': 'OneBd', 'onebd': 'OneBd', '二居室': 'TwoBd',
           '2br': 'TwoBd', 'twobd': 'TwoBd', '三居及以上': 'ThreePlusBd',
           'threeplusbd': 'ThreePlusBd', '3+br': 'ThreePlusBd'}
METRICS = ('median_asking_rent', 'rental_inventory')
MESSAGES = {
    'available': ('有同口径数据。', 'Comparable evidence is available.'),
    'evidence_gap': ('缺少适用证据；不会用全部户型或旧月份替代。', 'Applicable evidence is incomplete; no layout or month substitution is made.'),
    'stale_evidence': ('数据超出允许时间范围，不能作为当前市场依据。', 'Evidence is outside the permitted current-market time window.'),
    'unsupported_scope': ('不支持该区域或户型范围。', 'The requested area or layout is unsupported.'),
}


def normalize_scope(borough, layout):
    borough = ' '.join(str(borough).split())
    borough = ALIASES.get(borough, borough)
    canonical = {name.casefold(): name for name in BOROUGHS}
    borough = canonical.get(borough.casefold(), borough)
    layout = LAYOUTS.get(str(layout).strip().casefold(), str(layout).strip())
    return borough, layout


def result(status, reason, borough, layout, period, locale='zh', rows=None, max_age_days=90):
    return {'status': status, 'reason': reason,
            'message': MESSAGES[status][0 if locale.lower().startswith('zh') else 1],
            'borough': borough, 'layout': layout, 'period': period,
            'max_age_days': max_age_days, 'rows': rows or []}


def supported(borough, layout):
    return borough in BOROUGHS and layout in set(LAYOUTS.values())


def validate_request(period, as_of, max_age_days):
    # Backend policy, not model-controlled. Tightening the 90-day limit is allowed.
    if type(max_age_days) is not int or not 0 <= max_age_days <= 90:
        raise ValueError('max_age_days must be an integer between 0 and 90')
    today = date.fromisoformat(as_of) if as_of is not None else date.today()
    if period is not None:
        if not isinstance(period, str) or not re.fullmatch(r'\d{4}-\d{2}', period):
            raise ValueError('period must be YYYY-MM')
        date.fromisoformat(period + '-01')
    return today


def assess(rows, borough, layout, period, *, as_of=None, locale='zh', max_age_days=90):
    """Rows must use Task 2 canonical fields; extra provenance fields are preserved."""
    today = validate_request(period, as_of, max_age_days)
    def response(status, reason, evidence=None):
        return result(status, reason, borough, layout, period, locale, evidence, max_age_days)
    if not supported(borough, layout):
        return response('unsupported_scope', 'unrecognized_area_or_layout')
    if not period or len(rows) != 2 or {r.get('metric') for r in rows} != set(METRICS):
        return response('evidence_gap', 'missing_layout_or_metric')
    if any(r.get('source_id') != 'streeteasy' or r.get('geography_level') != 'borough'
           or r.get('use_scope') != 'current_market' or r.get('borough') != borough
           or r.get('layout') != layout or r.get('period') != period for r in rows):
        return response('evidence_gap', 'incompatible_scope')
    if any(r.get('value') is None for r in rows):
        return response('evidence_gap', 'missing_or_suppressed_value')
    rent = next(r for r in rows if r['metric'] == 'median_asking_rent')
    inventory = next(r for r in rows if r['metric'] == 'rental_inventory')
    if (rent.get('currency') != 'USD' or rent.get('unit') != 'USD/month'
            or inventory.get('currency') is not None
            or inventory.get('unit') != 'listings_seen_during_month'):
        return response('evidence_gap', 'incompatible_units')
    for row in rows:
        value = row['value']
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(value) or value < 0):
            return response('evidence_gap', 'invalid_value')
    if rent['value'] <= 0 or not float(inventory['value']).is_integer():
        return response('evidence_gap', 'invalid_value')
    year, month = map(int, period.split('-'))
    age = (today - date(year, month, calendar.monthrange(year, month)[1])).days
    if age < 0 or age > max_age_days:
        return response('stale_evidence', 'future_or_expired_period')
    return response('available', 'same_source_month_borough_layout', rows)
