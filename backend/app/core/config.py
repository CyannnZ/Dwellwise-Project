"""Explicit server configuration. No secrets or database paths in browser DTOs."""
from dataclasses import dataclass, field, replace
import os
from pathlib import Path
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[3]
# DWELLWISE_MIXED_MODELS: which hosted model serves each role. Each has its own price file under data/pricing.
MIXED_ROLE_MODELS = {'advisor': 'gpt-6.2-sol', 'location_followup': 'gpt-6-luna', 'listing_search': 'gpt-6.1-terra'}


@dataclass(frozen=True)
class Settings:
    database: Path = ROOT / 'data/warehouse/dwellwise.sqlite3'
    trace_dir: Path = ROOT / 'runs/traces'
    frontend_dist: Path = ROOT / 'frontend/dist'
    private_database: Path = ROOT / 'data/private/app_state.sqlite3'
    admin_password: str | None = field(default=None, repr=False)
    budget_enabled: bool = False
    admin_eval_dir: Path = ROOT / 'runs/admin'
    google_maps_proxy_key: str | None = field(default=None, repr=False)
    google_places_per_minute: int = 10
    google_places_daily_requests: int = 50
    traveltime_app_id: str | None = field(default=None, repr=False)
    traveltime_api_key: str | None = field(default=None, repr=False)
    traveltime_hpm: int = 60
    traveltime_daily_requests: int = 300
    inventory_path: Path | None = field(default=None, repr=False)
    openai_api_key: str | None = field(default=None, repr=False)
    openai_model: str | None = None
    mixed_models: bool = False
    model_pricing_path: Path | None = None
    agent_max_steps: int = 10
    agent_max_tools: int = 12
    agent_timeout_seconds: float = 120
    model_timeout_seconds: float = 35
    agent_token_budget: int = 50000
    # Weight of a cached input token against agent_token_budget (0-1). None = the price ratio from
    # the model pricing file (cached / input); no pricing file = 1 (no discount).
    agent_cached_token_weight: float | None = None
    # Reasoning effort for advisor calls. Unset, the provider default spent 6-13 s per call on
    # reasoning before the first word (traces, 2026-12-01); the host enforces the rules itself.
    agent_reasoning_effort: str | None = 'low'
    # Send every advisor tool on each call (fixed, cacheable prefix) and restrict calls with the
    # provider's tool_choice allowed_tools. If the provider rejects that parameter, the client falls
    # back to the per-call tool list for the rest of the process. The host still checks every call.
    agent_fixed_tool_catalog: bool = True
    # Hosted OpenAI web_search, off by default. The provider runs the search; the
    # host enforces gates, reservations and post-validation (backend/app/tools/web_search.py).
    web_search_enabled: bool = False
    # Optional provider-side restriction; empty means open web.
    web_search_allowed_domains: tuple[str, ...] = ()
    # Host-side drop list; subdomains included.
    web_search_blocked_domains: tuple[str, ...] = ()
    web_search_max_calls_per_turn: int = 3
    web_search_daily_call_limit: int = 60
    web_search_daily_usd_limit: float | None = None
    web_search_price_per_1k_calls: float | None = None
    web_search_context_size: str = 'low'
    web_search_max_output_tokens: int = 4000
    # Reasoning effort for the isolated search request only; the host re-reads every unit
    # page itself, so the provider model does not need to deliberate over each page.
    web_search_reasoning_effort: str | None = 'low'
    # The search has its own clock and does not count against agent_timeout_seconds.
    web_search_timeout_seconds: float = 90
    # One search_listing_pages call may cover several areas in parallel (one provider request per
    # area, each against the local quota). The host may add one bounded recovery round (nearby
    # areas the model named, or other listing sources in the same areas) when too few viable
    # listings came back. All area searches of one turn together stay within this count and the
    # search wall-clock budget below; there is no retry of a failed request.
    web_search_max_searches_per_turn: int = 5
    web_search_recovery_rounds: int = 1
    web_search_turn_seconds: float = 160
    # Place search when the map provider is busy or failing (user decision 2026-11-28): retry in
    # the turn after these waits (seconds) while the total stays within the turn budget, then keep
    # trying in a background watch that posts the outcome to the chat. Every attempt goes through
    # the provider's local quota; the daily quota and credential failures still stop at once.
    place_retry_waits: tuple[float, ...] = (3.0, 10.0)
    place_retry_turn_budget_seconds: float = 20
    place_watch_enabled: bool = True
    place_watch_interval_seconds: float = 60
    place_watch_max_attempts: int = 10
    place_watch_max_seconds: float = 900

    def __post_init__(self):
        # Upper bounds keep a mistyped .env value from turning the local ceiling into "unlimited".
        if not 1 <= self.google_places_per_minute <= 60 or not 1 <= self.google_places_daily_requests <= 2000:
            raise ValueError('Invalid Google Places local limits')
        if not 1 <= self.traveltime_hpm <= 120 or not 1 <= self.traveltime_daily_requests <= 10000:
            raise ValueError('Invalid TravelTime local limits')
        if not 1 <= self.web_search_max_calls_per_turn <= 5 or not 1 <= self.web_search_daily_call_limit <= 2000:
            raise ValueError('Invalid web search call limits')
        if self.web_search_context_size not in ('low', 'medium', 'high'):
            raise ValueError('Invalid web search context size')
        if not 1000 <= self.web_search_max_output_tokens <= 16000:
            raise ValueError('Invalid web search output token limit')
        if self.web_search_reasoning_effort not in (None, 'minimal', 'low', 'medium', 'high'):
            raise ValueError('Invalid web search reasoning effort')
        if self.agent_cached_token_weight is not None and not 0 <= self.agent_cached_token_weight <= 1:
            raise ValueError('Cached token weight must be 0-1')
        if self.agent_reasoning_effort not in (None, 'minimal', 'low', 'medium', 'high'):
            raise ValueError('Invalid agent reasoning effort')
        if not 20 <= self.web_search_timeout_seconds <= 150:
            raise ValueError('Invalid web search timeout')
        if (not 1 <= self.web_search_max_searches_per_turn <= 8 or not 0 <= self.web_search_recovery_rounds <= 2
                or not 30 <= self.web_search_turn_seconds <= 240):
            raise ValueError('Invalid web search per-turn limits')
        for value in (self.web_search_daily_usd_limit, self.web_search_price_per_1k_calls):
            if value is not None and not 0 <= value <= 1000:
                raise ValueError('Invalid web search price or spend limit')
        if len(self.place_retry_waits) > 3 or any(not 0 <= wait <= 30 for wait in self.place_retry_waits):
            raise ValueError('Place retry: at most 3 in-turn retries, each wait 0-30 s')
        if not 0 <= self.place_retry_turn_budget_seconds <= 45:
            raise ValueError('Place retry turn budget must be 0-45 s')
        if (not 0 <= self.place_watch_interval_seconds <= 600 or not 1 <= self.place_watch_max_attempts <= 20
                or not 0 <= self.place_watch_max_seconds <= 3600):
            raise ValueError('Invalid place watch limits')
        for domains in (self.web_search_allowed_domains, self.web_search_blocked_domains):
            if len(domains) > 100 or any(not d or '/' in d or ':' in d or d != d.strip().lower() for d in domains):
                raise ValueError('Domain lists must be at most 100 lowercase host names without scheme')

    def for_model(self, model):
        """Immutable role settings keep both budget reservation and settlement on the same price."""
        if model not in MIXED_ROLE_MODELS.values():
            raise ValueError('Unsupported mixed model')
        return replace(self, openai_model=model, model_pricing_path=ROOT / 'data/pricing' / f'openai-{model}.json')

    def for_role(self, role):
        """Role settings under DWELLWISE_MIXED_MODELS; otherwise every role uses OPENAI_MODEL."""
        return self.for_model(MIXED_ROLE_MODELS[role]) if self.mixed_models else self

    def for_search(self):
        return self.for_role('listing_search')

    @property
    def web_search_configured(self):
        return bool(self.web_search_enabled and self.agent_configured)

    @property
    def maps_configured(self):
        return bool(self.traveltime_app_id and self.traveltime_api_key)

    @property
    def agent_configured(self):
        return bool(self.openai_api_key and self.openai_model)
    session_ttl_seconds: int = 7200
    max_sessions: int = 128
    allowed_origins: tuple[str, ...] = ('http://127.0.0.1:5173', 'http://localhost:5173',
                                       'http://127.0.0.1:8000', 'http://localhost:8000')

    @classmethod
    def from_env(cls):
        values = {**dotenv_values(ROOT / '.env'), **os.environ}
        def local_path(key, default):
            value = values.get(key, default)
            if value is None or not str(value).strip():
                raise ValueError(f'{key} must be omitted or a nonempty server path')
            path = Path(value).expanduser()
            return path.resolve() if path.is_absolute() else (ROOT / path).resolve()
        inventory = values.get('DWELLWISE_INVENTORY_PATH')
        def optional_float(key):
            value = values.get(key)
            return float(value) if value is not None and str(value).strip() else None
        def domain_list(key):
            return tuple(dict.fromkeys(item.strip().lower() for item in
                         str(values.get(key) or '').split(',') if item.strip()))
        return cls(database=local_path('DWELLWISE_DATA_DB', cls.database),
                   private_database=local_path('DWELLWISE_PRIVATE_DB', cls.private_database),
                   admin_password=values.get('DWELLWISE_ADMIN_PASSWORD') or None,
                   budget_enabled=str(values.get('DWELLWISE_BUDGET_ENABLED', 'false')).lower() == 'true',
                   admin_eval_dir=local_path('DWELLWISE_ADMIN_EVAL_DIR', cls.admin_eval_dir),
                   trace_dir=local_path('DWELLWISE_TRACE_DIR', cls.trace_dir),
                   google_maps_proxy_key=values.get('GOOGLE_MAPS_PROXY_KEY') or None,
                   google_places_per_minute=int(values.get('GOOGLE_PLACES_HPM_LIMIT', '10')),
                   google_places_daily_requests=int(values.get('GOOGLE_PLACES_DAILY_REQUEST_LIMIT', '50')),
                   traveltime_app_id=values.get('TRAVELTIME_APP_ID') or None,
                   traveltime_api_key=values.get('TRAVELTIME_API_KEY') or None,
                   traveltime_hpm=int(values.get('TRAVELTIME_HPM_LIMIT','60')),
                   traveltime_daily_requests=int(values.get('TRAVELTIME_DAILY_REQUEST_LIMIT','300')),
                   openai_api_key=values.get('OPENAI_API_KEY') or None,
                   openai_model=values.get('OPENAI_MODEL') or None,
                   mixed_models=str(values.get('DWELLWISE_MIXED_MODELS', 'false')).strip().lower() == 'true',
                   # Blank = provider default.
                   agent_reasoning_effort=str(values.get('DWELLWISE_AGENT_REASONING_EFFORT', 'low')).strip().lower() or None,
                   agent_cached_token_weight=optional_float('DWELLWISE_AGENT_CACHED_TOKEN_WEIGHT'),
                   agent_fixed_tool_catalog=str(values.get('DWELLWISE_AGENT_FIXED_TOOL_CATALOG', 'true')).strip().lower() == 'true',
                   model_pricing_path=local_path('DWELLWISE_MODEL_PRICING_PATH', '') if values.get('DWELLWISE_MODEL_PRICING_PATH') else None,
                   inventory_path=local_path('DWELLWISE_INVENTORY_PATH', '') if inventory else None,
                   web_search_enabled=str(values.get('DWELLWISE_WEB_SEARCH_ENABLED', 'false')).strip().lower() == 'true',
                   web_search_allowed_domains=domain_list('DWELLWISE_WEB_SEARCH_ALLOWED_DOMAINS'),
                   web_search_blocked_domains=domain_list('DWELLWISE_WEB_SEARCH_BLOCKED_DOMAINS'),
                   web_search_max_calls_per_turn=int(values.get('DWELLWISE_WEB_SEARCH_MAX_CALLS_PER_TURN', '3')),
                   web_search_daily_call_limit=int(values.get('DWELLWISE_WEB_SEARCH_DAILY_CALL_LIMIT', '60')),
                   web_search_daily_usd_limit=optional_float('DWELLWISE_WEB_SEARCH_DAILY_USD_LIMIT'),
                   web_search_price_per_1k_calls=optional_float('DWELLWISE_WEB_SEARCH_PRICE_PER_1K_CALLS'),
                   web_search_context_size=str(values.get('DWELLWISE_WEB_SEARCH_CONTEXT_SIZE', 'low')).strip().lower(),
                   web_search_max_output_tokens=int(values.get('DWELLWISE_WEB_SEARCH_MAX_OUTPUT_TOKENS', '4000')),
                   # Blank = provider default.
                   web_search_reasoning_effort=str(values.get('DWELLWISE_WEB_SEARCH_REASONING_EFFORT', 'low')).strip().lower() or None,
                   web_search_timeout_seconds=float(values.get('DWELLWISE_WEB_SEARCH_TIMEOUT_SECONDS', '90')),
                   web_search_max_searches_per_turn=int(values.get('DWELLWISE_WEB_SEARCH_MAX_SEARCHES_PER_TURN', '5')),
                   web_search_recovery_rounds=int(values.get('DWELLWISE_WEB_SEARCH_RECOVERY_ROUNDS', '1')),
                   web_search_turn_seconds=float(values.get('DWELLWISE_WEB_SEARCH_TURN_SECONDS', '160')),
                   place_watch_enabled=str(values.get('DWELLWISE_PLACE_WATCH_ENABLED', 'true')).strip().lower() == 'true',
                   place_watch_interval_seconds=float(values.get('DWELLWISE_PLACE_WATCH_INTERVAL_SECONDS', '60')),
                   place_watch_max_attempts=int(values.get('DWELLWISE_PLACE_WATCH_MAX_ATTEMPTS', '10')),
                   place_watch_max_seconds=float(values.get('DWELLWISE_PLACE_WATCH_MAX_SECONDS', '900')))
