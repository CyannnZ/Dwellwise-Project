"""Recompute the study's headline results from sanitized records, offline."""
from collections import Counter
import json
from math import isclose
from pathlib import Path
from statistics import mean, median


def read(name):
    return json.loads(Path(__file__).with_name(name + '.json').read_text(encoding='utf-8'))


def check(value, expected, label):
    if not isclose(value, expected, abs_tol=0.000001):
        raise ValueError(f'{label} measured {value}, expected {expected}')


summary = read('study-summary')
for key, name in [('B', 'reliability'), ('D', 'decisions')]:
    rows = read(name)
    info = summary[key]
    cases = Counter(row['case'] for row in rows)
    check(len(cases), info['cases'], 'unique cases')
    check(len(rows), info['runs'], 'attempts')
    for case, count in cases.items():
        attempts = {r['attempt'] for r in rows if r['case'] == case}
        if count != 3 or attempts != {1, 2, 3}:
            raise ValueError(f'Unexpected repetitions for {case}')
    passed = sum(r['passed'] for r in rows)
    stable = len(cases) - len({r['case'] for r in rows if not r['passed']})
    check(passed, info['passed'], 'passes')
    check(stable, info['stable'], 'stable cases')
    check(sum(r['cost_usd'] for r in rows), info['model_usd'], 'advisor USD')
    check(sum(r['model_calls'] for r in rows), info['by_model']['models']['gpt-6.2-sol']['calls'], 'calls')
    print(f'{name}  {passed}/{len(rows)} ({passed/len(rows):.1%}), {stable}/{len(cases)} stable')

profiles = read('public-runs')['profiles']
audit = read('listing-audit')
check(len(profiles), 3, 'profiles')
check(sum(p['relogin'] for p in profiles), 3, 'restored projects')
check(median(p['search_seconds'] for p in profiles), read('public-runs')['search_median'], 'search seconds')
check(len(audit), 6, 'audited leads')
for p in profiles:
    check(sum(r['profile'] == p['key'] for r in audit), p['leads'], 'profile leads')
both = sum(bool(r['unit_confirmed'] and r['rent_confirmed']) for r in audit)
check(both, 1, 'unit and rent')
check(sum(r['rent_confirmed'] is True for r in audit), 2, 'rent supported')
check(sum(r['tier'] == 'provider' for r in audit), 4, 'provider only')
print(f'Railway  {len(profiles)} profiles, {both}/{len(audit)} leads with unit and rent confirmed')

usage = summary['B']['by_model']['models']['gpt-6.2-sol']
check(read('cost-stages')[-1]['cost_usd'], summary['B']['model_usd'], 'final batch')
print(f"Reliability  ${usage['cost_usd']:.2f}, {usage['cached_input_tokens']/usage['input_tokens']:.1%} cached input")
mixed = read('mixed-model-costs')
rates = next(r for r in mixed['rates'] if r['model'] == 'gpt-6.2-sol')
for r in mixed['runs']:
    price = ((r['tokens_in'] - r['cached_in']) * float(rates['input_per_million'])
             + r['cached_in'] * float(rates['cached_input_per_million'])
             + r['tokens_out'] * float(rates['output_per_million'])) / 1e6 + r['search_fees']
    check(price, r['sol_cached'], 'counterfactual price')
actual = mean(r['mixed'] for r in mixed['runs'])
baseline = mean(r['sol_cached'] for r in mixed['runs'])
check(actual, mixed['mean']['mixed'], 'mixed price')
check(baseline, mixed['mean']['sol_cached'], 'Sol comparison')
print(f'Mixed pricing  ${actual:.5f} vs ${baseline:.5f}, {1-actual/baseline:.1%} lower at fixed usage')
