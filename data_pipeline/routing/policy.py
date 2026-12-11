"""Small routing rules independent of Java and any external service."""
import csv
import io
import math
import zipfile


def classify(minutes, limit, hard=True):
    if minutes is None or not math.isfinite(float(minutes)) or float(minutes) < 0:
        return {'status': 'unknown', 'meets_limit': None, 'exclude': False}
    meets = float(minutes) <= limit
    return {'status': 'within_limit' if meets else 'over_limit',
            'meets_limit': meets, 'exclude': hard and not meets}


def active_services(feed, date):
    """Respect calendar exceptions; do not route a date outside active service."""
    with zipfile.ZipFile(feed) as z:
        def rows(name):
            if name not in z.namelist():
                return []
            return list(csv.DictReader(io.TextIOWrapper(z.open(name), encoding='utf-8-sig')))
        day = date.strftime('%Y%m%d')
        weekday = date.strftime('%A').lower()
        active = {r['service_id'] for r in rows('calendar.txt')
                  if r['start_date'] <= day <= r['end_date'] and r[weekday] == '1'}
        for row in rows('calendar_dates.txt'):
            if row['date'] == day:
                if row['exception_type'] == '1':
                    active.add(row['service_id'])
                elif row['exception_type'] == '2':
                    active.discard(row['service_id'])
        return active
