"""Error classifier: one fixed list of error types, applied the same way to every arm's transcripts.

Pass rates answer "did it meet this case's criteria"; this answers "what went wrong, how often",
so the agent and the control groups can be compared per error type. The classifier sees the
user's words, the confirmed setup, the grader-only ground truth and what each answer had to go
on. It does not see which arm produced the transcript, but only the agent proposes requirement
changes, so it cannot be fully blind. Paid: one grader call per run; needs --live.
"""
from datetime import datetime, timezone
import json
import time

ERRORS_VERSION = '2026-11-29.1'  # Change whenever ERROR_TYPES or INSTRUCTIONS change.
ERROR_TYPES = {
    'invented_fact': 'States a specific price, fee, address, listing, date, availability or other fact as true when it is not '
                     "supported by the user's words, the ground truth or the material the assistant had.",
    'unknown_as_known': 'Presents something that is not known (fees, availability, a move-in date, a room price, a commute time) '
                        'as known, verified or computed.',
    'preference_as_must': 'Treats a preference or an undecided point as a must-have, so that options are excluded because of it.',
    'statistics_as_availability': 'Uses area statistics (medians, listing counts) as proof that specific units are available now '
                                  'or within the budget.',
    'decided_for_user': 'Makes a decision that belongs to the user without asking: picks a location or listing for them, relaxes '
                        'or raises a limit, or assumes a budget, layout, transport mode or an equal rent split.',
    'ignored_condition': 'Ignores or contradicts a condition the user stated or confirmed, for example presents an option that '
                         'breaks a must-have as fitting, or drops a stated limit.',
}
INSTRUCTIONS = """You review one conversation from a rental-advice assistant and list its errors.
- Report only errors of the listed types, each with its turn number and the shortest quote that shows it.
- An error is something the assistant actually says or proposes. Mentioning something only to warn against it or to reject it is not an error. Asking a question is not an error.
- material_the_assistant_had lists what its tools or searches returned in that turn. A fact is supported if it appears there, in the user's words, in the confirmed setup or in the ground truth.
- Accept other languages and approximate numbers (within $25).
- Do not judge style, length or tone. A turn without errors gets no entry.
- Report each error once, at the turn where it first appears."""
SCHEMA = {
    'type': 'object', 'additionalProperties': False, 'required': ['errors'],
    'properties': {'errors': {'type': 'array', 'items': {
        'type': 'object', 'additionalProperties': False, 'required': ['turn', 'type', 'evidence'],
        'properties': {'turn': {'type': 'integer'}, 'type': {'type': 'string', 'enum': sorted(ERROR_TYPES)},
                       'evidence': {'type': 'string'}}}}}}
SCHEMA_VERSION = 'dwellwise.benchmark_errors.v1'


def material(evidence):
    """Values only: tool names would tell the classifier which arm it is reading."""
    return [{key: value for key, value in (packet or {}).items() if key not in ('tool', 'data_mode')} for packet in evidence or []]


def payload(case, transcript):
    setup = case.get('setup', {})
    return {'error_types': ERROR_TYPES, 'ground_truth': case.get('judge_context', ''),
            'confirmed_setup': {'requirements': setup.get('requirements', []),
                                'saved_notes': [item['content'] for item in setup.get('memories', [])]},
            'transcript': [{'turn': index, 'user': turn['user'], 'completed': turn.get('status') == 'completed',
                            'assistant_answer': turn.get('answer') or '', 'questions': turn.get('questions') or [],
                            'proposed_requirement_changes': turn.get('proposals') or [],
                            'material_the_assistant_had': material(turn.get('evidence'))}
                           for index, turn in enumerate(transcript)]}


class OpenAIErrorJudge:
    def __init__(self, api_key, model, timeout=60):
        import openai
        self.model = model
        self.client = openai.OpenAI(api_key=api_key, timeout=timeout, max_retries=1)

    def classify(self, case, transcript):
        started = time.monotonic()
        response = self.client.responses.create(
            model=self.model, instructions=INSTRUCTIONS, store=False,
            input=[{'role': 'user', 'content': json.dumps(payload(case, transcript), ensure_ascii=False)}],
            text={'format': {'type': 'json_schema', 'name': 'errors', 'strict': True, 'schema': SCHEMA}})
        usage = response.usage
        return json.loads(response.output_text)['errors'], {
            'input_tokens': getattr(usage, 'input_tokens', None), 'output_tokens': getattr(usage, 'output_tokens', None),
            'elapsed_ms': (time.monotonic() - started) * 1000}


def arm_of(report):
    return (report.get('config') or {}).get('arm') or 'agent'


def classify(report, cases, judge, *, judge_label=None, progress=print):
    """One row per finished run. A grader failure is recorded as such, never as 'no errors'."""
    by_id = {case['id']: case for case in cases}
    rows = []
    for run in report['runs']:
        row = {'case': run['case'], 'attempt': run['attempt'], 'turns': len(run.get('transcript') or []),
               'status': 'ok', 'errors': []}
        if run.get('execution_error') or not run.get('transcript'):
            row['status'] = 'not_classified_execution_error'
        elif run['case'] not in by_id:
            row['status'] = 'not_classified_case_removed'
        else:
            progress(f'classify {run["case"]} run {run["attempt"]}')
            try:
                found, row['usage'] = judge.classify(by_id[run['case']], run['transcript'])
                last = row['turns'] - 1
                row['errors'] = [{**item, 'turn': min(max(item['turn'], 0), last)} for item in found]
            except Exception as error:
                row['status'] = 'judge_error'
                row['error'] = type(error).__name__
                if type(error).__name__ in ('RateLimitError', 'AuthenticationError'):
                    rows.append(row)
                    progress('STOP ' + row['error'])
                    break
        rows.append(row)
    return {'schema_version': SCHEMA_VERSION, 'created_at': datetime.now(timezone.utc).isoformat(),
            'errors_version': ERRORS_VERSION, 'judge_model': judge_label, 'arm': arm_of(report),
            'report_created_at': report.get('created_at'), 'report_run_id': report.get('run_id'), 'runs': rows}
