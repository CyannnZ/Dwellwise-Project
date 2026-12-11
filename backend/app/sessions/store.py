"""Private single-process sessions. Public warehouse never stores this state."""
from collections import OrderedDict
from dataclasses import dataclass, field
import secrets
from threading import RLock, Lock
import time
from typing import Callable
from backend.app.domain.requirements import RequirementDocument
from backend.app.domain.requirements.updates import Issue
from backend.app.domain.market import CommuteTools, EngineeringConfig
from ..core.config import Settings
from ..domain.market.traveltime import TravelTime
from ..core.errors import ApiError


def project_title(city, document):
    """City + the user's regular place ("New York · New York University"). None keeps the
    current title, e.g. while no place is set or after it was withdrawn."""
    slot = document.requirements.destination
    if slot.status != 'active' or slot.value is None:
        return None
    place = slot.value.address.split(',')[0].strip()[:80]
    return f'{city} · {place}'[:100] if place else None


@dataclass
class Session:
    document: RequirementDocument = field(default_factory=RequirementDocument)
    pending: list[Issue] = field(default_factory=list)
    results: OrderedDict = field(default_factory=OrderedDict)
    resolution: object = None
    destination: object = None
    tools: CommuteTools | None = None
    touched: float = 0
    lock: RLock = field(default_factory=RLock)
    task_id: str = field(default_factory=lambda: secrets.token_hex(16))
    owner_id: str | None = None
    project_id: str | None = None
    project_title: str | None = None
    project_revision: int = 0
    last_query: dict | None = None
    selected_ids: list[str] = field(default_factory=list)
    messages: list[dict] = field(default_factory=list)
    comparison: dict | None = None
    request_notes: list[dict] = field(default_factory=list)
    evidence_ledger: list[dict] = field(default_factory=list)
    travel_places: dict = field(default_factory=dict)
    listing_search_started: bool = False
    # Set by the user's Recommend click, read once by the next turn: that turn searches current
    # listings and is not offered the area statistics tools. In memory only, never persisted.
    recommendation_turn: bool = False
    # Listings shown by the latest live searches (page-stated facts with observed time), so a
    # follow-up about one of them is answered without a new search. Never treated as current.
    shown_listings: list[dict] = field(default_factory=list)
    destination_place_id: str | None = None
    # Requirement version at which the agent last offered "start recommending"; asked once per version.
    recommendation_offered: int | None = None

    def invalidate(self, previous):
        if previous.version != self.document.version:
            self.results.clear()
            self.last_query = self.comparison = None
            self.selected_ids.clear()
        if previous.requirements.destination != self.document.requirements.destination:
            self.resolution = self.destination = None
            self.destination_place_id = None
            for home in self.shown_listings:
                home.pop('previous_walk_home', None)
                home.pop('commute', None)


