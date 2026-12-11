"""Background place-search watch (user decision 2026-11-28).

When the map provider stays busy or failing after the in-turn retries, or the user stops the turn
while it is retrying, the host keeps trying the SAME search in the background and posts the outcome
to the project's chat as its own task (kind `place_watch`). Bounded: a few attempts over a few
minutes, every attempt through the provider's local quota; the daily quota, rejected credentials,
an archived project, a newer place search or a destination choice end it at once. In memory only:
a restart marks the task interrupted (recover_interrupted) and never replays the paid request.
"""
from dataclasses import dataclass, field
import secrets
from threading import Event, Lock, Thread
import time

from ..core.errors import ApiError
from .feedback import place_record
from ..observability.telemetry import Span, record
from ..repositories.private_store import now
from ..tasks.contracts import CreateTask
from ..tools.travel import GooglePlaces, place_retryable, remember_places, search_specific_places

MAX_WATCHES = 8


@dataclass
class Watch:
    task_id: str
    owner: str
    project_id: str
    session: object
    plan: dict
    zh: bool
    first_wait: float
    stop: Event = field(default_factory=Event)
    reason: str = 'user_cancelled'


def text(zh, chinese, english):
    return chinese if zh else english


class PlaceWatches:
    def __init__(self, repository, store, settings, *, sleep=None):
        self.repository, self.store, self.settings = repository, store, settings
        self.lock = Lock()
        self.watches = {}
        self.closed = False
        self._sleep = sleep  # Tests: replace waiting with a callable(stop_event, seconds) -> stopped.

    # Lifecycle --------------------------------------------------------------------------------
    def start(self, session, plan, *, zh, retry_after=None):
        """Register and start one watch for this project (a newer one replaces it). Returns the task id."""
        settings = self.settings
        if not settings.place_watch_enabled or self.closed or not plan or not session.project_id:
            return None
        self.cancel_project(session.owner_id, session.project_id, reason='superseded')
        with self.lock:
            if sum(not watch.stop.is_set() for watch in self.watches.values()) >= MAX_WATCHES:
                return None
            task = self.repository.create_task(session.owner_id, session.project_id, CreateTask(
                kind='place_watch', goal='Background place search retry', state_version=session.document.version,
                idempotency_key='place-watch:' + secrets.token_hex(12),
                arguments={key: plan[key] for key in ('search', 'language', 'query', 'purpose', 'address_checked')} | {'zh': zh}))
            self.repository.transition(session.owner_id, task['id'], 'pending', 'running')
            watch = Watch(task['id'], session.owner_id, session.project_id, session, plan, zh,
                          first_wait=max(settings.place_watch_interval_seconds, float(retry_after or 0)))
            self.watches[task['id']] = watch
            watch.thread = Thread(target=self._run, args=(watch,), name='dwellwise-place-watch', daemon=True)
        watch.thread.start()
        return task['id']

    def cancel(self, owner, task_id, reason='user_cancelled'):
        with self.lock:
            watch = self.watches.get(task_id)
            if watch is None or watch.owner != owner or watch.stop.is_set():
                return False
            watch.reason = reason
            watch.stop.set()
            return True

    def cancel_project(self, owner, project_id, reason='superseded'):
        with self.lock:
            ids = [key for key, watch in self.watches.items() if watch.owner == owner and watch.project_id == project_id]
        for key in ids:
            self.cancel(owner, key, reason)

    def active(self, owner, project_id):
        with self.lock:
            return [key for key, watch in self.watches.items()
                    if watch.owner == owner and watch.project_id == project_id and not watch.stop.is_set()]

    def close(self, timeout=5):
        """Stop every watch and wait briefly, so no watch writes after shutdown."""
        with self.lock:
            self.closed = True
            watches = list(self.watches.values())
        for watch in watches:
            watch.reason = 'service_stopping'
            watch.stop.set()
        deadline = time.monotonic() + timeout
        for watch in watches:
            thread = getattr(watch, 'thread', None)
            if thread is not None and thread.is_alive():
                thread.join(max(0, deadline - time.monotonic()))

    # Worker ------------------------------------------------------------------------------------
    def _wait(self, watch, seconds):
        if self._sleep is not None:
            return self._sleep(watch.stop, seconds)
        return watch.stop.wait(seconds)

    def _run(self, watch):
        try:
            self._loop(watch)
        except Exception:
            self._end(watch, 'failed', 'place_watch_failed', None)
        finally:
            with self.lock:
                self.watches.pop(watch.task_id, None)

    def _loop(self, watch):
        settings = self.settings
        started = time.monotonic()
        wait, view = watch.first_wait, None
        for attempt in range(1, settings.place_watch_max_attempts + 1):
            if self._wait(watch, wait):
                return self._stopped(watch)
            if time.monotonic() - started > settings.place_watch_max_seconds:
                break
            view = self._search(watch, attempt)
            if view is None:
                return self._end(watch, 'failed', 'maps_not_configured', self._reply(watch, 'unavailable', None))
            if view.status in ('ok', 'not_found'):
                return self._found(watch, view)
            if not place_retryable(view):
                kind = 'daily_quota' if view.error_code == 'local_limit_reached' else 'unavailable'
                return self._end(watch, 'failed', view.error_code or 'place_search_failed', self._reply(watch, kind, view))
            wait = max(settings.place_watch_interval_seconds, float(view.retry_after_seconds or 0))
        self._end(watch, 'failed', 'place_watch_exhausted', self._reply(watch, 'exhausted', view))

    def _search(self, watch, attempt):
        settings, session = self.settings, watch.session
        maps = GooglePlaces(settings) if settings.google_maps_proxy_key else getattr(session.tools, 'provider', None)
        if maps is None or not getattr(maps, 'available', True):
            return None
        tick = time.monotonic()
        view = search_specific_places(maps, watch.plan['search'], watch.plan['language'],
                                      broad=watch.plan.get('broad_place', False))
        try:
            # Metadata only: no query, address or provider response.
            record(self.repository, settings.trace_dir, watch.owner, Span(
                run_id=watch.task_id, task_id=watch.task_id, project_id=watch.project_id, kind='tool',
                operation='place_watch_search', status='success' if view.status in ('ok', 'not_found') else 'error',
                error_code=view.error_code, elapsed_ms=(time.monotonic() - tick) * 1000, attempt=attempt,
                data_mode='synthetic_fixture' if view.simulated else 'current_route_scenario'))
        except (OSError, ValueError, ApiError):
            pass
        return view

    # Outcomes ----------------------------------------------------------------------------------
    def _reply(self, watch, kind, view):
        zh, query = watch.zh, watch.plan['query']
        answers = {
            'found': text(zh, f'地图服务恢复了，我找到了「{query}」的候选地点。请确认是哪一个：',
                          f'The map service is back. I found these places for “{query}”. Which one is it?'),
            'found_elsewhere': text(zh, f'地图服务恢复了，找到了「{query}」的候选地点。回到这个项目后再发一次地点名，就可以确认。',
                                    f'The map service is back and found places for “{query}”. Send the place name again in this project to confirm it.'),
            'not_found': text(zh, f'地图服务恢复了，但没有找到「{query}」。可以告诉我街道地址、楼名或最近的十字路口吗？',
                              f'The map service is back, but it found nothing for “{query}”. Could you give me the street address, building name or nearest cross streets?'),
            'daily_quota': text(zh, '今天的地点搜索额度用完了，后台查询已停止。请明天再试。',
                                "Today's place-search quota is used up, so I stopped trying. Please try again tomorrow."),
            'unavailable': text(zh, '地点服务暂时不可用，后台查询已停止。', 'Place search is temporarily unavailable, so I stopped trying.'),
            'exhausted': text(zh, '地图服务商一直繁忙，我已经停止后台重试。你可以过一会儿再发一次地点。',
                              'The map provider stayed busy, so I stopped retrying. You can send the place again in a while.'),
        }
        reply = {'answer': answers[kind], 'questions': [], 'options': [], 'multi_select': False,
                 'understanding': [], 'remaining_work': []}
        evidence = []
        if view is not None and kind in ('found', 'not_found'):
            payload = {key: value for key, value in view.model_dump(mode='json').items() if key != 'places'}
            payload |= place_record(view.places)
            payload |= {'place_refs': [place.ref for place in view.places], 'purpose': watch.plan.get('purpose'),
                        'city': 'New York City', 'address_checked': watch.plan.get('address_checked', False),
                        'areas_only': bool(view.places) and not any(place.precise for place in view.places)}
            evidence.append({'tool_name': 'travel_find_destination', 'execution_status': 'success',
                             'result_ref': secrets.token_hex(16), 'payload': payload,
                             'data_mode': 'synthetic_fixture' if view.simulated else
                                          ('geocoding' if view.provider == 'Google Maps' else 'current_route_scenario')})
        return {'reply': reply, 'evidence': evidence, 'proposals': [], 'steps': [], 'warnings': [],
                'saved_memories': [], 'model_calls': 0, 'run_id': watch.task_id, 'user_event_ref': 'place-watch:' + watch.task_id}

    def _found(self, watch, view):
        session = watch.session
        for candidate in view.places:
            candidate._user_query = watch.plan['query']
        here = session.project_id == watch.project_id
        kind = 'not_found' if view.status == 'not_found' else 'found' if here else 'found_elsewhere'
        self._end(watch, 'completed', None, self._reply(watch, kind, view if here or kind == 'not_found' else None),
                  places=view.places if kind == 'found' else ())

    def _stopped(self, watch):
        status = 'interrupted' if watch.reason == 'service_stopping' else 'cancelled'
        self._transition(watch, status, watch.reason, None)

    def _transition(self, watch, status, code, result):
        try:
            self.repository.transition(watch.owner, watch.task_id, 'running', status, result=result, error_code=code)
            return True
        except ApiError:
            return False

    def _end(self, watch, status, code, result, places=()):
        """Post the outcome to the chat, unless the watch was stopped meanwhile."""
        if watch.stop.is_set():
            return self._stopped(watch)
        with self.store.request_lock(watch.project_id):
            if watch.stop.is_set():
                return self._stopped(watch)
            project = self.repository.project(watch.owner, watch.project_id, payload=True)
            if project['status'] != 'active':
                return self._transition(watch, 'cancelled', 'project_archived', None)
            if not self._transition(watch, status, code, result):
                return
            if result is None:
                return
            message = {'request_id': watch.task_id + ':reply', 'task_id': watch.task_id, 'role': 'assistant',
                       'text': result['reply']['answer'], 'created_at': now()}
            session = watch.session
            if session.project_id == watch.project_id:
                with self.store.project_lock(watch.project_id), session.lock:
                    self.store.refresh(session)  # May reload the session, which clears live candidates: add them after.
                    if places:
                        remember_places(session, places)
                    session.messages.append(message)
                    self.store.persist(session)
            else:
                # The browser session moved to another project: write the message into this project's record.
                payload = project['payload']
                payload['messages'] = (payload.get('messages') or []) + [message]
                self.repository.save_project(watch.owner, watch.project_id, project['revision'], payload)
