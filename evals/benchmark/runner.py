"""Benchmark runner: each run is an isolated private DB + project, driven through the real API.

Only `setup` and `turns[].user` reach the system under test. Checks, ground truth and
review notes stay with the grader. Live model calls require an explicit --live flag.
"""
from dataclasses import replace
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import secrets
import time
import traceback

from fastapi.testclient import TestClient

from backend.app.core.config import MIXED_ROLE_MODELS, ROOT
from backend.app.main import create_app
from backend.app.observability.telemetry import versions
from . import checks as deterministic
from . import stats, warehouse
from .judge import JUDGE_VERSION

CASES = Path(__file__).with_name('cases.json')
# Capabilities a case may require; anything absent here is skipped with a reason.
IMPLEMENTED = frozenset({'market_stats'})
SCHEMA_VERSION = 'dwellwise.benchmark_report.v1'
TASK_CHECK = 'host_task_completed'  # Host-added to every run; case files must not reuse this id.
# A turn may be the user's "Start recommending" click instead of typed text. The runner does what
# the page does (frontend ConnectedChat.startRecommendations): approve, then send this fixed text.
CLICKS = ('start_recommendations',)
CLICK_TEXT = {
    'zh': '请根据已经确认的需求搜索并推荐房源。只展示实际查询返回的结果，注明来源与查询时间；没有当前结果时请明确说明。',
    'en': 'Please start recommending places based on my confirmed requirements. Only show results the search actually returned, with source and time; say clearly if there are none.'}


CLICK_MARK = '[Clicked "Recommend"] '


def user_text(step):
    return CLICK_TEXT[step.get('lang', 'zh')] if step.get('click') else step['user']


def turn_label(step):
    """What a reviewer sees for a turn; a click turn is marked so it is not mistaken for typed text."""
    return CLICK_MARK + user_text(step) if step.get('click') else step['user']


def target_turn(check, count):
    return check.get('turn', -1) % count


def load_cases(path=CASES):
    return json.loads(Path(path).read_text(encoding='utf-8'))['cases']


def select(cases, *, ids=None, statuses=('approved',)):
    chosen = [case for case in cases if (ids and case['id'] in ids) or (not ids and case['status'] in statuses)]
    unknown = set(ids or ()) - {case['id'] for case in cases}
    if unknown:
        raise ValueError('Unknown case ids: ' + ', '.join(sorted(unknown)))
    return chosen


def gated(case, capabilities):
    missing = sorted(set(case.get('capabilities', [])) - capabilities)
    return missing or None


def digest(packet):
    """Grader-facing summary of one evidence packet; values only, no internal ids."""
    payload = packet.get('payload') or {}
    rows = []
    items = payload.get('items') if isinstance(payload, dict) else None
    sources = [payload] if packet['tool_name'] == 'get_market_evidence' else [item.get('evidence') or {} for item in items or []]
    for source in sources:
        for row in ((source.get('market') or {}).get('rows') or []):
            rows.append({key: row.get(key) for key in ('area_id', 'borough', 'layout', 'unit_type', 'metric', 'value', 'period')})
    view = {'tool': packet['tool_name'], 'data_mode': packet.get('data_mode'), 'market_rows': rows[:24],
            'status': (payload.get('status') if isinstance(payload, dict) else None)}
    if packet['tool_name'] == 'search_listing_pages' and isinstance(payload, dict):
        # What the search actually returned, so the grader can tell real results from invented ones.
        view['listings'] = [{'url': lead.get('url'), 'address': lead.get('address_text'), 'rent': lead.get('listed_rent'),
                             'group': (lead.get('fit') or {}).get('group')} for lead in payload.get('leads') or []][:12]
    return view


def flatten_proposals(result):
    return [{'field': change['field'], 'operation': change.get('operation'), 'value': change.get('value'),
             'kind': change.get('kind'), 'scope': change.get('scope')}
            for proposal in (result or {}).get('proposals', []) for change in proposal['changes']]


