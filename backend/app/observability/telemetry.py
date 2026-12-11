"""Typed, body-free spans for real model calls and explicit metric denominators."""
import json
import hashlib
from functools import lru_cache
import math
from pathlib import Path
import secrets
from statistics import median
from typing import Annotated, Literal
from pydantic import Field, model_validator
from ..schemas import DTO
from ..repositories.private_store import now
from ..core.config import ROOT


@lru_cache(maxsize=1)
def versions():
    files = sorted((ROOT/'backend/app').rglob('*.py'))
    return {'backend_sha256':hashlib.sha256(b''.join(p.relative_to(ROOT).as_posix().encode()+p.read_bytes() for p in files)).hexdigest(),
            'source_lock_sha256':hashlib.sha256((ROOT/'data/sources.lock.json').read_bytes()).hexdigest()}


class Span(DTO):
    schema_version: Literal['dwellwise.application_span.v1'] = 'dwellwise.application_span.v1'
    span_id: str = Field(default_factory=lambda:secrets.token_hex(16),pattern=r'^[0-9a-f]{32}$')
    run_id: str = Field(pattern=r'^[0-9a-f]{32}$')
    task_id: str = Field(pattern=r'^[0-9a-f]{32}$')
    project_id: str = Field(pattern=r'^[0-9a-f]{32}$')
    parent_span_id: str | None = Field(default=None,pattern=r'^[0-9a-f]{32}$')
    timestamp: str = Field(default_factory=now)
    kind: Literal['task','model','tool']
    operation: str = Field(pattern=r'^[a-z][a-z0-9_]{0,79}$')
    status: Literal['success','error','unavailable']
    elapsed_ms: float = Field(ge=0,allow_inf_nan=False)
    first_output_ms: float | None = Field(default=None,ge=0,allow_inf_nan=False)
    first_progress_ms: float | None = Field(default=None,ge=0,allow_inf_nan=False)
    first_answer_ms: float | None = Field(default=None,ge=0,allow_inf_nan=False)
    first_listing_ms: float | None = Field(default=None,ge=0,allow_inf_nan=False)
    error_code: str | None = Field(default=None,pattern=r'^[a-z][a-z0-9_]{0,79}$')
    # Schema paths of a rejected answer (e.g. "pending_changes.0.value"): field names only, never values.
    issue_fields: list[Annotated[str,Field(max_length=120,pattern=r'^[a-z][a-z0-9_.:]{0,119}$')]] = Field(default_factory=list,max_length=8)
    provider: str | None = Field(default=None,max_length=80,pattern=r'^[a-zA-Z0-9_.:/-]+$')
    model: str | None = Field(default=None,max_length=120,pattern=r'^[a-zA-Z0-9_.:/-]+$')
    input_tokens: int | None = Field(default=None,ge=0,strict=True)
    output_tokens: int | None = Field(default=None,ge=0,strict=True)
    cached_input_tokens: int | None = Field(default=None,ge=0,strict=True)
    # How tools were offered: fixed catalog + provider allow list, or the per-call list (fallback).
    tool_mode: Literal['allowed_tools','dynamic'] | None = None
    estimated_cost: float | None = Field(default=None,ge=0,allow_inf_nan=False)
    cost_basis: Literal['unknown','estimated','reported'] = 'unknown'
    currency: Literal['USD'] = 'USD'
    price_version: str | None = Field(default=None,max_length=80,pattern=r'^[a-zA-Z0-9_.:/-]+$')
    attempt: int = Field(default=1,ge=1,le=20,strict=True)
    prompt_sha256: str | None = Field(default=None,pattern=r'^[0-9a-f]{64}$')
    data_mode: Literal['local_warehouse','historical_demo','authorized_snapshot','synthetic_fixture','model_usage','current_route_scenario','live_web_search'] = 'local_warehouse'
    state_version: int | None = Field(default=None,ge=0)
    versions: dict[str,str] = Field(default_factory=versions)

    @model_validator(mode='after')
    def coherent(self):
        if (self.estimated_cost is None) != (self.cost_basis=='unknown'):
            raise ValueError('Unknown cost must stay null')
        if self.cost_basis=='estimated' and not self.price_version:
            raise ValueError('Estimated cost needs a price version')
        if self.kind=='model' and (not self.provider or not self.model):
            raise ValueError('Model identity required')
        if self.cached_input_tokens is not None and (self.input_tokens is None or self.cached_input_tokens>self.input_tokens):
            raise ValueError('Invalid cached token subtotal')
        return self


