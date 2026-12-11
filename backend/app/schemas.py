"""HTTP contracts; the existing RequirementDocument remains authoritative."""
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, JsonValue, StrictBool, StrictInt
from backend.app.domain.requirements import RequirementDocument
from backend.app.domain.requirements.cards import ConditionCard
from backend.app.domain.requirements.state import FieldKey, Kind, Scope, Token
from backend.app.domain.requirements.updates import Issue
from backend.app.domain.market.contracts import TimeScenario, DestinationResolution, ConfirmedDestination


class DTO(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)


class CardEdit(DTO):
    request_id: Token
    expected_version: StrictInt = Field(ge=0)
    field: FieldKey
    operation: Literal['set', 'withdraw', 'skip', 'uncertain', 'explore'] = 'set'
    value: JsonValue = None
    kind: Kind = 'unknown'
    confirmed: StrictBool = False
    explicit_change: StrictBool = False
    scope: Scope = Field(default_factory=Scope)
    resolves_pending: StrictBool = False


class MessageEdit(DTO):
    request_id: Token
    expected_version: StrictInt = Field(ge=0)
    text: str = Field(min_length=1, max_length=2000)
    focus_field: FieldKey | None = None
    resolves_pending: StrictBool = False


class CityView(DTO):
    id: str
    names: dict[str, str]


class SessionView(DTO):
    city: CityView | None = None
    advisor_step: Literal['destination','living_arrangement','rental_scope','commute_mode','ideal_commute','has_car','parking','clarify','review'] = 'destination'
    advisor_place_ref: str | None = None
    recommendation_ready: bool = False
    recommendation_approved: bool = False
    destination_needs_reconfirm: bool = False
    document: RequirementDocument
    pending_issues: list[Issue]
    summary: list[str]
    expires_in_seconds: int
    geocode_calls: int
    route_calls: int
    geocode_limit: int
    route_limit: int
    project_id: str | None = None
    project_title: str | None = None


class UpdateView(DTO):
    status: Literal['applied', 'noop', 'duplicate', 'clarification_required', 'version_conflict']
    session: SessionView
    issues: list[Issue] = Field(default_factory=list)


class VersionRequest(DTO):
    state_version: StrictInt = Field(ge=0)


class CardsView(DTO):
    cards: list[ConditionCard]


class MarketRequest(DTO):
    areas: list[str] = Field(default_factory=lambda: ['Astoria', 'Long Island City', 'Sunnyside'], min_length=1, max_length=5)
    layout: str = Field(default='All', max_length=40)
    period: str | None = Field(default=None, pattern=r'^\d{4}-\d{2}$')
    question: str = Field(default='', max_length=4000)
    locale: Literal['zh-CN', 'en'] = 'zh-CN'


class MarketRecord(DTO):
    value: float
    metric: str
    unit: str
    period: str
    source_id: str
    source_url: str | None = None
    evidence_id: str
    citation_ref: str


class AreaEvidence(DTO):
    area: str
    statuses: dict[str, str]
    records: list[MarketRecord]
    limitations: list[str]


class MarketView(DTO):
    areas: list[AreaEvidence]
    period: str
    layout: str
    knowledge_status: str
    passages: list[dict[str, Any]]
    sources: list[dict[str, Any]]
    data_mode: Literal['regional_market_statistics'] = 'regional_market_statistics'
    is_current_inventory: Literal[False] = False


class ListingRequest(VersionRequest):
    mode: Literal['historical_demo', 'current_sample'] = 'historical_demo'
    center_kind: Literal['statistical', 'destination'] = 'statistical'
    radius_km: float = Field(default=8, ge=0.5, le=50)
    bedrooms: list[StrictInt] = Field(default_factory=list, max_length=12)
    max_schemes: StrictInt = Field(default=4, ge=1, le=8)
    distance_band_km: float = Field(default=2, ge=0.5, le=20)
    min_sample_size: StrictInt = Field(default=5, ge=2, le=30)


class ListingView(DTO):
    id: str
    address: str | None
    rent: float | None
    currency: str
    bedrooms: float | None
    bathrooms: float | None
    layout: str | None
    latitude: float | None
    longitude: float | None
    photos: list[str]
    facilities: dict[str, bool | None]
    historical: bool
    rental_scope: str | None
    total_monthly_cost: float | None = None
    current_available: bool | None = None
    source_url: str
    map_url: str
    route_url: str | None
    observed_at: str


class RecommendationView(DTO):
    state_version: int
    recommended_ids: list[str]
    eligible_ids: list[str]
    pending_ids: list[str]
    excluded_ids: list[str]
    near_budget_ids: list[str] = Field(default_factory=list)
    budget_tolerance: dict[str, float] = Field(default_factory=dict)
    issues: list[str]
    comments: dict[str, str]
    hard_checks: dict[str, Any]
    soft_checks: dict[str, Any]
    default_order_policy: dict[str, Any] = Field(default_factory=dict)
    default_order: dict[str, Any] = Field(default_factory=dict)
    ordering_policy: str


class QueryView(DTO):
    reference: str
    state_version: int
    mode: str
    query_id: str
    rows: list[ListingView]
    overview: dict[str, Any]
    recommendation: RecommendationView | None
    pending_issues: list[Issue]
    matched_before_limit: int
    truncated: bool
    download_allowed: bool
    recommendation_notice: str | None = None


class ResultRequest(VersionRequest):
    reference: str = Field(min_length=1, max_length=96)


class CompareRequest(ResultRequest):
    listing_ids: list[str] = Field(min_length=2, max_length=5)


class ComparisonView(DTO):
    state_version: int
    rows: list[ListingView]
    differences: dict[str, list[str]]
    price_differences: dict[str, float | None]
    limitations: list[str]


class DestinationConfirm(VersionRequest):
    candidate_id: str = Field(min_length=1, max_length=500)
    user_confirmed: StrictBool
    acknowledge_ambiguity: StrictBool = False


class DestinationView(DTO):
    resolution: DestinationResolution | None
    confirmed: ConfirmedDestination | None
    session: SessionView


class RoutesRequest(ResultRequest):
    scenario: TimeScenario
    allowed_modes: list[Literal['transit', 'walk', 'bicycle', 'drive']] = Field(default_factory=list, max_length=4)
    user_consent: StrictBool = False


class RoutesView(DTO):
    routes: list[dict[str, Any]]
    overview: dict[str, Any]
    session: SessionView


class Capabilities(DTO):
    model: bool = False
    live_search: bool = False
    google_places_configured: bool = False
    maps_configured: bool
    current_snapshot_configured: bool
    languages: list[str] = Field(default_factory=lambda: ['zh-CN', 'en'])
    group_cost_allocation: Literal[False] = False
    session_storage: Literal['private_sqlite'] = 'private_sqlite'
    authentication: Literal['local_anonymous_device'] = 'local_anonymous_device'


class Metadata(DTO):
    areas: list[str]
    layouts: list[str]
    latest_period: str | None
    capabilities: Capabilities
