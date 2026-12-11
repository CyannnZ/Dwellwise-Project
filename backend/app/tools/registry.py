"""Immutable tool catalogue. Discovery metadata never grants execution authority."""
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal
from pydantic import BaseModel
from ..schemas import SessionView, QueryView, RecommendationView, ComparisonView, DestinationView, RoutesView, UpdateView
from ..domain.market.travel_contracts import AdvisorPlaceSearch, AdvisorPlaceView, PlaceSearch, NearbySearch, PlaceConfirmation, TravelSearch, TravelView
from .contracts import (EmptyInput, CandidatePageInput, CandidatePageView, ProposalInput, ProposalView, EvidenceInput, EvidencePacket,EvidenceBatchInput,EvidenceBatchView,MarketComparisonInput,
    InventoryInput, ResultInput, ComparisonInput, OverviewView, ApplyProposalInput,
    ConfirmDestinationInput, ToolResult, LivingOptionsInput, LivingOptionsView, WebSearchInput, WebSearchView,
    ListingCommuteInput, ListingCommuteView, HomeDecisionInput, HomeDecisionView)


@dataclass(frozen=True)
class ToolSpec:
    name: str
    audience: Literal['model', 'workflow']
    implementation: Literal['implemented', 'partial', 'planned']
    description: str
    input_model: type[BaseModel] | None
    output_model: type[BaseModel] | None
    handler: str | None
    source: str
    limitation: str = ''
    capability: Literal['local', 'geocoding', 'routes', 'live_search', 'travel', 'advisor_places', 'listing_commute'] = 'local'

    def metadata(self):
        return {'name': self.name, 'audience': self.audience, 'implementation': self.implementation,
                'description': self.description, 'source': self.source, 'limitation': self.limitation,
                'capability': self.capability,
                'input_schema': self.input_model.model_json_schema() if self.input_model else None,
                'output_schema': ToolResult[self.output_model].model_json_schema() if self.output_model else None}