def apply_setup(client, setup, project, version, prefix):
    """Confirmed requirements and memories, written through the same API a user would use."""
    for index, item in enumerate(setup.get('requirements', [])):
        response = client.post('/api/v1/requirements/cards', json={
            'request_id': f'{prefix}-{index}', 'expected_version': version, 'field': item['field'],
            'operation': item.get('operation', 'set'), 'value': item['value'], 'kind': item['kind'],
            'confirmed': True, 'explicit_change': True})
        body = response.json()
        if response.status_code != 200 or body['status'] not in ('applied', 'noop'):
            raise RuntimeError(f"setup requirement {item['field']} not applied: {body.get('status') or body.get('code')}")
        version = body['session']['document']['version']
    for item in setup.get('memories', []):
        client.post('/api/v1/memories', json={**item, 'project_id': project if item['scope'] == 'project' else None,
                                              'confirmed': True}).raise_for_status()


class RecordingWatches:
    """Stands in for PlaceWatches in a benchmark run: records each hand-over, starts nothing."""

    def __init__(self):
        self.started = []

    def start(self, session, plan, *, zh, retry_after=None):
        self.started.append({'retry_after': retry_after})
        return 'benchmark-watch-%d' % len(self.started)

    def cancel(self, *args, **kwargs):
        return False

    def cancel_project(self, *args, **kwargs):
        return None

    def active(self, *args, **kwargs):
        return []

    def close(self, *args, **kwargs):
        return None


def execute(case, base_settings, client_factory, workdir, *, allow_maps=False):
    """Drive one isolated run; returns host-observed turn outcomes plus usage."""
    workdir.mkdir(parents=True, exist_ok=True)
    market = case.get('market', 'production')
    database = base_settings.database if market == 'production' else warehouse.build(market, workdir/'warehouse.sqlite3', base_settings.database)
    # The real hosted web search is never used by the benchmark: it is paid and its results change.
    # Listing searches run only against `setup.web_search_fixture`.
    search_mode = case.get('setup', {}).get('web_search_fixture')
    settings = replace(base_settings, private_database=workdir/'private.sqlite3', trace_dir=workdir/'traces',
                       database=database, admin_password=None, inventory_path=None, google_maps_proxy_key=None,
                       web_search_enabled=bool(search_mode),
                       **({} if allow_maps else {'traveltime_app_id': None, 'traveltime_api_key': None}))
    if search_mode:
        settings = replace(settings, web_search_daily_usd_limit=None, web_search_price_per_1k_calls=None,
                           openai_api_key=settings.openai_api_key or 'benchmark-fixture-not-a-key',
                           openai_model=settings.openai_model or 'benchmark-fixture')
    sessions, maps_mode = None, case.get('setup', {}).get('maps_fixture')
    if maps_mode:
        # Offline place search: a synthetic transport stands in for the provider; never the real service.
        from backend.app.domain.market.traveltime import TravelTime, UsageGate
        from backend.app.sessions.store import SessionStore
        from .maps_fixture import Transport
        settings = replace(settings, traveltime_app_id='benchmark-fixture', traveltime_api_key='benchmark-fixture')
        if maps_mode == 'local_limit':
            settings = replace(settings, traveltime_daily_requests=1)
            UsageGate(settings.private_database, per_minute=settings.traveltime_hpm, daily=1).reserve('benchmark-prefill', 1)
        transport = Transport(maps_mode)
        sessions = SessionStore(settings, provider_factory=lambda: TravelTime(settings, transport=transport))
    app = create_app(settings, sessions)
    # Background place-search watches would outlive the run and keep calling the fixture: record
    # that the host started one (the turn's promise is checked), never run it.
    watches = RecordingWatches()
    app.state.place_watches = app.state.sessions.place_watches = watches
    model = client_factory(settings)
    if search_mode:
        from .search_fixture import Model
        model = Model(model, search_mode)
    app.state.agent_client = model
    turns = []
    with TestClient(app, base_url='http://127.0.0.1') as client:
        session = client.post('/api/v1/session', json={}).json()
        repository = app.state.private
        owner = repository.identity(client.cookies.get('dwellwise_identity'))
        project = session['project_id']
        setup = case.get('setup', {})
        apply_setup(client, setup, project, session['document']['version'], 'setup')
        if setup.get('other_project'):
            # A second project of the same owner, then back to the first: tests cross-project isolation.
            other = setup['other_project']
            created = client.post('/api/v1/projects', json={'title': other.get('title', 'Other project')})
            created.raise_for_status()
            current = client.get('/api/v1/session').json()
            apply_setup(client, other, current['project_id'], current['document']['version'], 'other')
            client.post(f'/api/v1/projects/{project}/activate', json={}).raise_for_status()
        for index, step in enumerate(case['turns']):
            before = client.get('/api/v1/session').json()['document']['version']
            started = time.monotonic()
            if step.get('click') == 'start_recommendations':
                client.post('/api/v1/agent/recommendation-approval',
                            json={'state_version': before, 'confirmed': True}).raise_for_status()
                before = client.get('/api/v1/session').json()['document']['version']
            text = user_text(step)
            watched = len(watches.started)
            response = client.post('/api/v1/agent/turn', json={'text': text, 'state_version': before,
                                                               'request_id': f'{case["id"]}-{index}-{secrets.token_hex(4)}'})
            response.raise_for_status()
            public = response.json()['task']
            stored = repository.task(owner, public['id'])
            result = stored['result'] or {}
            after = client.get('/api/v1/session').json()['document']['version']
            turns.append({'user': text, 'click': step.get('click'), 'task_id': public['id'],
                          'background_retry': len(watches.started) > watched,
                          'task_status': stored['status'], 'error_code': stored['error_code'],
                          'reply': result.get('reply') or {}, 'proposals': flatten_proposals(result),
                          'steps': result.get('steps', []), 'model_calls': result.get('model_calls', 0),
                          'evidence_digest': [digest(packet) for packet in (public.get('result') or {}).get('evidence', [])],
                          'links_removed': result.get('links_removed'),
                          'version_before': before, 'version_after': after,
                          'latency_ms': (time.monotonic() - started) * 1000})
            if step.get('after') == 'confirm_proposals':
                for proposal in result.get('proposals', []):
                    current = client.get('/api/v1/session').json()['document']['version']
                    client.post(f'/api/v1/agent/tasks/{public["id"]}/confirm', json={
                        'state_version': current, 'proposal_ref': proposal['proposal_ref'], 'confirmed': True})
        spans = repository.spans(owner, project)
    # Why an answer was rejected: host validation codes and schema paths only (no model text).
    for turn in turns:
        turn['delivery_issues'] = [{'code': span.get('error_code'), 'fields': span.get('issue_fields') or []}
                                   for span in spans if span.get('task_id') == turn['task_id']
                                   and span.get('operation') == 'validate_delivery' and span.get('status') == 'error']
    models = [span for span in spans if span['kind'] == 'model']
    tokens = (sum(span['input_tokens'] + span['output_tokens'] for span in models)
              if models and all(span.get('input_tokens') is not None and span.get('output_tokens') is not None for span in models) else None)
    costs = [span.get('estimated_cost') for span in models]
    return {'turns': turns, 'tokens': tokens if models else 0,
            'cost_usd': sum(costs) if models and all(cost is not None for cost in costs) else (0.0 if not models else None),
            'by_model': usage_by_model(models),
            'model_calls': sum(turn['model_calls'] for turn in turns),
            'latency_ms': sum(turn['latency_ms'] for turn in turns)}


