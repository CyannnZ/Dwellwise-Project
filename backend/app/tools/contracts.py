"""Agent boundary types; trusted policy and user approval are deliberately absent."""
from typing import Annotated, Generic, Literal, TypeVar
from pydantic import BaseModel, ConfigDict, Field, JsonValue, StrictBool, StrictInt, model_validator,field_validator
from backend.app.domain.requirements.state import FieldKey, Kind, Scope, Token
from backend.app.domain.requirements.understanding import UnderstandingItem


class Contract(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)


class ToolRequest(Contract):
    tool_name: str = Field(min_length=1, max_length=80)
    expected_state_version: StrictInt = Field(ge=0)
    arguments: dict[str, JsonValue] = Field(default_factory=dict)


class EmptyInput(Contract):
    pass


class CandidatePageInput(Contract):
    reference: Token
    offset: StrictInt = Field(default=0,ge=0)
    limit: StrictInt = Field(default=8,ge=1,le=12)
    listing_ids: list[Token] = Field(default_factory=list,max_length=12)


class CandidatePageView(Contract):
    reference: Token
    mode: str
    rows: list[dict[str,JsonValue]]
    total_count: StrictInt
    next_offset: StrictInt | None
    selection_method: str


class ProposedChange(Contract):
    field: FieldKey
    operation: Literal['set', 'withdraw', 'skip', 'uncertain', 'explore'] = 'set'
    value: JsonValue = None
    kind: Kind = 'unknown'
    scope: Scope = Field(default_factory=Scope)

    @model_validator(mode='after')
    def shape(self):
        if self.operation in ('set', 'explore'):
            if self.value is None or self.kind == 'unknown':
                raise ValueError('Set proposals need a value and kind')
        elif self.value is not None or self.kind != 'unknown':
            raise ValueError('Clear proposals cannot carry a value or kind')
        return self


class ProposalInput(Contract):
    user_event_ref: Token
    changes: list[ProposedChange] = Field(min_length=1, max_length=32)
    understanding: list[UnderstandingItem] = Field(default_factory=list,max_length=64)

    @model_validator(mode='after')
    def unique_fields(self):
        if len({change.field for change in self.changes}) != len(self.changes):
            raise ValueError('A proposal cannot change the same field twice')
        return self


class ProposalView(ProposalInput):
    proposal_ref: Token
    state_version: StrictInt
    status: Literal['intent_only'] = 'intent_only'
    executed: Literal[False] = False


class EvidenceInput(Contract):
    city: str = Field(default='New York City', min_length=1, max_length=100)
    area_id: str | None = Field(default=None, min_length=1, max_length=100)
    borough: str | None = Field(default=None, min_length=1, max_length=100)
    layout: str = Field(default='All', min_length=1, max_length=40)
    period: str | None = Field(default=None, pattern=r'^\d{4}-\d{2}$')
    question: str = Field(default='', max_length=4000)
    locale: str = Field(default='zh-CN', min_length=1, max_length=35)
    retrieval_query: str | None = Field(default=None, max_length=1000)
    period_metric: Literal['median_asking_rent', 'rental_inventory'] = 'median_asking_rent'

    @field_validator('area_id','borough')
    @classmethod
    def normalize_area(cls,value):
        if value is None:return value
        from data_pipeline.area_query import canonical_area
        return canonical_area(value.replace('_',' '))

    @field_validator('layout')
    @classmethod
    def normalize_layout(cls,value):
        from data_pipeline.market_rules import normalize_scope
        return normalize_scope('',value)[1]

    @field_validator('period')
    @classmethod
    def valid_month(cls,value):
        if value is not None and not 1<=int(value[5:7])<=12:
            raise ValueError('Use a real calendar month YYYY-MM')
        return value

    @model_validator(mode='after')
    def area_or_borough(self):
        if self.area_id is not None and self.borough is not None:
            raise ValueError('Choose area or borough')
        return self