def record(repository, trace_dir, owner, span):
    # Inputs and outputs are deliberately absent from the accepted schema.
    event = span.model_dump(mode='json')
    target = Path(trace_dir)/'application'/f'{span.run_id}.jsonl'
    target.parent.mkdir(parents=True,exist_ok=True)
    with target.open('a',encoding='utf-8',newline='\n') as stream:
        stream.write(json.dumps(event,ensure_ascii=False,allow_nan=False)+'\n')
    repository.record_span(owner,span.project_id,span.task_id,event)


def _percentile(values, fraction):
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered)*fraction)-1)]


def overview(repository, *, days=14, failure_limit=20):
    """Cross-project, body-free operating view for the local admin console.

    Reads only span metadata and task status/error columns; never task arguments,
    results, messages or memories. Unknown usage/cost stays null, never zero.
    """
    days = max(1, min(int(days), 90))
    with repository.connect() as db:
        events = [json.loads(row[0]) for row in db.execute('SELECT event FROM spans')]
        task_rows = [dict(row) for row in db.execute(
            'SELECT id,project_id,kind,status,error_code,created_at,updated_at,evaluation FROM tasks')]
        project_count = db.execute('SELECT COUNT(*) FROM projects').fetchone()[0]
    models = [row for row in events if row.get('kind') == 'model']
    tools = [row for row in events if row.get('kind') == 'tool']
    turns = [row for row in events if row.get('kind') == 'task' and row.get('operation') == 'advisor_turn']

    def known_sum(rows, field):
        return sum(row[field] for row in rows) if rows and all(row.get(field) is not None for row in rows) else None

    statuses = {}
    for row in task_rows:
        statuses[row['status']] = statuses.get(row['status'], 0) + 1
    evaluated = [json.loads(row['evaluation']) for row in task_rows if row['evaluation']]

    error_codes = {}
    for row in task_rows:
        if row['error_code']:
            key = ('task', row['kind'], row['error_code'])
            error_codes[key] = error_codes.get(key, 0) + 1
    for row in events:
        if row.get('status') != 'success' and row.get('error_code') and row.get('kind') in ('model', 'tool'):
            key = (row['kind'], row['operation'], row['error_code'])
            error_codes[key] = error_codes.get(key, 0) + 1

    operations = {}
    for row in tools + models:
        item = operations.setdefault((row['kind'], row['operation']), {'calls': 0, 'errors': 0, 'elapsed': []})
        item['calls'] += 1
        item['errors'] += row.get('status') != 'success'
        item['elapsed'].append(row['elapsed_ms'])

    daily = {}
    for row in task_rows:
        day = daily.setdefault(row['created_at'][:10], {'tasks': 0, 'failed': 0, 'model_calls': 0,
                                                        'tokens': 0, 'tokens_known': True, 'cost': None})
        day['tasks'] += 1
        day['failed'] += row['status'] in ('failed', 'interrupted', 'unavailable')
    for row in models:
        day = daily.setdefault(row['timestamp'][:10], {'tasks': 0, 'failed': 0, 'model_calls': 0,
                                                       'tokens': 0, 'tokens_known': True, 'cost': None})
        day['model_calls'] += 1
        if row.get('input_tokens') is None or row.get('output_tokens') is None:
            day['tokens_known'] = False
        else:
            day['tokens'] += row['input_tokens'] + row['output_tokens']
        if row.get('estimated_cost') is not None:
            day['cost'] = (day['cost'] or 0) + row['estimated_cost']
    series = [{'date': key, 'tasks': value['tasks'], 'failed': value['failed'], 'model_calls': value['model_calls'],
               'tokens': value['tokens'] if value['tokens_known'] else None, 'known_cost': value['cost']}
              for key, value in sorted(daily.items())[-days:]]

    failures = sorted((row for row in task_rows if row['status'] in ('failed', 'interrupted', 'unavailable')),
                      key=lambda row: row['created_at'], reverse=True)[:failure_limit]
    model_elapsed = [row['elapsed_ms'] for row in models]
    turn_elapsed = [row['elapsed_ms'] for row in turns]
    first_answers = [row['first_answer_ms'] for row in turns if row.get('first_answer_ms') is not None]
    first_progress = [row['first_progress_ms'] for row in turns if row.get('first_progress_ms') is not None]
    calls_per_turn = {}
    for row in models:
        calls_per_turn[row['run_id']] = calls_per_turn.get(row['run_id'], 0) + 1
    model_names = {}
    for row in models:
        model_names[row.get('model') or 'unknown'] = model_names.get(row.get('model') or 'unknown', 0) + 1
    return {
        'schema_version': 'dwellwise.admin_overview.v1',
        'generated_at': now(),
        'totals': {
            'projects': project_count, 'tasks': len(task_rows), 'task_status': statuses,
            'advisor_turns': len(turns),
            'turn_error_rate': sum(row['status'] != 'success' for row in turns)/len(turns) if turns else None,
            'model_calls': len(models),
            'model_error_rate': sum(row['status'] != 'success' for row in models)/len(models) if models else None,
            'tool_calls': len(tools),
            'tool_error_rate': sum(row['status'] != 'success' for row in tools)/len(tools) if tools else None,
            'delivery_validation_failures': sum(row['operation'] == 'validate_delivery' and row['status'] != 'success' for row in tools),
            'input_tokens': known_sum(models, 'input_tokens'), 'output_tokens': known_sum(models, 'output_tokens'),
            'cached_input_tokens': known_sum(models, 'cached_input_tokens'),
            'known_cost_subtotal': sum(row['estimated_cost'] for row in models if row.get('estimated_cost') is not None)
                if any(row.get('estimated_cost') is not None for row in models) else None,
            'cost_coverage': sum(row.get('estimated_cost') is not None for row in models)/len(models) if models else None,
            'currency': 'USD',
            'p50_model_ms': median(model_elapsed) if model_elapsed else None,
            'p95_model_ms': _percentile(model_elapsed, .95),
            'p50_turn_ms': median(turn_elapsed) if turn_elapsed else None,
            'p95_turn_ms': _percentile(turn_elapsed, .95),
            'p50_first_progress_ms': median(first_progress) if first_progress else None,
            'p50_first_answer_ms': median(first_answers) if first_answers else None,
            'avg_model_calls_per_turn': sum(calls_per_turn.values())/len(calls_per_turn) if calls_per_turn else None,
            'evaluated_tasks': len(evaluated),
            'task_success_rate': sum(bool(row.get('passed')) for row in evaluated)/len(evaluated) if evaluated else None,
            'success_denominator': 'explicitly_evaluated_tasks', 'execution_is_not_goal_success': True,
        },
        'models': [{'model': key, 'calls': value} for key, value in sorted(model_names.items(), key=lambda item: -item[1])],
        'operations': sorted(({'kind': kind, 'operation': operation, 'calls': item['calls'], 'errors': item['errors'],
                               'error_rate': item['errors']/item['calls'],
                               'p50_ms': median(item['elapsed']), 'p95_ms': _percentile(item['elapsed'], .95)}
                              for (kind, operation), item in operations.items()), key=lambda row: -row['calls']),
        'error_codes': sorted(({'source': source, 'operation': operation, 'error_code': code, 'count': count}
                               for (source, operation, code), count in error_codes.items()), key=lambda row: -row['count'])[:30],
        'daily': series,
        'recent_failures': [{key: row[key] for key in ('id', 'project_id', 'kind', 'status', 'error_code', 'created_at')}
                            for row in failures],
    }