class SessionStore:
    def __init__(self, settings: Settings, provider_factory=None, clock: Callable = time.monotonic, repository=None):
        self.settings = settings
        self.clock = clock
        self.sessions = {}
        self.lock = RLock()
        self.provider_factory = provider_factory or (lambda: TravelTime(settings))
        self.repository = repository
        self.project_locks = {}
        self.request_locks = {}

    def request_lock(self, project_id):
        # FastAPI may resume yield dependencies on a different worker thread.
        # A plain mutex supports that; a thread-owned RLock must not cross yield.
        with self.lock:
            return self.request_locks.setdefault(project_id, Lock())

    def project_lock(self, project_id):
        with self.lock:
            return self.project_locks.setdefault(project_id, RLock())

    @staticmethod
    def payload(session):
        return {'document':session.document.model_dump(mode='json'),
                'pending':[item.model_dump(mode='json') for item in session.pending],
                'geocode_calls':session.tools.geocode_calls,'route_calls':session.tools.route_calls,
                'last_query':session.last_query,'selected_ids':session.selected_ids,
                'messages':session.messages,'comparison':session.comparison,'request_notes':session.request_notes[-100:],
                'evidence_ledger':session.evidence_ledger,
                'listing_search_started':session.listing_search_started,
                'shown_listings':session.shown_listings[-12:],
                'destination_place_id':session.destination_place_id}

    def hydrate(self, session, project):
        payload = project['payload']
        session.document = RequirementDocument.model_validate(payload['document'])
        session.pending = [Issue.model_validate(item) for item in payload.get('pending',[])]
        session.project_id, session.project_title = project['id'], project['title']
        session.project_revision = project['revision']
        session.last_query = payload.get('last_query')
        session.selected_ids = payload.get('selected_ids',[])
        session.comparison = payload.get('comparison')
        session.messages = payload.get('messages',[])
        session.request_notes = payload.get('request_notes',[])
        session.evidence_ledger = payload.get('evidence_ledger',[])
        session.tools.geocode_calls = payload.get('geocode_calls',0)
        session.tools.route_calls = payload.get('route_calls',0)
        session.travel_places.clear()
        session.destination_place_id = payload.get('destination_place_id')
        session.listing_search_started = payload.get('listing_search_started') is True
        session.shown_listings = list(payload.get('shown_listings') or [])
        if 'listing_search_started' not in payload and self.repository and session.owner_id:
            session.listing_search_started = ((session.last_query or {}).get('center_kind') == 'destination'
                or self.repository.had_listing_search(session.owner_id, project['id']))
        session.recommendation_offered = None
        session.resolution = session.destination = None
        session.results.clear()

    def refresh(self, session):
        with session.lock:
            destination = session.destination
            if destination and destination._expires_at is not None and time.monotonic() >= destination._expires_at:
                session.travel_places.pop(destination.candidate.candidate_id, None)
                session.destination = None
                session.results.clear()
        if self.repository and session.project_id:
            project = self.repository.project(session.owner_id,session.project_id,payload=True)
            if project['revision'] != session.project_revision:
                self.hydrate(session,project)
            return project

    def persist(self, session):
        if not self.repository or not session.project_id:
            return
        payload = self.payload(session)
        old = self.repository.project(session.owner_id,session.project_id,payload=True)
        if old['revision'] != session.project_revision:
            self.hydrate(session,old)
            raise ApiError(409,'project_conflict','The project was updated. Please reopen it.')
        title = project_title(old.get('city') or 'New York', session.document)
        if old['payload'] != payload or (title and title != old['title']):
            project = self.repository.save_project(session.owner_id,session.project_id,session.project_revision,payload,title=title)
            session.project_revision = project['revision']
            session.project_title = project['title']

    def attach(self, session, owner_id, project):
        session.owner_id = owner_id
        self.hydrate(session,project)

    def create(self):
        with self.lock:
            now = self.clock()
            for key in list(self.sessions):
                if now - self.sessions[key].touched > self.settings.session_ttl_seconds:
                    del self.sessions[key]
            if len(self.sessions) >= self.settings.max_sessions:
                raise ApiError(503, 'session_capacity', 'The session limit has been reached. Try again later.')
            token = secrets.token_urlsafe(32)
            session = Session(touched=now, tools=CommuteTools(provider=self.provider_factory(),
                              config=EngineeringConfig(max_route_candidates=4, max_route_calls=12)))
            self.sessions[token] = session
            return token, session

    def get(self, token):
        if not token:
            raise ApiError(401, 'session_required', 'Start a session to continue.')
        with self.lock:
            session = self.sessions.get(token)
            if session is None or self.clock() - session.touched > self.settings.session_ttl_seconds:
                self.sessions.pop(token, None)
                raise ApiError(410, 'session_expired', 'The session expired or the service restarted. Start a new session.')
            session.touched = self.clock()
            return session

    def delete(self, token):
        with self.lock:
            self.sessions.pop(token, None)
