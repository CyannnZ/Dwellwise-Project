"""Run registered evaluation jobs and keep their reports apart from user tasks."""
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
from threading import Lock, Thread
import time

from evals.human_review import runner as review
from ..core.config import ROOT
from ..core.errors import ApiError
from ..repositories.private_store import now


OFFLINE = {
    'advisor': ('Advisor and requirements regression', 'backend.tests.test_advisor_delivery'),
    'travel': ('Places and commute regression', 'backend.tests.test_travel'),
}
LIVE_CASES = {'fictional_compound_zh', 'fictional_compound_en'}
BENCHMARK = 'benchmark'
BENCHMARK_STATUSES = ('approved', 'needs_review', 'draft')
RUN_ID = re.compile(r'[0-9a-f]{24}')
# Playwright suites whose JSON reporter output the console summarizes (paths under runs/).
BROWSER_SUITES = {
    'journey_dev': ('User home page and admin console (dev build)', 'migration/browser-results.json', None),
    'journey_production': ('User home page and admin console (production build)', 'migration/production-browser-results.json', None),
    'connected': ('Full current UI flow (chat, requirements, search cards, project isolation)', 'figma/connected-browser-results.json', None),
}
# Fixed rubric for rating live search samples (shown in the console next to assistant ratings).
SEARCH_RUBRIC = {
    'good': 'search succeeded and at least 2 leads meet every hard condition (a comparison can run), none high risk',
    'ok': 'search succeeded and exactly 1 lead meets every hard condition, or 2+ meet them but one is high risk',
    'poor': 'search failed, or no lead meets every hard condition',
}
# `python -m evals.benchmark run` writes runs/benchmark/<16 hex>/report.json; shown read-only as `cli-<id>`.
CLI_RUN_ID = re.compile(r'cli-([0-9a-f]{16})')


BENCHMARK_CASES = ROOT/'evals/benchmark/cases.json'


def benchmark_cases(path=BENCHMARK_CASES):
    return json.loads(Path(path).read_text(encoding='utf-8'))['cases']


def evaluation_catalog(cases_path=BENCHMARK_CASES):
    from evals.benchmark.review import revision
    from evals.benchmark.runner import turn_label
    live = json.loads((ROOT/'evals/agent_delivery/cases.json').read_text(encoding='utf-8'))['cases']
    cases = benchmark_cases(cases_path)
    return {
        # Admin-only view: grading material is shown to developers, never sent to the agent.
        'development': [{'id': case['id'], 'description': case['title'], 'status': case['status'],
                         'category': case['category'], 'summary': case['checks_summary'],
                         'capabilities': case.get('capabilities', []), 'market': case.get('market', 'production'),
                         'input': [turn_label(turn) for turn in case['turns']], 'rubric': case['checks'],
                         'judge_context': case.get('judge_context'), 'revision': revision(case),
                         'review_notes': case.get('review_notes')} for case in cases],
        'benchmark_statuses': {status: sum(case['status'] == status for case in cases) for status in BENCHMARK_STATUSES},
        'offline': [{'id': key, 'label': item[0]} for key, item in OFFLINE.items()],
        'live': [{'id': case['id'], 'label': case['id'], 'input': case['user_input']}
                 for case in live if case['id'] in LIVE_CASES],
        'review_dimensions': list(review.DIMENSIONS),
    }


def benchmark_summary(report):
    """Compact, transcript-free summary stored with the run row."""
    if report.get('schema_version') != 'dwellwise.benchmark_report.v1':
        raise ValueError('Unsupported benchmark report')
    return {'overall': report['overall'], 'config': report['config'],
            'versions': {key: report['versions'].get(key) for key in ('backend_sha256', 'cases_sha256', 'prompt_manifest')},
            'skipped': report['skipped'],
            'cases': [{key: row[key] for key in ('id', 'title', 'status', 'category', 'runs', 'passed_runs', 'pass_rate',
                                                 'ci95', 'flaky', 'execution_errors', 'judge_incomplete',
                                                 'mean_tokens', 'mean_cost_usd', 'mean_latency_ms')}
                      | {'checks': {check: {'pass_rate': value['pass_rate'], 'type': value['type']}
                                    for check, value in row['checks'].items()}}
                      for row in report['cases']]}


def summarize_report(value):
    if value.get('schema_version') != 'dwellwise.agent_live_acceptance.v1':
        raise ValueError('Unsupported evaluation report')
    scenario = value.get('scenario')
    status = value.get('task_status')
    checks = value.get('checks', {})
    if (scenario not in LIVE_CASES|{'market','inventory'} or status not in
        {'pending','running','completed','failed','interrupted','unavailable','cancelled'} or
        not isinstance(checks,dict) or len(checks)>40 or any(
            not isinstance(key,str) or not re.fullmatch(r'[a-z_][a-z0-9_]{0,79}',key) or type(result) is not bool
            for key,result in checks.items())):
        raise ValueError('Invalid evaluation report')
    return {'case': scenario, 'execution_status': status, 'checks': checks}