class EvidencePacket(Contract):
    schema_version: Literal[1]
    city: str
    response_language: str
    market: dict[str, JsonValue]
    knowledge: dict[str, JsonValue]
    sources: list[dict[str, JsonValue]]
    limitations: list[str]
    external_calls_made: Literal[False]
    snapshot_id: str


class EvidenceBatchInput(Contract):
    queries: list[EvidenceInput] = Field(min_length=1,max_length=6)


class MarketComparisonInput(Contract):
    areas: list[str] = Field(min_length=1,max_length=4)
    layouts: list[str] = Field(min_length=1,max_length=3)
    period: str | None = Field(default=None,pattern=r'^\d{4}-\d{2}$')
    locale: str = Field(default='zh-CN',max_length=35)

    @model_validator(mode='after')
    def distinct_scopes(self):
        if len(set(self.areas))!=len(self.areas) or len(set(self.layouts))!=len(self.layouts):
            raise ValueError('Use distinct areas and layouts')
        return self


class EvidenceBatchItem(Contract):
    query_index: StrictInt
    status: Literal['success','unavailable','rejected']
    error_code: str | None
    evidence: EvidencePacket | None


class EvidenceBatchView(Contract):
    items: list[EvidenceBatchItem]
    external_calls_made: Literal[False] = False


class LivingOptionsInput(Contract):
    area_id: str = Field(min_length=2, max_length=60)
    period: str | None = Field(default=None, pattern=r'^\d{4}-\d{2}$')


class LivingOption(Contract):
    arrangement: Literal['solo_whole_unit', 'co_lease_whole_unit', 'room_in_shared_unit']
    layout: str | None
    people: int
    status: str
    whole_unit_median: float | None = None
    per_person_equal_split: float | None = None
    split_basis: Literal['whole_unit_price', 'equal_split_assumption', 'not_available']
    listings_seen: float | None = None
    period: str | None = None
    source_url: str | None = None
    evidence_id: str | None = None
    note: str


class LivingOptionsView(Contract):
    area_id: str
    period: str
    options: list[LivingOption]
    sources: list[dict]
    limitations: list[str]
    external_calls_made: Literal[False] = False


class InventoryInput(Contract):
    center_kind: Literal['statistical', 'destination'] = 'statistical'
    radius_km: float = Field(default=8, ge=0.5, le=50)
    bedrooms: list[StrictInt] = Field(default_factory=list, max_length=12)


class ResultInput(Contract):
    reference: Token


class ComparisonInput(ResultInput):
    listing_ids: list[Token] = Field(min_length=2, max_length=5)

    @model_validator(mode='after')
    def distinct(self):
        if len(set(self.listing_ids)) != len(self.listing_ids):
            raise ValueError('Distinct listing IDs required')
        return self


AreaRef = Annotated[str, Field(min_length=2, max_length=60)]
# Areas searched in parallel by one call; recovery may add up to the per-turn search count.
MAX_PARALLEL_AREAS = 3


class WebSearchInput(Contract):
    """Only areas are model-chosen; conditions come from the requirement contract.

    area_ids are searched in parallel. fallback_area_ids are nearby catalog areas the host may
    search in its one bounded recovery round when too few viable listings come back; the host
    never uses them outside a hard area limit the user set."""
    area_id: AreaRef | None = None
    area_ids: list[AreaRef] = Field(default_factory=list, max_length=MAX_PARALLEL_AREAS)
    fallback_area_ids: list[AreaRef] = Field(default_factory=list, max_length=4)
    max_leads: StrictInt = Field(default=8, ge=1, le=10)

    @model_validator(mode='after')
    def some_area(self):
        if not self.areas():
            raise ValueError('Give area_ids (or area_id)')
        if len(self.areas()) > MAX_PARALLEL_AREAS:
            raise ValueError('At most 3 areas per search')
        return self

    def areas(self):
        """Requested areas in order, without repeats (area_id first for older callers)."""
        return list(dict.fromkeys(([self.area_id] if self.area_id else []) + list(self.area_ids)))


class SearchCondition(Contract):
    field: str
    kind: Literal['hard', 'soft']
    value: JsonValue


