"""Narrow, source-bound fallback for an explicitly flexible move-in before search."""
import re


_FLEXIBLE = re.compile(
    r"(?:(?:my |our |the )?move[- ]?in(?: date| time)?(?: is|:)? (flexible)"
    r"|(?:i['’]m|i am|we are|we['’]re) (flexible) (?:on|about|with) (?:the |my |our )?move[- ]?in(?: date| time)?"
    r"|(?:我的|我们的)?入住(?:日期|时间)?(?:很|比较|可以)?(灵活|不限|都可以))", re.I)


def flexible_move_in(text, segments, slot):
    """Never replace an existing date, infer from questions, or discard a qualifying clause."""
    if slot.status == 'active' or re.search(r'[?？]', text):
        return None
    if len(re.findall(r'move[- ]?in\b|入住', text, re.I)) != 1:
        return None
    for segment in segments:
        for clause in re.split(r'\.\s+|[；;]', segment['text']):
            match = _FLEXIBLE.fullmatch(clause.strip().rstrip('.'))
            if match:
                value = next(part for part in match.groups() if part)
                return {
                    'changes': [dict(field='move_in', operation='set', kind='soft', scope=None,
                                     value=dict(text=value, earliest=None, latest=None))],
                    'understanding': [dict(source_ref=segment['source_ref'], field='move_in',
                                           interpretation=match.group(), status='requirement', question=None)]}
    return None


def prepare_save(arguments, fallback):
    """Accept missing nullable metadata from older clients. Never supply missing evidence."""
    if not isinstance(arguments, dict):
        return arguments
    changes, notes = arguments.get('changes'), arguments.get('understanding')
    if not (isinstance(changes, list) and isinstance(notes, list) and changes and notes
            and all(isinstance(row, dict) for row in changes + notes)):
        return arguments
    changes = [{'scope': None, **row} for row in changes]
    notes = [{'question': None, **row} for row in notes]
    if fallback:
        timing = [row for row in changes if row.get('field') == 'move_in']
        evidence = [row for row in notes if row.get('field') == 'move_in']
        expected = fallback['changes'][0]
        source = fallback['understanding'][0]['source_ref']
        if (not timing and len(changes) < 32 and (evidence or len(notes) < 64)
                and all(row.get('source_ref') == source and row.get('status') == 'requirement' for row in evidence)):
            changes.append(expected)
            if not evidence:
                notes += fallback['understanding']
        elif len(timing) == 1 and timing[0].get('operation') == 'set':
            # The shared value union also accepts strings. MoveIn itself requires an object.
            if timing[0].get('value') == expected['value']['text']:
                timing[0]['value'] = expected['value']
    return {**arguments, 'changes': changes, 'understanding': notes}


def save_issue_fields(error):
    """Only fixed schema keys may reach telemetry, never model-supplied extra field names."""
    fields = []
    for issue in error.errors(include_input=False, include_url=False):
        path = []
        for part in issue['loc']:
            if part in ('changes','understanding','start_if_ready','field','kind','scope','operation',
                        'value','source_ref','interpretation','question','status'):
                path.append(part)
            elif isinstance(part, int) and 0 <= part < 64:
                path.append(str(part))
            else:
                break
        key = '.'.join(path) if path and path[0][0].isalpha() else 'input'
        if key not in fields:
            fields.append(key)
    return fields[:8]
