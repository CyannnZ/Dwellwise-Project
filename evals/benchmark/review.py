"""Developer review of benchmark cases: approve as-is, or edit (which returns the case to review).

Only grader/developer material and the synthetic user turns are editable. Identity, origin,
category, market, setup and capabilities stay fixed, so an edit cannot change which data or
host state a case runs against. Every write is validated like `test_cases_are_well_formed`,
is atomic, guarded by the case revision the reviewer saw, and refreshes CASES.md.
"""
from datetime import date
import hashlib
import json
from pathlib import Path
from threading import Lock

from . import checks as deterministic
from . import runner

EDITABLE = ('title', 'checks_summary', 'turns', 'judge_context', 'checks', 'review_notes')
STATUSES = ('approved', 'needs_review', 'draft', 'deferred')
CATALOG = Path(runner.__file__).with_name('CASES.md')
_lock = Lock()


def revision(case):
    return hashlib.sha256(json.dumps(case, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def validate(case):
    if case['status'] not in STATUSES:
        raise ValueError('Unknown status')
    if not isinstance(case.get('title'), str) or not case['title'].strip() or len(case['title']) > 200:
        raise ValueError('Title must be 1..200 characters')
    if not isinstance(case.get('checks_summary'), str) or not case['checks_summary'].strip():
        raise ValueError('Describe what the case checks')
    turns = case.get('turns')
    if not isinstance(turns, list) or not 1 <= len(turns) <= 8:
        raise ValueError('A case needs 1..8 turns')
    for turn in turns:
        if isinstance(turn, dict) and 'click' in turn:
            if (set(turn) - {'click', 'lang', 'after'} or turn['click'] not in runner.CLICKS
                    or turn.get('lang', 'zh') not in runner.CLICK_TEXT or turn.get('after', 'confirm_proposals') != 'confirm_proposals'):
                raise ValueError('A click turn needs a known click and language, and no user text')
            continue
        if (not isinstance(turn, dict) or set(turn) - {'user', 'user_en', 'after'} or turn.get('after', 'confirm_proposals') != 'confirm_proposals'
                or not isinstance(turn.get('user'), str) or not turn['user'].strip() or len(turn['user']) > 4000):
            raise ValueError('Each turn needs non-empty user text of at most 4000 characters')
        # `user_en` is a reviewer-only English gloss of non-English user text; it never reaches the agent.
        if 'user_en' in turn and (not isinstance(turn['user_en'], str) or not turn['user_en'].strip()):
            raise ValueError('An English gloss must be non-empty text')
    if not isinstance(case.get('judge_context', ''), str):
        raise ValueError('Judge context must be text')
    items = case.get('checks')
    if not isinstance(items, list) or not items:
        raise ValueError('At least one check is required')
    ids = [item.get('id') if isinstance(item, dict) else None for item in items]
    if any(not isinstance(key, str) or not key for key in ids) or len(set(ids)) != len(ids) or runner.TASK_CHECK in ids:
        raise ValueError('Check ids must be unique, non-empty and not the host check id')
    dummy = {'user': '', 'task_status': 'completed', 'reply': {}, 'proposals': [], 'steps': [],
             'version_before': 0, 'version_after': 0}
    for item in items:
        if item.get('type') == 'judge':
            if len({'must', 'must_not'} & set(item)) != 1 or set(item) - {'id', 'type', 'must', 'must_not', 'turn'}:
                raise ValueError(f"Judge check {item['id']} needs exactly one of must / must_not")
            if 'turn' in item and (type(item['turn']) is not int or not 0 <= item['turn'] < len(turns)):
                raise ValueError(f"Judge check {item['id']} points at a turn that does not exist")
            text = item.get('must', item.get('must_not'))
            if not isinstance(text, str) or not text.strip():
                raise ValueError(f"Judge check {item['id']} needs text")
        else:
            try:
                deterministic.evaluate(item, [dummy] * len(turns))
            except Exception as error:
                raise ValueError(f"Deterministic check {item.get('id')} is not valid: {error}") from None
    if not isinstance(case.get('review_notes') or '', str):
        raise ValueError('Review notes must be text')


def _load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def _save(path, document):
    path = Path(path)
    draft = path.with_suffix('.tmp')
    draft.write_text(json.dumps(document, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    draft.replace(path)
    if path.resolve() == runner.CASES.resolve():
        CATALOG.write_text(runner.catalog_markdown(document['cases']), encoding='utf-8')


def _change(path, case_id, expected, apply):
    with _lock:
        document = _load(path)
        matches = [index for index, case in enumerate(document['cases']) if case['id'] == case_id]
        if not matches:
            raise LookupError(case_id)
        index = matches[0]
        current = document['cases'][index]
        if revision(current) != expected:
            raise RuntimeError('stale_case_revision')
        updated = apply(json.loads(json.dumps(current)))
        validate(updated)
        document['cases'][index] = updated
        _save(path, document)
        return updated


def approve(case_id, expected, note=None, *, path=runner.CASES):
    """Mark reviewed and runnable. An optional note is appended, dated."""
    def apply(case):
        case['status'] = 'approved'
        stamp = f'Approved ({date.today().isoformat()})' + (f': {note.strip()}' if note and note.strip() else '')
        case['review_notes'] = (case.get('review_notes') + '\n' if case.get('review_notes') else '') + stamp
        return case
    return _change(path, case_id, expected, apply)


def edit(case_id, expected, changes, *, path=runner.CASES):
    """Replace editable fields. The case goes back to needs_review until approved again."""
    unknown = set(changes) - set(EDITABLE)
    if unknown:
        raise ValueError('Not editable: ' + ', '.join(sorted(unknown)))
    def apply(case):
        for key, value in changes.items():
            if key == 'turns':
                # User text only: a turn's host action (`after`) stays with its position.
                if not isinstance(value, list) or not all(isinstance(text, str) for text in value):
                    raise ValueError('Turns must be a list of user texts')
                old = case['turns']
                turns = []
                for index, text in enumerate(value):
                    previous = old[index] if index < len(old) else {}
                    if previous and (text == runner.turn_label(previous) or text == previous.get('user')):
                        turns.append(previous)  # An unchanged turn (click or typed) keeps its click and English gloss.
                    else:
                        # Edited text: the old gloss no longer describes it, so it is dropped.
                        turns.append({key: item for key, item in previous.items() if key not in ('click', 'lang', 'user_en')} | {'user': text})
                case['turns'] = turns
            elif key in ('judge_context', 'review_notes') and (value is None or value == ''):
                case.pop(key, None)
            else:
                case[key] = value
        case['status'] = 'needs_review'
        return case
    return _change(path, case_id, expected, apply)
