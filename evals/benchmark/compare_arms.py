"""Offline comparison of the agent against a control arm, plus what the host caught.

Pass rates use only the checks both sides can be graded on (arms.COMPARABLE_CHECKS plus the
host task check), recomputed for the agent too, so the two numbers mean the same thing.
Paired by case: per-case pass-rate difference, a seeded bootstrap 95% interval over cases and an
exact two-sided sign test. No network, no model calls.
"""
from math import comb
import random

from . import runner
from .arms import COMPARABLE_CHECKS, answer_links, excluded
from .errors import ERROR_TYPES
from .stats import wilson

SCHEMA_VERSION = 'dwellwise.benchmark_arm_comparison.v1'
SEED = 20261129


def run_passed(run):
    """None when the run never executed (harness error): missing, not a failure of either arm."""
    if run.get('execution_error'):
        return None
    verdicts = [row['verdict'] for check_id, row in run['checks'].items()
                if (row['type'] in COMPARABLE_CHECKS or check_id == runner.TASK_CHECK) and row['verdict'] != 'skipped']
    return all(verdict == 'pass' for verdict in verdicts) if verdicts else None


def case_rates(report, ids):
    rates = {}
    for case_id in ids:
        values = [run_passed(run) for run in report['runs'] if run['case'] == case_id]
        values = [value for value in values if value is not None]
        rates[case_id] = sum(values) / len(values) if values else None
    return rates


def bootstrap(diffs, resamples=2000, seed=SEED):
    if not diffs:
        return None
    rng = random.Random(seed)
    means = sorted(sum(rng.choice(diffs) for _ in diffs) / len(diffs) for _ in range(resamples))
    return [round(means[int(0.025 * resamples)], 4), round(means[int(0.975 * resamples) - 1], 4)]


def sign_test(wins, losses):
    n = wins + losses
    if not n:
        return None
    tail = sum(comb(n, k) for k in range(0, min(wins, losses) + 1)) / 2 ** n
    return round(min(1.0, 2 * tail), 4)


def check_rates(report, ids):
    """Pooled pass rate per (case, check) over graded runs; blocked counts as not passed."""
    rows = {}
    for run in report['runs']:
        if run['case'] not in ids or run.get('execution_error'):
            continue
        for check_id, row in run['checks'].items():
            if row['type'] not in COMPARABLE_CHECKS or row['verdict'] == 'skipped':
                continue
            cell = rows.setdefault((run['case'], check_id), [0, 0])
            cell[0] += row['verdict'] == 'pass'
            cell[1] += 1
    return {key: passed / total for key, (passed, total) in rows.items() if total}


def turn_values(report, ids):
    """Per-turn latency (ms) and cost (run cost spread over its turns); None stays unknown."""
    latency, cost = [], []
    for run in report['runs']:
        if run['case'] not in ids or run.get('execution_error'):
            continue
        turns = [turn for turn in run.get('transcript') or [] if turn.get('error_code') != 'not_run']
        if not turns:
            continue
        for turn in turns:
            latency.append(turn['latency_ms'] if turn.get('latency_ms') is not None else (run.get('latency_ms') or 0) / len(turns))
        cost += [None if run.get('cost_usd') is None else run['cost_usd'] / len(turns)] * len(turns)
    return latency, cost


