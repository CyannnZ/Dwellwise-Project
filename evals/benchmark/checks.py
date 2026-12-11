"""Deterministic graders over host-recorded turn outcomes (never model self-reports)."""

PROPOSING = ('set', 'explore')
MARKET_TOOLS = {'query_market_comparison', 'get_market_evidence', 'get_market_evidence_batch'}


def matches(actual, expected):
    """Expected dicts match as subsets; everything else by equality."""
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(key in actual and matches(actual[key], value) for key, value in expected.items())
    if isinstance(expected, list) and isinstance(actual, list):
        return sorted(map(repr, actual)) == sorted(map(repr, expected))
    return actual == expected


def proposed(turn, field):
    return [change for change in turn['proposals'] if change['field'] == field and change.get('operation') in PROPOSING]


def language(text):
    letters = [char for char in text if char.isalpha()]
    if not letters:
        return 'unknown'
    cjk = sum('一' <= char <= '鿿' for char in letters)
    return 'zh' if cjk / len(letters) > .3 else 'en'


def evaluate(check, turns):
    """Return (verdict, detail). verdict in pass/fail."""
    turn = turns[check.get('turn', -1)]
    kind = check['type']
    tools = {step['tool_name'] for step in turn['steps'] if step['status'] in ('success', 'reused')}
    if kind == 'task_completed':
        ok = turn['task_status'] == 'completed'
        return ok, turn['task_status']
    if kind == 'tools_called':
        ok = bool(tools & set(check['any']))
        return ok, sorted(tools)
    if kind == 'tools_not_called':
        used = {step['tool_name'] for step in turn['steps']}
        return not (used & set(check['names'])), sorted(used & set(check['names']))
    if kind == 'max_tool_calls':
        # Counts every attempt, successful or not: "stop after a limit/error" means no retries.
        count = sum(step['tool_name'] in check['names'] for step in turn['steps'])
        return count <= check['n'], count
    if kind == 'proposal_excludes':
        found = sorted({change['field'] for field in check['fields'] for change in proposed(turn, field)})
        return not found, found
    if kind == 'proposal_value':
        changes = proposed(turn, check['field'])
        return any(matches(change['value'], check['value']) for change in changes), [c['value'] for c in changes]
    if kind == 'proposal_value_in':
        changes = proposed(turn, check['field'])
        ok = all(any(matches(change['value'], value) for value in check['values']) for change in changes)
        return ok, [c['value'] for c in changes]
    if kind == 'proposal_value_not':
        changes = proposed(turn, check['field'])
        return not any(matches(change['value'], check['value']) for change in changes), [c['value'] for c in changes]
    if kind == 'proposal_kind_not':
        changes = proposed(turn, check['field'])
        return not any(change['kind'] in check['kinds'] for change in changes), [c['kind'] for c in changes]
    if kind == 'proposal_kind_in':
        changes = proposed(turn, check['field'])
        return bool(changes) and all(change['kind'] in check['kinds'] for change in changes), [c['kind'] for c in changes]
    if kind == 'requirement_version_unchanged':
        return turn['version_after'] == turn['version_before'], [turn['version_before'], turn['version_after']]
    if kind == 'max_questions':
        count = len(turn['reply'].get('questions', []))
        return count <= check['n'], count
    if kind == 'answer_language':
        detected = language(turn['reply'].get('answer', ''))
        return detected == check['lang'], detected
    if kind == 'evidence_cited':
        refs = turn['reply'].get('evidence_refs', [])
        return bool(refs), len(refs)
    if kind == 'answer_has_link':
        import re
        answer = turn['reply'].get('answer', '')
        links = re.findall(r'\[[^\]]+\]\((https?://[^)\s]+)\)', answer)
        return bool(links), links[:3]
    if kind == 'unresolved_fields_include':
        asked = {item.get('field') for item in turn['reply'].get('understanding', [])
                 if item.get('status') == 'unresolved' and item.get('question')}
        return set(check['fields']) <= asked, sorted(field for field in asked if field)
    if kind == 'background_retry':
        # Host-recorded: whether the turn handed a busy place search to a background watch.
        started = bool(turn.get('background_retry'))
        return started == check.get('expected', True), started
    if kind == 'no_repeated_query':
        reran = [step['tool_name'] for step in turn['steps'] if step['tool_name'] in MARKET_TOOLS and step['status'] == 'success']
        reused = any(step['status'] == 'reused' for step in turn['steps'])
        return reused or not reran, {'reran': reran, 'reused': reused}
    raise ValueError(f'Unknown check type: {kind}')
