"""Small privacy allowlist for one evidence-tool span per JSONL record."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def code_version():
    files = ['data_pipeline/agent.py', 'data_pipeline/store.py',
             'data_pipeline/market_rules.py', 'data_pipeline/tracing.py',
             'data_pipeline/runtime.py', 'data_pipeline/demo.py', 'data_pipeline/area_query.py']
    source = hashlib.sha256(''.join(f + digest(ROOT / f) for f in files).encode()).hexdigest()
    git = shutil.which('git')
    revision, dirty = None, None
    if git:
        try:
            revision = subprocess.check_output([git, '-C', str(ROOT), 'rev-parse', 'HEAD'], stderr=subprocess.DEVNULL, text=True).strip()
            dirty = bool(subprocess.check_output([git, '-C', str(ROOT), 'status', '--porcelain'], stderr=subprocess.DEVNULL))
        except (OSError, subprocess.SubprocessError):
            pass
    return {'git_commit': revision, 'working_tree_dirty': dirty, 'tool_source_sha256': source}


class TraceSession:
    """Create per trusted request/session; never take identifiers from user text.

    Writes must succeed before a result is released. A deployment must allocate
    separate paths per run; shared multiprocess append files are not supported.
    """
    def __init__(self, path=None):
        self.run_id = uuid.uuid4().hex
        self.task_id = uuid.uuid4().hex
        self.step = 0
        self.path = Path(path) if path else Path(os.environ.get('DWELLWISE_TRACE_DIR', ROOT / 'runs/traces')) / (self.run_id + '.jsonl')
        self.versions = {'code': code_version(), 'source_lock_sha256': digest(ROOT / 'data/sources.lock.json'),
                         'prompt': {'status': 'not_invoked', 'version': None, 'sha256': None}}

    def record_tool(self, *, tool_name, audience, execution_status, business_status,
                    state_version, data_mode, error_code, elapsed_ms, boundary_sha256):
        """Trusted tool wrapper span, sharing evidence run/task IDs and step counter.

        No arguments, user text, result bodies, references supplied by the model,
        paths, credentials or exception messages are accepted into this record.
        """
        tokens = (tool_name, audience, execution_status, business_status, data_mode)
        if any(not isinstance(value, str) or not re.fullmatch(r'[a-z][a-z0-9_]{0,79}', value) for value in tokens):
            raise ValueError('Invalid tool trace classification')
        if error_code is not None and not re.fullmatch(r'[a-z][a-z0-9_]{0,79}', error_code):
            raise ValueError('Invalid error classification')
        if not re.fullmatch(r'[0-9a-f]{64}', boundary_sha256):
            raise ValueError('Invalid boundary version')
        self.step += 1
        event = {'schema_version':'dwellwise.tool_trace.v1', 'run_id':self.run_id, 'task_id':self.task_id,
                 'timestamp':datetime.now(timezone.utc).isoformat(), 'step':self.step,
                 'tool_name':tool_name, 'audience':audience, 'execution_status':execution_status,
                 'business_status':business_status, 'state_version':state_version, 'data_mode':data_mode,
                 'error_code':error_code, 'elapsed_ms':round(elapsed_ms, 3), 'versions':self.versions,
                 'boundary_sha256':boundary_sha256, 'model_usage':{'status':'not_invoked', 'calls':0},
                 'live_search_calls':0}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open('a', encoding='utf-8', newline='\n') as stream:
            stream.write(json.dumps(event, ensure_ascii=False, allow_nan=False) + '\n')
        return self.step

    def call_evidence(self, params, *, store=None, data_mode='local_warehouse', backend_as_of=None):
        from .agent import build_agent_evidence
        from .market_rules import normalize_scope, BOROUGHS, LAYOUTS
        from .store import DataStore
        if data_mode not in ('local_warehouse', 'synthetic_fixture'):
            raise ValueError('Unsupported backend data mode')
        self.step += 1
        start = time.perf_counter()
        event = {'schema_version': 'dwellwise.trace.v1', 'run_id': self.run_id, 'task_id': self.task_id,
                 'timestamp': datetime.now(timezone.utc).isoformat(), 'step': self.step,
                 'tool_name': 'build_agent_evidence', 'arguments_summary': {}, 'versions': self.versions,
                 'data_mode': data_mode, 'data_version': None, 'evidence_ids': [], 'snapshot_id': None,
                 'model_usage': {'status': 'not_invoked', 'calls': 0, 'input_tokens': None, 'output_tokens': None},
                 'error_type': None}
        packet = None
        try:
            allowed = {'borough', 'layout', 'period', 'question', 'city', 'locale', 'retrieval_query', 'area_id', 'period_metric'}
            if not isinstance(params, dict) or set(params) - allowed:
                raise ValueError('Unsupported tool arguments')
            if any(not isinstance(v, str) for v in params.values()):
                raise ValueError('Tool arguments must be strings')
            if any(len(v) > (4000 if k == 'question' else 1000 if k == 'retrieval_query' else 100) for k, v in params.items()):
                raise ValueError('Argument too long')
            from .area_query import canonical_area, supported_areas, METRICS
            AREAS = supported_areas()  # Public market scope names only; anything else is masked.
            area = canonical_area(params.get('area_id', ''), AREAS)
            borough, layout = normalize_scope(params.get('borough', ''), params.get('layout', 'All'))
            period = params.get('period')
            event['arguments_summary'] = {
                'area_id': area if area in AREAS else 'not_provided_or_unsupported',
                'metric': params.get('period_metric', 'median_asking_rent') if params.get('period_metric', 'median_asking_rent') in METRICS else 'unsupported',
                'borough': borough if borough in BOROUGHS else 'not_provided_or_unsupported',
                'layout': layout if layout in set(LAYOUTS.values()) else 'unsupported',
                'period': period if period and re.fullmatch(r'\d{4}-\d{2}', period) else 'unspecified_or_invalid',
                'question_present': bool(params.get('question')),
                'retrieval_query_present': bool(params.get('retrieval_query')),
                'locale': params.get('locale') if params.get('locale') in ('zh', 'zh-CN', 'en', 'es') else 'other_or_unspecified'}
            store = store or DataStore()
            # DB report contains the source-lock version actually used to build it.
            event['data_version'] = store.status().get('lock_sha256')
            packet = build_agent_evidence(**params, store=store, as_of=backend_as_of)
            event.update(status='success', snapshot_id=packet['snapshot_id'],
                         evidence_ids=[packet['snapshot_id'] + ':' + x['id'] for x in packet['sources']],
                         result_status={'market': packet['market']['status'], 'knowledge': packet['knowledge']['status']})
            statuses = list(event['result_status'].values())
            event['terminal_state'] = 'evidence_ready' if 'available' in statuses and all(s in ('available', 'not_requested') for s in statuses) else 'partial_evidence'
        except Exception as exc:
            event.update(status='error', error_type=type(exc).__name__, result_status=None,
                         terminal_state='clarification_required' if isinstance(exc, (ValueError, TypeError)) else 'tool_unavailable')
            # Exception messages, stack locals and SQL/paths can contain private text.
        event['elapsed_ms'] = round((time.perf_counter() - start) * 1000, 3)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open('a', encoding='utf-8', newline='\n') as stream:
            stream.write(json.dumps(event, ensure_ascii=False, allow_nan=False) + '\n')
        return {'run_id': self.run_id, 'task_id': self.task_id, 'step': self.step,
                'status': event['status'], 'terminal_state': event['terminal_state'],
                'error_type': event['error_type'], 'evidence': packet}
