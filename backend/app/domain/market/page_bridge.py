"""Adapt the displayed catalog to P2 without loading or running a model."""
import hashlib
import json
import time
from statistics import median
from .contracts import Inventory, Listing, Point, Source, Query
from .inventory import ROOT, point, timestamp
from .commute import destination_key

CATALOG_PATH = 'data/seeds/historical_display.json'


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def catalog_inventory(catalog):
    """Use exactly the already loaded UI snapshot, including rows without photos."""
    raw = (ROOT/CATALOG_PATH).read_bytes()
    if json.loads(raw.decode('utf-8-sig')) != catalog:
        raise ValueError('Catalog changed since the page loaded; reload before querying')
    source = Source(
        source_id='renthop_visual', name='RentHop 2016 NYC · current prototype sample',
        path=CATALOG_PATH, sha256=hashlib.sha256(raw).hexdigest(),
        access='local_research',
        sampling='Listings with local photos first, the rest filled by fixed sampling; not a representative sample of the whole market.',
    )
    rows = []
    for r in catalog['rows']:
        if r.get('historical') is not True or r.get('market_ref') != 'nyc':
            raise ValueError('Expected historical NYC catalog')
        listing_id = str(r['listing_id'])
        bed = r.get('bedrooms')
        rows.append(Listing(
            record_id='renthop_visual:' + listing_id, source_id=source.source_id,
            source_listing_id=listing_id,
            evidence_refs=[source.path + '#listing_id=' + listing_id,
                           'RentHop original source SHA256=' + catalog['source_hash']],
            source_url='https://www.kaggle.com/competitions/two-sigma-connect-rental-listing-inquiries',
            market='NYC', historical=True, observed_at=timestamp(r['created']),
            address=r.get('address'), point=point(r.get('latitude'), r.get('longitude')),
            granularity='advertisement', bedrooms=int(bed) if isinstance(bed, (int, float)) and not isinstance(bed, bool) and float(bed).is_integer() else None,
            advertised_rent=r.get('rent'), currency=r.get('currency', 'USD'),
            rent_period='month', rent_basis='advertised',
            quality_flags=['historical_advertisement', 'unit_and_coordinates_unverified', 'fees_unknown'],
        ))
    return Inventory(sources=[source], rows=rows)


def statistical_center(inventory):
    points = [r.point for r in inventory.rows if r.point]
    if not points:
        raise ValueError('No source coordinates')
    return Point(latitude=median(p.latitude for p in points), longitude=median(p.longitude for p in points))


def destination_is_current(destination, doc):
    slot = doc.requirements.destination
    return bool(destination and (destination._expires_at is None or time.monotonic() < destination._expires_at)
                and slot.status == 'active' and slot.confirmed
                and slot.kind in ('soft', 'hard')
                and destination.destination_key == destination_key(doc)
                and destination.destination_version == slot.version
                and not destination.candidate.simulated)


def make_query(inventory, doc, *, mode, center_kind, destination, radius, bedrooms, scenario_ref):
    if center_kind == 'destination':
        if not destination_is_current(destination, doc):
            raise ValueError('Identify and confirm the destination location first.')
        center = destination.candidate.point
        reference = destination.candidate.candidate_id
    else:
        if mode != 'historical_demo':
            raise ValueError('A current listing query needs a confirmed destination; the historical sample center cannot be used automatically.')
        center = statistical_center(inventory)
        reference = 'Median point of historical sample coordinates, a statistical reference only; not the user destination or a neighborhood center'
    return Query(market='NYC', center=center, center_reference=reference,
                 radius_km=radius, mode=mode, bedrooms=bedrooms or None, scenario_ref=scenario_ref)


def invalidate_state(state, doc, controls_key):
    """UI edits invalidate evidence, but never reset cumulative request budgets."""
    slot = doc.requirements.destination
    identity = (destination_key(doc), slot.version, slot.status, slot.confirmed)
    if state.get('destination_identity') != identity:
        state['resolution'] = None
        state['destination'] = None
        state['destination_identity'] = identity
    key = (doc.model_dump_json(), controls_key)
    if state.get('view_key') != key:
        state['result'] = None
        state['routes'] = None
        state['route_key'] = None
        state['view_key'] = key


def route_table(batch):
    statuses = {'ok':'Estimated', 'unavailable':'Service not connected', 'unknown_origin':'Origin unknown',
                'no_route':'No route found', 'unsupported':'Mode / time not supported', 'error':'Query failed',
                'limit_reached':'Request limit reached', 'not_selected':'Not included in this run'}
    modes = {'transit':'Transit', 'walk':'Walk', 'bicycle':'Bike', 'drive':'Drive'}
    return [{'Listing ID':r.record_id, 'Mode':modes[r.mode],
             'Status':'Test result, excluded' if r.simulated else statuses[r.status],
             'Minutes':r.minutes if not r.simulated else None,
             'Endpoints verified':r.origin_verified and r.destination_precise,
             'Depart / arrive':r.scenario.kind, 'Scenario time':r.scenario.at.isoformat(),
             'Computed at':r.computed_at.isoformat(), 'Source':r.provider}
            for r in batch['routes']]