class LeadFit(Contract):
    group: Literal['recommended', 'near_budget', 'needs_check']
    hard_met: list[str] = Field(default_factory=list)
    hard_near: list[str] = Field(default_factory=list)
    hard_unknown: dict[str, str | None] = Field(default_factory=dict)
    soft_met: list[str] = Field(default_factory=list)
    soft_missed: list[str] = Field(default_factory=list)
    soft_unknown: list[str] = Field(default_factory=list)
    # Hard conditions the page does not state but that do not hold the lead back (move-in date):
    # kept so a later message to the publisher can ask about them.
    ask_publisher: list[str] = Field(default_factory=list)
    order_basis: str
    # verified_match: every confirmed must-have is met by facts the host itself read on the page;
    # potential_match: nothing fails, but a must-have is only near (rent tolerance), not stated on the
    # page (move-in) or read only by the hosted search; missing_info: a must-have is unknown or a
    # risk/availability review is pending. Never "meets all must-haves" unless verified_match.
    match_level: Literal['verified_match', 'potential_match', 'missing_info'] = 'missing_info'
    unverified_must_haves: list[str] = Field(default_factory=list)


class ListingLead(Contract):
    observed_at: str | None = None
    availability_evidence: str | None = None
    floor_area: str | None = None
    photos: list[str] = Field(default_factory=list,max_length=12)
    lead_ref: Token
    url: str = Field(min_length=8, max_length=600)
    domain: str = Field(min_length=3, max_length=120)
    title: str = Field(max_length=200)
    listed_rent: float | None = Field(default=None, gt=0, lt=100000)
    currency: Literal['USD'] | None = None
    # Net effective = free months spread over the lease; a lower bound of the contract rent, never the rent.
    net_effective_rent: float | None = Field(default=None, gt=0, lt=100000)
    rent_basis: Literal['base', 'net_effective', 'unknown'] = 'unknown'
    # A concession the page shows now ({text, seen_at}); not promised for the user's start date.
    concession: dict[str, JsonValue] | None = None
    offer_note: str | None = Field(default=None, max_length=600)
    # Stated move-in date {date, immediate, text, seen_by: host|provider}; only host-seen dates decide fit.
    available_on: dict[str, JsonValue] | None = None
    # Publisher phone/email as the page shows them, for "contact the building".
    contact: dict[str, JsonValue] | None = None
    move_in_note: str | None = Field(default=None, max_length=600)
    bedrooms: StrictInt | None = Field(default=None, ge=0, le=20)
    bathrooms: float | None = Field(default=None, ge=0, le=20)
    unit_kind: Literal['whole_unit', 'room', 'unknown'] = 'unknown'
    neighborhood: str | None = Field(default=None, max_length=80)
    address_text: str | None = Field(default=None, max_length=160)
    availability_claim: str | None = Field(default=None, max_length=160)
    fees_mentioned: str | None = Field(default=None, max_length=240)
    summary: str = Field(default='', max_length=400)
    source_type: Literal['listing_platform', 'property_manager', 'broker', 'classifieds', 'private_landlord', 'unknown'] = 'unknown'
    # Unit number or floor-plan name when the lead is one row of an availability page.
    unit_label: str | None = Field(default=None, max_length=60)
    # How the opened page supports "still for rent" (see skills/listing_page_reading).
    availability_basis: Literal['explicit', 'listed_by_publisher', 'unstated_private'] = 'explicit'
    # Who saw this unit on its page: host tiers (static / rendered) or only the hosted search (provider).
    verification: dict[str, JsonValue] | None = None
    known_platform: StrictBool = False
    # Model publisher label vs host platform list; display only, never drops or re-rates a lead.
    source_type_review: Literal['consistent', 'disputed', 'unverified'] = 'unverified'
    # Host request to the page: ok, or unverified when the site blocked/timeout. Dead pages are dropped.
    link_status: Literal['ok', 'unverified', 'not_checked'] = 'not_checked'
    risk_level: Literal['low', 'medium', 'high'] = 'low'
    risk_signals: list[Literal['contact_suspicious', 'upfront_payment', 'incomplete_info', 'cross_site_conflict',
                               'price_far_below_market']] = Field(default_factory=list, max_length=5)
    risk_notes: list[str] = Field(default_factory=list, max_length=5)
    market_reference: dict[str, JsonValue] | None = None
    # Host check against confirmed conditions (engine three-state checks); absent when not applied.
    fit: LeadFit | None = None
    # The catalog area whose search found this lead (several areas may be searched in one call).
    search_area: str | None = Field(default=None, max_length=60)
    # Short verbatim phrases the hosted search copied from the page (light/windows/exposure; office,
    # den or desk space). Page wording as reported by the search, not checked by the host.
    light_note: str | None = Field(default=None, max_length=160)
    workspace_note: str | None = Field(default=None, max_length=160)
    # TravelTime commute to the confirmed destination, computed this turn: {status, modes:[{mode,
    # status, minutes}], straight_line_km, destination, scenario, source, verified, calculated_at}.
    # Unknown stays unknown with a status reason; never a promise of the actual trip.
    commute: dict[str, JsonValue] | None = None
    data_mode: Literal['live_web_search_lead'] = 'live_web_search_lead'
    verified: Literal[False] = False


