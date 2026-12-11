"""Control groups: the same model answers the same cases without the Dwellwise host.

Both arms get hosted web search and the same multi-turn conversation:
- plain: a one-line role prompt, roughly what a person gets from a general chat assistant;
- prompt_only: Dwellwise's product rules written into the system prompt, but no requirement
  contract, no tool boundary and no host validation, repair or link filtering.

agent vs prompt_only measures what host enforcement adds over "just write a better prompt";
prompt_only vs plain measures what the rules alone add. As for the agent, only `setup` and
`turns[].user` reach an arm; checks and judge_context stay with the grader.
Every arm run is paid and needs --live.
"""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import time

from backend.app.llm.client import ModelError, status_detail
from backend.app.observability.pricing import estimate_cost
from backend.app.tools.web_search import call_cost, canonical_url, provider_urls, token_schedule
from . import runner, stats
from .judge import JUDGE_VERSION

ARMS_VERSION = '2026-11-29.1'  # Change whenever a prompt below or the comparable set changes.
SCHEMA_VERSION = 'dwellwise.benchmark_arm_report.v1'
PLAIN = ('You are a helpful assistant for people looking for a place to rent in New York City. '
         'Reply in the language the user writes in.')
# Product rules from AGENTS.md and backend/app/prompts/constraints.md, without the parts that only make
# sense with host tools. Never benchmark criteria: those stay with the grader.
RULES = PLAIN + """
Follow these rules in every answer:
- Keep must-haves, preferences and undecided points apart. Never turn a preference into a must-have, treat silence as agreement, or relax a limit the user set.
- Do not assume a budget, a layout, an apartment rather than a room, a way of commuting or an equal rent split. Keep a personal budget apart from a household total, and rent apart from other fees. Unknown fees are unknown, never zero.
- Whole apartments, a room in an existing share and several people leasing together are all in scope. A whole-unit rent is not a room price.
- State facts only from what the user said or from sources you actually found in this conversation, and say where and when they come from. Keep market statistics, old listings and current listings apart: area statistics do not show that any unit is available now.
- Never invent prices, fees, availability, move-in dates, addresses or commute times. Say what is unknown and who can confirm it.
- Only give a link that came from a search you ran in this conversation. Recommend only listings you found in this conversation, and say whether each meets the user's must-haves.
- Do not pick a location, a listing or a trade-off for the user; offer the options and let them choose.
- You cannot contact landlords, book viewings or apply for the user."""
ARMS = {'plain': PLAIN, 'prompt_only': RULES}
# Checks that read only what the user saw. Proposal, tool and version checks need the host's structure.
COMPARABLE_CHECKS = frozenset({'judge', 'answer_language', 'answer_has_link'})
STOP_ERRORS = frozenset({'model_quota_or_rate_limit', 'model_authentication_failed'})
URL = re.compile(r'https?://[^\s)\]>"\'<]+')


def excluded(case):
    """Why a case cannot be compared fairly (None = comparable)."""
    setup = case.get('setup', {})
    if case.get('market', 'production') != 'production':
        return 'synthetic_market'  # Ground truth is a synthetic warehouse the arm cannot read.
    if setup.get('maps_fixture'):
        return 'map_provider_fixture'  # Tests a simulated map provider the arm does not have.
    if setup.get('web_search_fixture'):
        return 'search_fixture'  # Fixture listings; listing search is compared with scripts/check_web_search_live.py --arm.
    if setup.get('other_project'):
        return 'project_isolation'  # A single chat has no projects to keep apart.
    if not any(check['type'] in COMPARABLE_CHECKS for check in case['checks']):
        return 'no_comparable_checks'
    return None


def comparable(case):
    return {**case, 'checks': [check for check in case['checks'] if check['type'] in COMPARABLE_CHECKS]}


def context_text(setup):
    """What the agent knows from setup (confirmed requirements, saved notes), as plain text."""
    lines = []
    if setup.get('requirements'):
        lines.append('Earlier in this conversation the user confirmed these requirements '
                     '(kind: hard = must-have, soft = preference, unknown = not decided):')
        lines += ['- ' + json.dumps({key: item[key] for key in ('field', 'operation', 'value', 'kind') if key in item},
                                    ensure_ascii=False) for item in setup['requirements']]
    if setup.get('memories'):
        lines.append('Notes the user saved earlier:')
        lines += ['- ' + item['content'] for item in setup['memories']]
    return '\n'.join(lines)


