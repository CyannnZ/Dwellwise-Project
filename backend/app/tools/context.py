"""Trusted host configuration, never included in model tool schemas."""
from dataclasses import dataclass, field
from typing import Callable, Literal
from backend.app.domain.market.contracts import TimeScenario
from backend.app.repositories.market import DataStore
from ..core.config import Settings
from ..sessions.store import Session


@dataclass(frozen=True)
class MapPermission:
    destination_version: int | None = None
    allow_geocoding: bool = False
    route_reference: str | None = None
    route_scenario: TimeScenario | None = None
    allowed_modes: tuple[str, ...] = ()


@dataclass
class ToolContext:
    session: Session
    settings: Settings
    inventory_mode: Literal['historical_demo', 'current_sample'] = 'historical_demo'
    user_event_refs: frozenset[str] = frozenset()
    maps: MapPermission = field(default_factory=MapPermission)
    evidence_store: DataStore | None = None
    evidence_data_mode: Literal['local_warehouse', 'synthetic_fixture'] = 'local_warehouse'
    travel_authorized: bool = False
    advisor_turn: bool = False
    max_calls: int = 32
    source_segments: list[dict] = field(default_factory=list)
    # Hosted search client (OpenAIClient.web_search). None keeps live search unavailable.
    search_client: object | None = None
    # url -> 'ok' | 'dead' | 'moved_away' | 'unverified'. None skips the host link check (tests, offline).
    link_checker: object | None = None
    # PageReader or a batch callable. None: only pages the hosted search opened count.
    page_reader: object | None = None
    on_listing_preview: Callable[[dict], None] | None = None
    cancelled: Callable[[], bool] | None = None

    def __post_init__(self):
        if self.inventory_mode not in ('historical_demo', 'current_sample'):
            raise ValueError('Unsupported inventory mode')
        if self.evidence_data_mode not in ('local_warehouse', 'synthetic_fixture'):
            raise ValueError('Unsupported evidence data mode')
        if type(self.max_calls) is not int or not 1 <= self.max_calls <= 200:
            raise ValueError('Invalid host call budget')