class WebSearchView(Contract):
    status: Literal['ok', 'no_results']
    area_id: str
    searched_at: str
    leads: list[ListingLead]
    conditions_used: list[SearchCondition]
    search_calls: StrictInt
    sources_consulted: StrictInt
    source_domains: list[str]
    dropped_leads: StrictInt
    dropped_reasons: dict[str, StrictInt] = Field(default_factory=dict)
    search_scope: Literal['open_web', 'allowlist']
    estimated_cost_usd: float | None
    cost_basis: Literal['estimated', 'calls_only', 'unknown']
    limitations: list[str]
    # Registered candidate set for compare_candidates / request_recommendations; valid for this requirement version.
    candidate_reference: Token | None = None
    fit_status: Literal['applied', 'requirements_pending', 'not_applied', 'unavailable'] = 'not_applied'
    fit_summary: dict[str, StrictInt] = Field(default_factory=dict)
    # Provider built-in actions by type (search / open_page / find_in_page); counts only.
    provider_actions: dict[str, StrictInt] = Field(default_factory=dict)
    # Host page reader counts: matched per tier, unread reasons (no URLs).
    page_reader: dict[str, JsonValue] = Field(default_factory=dict)
    # Every area search this call ran: [{area_id, round, focus, status, lead_count, error_code}].
    areas_searched: list[dict[str, JsonValue]] = Field(default_factory=list)
    # What was covered and why the search stopped; what was broadened (never a hard condition).
    coverage: dict[str, JsonValue] = Field(default_factory=dict)
    # Host-built side-by-side of the viable listings (rent, commute, workspace, light, availability).
    shortlist: dict[str, JsonValue] | None = None
    # TravelTime commute run for these leads: status and request counts only (lead_commute.attach).
    commute: dict[str, JsonValue] = Field(default_factory=dict)
    external_calls_made: Literal[True] = True


class HomeDecisionInput(Contract):
    listing_urls: list[Annotated[str, Field(min_length=8, max_length=600)]] = Field(min_length=1, max_length=3)
    walk_home_quote: str | None = Field(default=None, min_length=2, max_length=240)
    grocery_quote: str | None = Field(default=None, min_length=2, max_length=240)
    environment_quote: str | None = Field(default=None, min_length=2, max_length=240)
    leave_at: str | None = Field(default=None, pattern=r'^([01]\d|2[0-3]):[0-5]\d$')
    sleep_hours: list[Annotated[StrictInt, Field(ge=0, le=23)]] | None = Field(default=None, min_length=2, max_length=2)
    one_way_trips_per_month: StrictInt | None = Field(default=None, ge=1, le=124)

    @model_validator(mode='after')
    def distinct(self):
        if len(set(self.listing_urls)) != len(self.listing_urls):
            raise ValueError('Each home must be distinct')
        if self.sleep_hours and self.sleep_hours[0] == self.sleep_hours[1]:
            raise ValueError('Different start and end hours required')
        return self