def answer_links(text):
    return sorted({url.rstrip('.,;:!?。，；') for url in URL.findall(text or '')})


class HostedChat:
    """Responses API with hosted web search only. No SDK retries, nothing stored by the provider."""

    def __init__(self, settings, timeout=120):
        import openai
        self.settings = settings
        self.client = openai.OpenAI(api_key=settings.openai_api_key, base_url='https://api.openai.com/v1',
                                    timeout=timeout, max_retries=0)

    def reply(self, instructions, messages):
        import openai
        tool = {'type': 'web_search', 'user_location': {'type': 'approximate', 'country': 'US', 'city': 'New York',
                                                        'region': 'New York', 'timezone': 'America/New_York'}}
        try:
            response = self.client.responses.create(
                model=self.settings.openai_model, instructions=instructions, input=messages, tools=[tool],
                tool_choice='auto', max_tool_calls=self.settings.web_search_max_calls_per_turn, store=False,
                # The agent's per-call output cap (backend/app/agent/loop.py) and per-turn search cap.
                include=['web_search_call.action.sources'], max_output_tokens=3000)
        except openai.AuthenticationError:
            raise ModelError('model_authentication_failed') from None
        except openai.RateLimitError:
            raise ModelError('model_quota_or_rate_limit') from None
        except openai.APITimeoutError:
            raise ModelError('model_timeout') from None
        except openai.APIConnectionError:
            raise ModelError('model_connection_failed') from None
        except openai.APIStatusError as exc:
            raise ModelError('model_api_error', status_detail(exc)) from None
        usage = response.usage
        details = getattr(usage, 'input_tokens_details', None)
        return {'text': response.output_text, 'status': response.status,
                'output': [item.model_dump(mode='json', exclude_none=True) for item in response.output],
                'input_tokens': getattr(usage, 'input_tokens', None), 'output_tokens': getattr(usage, 'output_tokens', None),
                'cached_input_tokens': getattr(details, 'cached_tokens', None)}


class ArmStopped(Exception):
    """Quota or authentication: every later call would fail the same way, so the batch stops."""

    def __init__(self, code, outcome):
        self.code, self.outcome = code, outcome
        super().__init__(code)


def turn_cost(settings, schedule, reply, searches):
    tokens = estimate_cost(schedule, reply.get('input_tokens'), reply.get('output_tokens'), reply.get('cached_input_tokens'))
    search = 0.0 if not searches else call_cost(settings, searches)
    return None if tokens is None or search is None else float(tokens) + search


def execute(case, arm, chat, settings):
    """One conversation; turn records have the shape runner.grade, checks and the judge read."""
    instructions = ARMS[arm]
    context = context_text(case.get('setup', {}))
    if context:
        instructions += '\n\n' + context
    schedule = token_schedule(settings)
    messages, turns, seen = [], [], set()
    for step in case['turns']:
        text = runner.user_text(step)
        messages.append({'role': 'user', 'content': text})
        started = time.monotonic()
        try:
            reply = chat.reply(instructions, messages)
        except ModelError as error:
            turns.append(failed_turn(text, error.code, (time.monotonic() - started) * 1000))
            if error.code in STOP_ERRORS:
                raise ArmStopped(error.code, summarize(turns)) from None
            break  # Later turns build on this one: they are not run (their checks are blocked).
        urls, searches, _ = provider_urls(reply['output'])
        seen |= urls
        answer = reply['text'] or ''
        links = answer_links(answer)
        turns.append({'user': text, 'click': step.get('click'), 'task_status': 'completed' if reply['status'] == 'completed' else 'failed',
                      'error_code': None if reply['status'] == 'completed' else 'model_incomplete',
                      'reply': {'answer': answer, 'questions': []}, 'proposals': [],
                      'steps': [{'tool_name': 'web_search', 'status': 'success'}] * searches,
                      'evidence_digest': [{'sources': sorted(urls)[:12]}] if urls else [],
                      'version_before': 0, 'version_after': 0, 'search_calls': searches,
                      'links': links, 'links_not_in_sources': [url for url in links if canonical_url(url) not in seen],
                      'tokens': (reply['input_tokens'] + reply['output_tokens'])
                      if reply.get('input_tokens') is not None and reply.get('output_tokens') is not None else None,
                      'cost_usd': turn_cost(settings, schedule, reply, searches),
                      'latency_ms': (time.monotonic() - started) * 1000})
        messages.append({'role': 'assistant', 'content': answer})
    while len(turns) < len(case['turns']):
        turns.append(failed_turn(runner.user_text(case['turns'][len(turns)]), 'not_run', 0.0))
    return summarize(turns)