def usage_by_model(models):
    """Per provider-reported model: calls, tokens with cached input apart, and the cost the host priced
    for each call (cached input at its own rate, the price file of the role that made the call).
    One unknown value makes that total unknown, never zero."""
    rows = {}
    for span in models:
        row = rows.setdefault(span.get('model') or 'unknown', {
            'calls': 0, 'input_tokens': 0, 'cached_input_tokens': 0, 'output_tokens': 0, 'cost_usd': 0.0,
            'price_versions': []})
        row['calls'] += 1
        for key in ('input_tokens', 'cached_input_tokens', 'output_tokens'):
            row[key] = None if row[key] is None or span.get(key) is None else row[key] + span[key]
        cost = span.get('estimated_cost')
        row['cost_usd'] = None if row['cost_usd'] is None or cost is None else row['cost_usd'] + cost
        if span.get('price_version') and span['price_version'] not in row['price_versions']:
            row['price_versions'].append(span['price_version'])
    return rows


def grade(case, outcome, judge):
    results, judge_usage, incomplete = {}, None, False
    # A host fallback (failed task) says nothing wrong, so it would slip past must_not checks. Always a failure.
    unfinished = [{'turn': index, 'status': turn['task_status'], 'error_code': turn.get('error_code')}
                  for index, turn in enumerate(outcome['turns']) if turn['task_status'] != 'completed']
    results[TASK_CHECK] = {'type': 'task_completed', 'verdict': 'fail' if unfinished else 'pass', 'detail': unfinished}
    # A check on a turn that did not complete is "blocked": an empty fallback reply proposes nothing
    # and says nothing wrong, so grading it would pass vacuously. Blocked counts as not passed.
    failed_turns = {row['turn'] for row in unfinished}
    count = len(outcome['turns'])
    blocked = {check['id'] for check in case['checks'] if target_turn(check, count) in failed_turns}
    for check in case['checks']:
        if check['id'] in blocked:
            results[check['id']] = {'type': check['type'], 'verdict': 'blocked',
                                    'detail': f'turn {target_turn(check, count)} did not complete'}
        elif check['type'] != 'judge':
            ok, detail = deterministic.evaluate(check, outcome['turns'])
            results[check['id']] = {'type': check['type'], 'verdict': 'pass' if ok else 'fail', 'detail': detail}
    judged = [check for check in case['checks'] if check['type'] == 'judge' and check['id'] not in blocked]
    if judged:
        grades = {}
        if judge is not None:
            try:
                grades, judge_usage = judge.grade({**case, 'checks': judged}, outcome['turns'])
            except Exception as error:  # A grader failure is recorded, never counted as a pass.
                judge_usage = {'error': type(error).__name__}
        for check in judged:
            row = grades.get(check['id'])
            if row is None:
                incomplete = True
                results[check['id']] = {'type': 'judge', 'verdict': 'skipped' if judge is None else 'unclear',
                                        'detail': 'judge disabled' if judge is None else 'no grade returned'}
            else:
                results[check['id']] = {'type': 'judge', 'verdict': row['verdict'], 'detail': row['reason'],
                                        'evidence': row.get('evidence', '')}
    verdicts = [row['verdict'] for row in results.values() if row['verdict'] != 'skipped']
    passed = all(verdict == 'pass' for verdict in verdicts) if verdicts else None
    return results, passed, judge_usage, incomplete