def metrics(repository, owner, project_id):
    spans = repository.spans(owner,project_id)
    tasks = repository.tasks(owner,project_id)
    models = [row for row in spans if row['kind']=='model']
    elapsed = sorted(row['elapsed_ms'] for row in models)
    first_answers=[row['first_answer_ms'] for row in spans if row['kind']=='task' and row.get('first_answer_ms') is not None]
    evaluated = [row for row in tasks if row['evaluation'] is not None]
    def total(field):
        return sum(row[field] for row in models) if models and all(row[field] is not None for row in models) else None
    return {'model_calls':len(models),'model_error_rate':sum(row['status']=='error' for row in models)/len(models) if models else None,
            'delivery_validation_failures':sum(row['kind']=='tool' and row['operation']=='validate_delivery' and row['status']=='error' for row in spans),
            'p50_first_answer_ms':median(first_answers) if first_answers else None,
            'input_tokens':total('input_tokens'),'output_tokens':total('output_tokens'),
            'known_cost_subtotal':sum(row['estimated_cost'] for row in models if row['estimated_cost'] is not None) if any(row['estimated_cost'] is not None for row in models) else None,
            'cost_coverage':sum(row['estimated_cost'] is not None for row in models)/len(models) if models else None,
            'currency':'USD','p50_model_ms':median(elapsed) if elapsed else None,
            'p95_model_ms':elapsed[max(0,math.ceil(len(elapsed)*.95)-1)] if elapsed else None,
            'task_count':len(tasks),'completed_tasks':sum(row['status']=='completed' for row in tasks),
            'failed_tasks':sum(row['status']=='failed' for row in tasks),
            'evaluated_tasks':len(evaluated),'task_success_rate':sum(row['evaluation']['passed'] for row in evaluated)/len(evaluated) if evaluated else None,
            'success_denominator':'explicitly_evaluated_tasks','execution_is_not_goal_success':True}