class HomeDecisionView(Contract):
    status: Literal['ok','partial']
    checked_at: str
    homes: list[dict[str, JsonValue]]
    differences: list[dict[str, JsonValue]]
    limitations: list[str]
    simulated: StrictBool = False


class ListingCommuteInput(Contract):
    """One listing to/from the confirmed destination. Times are New York local time.
    Exactly one of: listing_url (a listing the host showed), or address (a listing the user named or
    shared themselves, copied from the user's own words this turn)."""
    listing_url: str | None = Field(default=None, min_length=8, max_length=600)
    address: str | None = Field(default=None, min_length=5, max_length=160)
    modes: list[Literal['transit', 'walk', 'drive']] = Field(min_length=1, max_length=3)
    direction: Literal['to_destination', 'from_destination'] = 'to_destination'
    day: str | None = Field(default=None, pattern=r'^\d{4}-\d{2}-\d{2}$')
    time: str | None = Field(default=None, pattern=r'^([01]\d|2[0-3]):[0-5]\d$')

    @model_validator(mode='after')
    def distinct_modes(self):
        if len(set(self.modes)) != len(self.modes):
            raise ValueError('Duplicate modes')
        if (self.listing_url is None) == (self.address is None):
            raise ValueError('Give exactly one of listing_url or address')
        return self


class ListingCommuteView(Contract):
    status: Literal['ok', 'no_result', 'destination_required', 'destination_not_located', 'listing_not_shown',
                    'address_not_in_message', 'listing_not_located', 'time_out_of_range', 'limit_reached', 'unavailable', 'error']
    error_code: str | None = None
    listing_url: str | None = None
    listing_address: str | None = None
    # shown_listing: found by the host search; user_message: an address the user wrote this turn.
    listing_source: Literal['shown_listing', 'user_message'] | None = None
    destination: str | None = None
    direction: Literal['to_destination', 'from_destination']
    # {kind: arrival|departure, at, label}; the default is a stated assumption, never the user's schedule.
    scenario: dict[str, JsonValue]
    # [{mode, status, minutes, parts: [{mode, instructions, minutes, distance_meters, line, departure_stop, arrival_stop}]}]
    journeys: list[dict[str, JsonValue]] = Field(default_factory=list)
    straight_line_km: float | None = None
    source: Literal['TravelTime'] = 'TravelTime'
    calculated_at: str
    request_ids: list[str] = Field(default_factory=list)
    request_count: StrictInt = 0
    simulated: StrictBool = False
    limitations: list[str] = Field(default_factory=list)


class ApplyProposalInput(Contract):
    proposal_ref: Token


class ConfirmDestinationInput(Contract):
    candidate_id: str = Field(min_length=1, max_length=500)
    user_confirmed: StrictBool
    acknowledge_ambiguity: StrictBool = False


class OverviewView(Contract):
    reference: Token
    overview_kind: Literal['sample_exploration'] = 'sample_exploration'
    overview: dict[str, JsonValue]


T = TypeVar('T')


class ToolResult(Contract, Generic[T]):
    schema_version: Literal['dwellwise.tool_result.v1'] = 'dwellwise.tool_result.v1'
    tool_name: str
    execution_status: Literal['success', 'rejected', 'unavailable', 'error']
    business_status: str
    state_version: StrictInt
    result_ref: str | None = None
    data_mode: str
    payload: T | None = None
    evidence_refs: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    error_code: str | None = None
    validation_errors: list[dict[str,JsonValue]] = Field(default_factory=list)
    run_id: str
    task_id: str
    step: StrictInt

    @model_validator(mode='after')
    def coherent(self):
        if self.execution_status == 'success' and (self.payload is None or self.result_ref is None):
            raise ValueError('Successful execution needs a payload and registered reference')
        if self.execution_status != 'success' and (self.payload is not None or self.result_ref is not None):
            raise ValueError('Failed execution must not release a success payload')
        return self