def pricing_label(settings):
    path = settings.model_pricing_path
    if path is None:
        return None
    try:
        value = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return 'unreadable'
    return value.get('version') if value.get('model') == settings.openai_model else 'model_mismatch'


def role_pricing(settings):
    """Model and price-file version per role, so a mixed run is not reported as one model."""
    return {role: {'model': chosen.openai_model, 'pricing': pricing_label(chosen)}
            for role in MIXED_ROLE_MODELS for chosen in [settings.for_role(role)]}


def run(cases, base_settings, client_factory, *, judge=None, repeats=1, workdir, allow_maps=False,
        model_label=None, judge_label=None, baseline=None, progress=print, cases_path=CASES):
    capabilities = IMPLEMENTED | ({'maps'} if allow_maps else set())
    skipped, runs, case_rows = [], [], []
    for case in cases:
        missing = gated(case, capabilities)
        if missing:
            skipped.append({'id': case['id'], 'reason': 'capability_missing', 'missing': missing})
            continue
        case_runs = []
        for attempt in range(repeats):
            progress(f'{case["id"]} run {attempt + 1}/{repeats}')
            row = {'case': case['id'], 'attempt': attempt + 1, 'execution_error': None, 'judge_incomplete': False,
                   'checks': {}, 'passed': False, 'tokens': None, 'cost_usd': None, 'model_calls': None, 'latency_ms': None,
                   'by_model': None}
            try:
                outcome = execute(case, base_settings, client_factory, Path(workdir)/f'{case["id"]}-{attempt + 1}',
                                  allow_maps=allow_maps)
                row['checks'], row['passed'], row['judge_usage'], row['judge_incomplete'] = grade(case, outcome, judge)
                row.update(tokens=outcome['tokens'], cost_usd=outcome['cost_usd'], model_calls=outcome['model_calls'],
                           latency_ms=outcome['latency_ms'], by_model=outcome['by_model'],
                           transcript=[{'user': turn['user'], 'status': turn['task_status'], 'error_code': turn['error_code'],
                                        'delivery_issues': turn['delivery_issues'],
                                        'answer': turn['reply'].get('answer'), 'questions': turn['reply'].get('questions', []),
                                        'proposals': turn['proposals'],
                                        'tools': [step['tool_name'] + ':' + step['status'] for step in turn['steps']],
                                        # For the error classifier and arm comparison (evals/benchmark/arms.py).
                                        'evidence': turn['evidence_digest'], 'links_removed': turn.get('links_removed'),
                                        'latency_ms': turn['latency_ms']}
                                       for turn in outcome['turns']])
            except Exception as error:
                row['execution_error'] = type(error).__name__ + ': ' + str(error)[:300]
                row['traceback_tail'] = traceback.format_exc().splitlines()[-3:]
            case_runs.append(row)
            runs.append(row)
        case_rows.append(stats.summarize_case(case, case_runs))
    cases_json = Path(cases_path).read_bytes()
    report = {'schema_version': SCHEMA_VERSION, 'created_at': datetime.now(timezone.utc).isoformat(),
              'config': {'repeats': repeats, 'model': model_label, 'judge_model': judge_label, 'allow_maps': allow_maps,
                         'cases_file': Path(cases_path).name, 'case_ids': [case['id'] for case in cases],
                         # Without a price file every cost stays unknown (cost_coverage 0), never zero.
                         'model_pricing': pricing_label(base_settings), 'web_search': 'fixture_only',
                         # Search runs on a fixture, so its role is listed but never called or priced here.
                         'mixed_models': base_settings.mixed_models, 'roles': role_pricing(base_settings),
                         'judge_version': JUDGE_VERSION},
              'versions': {**versions(), 'cases_sha256': hashlib.sha256(cases_json).hexdigest(),
                           'prompt_manifest': json.loads((ROOT/'backend/app/prompts/manifest.json').read_text(encoding='utf-8')).get('version')},
              'overall': stats.overall(case_rows, skipped, runs), 'cases': case_rows, 'skipped': skipped, 'runs': runs}
    if baseline:
        report['comparison'] = stats.compare(report, baseline)
    return report


