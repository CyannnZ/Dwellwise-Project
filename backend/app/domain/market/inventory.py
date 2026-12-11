"""Read-only adapters over existing cleaned files. No downloading or model loading."""
import hashlib
import json
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from .contracts import FixedFee, Inventory, Listing, Point, Source

ROOT = Path(__file__).resolve().parents[4]
LOCAL_FILES = {
    'renthop_demo': ('data/seeds/historical_query.json','RentHop 2016 NYC','NYC'),
    'uci_philadelphia': ('research/data_cleaning_v1/output/data/philadelphia_historical_candidates.json','UCI 2018–2019 Philadelphia','Philadelphia'),
    'housingfeed_preview': ('research/data_cleaning_v1/output/data/philadelphia_recent_preview.json','Saved HousingFeed preview','Philadelphia'),
}


def timestamp(value):
    stamp = datetime.fromisoformat(str(value).replace('Z','+00:00'))
    return stamp if stamp.utcoffset() is not None else stamp.replace(tzinfo=ZoneInfo('America/New_York'))


def point(lat, lon):
    if lat is None or lon is None:
        return None
    try:
        return Point(latitude=float(lat), longitude=float(lon))
    except (ValueError, TypeError):
        return None


def load_local(name, root=ROOT):
    relative, title, market = LOCAL_FILES[name]
    path = Path(root)/relative
    raw_bytes = path.read_bytes()
    raw = json.loads(raw_bytes.decode('utf-8-sig'))
    source = Source(source_id=name, name=title, path=relative,
                    sha256=hashlib.sha256(raw_bytes).hexdigest(), access='local_research',
                    sampling='Bounded historical/sample records; not representative of the whole rental market',
                    public_display_authorized=False)
    rows = []
    for index, r in enumerate(raw):
        ref = f'{relative}#row={index};record_id={r["record_id"]}'
        if name == 'renthop_demo':
            row = Listing(record_id=r['record_id'],source_id=name,source_listing_id=str(r['listing_id']),
                evidence_refs=[ref, str(r['source_file'])+'#listing_id='+str(r['listing_id'])],
                source_url='https://www.kaggle.com/competitions/two-sigma-connect-rental-listing-inquiries',
                market=market,historical=True,observed_at=timestamp(r['created']),
                address=r.get('street_address_clean'),point=point(r.get('latitude'),r.get('longitude')),
                granularity='advertisement',bedrooms=int(r['bedrooms']),advertised_rent=r['price'],
                rent_period='month',rent_basis='advertised',content_group=r.get('content_group'),
                quality_flags=[x for x in (r.get('quality_flags') or '').split('|') if x])
        else:
            fees = []
            if r.get('application_fee_usd') is not None:
                fees.append(FixedFee(name='application_fee',amount=r['application_fee_usd'],currency='USD',
                    cadence='one_time',applies_to='unknown',verified=False,
                    evidence_ref=r.get('supplemental_evidence') or ref))
            granularity = r.get('listing_granularity')
            basis = r.get('rent_basis','')
            rows_range = None
            if r.get('advertised_rent_min_usd') is not None and r.get('advertised_rent_max_usd') is not None and r['advertised_rent_min_usd'] != r['advertised_rent_max_usd']:
                rows_range = (r['advertised_rent_min_usd'],r['advertised_rent_max_usd'])
            row = Listing(record_id=r['record_id'],source_id=name,source_listing_id=str(r['source_id']),
                evidence_refs=[ref,r['source_record_ref']],source_url=r.get('source_listing_url') or r.get('source_url'),
                market=market,historical=bool(r['historical_sample']),observed_at=timestamp(r['source_date_utc']),
                address=r.get('address'),point=point(r.get('latitude_raw'),r.get('longitude_raw')),
                coordinate_verified=r.get('coordinate_verified') is True,
                granularity=granularity if granularity in ('unit','floorplan','building') else 'advertisement',
                property_type='apartment' if r.get('category') in ('apartment','housing/rent/apartment') else 'unknown',
                bedrooms=int(r['bedrooms']) if r.get('bedrooms') is not None and float(r['bedrooms']).is_integer() else None,
                advertised_rent=r.get('advertised_rent_usd'),advertised_range=rows_range,
                rent_period='month' if r.get('rent_period')=='Monthly' else 'unknown',
                rent_basis='net_effective' if 'net_effective' in basis else 'advertised' if 'historical_advertised' in basis else 'unknown',
                fixed_fees=fees,fees_complete=False,content_group=r.get('possible_repost_group'),
                quality_flags=[x for x in (r.get('quality_flags') or '').split('|') if x])
        rows.append(row)
    return Inventory(sources=[source],rows=rows)


def load_authorized_snapshot(path):
    """Host supplies a normalized, authorized local export; never fetch from a URL."""
    path = Path(path)
    data = path.read_bytes()
    inventory = Inventory.model_validate_json(data)
    if any(s.access != 'authorized_current' or not s.permission_ref for s in inventory.sources):
        raise ValueError('Current inventory needs explicit authorization references for every source')
    for source in inventory.sources:
        source.path = str(path.resolve())
        source.sha256 = hashlib.sha256(data).hexdigest()
    return inventory