_SPECS = [
    *[ToolSpec(name,'workflow','implemented',description,input_type,TravelView,handler,
        'backend/app/tools/travel.py','Location exploration; unknowns stay unknown, and formal requirements still need separate confirmation.','travel')
      for name,description,input_type,handler in [
        ('travel_search_places','Search address or venue candidates within a city.',PlaceSearch,'travel_search_places'),
        ('travel_nearby','Find places of a selected type near a confirmed location.',NearbySearch,'travel_nearby'),
        ('travel_confirm_place','The user picks a location after reviewing the candidate.',PlaceConfirmation,'travel_confirm_place'),
        ('travel_isochrone','Commute reach for a given time window, mode and threshold.',TravelSearch,'travel_isochrone'),
        ('travel_matrix','Batch travel times from a confirmed origin.',TravelSearch,'travel_matrix'),
        ('travel_route','Step-by-step route between confirmed endpoints.',TravelSearch,'travel_route')]],
    ToolSpec('travel_find_destination', 'model', 'implemented',
        'Look up, in New York, the commute destination mentioned this turn. query copies the store, institution or address exactly as written; source_ref binds that source segment; area_hint may copy the neighbourhood wording from this turn; detail_hint copies, exactly as written, the school, department, programme or team the user named with the place (e.g. "architecture" in "I study architecture at NYU"), and the host searches the place together with it, falling back to the place name alone if that finds nothing. purpose is school, work or other as the user said, or empty when unknown. '
        'To refresh the confirmed project destination, use advisor_intake.saved_destination_ref as source_ref and leave all other fields empty. The host searches the saved address. '
        'If the original name is in a non-Latin script and the place has a widely used English or romanized name, put that name in alternate_query (never add a street number, branch or code the user did not give). '
        'Set broad_place true only when the words name a broad place (a district or area such as Chinatown or Harlem) rather than a store, institution, building or address; the host then returns the matching places so the user can say which one.',
        AdvisorPlaceSearch, AdvisorPlaceView, 'travel_find_destination', 'backend/app/tools/travel.py',
        'Once per turn; if the original name finds nothing, the host tries alternate_query once. The user checks the candidates.', 'advisor_places'),
    ToolSpec('query_market_comparison','model','implemented','Compare several areas and layouts in one call: areas x layouts (up to 4 areas, 3 layouts), same month, from the local warehouse.',
             MarketComparisonInput,EvidenceBatchView,'market_comparison','backend/app/tools/handlers.py:market_comparison',
             'At most 12 scopes, each keeping its own source and status; not room prices and not current available inventory.'),
    ToolSpec('compare_living_options','model','implemented',
             'For one area and month, compare living alone in a whole unit with co-leasing a whole unit: Studio, 1-bed and 2-bed whole-unit medians, plus equal-split scenarios of 2-bed / 2 and 3-bed+ / 3. Use it for "share or live alone, and what does each cost".',
             LivingOptionsInput,LivingOptionsView,'living_options','backend/app/tools/handlers.py:living_options',
             'Per-person amounts assume an equal split and are not room market prices; room prices need a live listing search, not connected yet.'),
    ToolSpec('get_market_evidence_batch','model','implemented','Batch up to 6 explicit scopes from the local warehouse in one call; areas and layouts come from the host catalog.',
             EvidenceBatchInput,EvidenceBatchView,'evidence_batch','backend/app/tools/handlers.py:evidence_batch',
             'Each scope has its own status; whole-unit rent cannot be converted into room prices; no web search.'),
    ToolSpec('get_candidate_page', 'model', 'implemented', 'Read a page of this turn\'s candidate query, or details for listing_ids that exist in it; order is unchanged.',
             CandidatePageInput,CandidatePageView,'candidate_page','backend/app/tools/handlers.py:candidate_page',
             'Needs a reference valid for the current version; historical ads do not prove current availability.'),
    ToolSpec('get_requirements', 'model', 'implemented', 'Read the current requirements; never fills in default choices.', EmptyInput, SessionView,
             'requirements', 'backend/app/services/product.py:session_view', 'Group budget and split fields are not finished.'),
    ToolSpec('propose_requirement_update', 'model', 'implemented', 'Register a change proposal bound to a user event; does not change state.', ProposalInput, ProposalView,
             'propose', 'backend/app/tools/handlers.py:propose', 'The trusted host checks meaning and gets the user\'s approval; no automatic multilingual parsing.'),
    ToolSpec('get_market_evidence', 'model', 'implemented', 'Get market or knowledge evidence from the warehouse through the existing trace.', EvidenceInput, EvidencePacket,
             'evidence', 'data_pipeline/agent.py:build_agent_evidence', 'Statistics are not current unit inventory; unknown or stale values are never backfilled.'),
    ToolSpec('resolve_destination', 'model', 'implemented', 'Request destination candidates; cannot confirm a location itself.', EmptyInput, DestinationView,
             'resolve', 'backend/app/services/product.py:resolve_destination', 'External map calls are off by default; needs host authorization and an available service.', 'geocoding'),
    ToolSpec('query_commutes', 'model', 'partial', 'Request commute results for authorized candidates, modes and time window.', ResultInput, RoutesView,
             'commutes', 'backend/app/services/product.py:commute_routes', 'Routes are not fully wired into recommendation facts; time window and modes are bound by the host.', 'routes'),
    ToolSpec('build_area_options', 'workflow', 'partial', 'Build exploration options from a registered sample query.', ResultInput, OverviewView,
             'overview', 'backend/app/domain/market/overview.py:build_overview', 'Sample exploration only, not an area recommendation based on formal statistics.'),
    ToolSpec('build_search_plan', 'workflow', 'planned', 'Build a search plan that has passed readiness checks.', None, None, None,
             'docs/AGENT_ARCHITECTURE.md', 'No executor or final parameter contract yet.'),
    ToolSpec('query_candidate_inventory', 'model', 'implemented', 'Request normalized candidates in the host-chosen mode for this session; the spatial range is for exploration only.', InventoryInput, QueryView,
             'inventory', 'backend/app/services/product.py:query_inventory', 'Historical demo by default; tool arguments cannot switch to current inventory.'),
    ToolSpec('request_recommendations', 'model', 'implemented', 'Ask the workflow to apply the existing hard-condition and explicit soft-goal rules.', ResultInput, RecommendationView,
             'recommendations', 'backend/app/tools/handlers.py:recommendations', 'Registered candidates only; no weights, relaxation parameters or model-made listings.'),
    ToolSpec('assess_and_recommend', 'workflow', 'implemented', 'Run the existing deterministic recommendation and three-state hard-condition check.', ResultInput, RecommendationView,
             'recommendations', 'backend/app/domain/recommendations/engine.py:recommend', 'Dynamic pages, rooms, group costs and full route support are still to be built.'),
    ToolSpec('compare_candidates', 'model', 'implemented', 'Request a factual comparison of 2-5 eligible candidates from the current result.', ComparisonInput, ComparisonView,
             'comparison', 'backend/app/services/product.py:compare', 'Historical samples, or a web-search batch via its candidate_reference; candidates still to be checked never pass as meeting hard conditions.'),
    ToolSpec('search_listing_pages', 'model', 'implemented',
             'Search the web for current listing leads. area_ids: 1-3 market catalog areas searched in parallel (when the user wants options, '
             'give the 2-3 most relevant areas at once instead of one per turn). fallback_area_ids: up to 4 nearby catalog areas, nearest first, '
             'that the host may search on its own if fewer than 3 viable listings come back (never outside an area list the user made firm). '
             'The host builds the search conditions from the saved requirements, and no conditions can be added or relaxed. '
             'Not for questions about a listing already shown: answer those from shown_listings; a new search returns other listings.',
             WebSearchInput, WebSearchView, 'search_listings', 'backend/app/tools/web_search.py',
             'One call per turn (several areas plus at most one host recovery round, within the per-turn search limit); results are unverified leads. '
             'Price, availability and fees are as stated on the page; anything not stated stays unknown. '
             'The host checks kept leads against confirmed conditions (fit.group; fit.match_level verified_match / potential_match / missing_info; '
             'hard failures are dropped and counted in coverage.hard_failures_by_field), reports coverage, builds a shortlist comparison '
             'when 2+ listings are viable, and returns candidate_reference for compare_candidates.', 'live_search'),
    ToolSpec('compare_homes', 'model', 'implemented',
             'Use once for a decision between shown listings. listing_urls in user order. No external calls for price differences. '
             'Optional checks only if relevant to this decision: copy exact short user phrases from this request into walk_home_quote '
             '(walk back), grocery_quote (groceries on foot on the way home), environment_quote (noise, roads or construction). '
             'Use leave_at HH:MM New York time and sleep_hours [start,end] in 24-hour whole hours only if stated. '
             'one_way_trips_per_month only if explicitly given. Omit other options. No store opening hours.',
             HomeDecisionInput, HomeDecisionView, 'compare_homes', 'backend/app/tools/home_decision.py',
             'Shows differences and limited outdoor signals, never an indoor noise measurement, ranking or lease verification.'),
    ToolSpec('listing_commute', 'model', 'implemented',
             'TravelTime route between one listing and the confirmed destination. The listing is either one the host showed (listing_url exactly as in '
             'shown_listings or this turn\'s search) or one the user found and named themselves, e.g. a link or screenshot they shared (address: '
             'the street address copied exactly as the user wrote it; never ask the user for a link when they gave the address). Returns: minutes per mode and the legs (line, stops, walking). Use it when the user '
             'asks how long such a listing takes (any listing without a commute yet, another mode, another time, the other direction, or step by step). '
             'direction: to_destination (arrival time) or from_destination (departure time). day (YYYY-MM-DD) and time (HH:MM, New York) '
             'only when the user said them; omitted means the next weekday, arriving 09:00 / leaving 18:00. '
             'Only for a route or commute comparison, not deciding which homes to tour. Call once per home with modes in preference order. A soft walking preference on a general commute question means walk then transit, unless restricted. For a single mode at one home reuse shown_listings if sufficient.',
             ListingCommuteInput, ListingCommuteView, 'listing_commute', 'backend/app/tools/travel.py:listing_commute',
             'At most 3 calls per turn; each geocodes the listing (and the destination once) and requests one TravelTime route, '
             'counted against the local quota. Only numbered street addresses are located. An estimate, not a live trip; '
             'it never changes requirements.', 'listing_commute'),
    ToolSpec('read_listing_page', 'model', 'planned', 'Controlled reading of a specific listing page.', None, None, None,
             'docs/AGENT_ARCHITECTURE.md', 'Page reading is not implemented or enabled.', 'live_search'),
    ToolSpec('query_listing_feed', 'model', 'planned', 'Query an actually connected structured listing source.', None, None, None,
             'docs/AGENT_ARCHITECTURE.md', 'A local authorized snapshot is not a feed; not implemented.', 'live_search'),
    ToolSpec('normalize_listing_observations', 'workflow', 'planned', 'Normalize dynamic page facts with field-level sources.', None, None, None,
             'docs/AGENT_ARCHITECTURE.md', 'Existing cleaning does not mean general web extraction is done.'),
    ToolSpec('apply_requirement_update', 'workflow', 'implemented', 'Apply a proposal that exactly matches the object the trusted host approved.', ApplyProposalInput, UpdateView,
             'apply_proposal', 'backend/app/services/product.py:apply_approved_requirements', 'Never accepts approvals, sources or confirmations generated by the model.'),
    ToolSpec('confirm_destination', 'workflow', 'implemented', 'Receive the destination choice and confirmation from the trusted UI.', ConfirmDestinationInput, DestinationView,
             'confirm', 'backend/app/services/product.py:confirm_destination', 'Not a model tool; simulated locations can never become real confirmations.'),
]
if len({spec.name for spec in _SPECS}) != len(_SPECS):
    raise RuntimeError('Duplicate tool name')
REGISTRY = MappingProxyType({spec.name: spec for spec in _SPECS})


def catalog():
    """Includes planned/internal capabilities for documentation, never model exposure."""
    return [spec.metadata() for spec in REGISTRY.values()]
