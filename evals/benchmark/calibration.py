"""Judge calibration (stage 6 / G6): a person re-grades a sample of the judge's verdicts.

Offline: reads a finished report and the case file, writes a CSV, and scores it once filled.
Every failing judge verdict is included (they matter most), then passes sampled with a fixed
seed. The sheet shows what the judge saw (facts, rule, answer); the verdict sits in its own
column, so cover it while grading if you want a blind pass.
"""
import csv
import random

from . import runner

COLUMNS = ['case', 'attempt', 'check', 'rule', 'facts', 'user', 'answer', 'judge_verdict', 'judge_reason',
           'human_verdict', 'notes']
VERDICTS = ('pass', 'fail')
AGREEMENT_BAR = 0.90


def rows(report, cases):
    by_id = {case['id']: case for case in cases}
    for run in report['runs']:
        case = by_id.get(run['case'])
        if case is None:
            continue
        specs = {check['id']: check for check in case['checks'] if check.get('type') == 'judge'}
        for check_id, result in run['checks'].items():
            spec = specs.get(check_id)
            if spec is None or result.get('verdict') not in VERDICTS:
                continue  # blocked / unclear / skipped verdicts are not the judge's call
            transcript = run['transcript']
            turn = runner.target_turn(spec, len(transcript))
            rule = ('MUST: ' + spec['must']) if 'must' in spec else ('MUST NOT: ' + spec['must_not'])
            yield {'case': run['case'], 'attempt': run['attempt'], 'check': check_id, 'rule': rule,
                   'facts': case.get('judge_context') or '', 'user': transcript[turn].get('user') or '',
                   'answer': transcript[turn].get('answer') or '', 'judge_verdict': result['verdict'],
                   'judge_reason': result.get('detail') if isinstance(result.get('detail'), str) else '',
                   'human_verdict': '', 'notes': ''}


def sample(report, cases, size=40, seed=20261128):
    everything = list(rows(report, cases))
    fails = [row for row in everything if row['judge_verdict'] == 'fail']
    passes = [row for row in everything if row['judge_verdict'] == 'pass']
    random.Random(seed).shuffle(passes)
    return fails + passes[:max(0, size - len(fails))]


def write(path, chosen):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', encoding='utf-8-sig', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(chosen)


def score(path):
    """Agreement over rows a person marked pass or fail; blank or other marks are counted, not scored."""
    graded = agree = 0
    skipped = 0
    disagreements = []
    with path.open(encoding='utf-8-sig') as handle:
        marked = list(csv.DictReader(handle))
    for row in marked:
        human = (row.get('human_verdict') or '').strip().lower()
        if human not in VERDICTS:
            skipped += 1
            continue
        graded += 1
        if human == row['judge_verdict']:
            agree += 1
        else:
            disagreements.append({'case': row['case'], 'attempt': row['attempt'], 'check': row['check'],
                                  'judge': row['judge_verdict'], 'human': human})
    rate = round(agree / graded, 4) if graded else None
    return {'graded': graded, 'not_graded': skipped, 'agreement': rate, 'bar': AGREEMENT_BAR,
            'met': rate is not None and rate >= AGREEMENT_BAR, 'disagreements': disagreements}
