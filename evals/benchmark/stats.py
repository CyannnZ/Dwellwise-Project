"""Repeated-run statistics: pass rates, Wilson intervals, flakiness and cost."""
from math import sqrt
from statistics import mean, median


def wilson(passed, total, z=1.96):
    if not total:
        return None
    p = passed / total
    denominator = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denominator
    half = z * sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denominator
    return [round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4)]


def known_mean(values):
    values = [value for value in values if value is not None]
    return mean(values) if values else None


def add_known(left, right):
    return None if left is None or right is None else left + right


def merge_by_model(runs):
    """Sum each run's per-model usage. A run without usage (execution error, older report) is left
    out and counted in usage_runs' complement; an unknown value inside a total keeps it unknown."""
    rows, counted = {}, [run['by_model'] for run in runs if run.get('by_model') is not None]
    for usage in counted:
        for name, part in usage.items():
            row = rows.setdefault(name, {'calls': 0, 'input_tokens': 0, 'cached_input_tokens': 0,
                                         'output_tokens': 0, 'cost_usd': 0.0, 'price_versions': []})
            row['calls'] += part['calls']
            for key in ('input_tokens', 'cached_input_tokens', 'output_tokens', 'cost_usd'):
                row[key] = add_known(row[key], part[key])
            row['price_versions'] += [v for v in part['price_versions'] if v not in row['price_versions']]
    for row in rows.values():
        row['cached_input_share'] = (row['cached_input_tokens'] / row['input_tokens']
                                     if row['input_tokens'] and row['cached_input_tokens'] is not None else None)
        row['cost_usd'] = round(row['cost_usd'], 6) if row['cost_usd'] is not None else None
    return {'usage_runs': len(counted), 'runs': len(runs), 'models': rows}


def cached_input_share(by_model):
    rows = by_model['models'].values()
    if not rows or any(row['input_tokens'] is None or row['cached_input_tokens'] is None for row in rows):
        return None
    total = sum(row['input_tokens'] for row in rows)
    return sum(row['cached_input_tokens'] for row in rows) / total if total else None


def summarize_case(case, runs):
    checks = {}
    for run in runs:
        for check_id, outcome in run['checks'].items():
            row = checks.setdefault(check_id, {'type': outcome['type'], 'pass': 0, 'fail': 0, 'unclear': 0,
                                               'blocked': 0, 'skipped': 0})
            row[outcome['verdict']] += 1
    for row in checks.values():
        # Blocked (its turn failed) is in the denominator: a check never shown to work has not passed.
        graded = row['pass'] + row['fail'] + row['unclear'] + row['blocked']
        row['pass_rate'] = row['pass'] / graded if graded else None
    passed = sum(run['passed'] is True for run in runs)
    graded_runs = [run for run in runs if run['passed'] is not None]
    rate = passed / len(graded_runs) if graded_runs else None
    return {'id': case['id'], 'title': case['title'], 'status': case['status'], 'category': case['category'],
            'runs': len(runs), 'passed_runs': passed, 'pass_rate': rate, 'ci95': wilson(passed, len(graded_runs)),
            'flaky': rate is not None and 0 < rate < 1,
            'execution_errors': sum(run['execution_error'] is not None for run in runs),
            'judge_incomplete': any(run['judge_incomplete'] for run in runs),
            'mean_model_calls': known_mean([run['model_calls'] for run in runs]),
            'mean_tokens': known_mean([run['tokens'] for run in runs]),
            'mean_cost_usd': known_mean([run['cost_usd'] for run in runs]),
            'mean_latency_ms': known_mean([run['latency_ms'] for run in runs]),
            'by_model': merge_by_model(runs),
            'checks': checks}


def overall(case_summaries, skipped, runs):
    rated = [row for row in case_summaries if row['pass_rate'] is not None]
    costs = [run['cost_usd'] for run in runs]
    rated_runs = [run for run in runs if run['passed'] is not None]
    turns = [turn['latency_ms'] for run in runs for turn in run.get('transcript') or []
             if turn.get('latency_ms') is not None]
    judgments = [check['verdict'] for run in runs for check in run.get('checks', {}).values()
                 if check['type'] == 'judge']
    by_model = merge_by_model(runs)
    return {'timed_turns': len(turns), 'median_turn_latency_ms': median(turns) if turns else None,
            'mean_turn_latency_ms': known_mean(turns),
            'judge_checks_skipped': judgments.count('skipped'),
            'judge_checks_unresolved': sum(v in ('blocked', 'unclear') for v in judgments),
            'pass_rate_scope': 'executed_checks_only' if 'skipped' in judgments else 'all_required_checks',
            'cases_run': len(case_summaries), 'cases_skipped': len(skipped), 'runs': len(runs),
            'mean_case_pass_rate': mean(row['pass_rate'] for row in rated) if rated else None,
            'run_pass_rate': sum(run['passed'] for run in rated_runs) / len(rated_runs) if rated_runs else None,
            'stable_pass_cases': sum(row['pass_rate'] == 1 for row in rated),
            'stable_fail_cases': sum(row['pass_rate'] == 0 for row in rated),
            'flaky_cases': sum(row['flaky'] for row in rated),
            'execution_errors': sum(run['execution_error'] is not None for run in runs),
            'known_cost_usd': sum(cost for cost in costs if cost is not None) if any(c is not None for c in costs) else None,
            'cost_coverage': sum(cost is not None for cost in costs) / len(costs) if costs else None,
            'mean_latency_ms': known_mean([run['latency_ms'] for run in runs]),
            # Raw tokens count cached input at full weight; cost is the comparable usage figure.
            'mean_tokens': known_mean([run['tokens'] for run in runs]),
            'mean_cost_usd': known_mean(costs),
            'cached_input_share': cached_input_share(by_model),
            'by_model': by_model,
            'delivery_issues': delivery_issues(runs)}


def delivery_issues(runs):
    """How often the host rejected an answer, by code and schema path (repairs included)."""
    counts = {}
    for run in runs:
        for turn in run.get('transcript') or []:
            for issue in turn.get('delivery_issues') or []:
                for key in [issue.get('code') or 'unknown'] + [f"{issue.get('code')}:{field}" for field in issue.get('fields') or []]:
                    counts[key] = counts.get(key, 0) + 1
    return dict(sorted(counts.items(), key=lambda item: -item[1]))


def compare(current, baseline):
    """Per-case pass-rate and mean cost per run against an earlier report (same case ids only)."""
    old = {row['id']: row for row in baseline.get('cases', [])}
    return [{'id': row['id'], 'before': old[row['id']]['pass_rate'], 'after': row['pass_rate'],
             'delta': None if row['pass_rate'] is None or old[row['id']]['pass_rate'] is None
             else round(row['pass_rate'] - old[row['id']]['pass_rate'], 4),
             'cost_before_usd': old[row['id']].get('mean_cost_usd'), 'cost_after_usd': row.get('mean_cost_usd')}
            for row in current['cases'] if row['id'] in old]
