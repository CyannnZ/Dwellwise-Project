"""Travel exploration is separate from confirmed rental requirements."""
from datetime import datetime
from typing import Literal
from pydantic import Field, PrivateAttr, model_validator
from ..requirements.state import Contract
from .contracts import Point, TimeScenario

TravelMode = Literal['drive', 'walk', 'transit']
TravelStatus = Literal['ok','not_found','unavailable','limit_reached','error','unsupported','unknown','no_route','outside_search_range']


class PlaceAttribution(Contract):
    name: str
    uri: str | None = None


class Place(Contract):
    ref: str
    label: str
    point: Point
    provider: Literal['TravelTime', 'Google Maps'] = 'TravelTime'
    attributions: list[PlaceAttribution] = Field(default_factory=list)
    _user_query: str | None = PrivateAttr(default=None)
    _map_requested: bool = PrivateAttr(default=False)
    # Google place ID: the one Google identifier allowed to be kept long-term.
    # Server-side only (dedup, later re-verification); not part of the API payload.
    _provider_place_id: str | None = PrivateAttr(default=None)
    source_type: str = 'unknown'
    confirmed: bool = False
    precise: bool = False
    # Present only for an interactive candidate whose provider ZIP differs from the input.
    input_postcode: str | None = Field(default=None, pattern=r'^[0-9]{5}$')
    simulated: bool = False


class RoutePart(Contract):
    mode: str
    instructions: str
    seconds: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    distance_meters: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    points: list[Point] = Field(default_factory=list, max_length=20000)
    line: str | None = None
    departure_stop: str | None = None
    arrival_stop: str | None = None
    # Transit legs (Google Routes): how the rider boards, rides and alights.
    vehicle: str | None = None
    headsign: str | None = None
    stop_count: int | None = Field(default=None, ge=0)
    departs_at: datetime | None = None
    arrives_at: datetime | None = None


class Journey(Contract):
    origin_ref: str
    destination_ref: str
    mode: TravelMode
    status: TravelStatus
    minutes: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    parts: list[RoutePart] = Field(default_factory=list, max_length=3000)
    within_target: bool | None = None
    assessment: Literal['meets','exceeds','unknown'] = 'unknown'
    excluded: bool = False

    @model_validator(mode='after')
    def duration(self):
        if (self.status == 'ok') != (self.minutes is not None):
            raise ValueError('Only known journeys have a duration')
        return self


class ReachableShape(Contract):
    mode: TravelMode
    shell: list[Point]
    holes: list[list[Point]] = Field(default_factory=list)


class TravelView(Contract):
    status: TravelStatus
    provider: str = 'TravelTime'
    checked_at: datetime
    endpoint: str
    request_count: int = 0
    request_id: str | None = None
    reserved_hits: int = 0
    error_code: str | None = None
    # Seconds until a retry can be accepted (provider back-off or local per-minute quota); None = unknown/none.
    retry_after_seconds: int | None = None
    simulated: bool = False
    attribution: str = 'Powered by TravelTime; © OpenStreetMap contributors'
    source_url: str = 'https://docs.traveltime.com/'
    places: list[Place] = Field(default_factory=list)
    journeys: list[Journey] = Field(default_factory=list)
    shapes: list[ReachableShape] = Field(default_factory=list)
    scenario: TimeScenario | None = None
    threshold_minutes: int | None = None
    condition_kind: Literal['hard','soft','exploration'] = 'exploration'
    limitations: list[str] = Field(default_factory=list)


class NearbySearch(Contract):
    center_ref: str = Field(pattern=r'^[0-9a-f]{32}$')
    category: Literal['supermarket', 'park', 'subway_station', 'pharmacy']
    radius_meters: int = Field(default=800, ge=50, le=5000, strict=True)
    language: str = Field(default='zh-CN', pattern=r'^[a-zA-Z]{2,3}(-[a-zA-Z0-9]{2,8})*$')


class PlaceSearch(Contract):
    purpose: Literal['explore', 'commute', 'google_places'] = 'explore'
    query: str = Field(min_length=2,max_length=300)
    city: str = Field(min_length=2,max_length=120)
    language: str = Field(default='zh-CN',pattern=r'^[a-zA-Z]{2,3}(-[a-zA-Z0-9]{2,8})*$')


class StaticMapRequest(Contract):
    ref: str = Field(pattern=r'^[0-9a-f]{32}$')
    compact: bool = False
    language: Literal['en', 'zh-CN'] = 'en'


class PlaceConfirmation(Contract):
    ref: str = Field(pattern=r'^[0-9a-f]{32}$')
    confirmed: Literal[True]


NYC_SEARCH_CITY = 'New York City'


class AdvisorPlaceSearch(Contract):
    source_ref: str = Field(min_length=1, max_length=100)
    query: str | None = Field(default=None, min_length=2, max_length=240)
    area_hint: str | None = Field(default=None, min_length=2, max_length=80)
    # The school, department, programme or team the user named with the place ("architecture"
    # for "I study architecture at NYU"), copied from this turn. Searched together with the place.
    detail_hint: str | None = Field(default=None, min_length=2, max_length=80)
    purpose: Literal['school','work','other'] | None = None
    # Widely used other-script/other-language name of the SAME place (e.g. an English
    # or romanized brand name). Used once, only when the original name finds nothing.
    alternate_query: str | None = Field(default=None, min_length=2, max_length=160)
    # The user named a broad place ("Chinatown", "Harlem"), not a store, building or address.
    # Several such places can share a name; the host then shows them so the user says which.
    broad_place: bool = False


class AdvisorPlaceView(TravelView):
    purpose: Literal['school','work','other'] | None = None
    city: Literal['New York City'] = NYC_SEARCH_CITY
    alternate_name_searched: bool = False
    address_checked: bool = False
    # detail_hint found nothing, so these candidates are for the place name alone.
    detail_dropped: bool = False
    # Every candidate is a broad place: the user picks which one, never a confirmable destination.
    areas_only: bool = False
    earlier_request_id: str | None = None
    # Host retries after a busy/failed provider: extra attempts in this turn, and whether a
    # background watch keeps trying after the turn (the chat gets a message when it ends).
    retry_attempts: int = 0
    background_retry: bool = False


class TravelSearch(Contract):
    destination_ref: str = Field(pattern=r'^[0-9a-f]{32}$')
    origin_refs: list[str] = Field(default_factory=list,max_length=10)
    modes: list[TravelMode] = Field(min_length=1,max_length=3)
    scenario: TimeScenario
    threshold_minutes: int = Field(default=45,ge=1,le=240,strict=True)
    condition_kind: Literal['hard','soft','exploration'] = 'exploration'
    # Instruction language for Google Routes; TravelTime ignores it.
    language: str = Field(default='zh-CN', pattern=r'^[a-zA-Z]{2,3}(-[a-zA-Z0-9]{2,8})*$')

    @model_validator(mode='after')
    def distinct(self):
        if len(set(self.modes)) != len(self.modes) or len(set(self.origin_refs)) != len(self.origin_refs):
            raise ValueError('Duplicate scopes')
        return self