class AdminEvaluations:
    def __init__(self, directory, settings, cli_directory=None, cases_path=BENCHMARK_CASES):
        self.cases_path = Path(cases_path)
        self.directory = directory.resolve()
        # Sibling of the admin directory: runs/admin -> runs/benchmark (the CLI's fixed output root).
        self.cli_directory = (cli_directory or self.directory.parent/'benchmark').resolve()
        self.settings = settings
        self.lock = Lock()
        self.active = None

    def save(self, result):
        path = self.directory/'runs'/f"{result['id']}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        draft = path.with_suffix('.tmp')
        draft.write_text(json.dumps(result,ensure_ascii=False,allow_nan=False),encoding='utf-8')
        draft.replace(path)

    def runs(self):
        with self.lock:
            result = []
            for path in sorted((self.directory/'runs').glob('*.json'),key=lambda p:p.stat().st_mtime,reverse=True)[:50]:
                if not RUN_ID.fullmatch(path.stem):
                    continue
                row = review.read_json(path)
                if row['status'] == 'running' and row['id'] != self.active:
                    row = {**row,'status':'interrupted'}
                result.append(row)
        result.extend(self.cli_runs())
        result.sort(key=lambda row: row.get('created_at') or '', reverse=True)
        return result[:50]

    def cli_runs(self):
        """Benchmark reports produced from the command line, summarised without transcripts."""
        rows = []
        if not self.cli_directory.is_dir():
            return rows
        for path in self.cli_directory.glob('*/report.json'):
            if not re.fullmatch(r'[0-9a-f]{16}', path.parent.name):
                continue
            try:
                report = review.read_json(path)
                summary = benchmark_summary(report)
            except (OSError, ValueError, KeyError, TypeError):
                continue
            rows.append({'id': 'cli-'+path.parent.name, 'mode': 'cli', 'suite': BENCHMARK, 'status': 'completed',
                         'created_at': report.get('created_at'), 'repeats': summary['config'].get('repeats'),
                         'benchmark': summary})
        return rows

    def catalog(self):
        return evaluation_catalog(self.cases_path)

    # Evidence produced outside the console (live search samples, Playwright reports) lives
    # under the sibling runs/ directory; the console only reads it, plus its own ratings.
    @property
    def runs_root(self):
        return self.directory.parent

    def search_samples(self):
        rows = []
        root = self.runs_root/'web_search'/'samples'
        if not root.is_dir():
            return rows
        for path in sorted(root.glob('*.json'), key=lambda p: p.stat().st_mtime, reverse=True)[:30]:
            if not re.fullmatch(r'[0-9a-f]{16}', path.stem):
                continue
            try:
                report = review.read_json(path)
            except (OSError, ValueError):
                continue
            if report.get('schema_version') != 'dwellwise.web_search_live_sample.v1':
                continue
            ratings = self.directory/'search_ratings'/f'{path.stem}.json'
            report['ratings'] = review.read_json(ratings) if ratings.is_file() else {}
            rows.append(report)
        return rows

    def rate_search_sample(self, sample_id, scenario, rating, reason, rater='admin'):
        """rater: 'admin' (a person in this console) or 'assistant_rubric' (Claude applying the fixed
        rubric in SEARCH_RUBRIC, shown as such and overridable by the admin)."""
        if rater not in ('admin', 'assistant_rubric'):
            raise ValueError('rater')
        if not re.fullmatch(r'[0-9a-f]{16}', sample_id):
            raise ApiError(404, 'sample_not_found', 'Sample not found.')
        source = self.runs_root/'web_search'/'samples'/f'{sample_id}.json'
        if not source.is_file():
            raise ApiError(404, 'sample_not_found', 'Sample not found.')
        if scenario not in {row.get('scenario') for row in review.read_json(source).get('runs', [])}:
            raise ApiError(422, 'scenario_not_found', 'This sample has no such scenario.')
        path = self.directory/'search_ratings'/f'{sample_id}.json'
        with self.lock:
            current = review.read_json(path) if path.is_file() else {}
            current[scenario] = {'rating': rating, 'reason': reason.strip(), 'rated_at': now(), 'rater': rater}
            path.parent.mkdir(parents=True, exist_ok=True)
            draft = path.with_suffix('.tmp')
            draft.write_text(json.dumps(current, ensure_ascii=False), encoding='utf-8')
            draft.replace(path)
        return current

    def browser_suites(self):
        """Latest Playwright JSON report per registered suite: counts, timing and failures."""
        result = []
        for key, (label, relative, note) in BROWSER_SUITES.items():
            path = self.runs_root/relative
            row = {'id': key, 'label': label, 'note': note, 'report': relative, 'available': path.is_file()}
            if path.is_file():
                try:
                    report = review.read_json(path)
                except (OSError, ValueError):
                    row['available'] = False
                    result.append(row)
                    continue
                stats = report.get('stats') or {}
                tests = []
                def walk(suite):
                    for child in suite.get('suites') or []:
                        walk(child)
                    for spec in suite.get('specs') or []:
                        for test in spec.get('tests') or []:
                            last = (test.get('results') or [{}])[-1]
                            message = ((last.get('error') or {}).get('message') or '')
                            message = re.sub(r'\x1b\[[0-9;]*m', '', message).strip().splitlines()
                            tests.append({'title': spec.get('title'), 'file': spec.get('file'), 'status': last.get('status'),
                                          'duration_ms': last.get('duration'), 'retries': len(test.get('results') or []) - 1,
                                          'error': message[0][:300] if message else None})
                for suite in report.get('suites') or []:
                    walk(suite)
                row.update(started_at=stats.get('startTime'), duration_ms=stats.get('duration'),
                           passed=stats.get('expected'), failed=stats.get('unexpected'), flaky=stats.get('flaky'),
                           skipped=stats.get('skipped'), tests=tests)
            result.append(row)
        return result

    def review_case(self, case_id, action, expected, *, note=None, changes=None):
        """Approve or edit one benchmark case. Not allowed while a benchmark is running."""
        from evals.benchmark import review as case_review
        with self.lock:
            if self.active:
                raise ApiError(409, 'eval_running', 'An evaluation is running. Review cases after it finishes.')
        try:
            if action == 'approve':
                case = case_review.approve(case_id, expected, note, path=self.cases_path)
            else:
                case = case_review.edit(case_id, expected, changes or {}, path=self.cases_path)
        except LookupError:
            raise ApiError(404, 'case_not_found', 'Case not found.') from None
        except RuntimeError:
            raise ApiError(409, 'case_changed', 'The case was modified. Refresh and try again.') from None
        except ValueError as error:
            raise ApiError(422, 'case_invalid', f'Invalid case content: {error}') from None
        return {'id': case['id'], 'status': case['status'], 'revision': case_review.revision(case)}

    def import_report(self, report):
        summary = summarize_report(report)
        row = {'id':secrets.token_hex(12),'mode':'imported','suite':summary['case'],
               'status':'imported','created_at':now(),'report':summary}
        with self.lock:
            self.save(row)
        return row

    def start(self, suite, mode, confirmed=False, repeats=1, statuses=('approved',)):
        if (mode == 'offline' and suite not in OFFLINE or
                mode == 'live' and suite not in LIVE_CASES | {BENCHMARK}):
            raise ApiError(422, 'eval_not_registered', 'Choose a registered evaluation.')
        if mode == 'live' and (not confirmed or not self.settings.agent_configured):
            raise ApiError(422, 'eval_live_requires_confirmation', 'A live-model evaluation needs a configured model and explicit confirmation.')
        statuses = tuple(dict.fromkeys(statuses)) or ('approved',)
        if not set(statuses) <= set(BENCHMARK_STATUSES) or not 1 <= repeats <= 5:
            raise ApiError(422, 'eval_options_invalid', 'Invalid evaluation options.')
        with self.lock:
            if self.active:
                raise ApiError(409, 'eval_running', 'An evaluation is already running.')
            row = {'id':secrets.token_hex(12),'mode':mode,'suite':suite,'status':'running','created_at':now()}
            if suite == BENCHMARK:
                row.update(repeats=repeats, statuses=list(statuses))
            self.save(row)
            self.active = row['id']
            Thread(target=self.execute, args=(row,), daemon=True).start()
        return row

    def execute(self, row):
        start = time.monotonic()
        work = self.directory/'work'/row['id']
        result = dict(row, status='failed')
        try:
            work.mkdir(parents=True)
            env = {**os.environ,'DWELLWISE_PRIVATE_DB':str(work/'state.sqlite3'),
                   'DWELLWISE_TRACE_DIR':str(work/'traces'),'TRAVELTIME_APP_ID':'','TRAVELTIME_API_KEY':'',
                   'GOOGLE_MAPS_PROXY_KEY':'','DWELLWISE_INVENTORY_PATH':'','DWELLWISE_ADMIN_PASSWORD':'',
                   'PYTHONIOENCODING':'utf-8','PYTHONDONTWRITEBYTECODE':'1'}
            timeout = 180
            if row['mode'] == 'offline':
                env.update(OPENAI_API_KEY='',OPENAI_MODEL='',DWELLWISE_MODEL_PRICING_PATH='')
                command = ['-m','unittest',OFFLINE[row['suite']][1],'-q']
            elif row['suite'] == BENCHMARK:
                env.update(OPENAI_API_KEY=self.settings.openai_api_key,OPENAI_MODEL=self.settings.openai_model)
                command = ['-m','evals.benchmark','run','--live','--repeats',str(row['repeats']),
                           '--status',','.join(row['statuses']),'--output',str(work/'report.json')]
                timeout = 3600
            else:
                env.update(OPENAI_API_KEY=self.settings.openai_api_key,OPENAI_MODEL=self.settings.openai_model)
                command = ['scripts/check_agent.py','--live','--case',row['suite'],'--output',str(work/'report.json')]
            proc = subprocess.run([sys.executable,'-B',*command],cwd=ROOT,env=env,
                                  capture_output=True,encoding='utf-8',errors='replace',timeout=timeout)
            result['status'] = 'passed' if proc.returncode == 0 else 'failed'
            if row['mode'] == 'offline':
                match = re.search(r'Ran (\d+) tests? in ',proc.stderr)
                result['test_count'] = int(match[1]) if match else None
            elif row['suite'] == BENCHMARK and (work/'report.json').is_file():
                report = review.read_json(work/'report.json')
                result['benchmark'] = benchmark_summary(report)
                # Completed execution is not goal success: the pass rate carries the result.
                result['status'] = 'completed' if proc.returncode == 0 else 'failed'
            elif (work/'report.json').is_file():
                result['report'] = summarize_report(review.read_json(work/'report.json'))
        except subprocess.TimeoutExpired:
            result.update(status='failed', error='timeout')
        except (OSError,ValueError,TypeError):
            result.update(status='failed', error='runner_failed')
        finally:
            result['elapsed_ms'] = round((time.monotonic()-start)*1000)
            with self.lock:
                try:
                    self.save(result)
                finally:
                    self.active = None

    def benchmark_report(self, key):
        """Full report (with per-run transcripts of synthetic inputs) for one benchmark run."""
        cli = CLI_RUN_ID.fullmatch(key)
        if cli:
            path = self.cli_directory/cli[1]/'report.json'
            if not path.is_file():
                raise ApiError(404, 'eval_report_not_found', 'This evaluation has no complete report.')
            return review.read_json(path)
        if not RUN_ID.fullmatch(key):
            raise ApiError(404, 'eval_run_not_found', 'Evaluation record not found.')
        path = self.directory/'work'/key/'report.json'
        if not path.is_file():
            raise ApiError(404, 'eval_report_not_found', 'This evaluation has no complete report.')
        return review.read_json(path)

    def review_dirs(self):
        root = self.directory/'reviews'
        return [path for path in root.iterdir() if path.is_dir() and RUN_ID.fullmatch(path.name)] if root.is_dir() else []

    def create_review(self, packet=None, responses=None):
        if packet is None:
            examples = Path(review.__file__).with_name('examples')
            packet = review.build_packet(review.read_json(examples/'case.json'))
            responses = review.response_template(packet)
            texts = review.read_json(examples/'answers.json')
            for row in responses['responses']:
                row.update(text=texts[row['variant_id']],origin='manual_example')
        key = secrets.token_hex(12)
        public = review.prepare_review(packet,responses,self.directory/'reviews'/key)
        return {'id':key,'review':public,'rated':False}

    def reviews(self):
        return [{'id': path.name,'review_id': public['review_id'],'is_demo':public['is_demo'],
                 'rated':(path/'rating.json').is_file()}
                for path in sorted(self.review_dirs(),key=lambda p:p.stat().st_mtime,reverse=True)[:50]
                for public in [review.load_review(path)[0]]]

    def review_path(self, key):
        path = self.directory/'reviews'/key
        if not RUN_ID.fullmatch(key) or not path.is_dir():
            raise ApiError(404,'review_not_found','Evaluation record not found.')
        return path

    def view_review(self, key):
        path = self.review_path(key)
        rated = (path/'rating.json').is_file()
        return {'id':key,'review':review.load_review(path)[0],'rated':rated,
                'summary':review.review_summary(path) if rated else None}

    def rate_review(self, key, feedback):
        with self.lock:
            path = self.review_path(key)
            if (path/'rating.json').is_file():
                raise ApiError(409,'review_already_rated','This blind review set has already been submitted.')
            return review.record_feedback(path,feedback)
