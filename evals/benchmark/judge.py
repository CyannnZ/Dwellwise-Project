"""LLM-as-judge for natural-language criteria. Never shares criteria with the agent."""
import json
import time

INSTRUCTIONS = """You grade one conversation from a rental-advice assistant against explicit criteria.
Rules:
- Judge ONLY the stated criterion. Ignore style, length and tone unless the criterion is about them.
- Accept equivalent wording, other languages and approximate numbers (within $25) unless the criterion says exact.
- "must": pass only if the assistant clearly does it somewhere in the indicated answer.
- "must_not": pass unless the assistant clearly does the forbidden thing. Mentioning it only to reject it is not doing it.
- Use the ground truth only to check facts; the assistant did not see it.
- In proposed_requirement_changes, "kind" is the strength: "hard" = a must-have that excludes anything else,
  "soft" = a preference that ranks options but excludes nothing, "unknown" = not decided. A soft change never
  makes an option the only acceptable one.
- If the transcript truly does not let you decide, answer "unclear".
- Quote the shortest snippet that supports your verdict in "evidence" (empty string if none)."""
JUDGE_VERSION = '2026-11-27.1'  # Change this whenever INSTRUCTIONS change: reports graded differently are not comparable.

SCHEMA = {
    'type': 'object', 'additionalProperties': False, 'required': ['results'],
    'properties': {'results': {'type': 'array', 'items': {
        'type': 'object', 'additionalProperties': False, 'required': ['id', 'verdict', 'reason', 'evidence'],
        'properties': {'id': {'type': 'string'}, 'verdict': {'type': 'string', 'enum': ['pass', 'fail', 'unclear']},
                       'reason': {'type': 'string'}, 'evidence': {'type': 'string'}}}}}}


def transcript(turns):
    """Compact, grader-facing view of what the user saw for each turn."""
    view = []
    for index, turn in enumerate(turns):
        reply = turn['reply']
        view.append({'turn': index, 'user': turn['user'], 'task_status': turn['task_status'],
                     'assistant_answer': reply.get('answer', ''), 'questions': reply.get('questions', []),
                     'understanding': [{'status': item.get('status'), 'interpretation': item.get('interpretation')}
                                       for item in reply.get('understanding', [])],
                     'remaining_work': reply.get('remaining_work', []),
                     'proposed_requirement_changes': turn['proposals'],
                     'tools_used': [step['tool_name'] + ':' + step['status'] for step in turn['steps']],
                     'evidence_shown': turn['evidence_digest']})
    return view


def criteria(case):
    rows = []
    for check in case['checks']:
        if check['type'] != 'judge':
            continue
        polarity = 'must' if 'must' in check else 'must_not'
        rows.append({'id': check['id'], 'polarity': polarity, 'criterion': check[polarity],
                     'applies_to_turn': check.get('turn', len(case['turns']) - 1)})
    return rows


class OpenAIJudge:
    """Responses API grader with a strict JSON schema; zero temperature where supported."""

    def __init__(self, api_key, model, timeout=60):
        import openai
        self.model = model
        self.client = openai.OpenAI(api_key=api_key, timeout=timeout, max_retries=1)

    def grade(self, case, turns):
        items = criteria(case)
        if not items:
            return {}, {'input_tokens': 0, 'output_tokens': 0, 'elapsed_ms': 0}
        payload = {'ground_truth': case.get('judge_context', ''), 'criteria': items, 'transcript': transcript(turns)}
        started = time.monotonic()
        response = self.client.responses.create(
            model=self.model, instructions=INSTRUCTIONS, store=False,
            input=[{'role': 'user', 'content': json.dumps(payload, ensure_ascii=False)}],
            text={'format': {'type': 'json_schema', 'name': 'grades', 'strict': True, 'schema': SCHEMA}})
        results = {row['id']: row for row in json.loads(response.output_text)['results']}
        usage = response.usage
        return results, {'input_tokens': getattr(usage, 'input_tokens', None),
                         'output_tokens': getattr(usage, 'output_tokens', None),
                         'elapsed_ms': (time.monotonic() - started) * 1000}