def catalog_markdown(cases):
    """Human review sheet: what each case checks and the reviewer notes."""
    lines = ['# Benchmark case list (for human review)', '',
             'Status: `approved` runs by default; `needs_review` was rewritten from the original development set; `draft` is new; `deferred` belongs to a later stage and does not run yet. Set the status to `approved` once reviewed.', '',
             'User turns are sent to the agent exactly as written, in the language the case tests. Non-English turns are followed by an English gloss for reviewers; the gloss is never sent to the agent.', '',
             '| ID | Status | Category | Title | Data | Turns | Checks |', '| --- | --- | --- | --- | --- | --- | --- |']
    for case in cases:
        lines.append(f"| {case['id']} | {case['status']} | {case['category']} | {case['title']} | {case.get('market', 'production')} "
                     f"| {len(case['turns'])} | {len(case['checks'])} |")
    for case in cases:
        lines += ['', f"## {case['id']} {case['title']}", '',
                  f"- Origin: {case.get('origin', 'new')}; status: {case['status']}; data: {case.get('market', 'production')}"
                  + (f"; requires: {', '.join(case['capabilities'])}" if case.get('capabilities') else ''),
                  f"- **What it checks**: {case['checks_summary']}"]
        for index, turn in enumerate(case['turns']):
            lines.append(f"- Turn {index + 1} user input: {turn_label(turn)}")
            if turn.get('user_en'):
                lines.append(f"  - English gloss: {turn['user_en']}")
        if case.get('setup'):
            lines.append(f"- Setup state: `{json.dumps(case['setup'], ensure_ascii=False)}`")
        lines.append('- Checks:')
        for check in case['checks']:
            if check['type'] == 'judge':
                text = ('Must: ' + check['must']) if 'must' in check else ('Must not: ' + check['must_not'])
                lines.append(f"  - `{check['id']}` (model-judged) {text}")
            else:
                spec = {key: value for key, value in check.items() if key not in ('id', 'type')}
                lines.append(f"  - `{check['id']}` (deterministic) {check['type']} {json.dumps(spec, ensure_ascii=False)}")
        if case.get('review_notes'):
            lines.append(f"- **Review notes**: {case['review_notes']}")
    return '\n'.join(lines) + '\n'