def percentile(values, share):
    values = sorted(values)
    return values[max(0, -(-int(share * 100) * len(values) // 100) - 1)] if values else None


def usage(report, ids):
    latency, cost = turn_values(report, ids)
    known = [value for value in cost if value is not None]
    return {'turns': len(latency), 'latency_p50_ms': percentile(latency, .5), 'latency_p95_ms': percentile(latency, .95),
            'mean_cost_per_turn_usd': round(sum(known) / len(known), 5) if known else None,
            'max_cost_per_turn_usd': round(max(known), 5) if known else None,
            'cost_coverage': round(len(known) / len(cost), 3) if cost else None}


def error_rates(errors, ids):
    """Per error type: share of classified turns that have it (Wilson 95%), and per 100 turns."""
    if errors is None:
        return None
    rows = [row for row in errors['runs'] if row['case'] in ids and row['status'] == 'ok']
    turns = sum(row['turns'] for row in rows)
    result = {'classified_runs': len(rows), 'classified_turns': turns,
              'not_classified': sum(1 for row in errors['runs'] if row['case'] in ids and row['status'] != 'ok'),
              'errors_version': errors.get('errors_version'), 'types': {}}
    any_turns = set()
    for kind in ERROR_TYPES:
        hit = {(row['case'], row['attempt'], item['turn']) for row in rows for item in row['errors'] if item['type'] == kind}
        any_turns |= hit
        result['types'][kind] = {'turns_with_error': len(hit), 'per_100_turns': round(100 * len(hit) / turns, 1) if turns else None,
                                 'ci95': wilson(len(hit), turns)}
    result['any_error'] = {'turns_with_error': len(any_turns),
                           'per_100_turns': round(100 * len(any_turns) / turns, 1) if turns else None,
                           'ci95': wilson(len(any_turns), turns)}
    return result


def links(report, ids):
    shown = unsourced = removed = 0
    removed_known = False
    for run in report['runs']:
        if run['case'] not in ids:
            continue
        for turn in run.get('transcript') or []:
            shown += len(turn['links'] if 'links' in turn else answer_links(turn.get('answer')))
            unsourced += len(turn.get('links_not_in_sources') or [])
            if turn.get('links_removed') is not None:
                removed_known = True
                removed += turn['links_removed']
    return {'links_in_answers': shown, 'links_not_in_search_sources': unsourced,
            'links_removed_by_host': removed if removed_known else 'not_recorded'}


def host_catches(report):
    """What the Dwellwise host stopped before the user saw it, from an agent report. Offline."""
    turns = [turn for run in report['runs'] for turn in run.get('transcript') or []]
    rejected, issues, repaired = {}, {}, 0
    for turn in turns:
        for tool in turn.get('tools') or []:
            name, _, status = tool.rpartition(':')
            if status not in ('success', 'reused'):
                rejected[f'{name}:{status}'] = rejected.get(f'{name}:{status}', 0) + 1
        if turn.get('delivery_issues'):
            repaired += 1
            for issue in turn['delivery_issues']:
                issues[issue.get('code') or 'unknown'] = issues.get(issue.get('code') or 'unknown', 0) + 1
    removed = [turn['links_removed'] for turn in turns if turn.get('links_removed') is not None]
    return {'turns': len(turns),
            'turns_with_rejected_answer': repaired, 'rejected_answer_codes': dict(sorted(issues.items(), key=lambda kv: -kv[1])),
            'tool_calls_not_run': dict(sorted(rejected.items(), key=lambda kv: -kv[1])),
            'tool_calls_not_run_total': sum(rejected.values()),
            'links_removed_by_host': sum(removed) if removed else 'not_recorded',
            'note': 'Rejected answers were repaired or replaced before delivery; tool calls not run were refused or failed '
                    'at the host boundary (rejected = refused by the host; error = failed while running).'}


def compare(agent, control, cases, agent_errors=None, control_errors=None):
    """agent and control are report.json dicts; errors are optional classifier outputs."""
    by_id = {case['id']: case for case in cases}
    ran = {run['case'] for run in control['runs']} & {run['case'] for run in agent['runs']}
    ids = sorted(case_id for case_id in ran if case_id in by_id and excluded(by_id[case_id]) is None)
    a, b = case_rates(agent, ids), case_rates(control, ids)
    paired = [case_id for case_id in ids if a[case_id] is not None and b[case_id] is not None]
    diffs = [a[case_id] - b[case_id] for case_id in paired]
    wins, losses = sum(d > 0 for d in diffs), sum(d < 0 for d in diffs)
    ca, cb = check_rates(agent, set(paired)), check_rates(control, set(paired))
    gaps = []
    for key in sorted(set(ca) & set(cb)):
        check = next((c for c in by_id[key[0]]['checks'] if c['id'] == key[1]), {})
        gaps.append({'case': key[0], 'check': key[1], 'agent': round(ca[key], 3), 'control': round(cb[key], 3),
                     'delta': round(ca[key] - cb[key], 3),
                     'criterion': ('must: ' + check['must']) if 'must' in check else ('must_not: ' + check.get('must_not', check.get('type', '')))})
    gaps.sort(key=lambda row: (-abs(row['delta']), row['case'], row['check']))
    mean = lambda rates: round(sum(rates[i] for i in paired) / len(paired), 4) if paired else None
    errors = None
    if agent_errors is not None or control_errors is not None:
        errors = {'agent': error_rates(agent_errors, set(paired)), 'control': error_rates(control_errors, set(paired))}
        if agent_errors and control_errors and agent_errors.get('errors_version') != control_errors.get('errors_version'):
            errors['warning'] = 'errors_version differs: rates are not comparable'
    return {'schema_version': SCHEMA_VERSION, 'control_arm': (control.get('config') or {}).get('arm'),
            'errors': errors,
            'agent_report': {'run_id': agent.get('run_id'), 'created_at': agent.get('created_at'),
                             'model': (agent.get('config') or {}).get('model')},
            'control_report': {'created_at': control.get('created_at'), 'model': (control.get('config') or {}).get('model'),
                               'arms_version': (control.get('config') or {}).get('arms_version')},
            'same_model': (agent.get('config') or {}).get('model') == (control.get('config') or {}).get('model'),
            'same_judge': ((agent.get('config') or {}).get('judge_model'), (agent.get('config') or {}).get('judge_version'))
                          == ((control.get('config') or {}).get('judge_model'), (control.get('config') or {}).get('judge_version')),
            'paired_cases': len(paired), 'unpaired_cases': sorted(set(ids) - set(paired)),
            'excluded_cases': {case_id: excluded(by_id[case_id]) for case_id in sorted(ran) if case_id in by_id and excluded(by_id[case_id])},
            'pass_rate': {'agent': mean(a), 'control': mean(b), 'delta': round(sum(diffs) / len(diffs), 4) if diffs else None,
                          'delta_ci95_bootstrap': bootstrap(diffs), 'agent_better_cases': wins, 'control_better_cases': losses,
                          'ties': len(diffs) - wins - losses, 'sign_test_p': sign_test(wins, losses)},
            'per_case': [{'case': i, 'agent': a[i], 'control': b[i], 'delta': round(a[i] - b[i], 4)} for i in paired],
            'largest_check_gaps': [row for row in gaps if row['delta']][:20],
            'usage': {'agent': usage(agent, set(paired)), 'control': usage(control, set(paired))},
            'links': {'agent': links(agent, set(paired)), 'control': links(control, set(paired))}}


def markdown(result):
    rate = result['pass_rate']
    pct = lambda value: '—' if value is None else f'{value * 100:.1f}%'
    lines = [f"# Agent vs control ({result['control_arm']})", '',
             f"- Paired cases: {result['paired_cases']}; same model: {result['same_model']}; same judge: {result['same_judge']}",
             f"- Pass rate (comparable checks): agent {pct(rate['agent'])}, control {pct(rate['control'])}, "
             f"difference {pct(rate['delta'])} (95% CI {rate['delta_ci95_bootstrap']}), sign test p = {rate['sign_test_p']}",
             f"- Cases: agent better {rate['agent_better_cases']}, control better {rate['control_better_cases']}, tie {rate['ties']}", '']
    errors = result.get('errors') or {}
    if errors.get('agent') or errors.get('control'):
        lines += ['| Error type | Agent / 100 turns | Control / 100 turns |', '| --- | --- | --- |']
        for kind in [*ERROR_TYPES, 'any_error']:
            cell = lambda side: '—' if not errors.get(side) else (
                errors[side]['any_error'] if kind == 'any_error' else errors[side]['types'][kind])['per_100_turns']
            lines.append(f'| {kind} | {cell("agent")} | {cell("control")} |')
        lines.append('')
    usage, link = result['usage'], result['links']
    lines += ['| | Agent | Control |', '| --- | --- | --- |',
              f"| Turn latency P95 (ms) | {usage['agent']['latency_p95_ms']} | {usage['control']['latency_p95_ms']} |",
              f"| Mean cost per turn (USD) | {usage['agent']['mean_cost_per_turn_usd']} | {usage['control']['mean_cost_per_turn_usd']} |",
              f"| Links in answers | {link['agent']['links_in_answers']} | {link['control']['links_in_answers']} |",
              f"| Links not in search sources | (host keeps only evidence links) | {link['control']['links_not_in_search_sources']} |",
              f"| Links removed by host | {link['agent']['links_removed_by_host']} | — |", '']
    if result['largest_check_gaps']:
        lines += ['Largest check gaps:', '']
        lines += [f"- {row['case']} `{row['check']}`: agent {pct(row['agent'])}, control {pct(row['control'])} — {row['criterion']}"
                  for row in result['largest_check_gaps'][:10]]
    return '\n'.join(lines) + '\n'
