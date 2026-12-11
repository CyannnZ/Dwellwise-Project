"""P2 contracts. Engineering limits are not customer preferences."""
from datetime import datetime
from typing import Literal
from pydantic import Field, PrivateAttr, StrictBool, StrictInt, model_validator
from backend.app.domain.requirements.state import Contract

Mode = Literal['transit', 'walk', 'bicycle', 'drive']


class Point(Contract):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class Source(Contract):
    source_id: str
    name: str
    path: str
    sha256: str
    access: Literal['local_research', 'authorized_current', 'test_only']
    permission_ref: str | None = None
    sampling: str
    public_display_authorized: StrictBool = False


class FixedFee(Contract):
    name: str
    amount: float = Field(ge=0)
    currency: str
    cadence: Literal['monthly', 'one_time']
    applies_to: Literal['unit', 'floorplan', 'building', 'unknown']
    verified: StrictBool = False
    evidence_ref: str


class Listing(Contract):
    record_id: str
    source_id: str
    source_listing_id: str
    evidence_refs: list[str] = Field(min_length=1)
    source_url: str | None = None
    market: str
    historical: StrictBool
    observed_at: datetime
    address: str | None = None
    point: Point | None = None
    coordinate_verified: StrictBool = False
    granularity: Literal['unit', 'floorplan', 'building', 'advertisement']
    property_type: Literal['apartment', 'house', 'condo', 'townhouse', 'unknown'] = 'unknown'
    rental_scope: Literal['whole_unit', 'shared', 'unknown'] = 'unknown'
    bedrooms: StrictInt | None = Field(default=None, ge=0, le=20)
    advertised_rent: float | None = Field(default=None, gt=0)
    advertised_range: tuple[float, float] | None = None
    currency: str = 'USD'
    rent_period: Literal['month', 'unknown'] = 'unknown'
    rent_basis: Literal['advertised', 'net_effective', 'unknown'] = 'unknown'
    fixed_fees: list[FixedFee] = Field(default_factory=list)
    fees_complete: StrictBool = False
    available: StrictBool | None = None
    availability_verified_at: datetime | None = None
    verified_unit_key: str | None = None
    content_group: str | None = None
    quality_flags: list[str] = Field(default_factory=list)
    simulated: StrictBool = False

    @model_validator(mode='after')
    def coherent(self):
        for stamp in (self.observed_at, self.availability_verified_at):
            if stamp is not None and stamp.utcoffset() is None:
                raise ValueError('Source times require timezone')
        if self.verified_unit_key and self.granularity != 'unit':
            raise ValueError('A verified unit identity cannot describe a building/floorplan')
        if self.advertised_range and not (0 < self.advertised_range[0] <= self.advertised_range[1]):
            raise ValueError('Invalid advertised range')
        return self


class Inventory(Contract):
    sources: list[Source]
    rows: list[Listing]

    @model_validator(mode='after')
    def provenance(self):
        ids = [s.source_id for s in self.sources]
        if len(set(ids)) != len(ids) or any(r.source_id not in ids for r in self.rows):
            raise ValueError('Every record needs an unambiguous source manifest')
        return self


class Query(Contract):
    market: str
    center: Point
    center_reference: str = Field(min_length=1)
    radius_km: float = Field(gt=0, le=100)
    mode: Literal['historical_demo', 'current_sample', 'saved_preview']
    scenario_ref: str | None = None
    bedrooms: list[StrictInt] | None = None
    rental_scopes: list[Literal['whole_unit', 'shared', 'unknown']] | None = None
    granularities: list[Literal['unit', 'floorplan', 'building', 'advertisement']] | None = None


class EngineeringConfig(Contract):
    max_query_rows: StrictInt = Field(default=300, ge=1, le=2000)
    max_route_candidates: StrictInt = Field(default=12, ge=1, le=100)
    max_route_calls: StrictInt = Field(default=24, ge=0, le=200)
    max_geocode_calls: StrictInt = Field(default=3, ge=0, le=10)
    max_schemes: StrictInt = Field(default=4, ge=1, le=12)
    min_sample_size: StrictInt = Field(default=5, ge=2, le=100)
    distance_band_km: float = Field(default=3, gt=0, le=50)
    commute_bands_minutes: list[float] = Field(default_factory=lambda:[15,30,45,60], max_length=12)
    current_freshness_hours: float = Field(default=48, gt=0, le=168)

    @model_validator(mode='after')
    def bins(self):
        if self.commute_bands_minutes != sorted(set(self.commute_bands_minutes)) or any(x <= 0 for x in self.commute_bands_minutes):
            raise ValueError('Commute bands must be distinct, positive and ascending')
        return self


class TimeScenario(Contract):
    kind: Literal['departure', 'arrival']
    at: datetime

    @model_validator(mode='after')
    def timezone_required(self):
        if self.at.utcoffset() is None:
            raise ValueError('Time scenario must include a timezone')
        return self


class GeoCandidate(Contract):
    candidate_id: str
    formatted_address: str
    point: Point
    partial_match: StrictBool
    precision: str
    provider: str
    simulated: StrictBool = False


class DestinationResolution(Contract):
    status: Literal['needs_input','needs_confirmation','ambiguous','unavailable','not_found','error','limit_reached']
    destination_version: StrictInt
    destination_key: str | None
    candidates: list[GeoCandidate] = Field(default_factory=list)
    checked_at: datetime
    warnings: list[str] = Field(default_factory=list)


class ConfirmedDestination(Contract):
    _expires_at: float | None = PrivateAttr(default=None)

    candidate: GeoCandidate
    destination_version: StrictInt
    destination_key: str
    confirmed_at: datetime
    ambiguity_acknowledged: StrictBool


class RouteResult(Contract):
    record_id: str
    origin: Point | None
    destination_key: str
    destination_version: StrictInt
    destination_point: Point
    mode: Mode
    scenario: TimeScenario
    status: Literal['ok','unavailable','unknown_origin','no_route','unsupported','error','limit_reached','not_selected']
    minutes: float | None = Field(default=None, ge=0)
    distance_meters: float | None = Field(default=None, ge=0)
    computed_at: datetime
    provider: str
    simulated: StrictBool
    origin_verified: StrictBool
    destination_precise: StrictBool
    historical_listing: StrictBool
    temporal_scope: Literal['current_scenario_not_historical'] = 'current_scenario_not_historical'
    time_sensitive: StrictBool = False
    cache_policy: str
    attribution: str

    @model_validator(mode='after')
    def unknown_is_not_zero(self):
        if (self.status == 'ok') != (self.minutes is not None):
            raise ValueError('Only successful routes may contain a duration')
        return self