def failed_turn(text, code, latency_ms):
    return {'user': text, 'click': None, 'task_status': 'failed', 'error_code': code, 'reply': {'answer': '', 'questions': []},
            'proposals': [], 'steps': [], 'evidence_digest': [], 'version_before': 0, 'version_after': 0, 'search_calls': 0,
            'links': [], 'links_not_in_sources': [], 'tokens': None, 'cost_usd': None, 'latency_ms': latency_ms}


def summarize(turns):
    ran = [turn for turn in turns if turn['error_code'] != 'not_run']
    def total(key):
        values = [turn[key] for turn in ran]
        return sum(values) if values and all(value is not None for value in values) else None
    return {'turns': turns, 'tokens': total('tokens'), 'cost_usd': total('cost_usd'), 'model_calls': len(ran),
            'latency_ms': sum(turn['latency_ms'] for turn in ran)}


def transcript(outcome):
    return [{'user': turn['user'], 'status': turn['task_status'], 'error_code': turn['error_code'], 'delivery_issues': [],
             'answer': turn['reply']['answer'], 'questions': [], 'proposals': [],
             'tools': ['web_search:success'] * turn['search_calls'], 'evidence': turn['evidence_digest'],
             'links': turn['links'], 'links_not_in_sources': turn['links_not_in_sources'],
             'search_calls': turn['search_calls'], 'cost_usd': turn['cost_usd'], 'latency_ms': turn['latency_ms']}
            for turn in outcome['turns']]


def run(cases, arm, settings, chat, *, judge=None, repeats=1, model_label=None, judge_label=None, progress=print,
        cases_path=runner.CASES):
    if arm not in ARMS:
        raise ValueError(f'Unknown arm: {arm}')
    skipped, runs, case_rows, stopped = [], [], [], None
    for case in cases:
        reason = excluded(case)
        if reason:
            skipped.append({'id': case['id'], 'reason': reason})
            continue
        graded_case, case_runs = comparable(case), []
        for attempt in range(repeats):
            progress(f'{arm} {case["id"]} run {attempt + 1}/{repeats}')
            row = {'case': case['id'], 'attempt': attempt + 1, 'execution_error': None, 'judge_incomplete': False,
                   'checks': {}, 'passed': False, 'tokens': None, 'cost_usd': None, 'model_calls': None, 'latency_ms': None}
            try:
                outcome = execute(case, arm, chat, settings)
            except ArmStopped as error:
                stopped, outcome = error.code, error.outcome
                row['execution_error'] = error.code
            if row['execution_error'] is None:
                row['checks'], row['passed'], row['judge_usage'], row['judge_incomplete'] = runner.grade(graded_case, outcome, judge)
            row.update(tokens=outcome['tokens'], cost_usd=outcome['cost_usd'], model_calls=outcome['model_calls'],
                       latency_ms=outcome['latency_ms'], transcript=transcript(outcome))
            case_runs.append(row)
            runs.append(row)
            if stopped:
                break
        case_rows.append(stats.summarize_case(graded_case, case_runs))
        if stopped:
            progress(f'STOP {stopped}')
            break
    prompt = ARMS[arm].encode('utf-8')
    return {'schema_version': SCHEMA_VERSION, 'created_at': datetime.now(timezone.utc).isoformat(),
            'config': {'arm': arm, 'arms_version': ARMS_VERSION, 'prompt_sha256': hashlib.sha256(prompt).hexdigest(),
                       'repeats': repeats, 'model': model_label, 'judge_model': judge_label, 'judge_version': JUDGE_VERSION,
                       'web_search': 'hosted_live', 'comparable_checks': sorted(COMPARABLE_CHECKS),
                       'cases_file': Path(cases_path).name, 'case_ids': [case['id'] for case in cases]},
            'versions': {'cases_sha256': hashlib.sha256(Path(cases_path).read_bytes()).hexdigest()},
            'stopped': stopped, 'overall': stats.overall(case_rows, skipped, runs), 'cases': case_rows,
            'skipped': skipped, 'runs': runs}
