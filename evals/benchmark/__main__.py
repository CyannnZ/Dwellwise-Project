"""CLI: `python -m evals.benchmark run|catalog`. Live model calls need --live."""
import argparse
import json
import os
from pathlib import Path
import secrets
import sys

from backend.app.core.config import ROOT, Settings
from . import runner


def resolve_judge_model(flag, settings, env_file=ROOT/'.env'):
    """--judge-model, then DWELLWISE_JUDGE_MODEL (.env or process env, env wins), then OPENAI_MODEL."""
    from dotenv import dotenv_values
    env = {**dotenv_values(env_file), **os.environ}  # Same precedence as Settings.from_env.
    return flag or env.get('DWELLWISE_JUDGE_MODEL') or settings.openai_model


def main(argv=None):
    parser = argparse.ArgumentParser(prog='python -m evals.benchmark', description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    run = sub.add_parser('run', help='Run cases against the hosted model (requires --live)')
    run.add_argument('--live', action='store_true', help='Allow paid hosted-model calls')
    run.add_argument('--cases-file', type=Path, default=runner.CASES,
                     help='Case file (default evals/benchmark/cases.json)')
    run.add_argument('--cases', help='Comma-separated case ids (overrides --status)')
    run.add_argument('--status', default='approved', help='Comma-separated statuses to run (approved,needs_review,draft)')
    run.add_argument('--repeats', type=int, default=3)
    run.add_argument('--judge-model', help='Grader model (default DWELLWISE_JUDGE_MODEL, then OPENAI_MODEL)')
    run.add_argument('--no-judge', action='store_true', help='Skip natural-language checks (marked skipped, not passed)')
    run.add_argument('--allow-maps', action='store_true', help='Allow real TravelTime calls for map cases')
    run.add_argument('--baseline', type=Path, help='Earlier report to compare against')
    run.add_argument('--output', type=Path)
    catalog = sub.add_parser('catalog', help='Write the human review sheet')
    catalog.add_argument('--cases-file', type=Path, default=runner.CASES)
    catalog.add_argument('--output', type=Path, default=Path(__file__).with_name('CASES.md'))
    calibrate = sub.add_parser('calibrate', help='Offline: sheet for a person to re-grade judge verdicts, or score it')
    calibrate.add_argument('--report', type=Path, help='Finished run report.json to sample from')
    calibrate.add_argument('--cases-file', type=Path, default=runner.CASES)
    calibrate.add_argument('--size', type=int, default=40)
    calibrate.add_argument('--output', type=Path, help='CSV to write (default next to the report)')
    calibrate.add_argument('--score', type=Path, metavar='CSV', help='Score a filled sheet instead')
    arm = sub.add_parser('arm', help='Control group: same cases and model without the Dwellwise host (requires --live)')
    arm.add_argument('--arm', required=True, choices=('plain', 'prompt_only'))
    arm.add_argument('--live', action='store_true', help='Allow paid hosted-model and web-search calls')
    arm.add_argument('--cases-file', type=Path, default=runner.CASES)
    arm.add_argument('--cases', help='Comma-separated case ids (overrides --status)')
    arm.add_argument('--status', default='approved')
    arm.add_argument('--repeats', type=int, default=1)
    arm.add_argument('--judge-model')
    arm.add_argument('--no-judge', action='store_true')
    arm.add_argument('--output', type=Path)
    errors = sub.add_parser('errors', help='Classify errors in a finished report (agent or arm; requires --live)')
    errors.add_argument('--report', type=Path, required=True)
    errors.add_argument('--cases-file', type=Path, default=runner.CASES)
    errors.add_argument('--live', action='store_true', help='Allow paid grader calls')
    errors.add_argument('--judge-model')
    errors.add_argument('--output', type=Path, help='Default: errors.json next to the report')
    versus = sub.add_parser('compare-arms', help='Offline: agent report vs control-arm report')
    versus.add_argument('--agent', type=Path, required=True)
    versus.add_argument('--control', type=Path, required=True)
    versus.add_argument('--agent-errors', type=Path)
    versus.add_argument('--control-errors', type=Path)
    versus.add_argument('--cases-file', type=Path, default=runner.CASES)
    versus.add_argument('--output', type=Path, help='Default: comparison_<arm>.json (and .md) next to the control report')
    catches = sub.add_parser('host-catches', help='Offline: what the host stopped in an agent report')
    catches.add_argument('--report', type=Path, required=True)
    args = parser.parse_args(argv)

    if args.command in ('compare-arms', 'host-catches', 'errors', 'arm'):
        return arm_commands(args, parser)

    if args.command == 'calibrate':
        from . import calibration
        if args.score:
            print(json.dumps(calibration.score(args.score), ensure_ascii=False))
            return 0
        if not args.report:
            parser.error('calibrate needs --report or --score')
        report = json.loads(args.report.read_text(encoding='utf-8'))
        chosen = calibration.sample(report, runner.load_cases(args.cases_file), size=args.size)
        output = args.output or args.report.with_name('judge_calibration.csv')
        calibration.write(output, chosen)
        print(json.dumps({'wrote': str(output), 'rows': len(chosen),
                          'judge_fails': sum(row['judge_verdict'] == 'fail' for row in chosen)}))
        return 0

    cases = runner.load_cases(args.cases_file)
    if args.command == 'catalog':
        args.output.write_text(runner.catalog_markdown(cases), encoding='utf-8')
        print(f'wrote {args.output}')
        return 0
    if not 1 <= args.repeats <= 10:
        parser.error('--repeats must be between 1 and 10')
    selected = runner.select(cases, ids=args.cases.split(',') if args.cases else None,
                             statuses=tuple(args.status.split(',')))
    settings = Settings.from_env()
    if not args.live or not settings.agent_configured:
        print(json.dumps({'status': 'not_invoked', 'configured': settings.agent_configured, 'live': args.live,
                          'cases': [case['id'] for case in selected]}))
        return 0
    from backend.app.llm.client import OpenAIClient
    judge, judge_model = None, None
    if not args.no_judge:
        from .judge import OpenAIJudge
        judge_model = resolve_judge_model(args.judge_model, settings)
        judge = OpenAIJudge(settings.openai_api_key, judge_model)
    run_id = secrets.token_hex(8)
    workdir = ROOT/'runs/benchmark'/run_id
    baseline = json.loads(args.baseline.read_text(encoding='utf-8')) if args.baseline else None
    report = runner.run(selected, settings, OpenAIClient, judge=judge, repeats=args.repeats, workdir=workdir/'work',
                        allow_maps=args.allow_maps, model_label=settings.openai_model, judge_label=judge_model,
                        baseline=baseline, progress=lambda line: print(line, file=sys.stderr), cases_path=args.cases_file)
    report['run_id'] = run_id
    output = args.output or workdir/'report.json'
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    overall = report['overall']
    print(json.dumps({'status': 'completed', 'report': str(output), 'overall': overall,
                      'cases': {row['id']: row['pass_rate'] for row in report['cases']},
                      'skipped': report['skipped']}, ensure_ascii=False))
    return 0


def read(path):
    return json.loads(path.read_text(encoding='utf-8')) if path else None


def arm_commands(args, parser):
    if args.command == 'host-catches':
        from .compare_arms import host_catches
        print(json.dumps(host_catches(read(args.report)), ensure_ascii=False, indent=2))
        return 0
    cases = runner.load_cases(args.cases_file)
    if args.command == 'compare-arms':
        from . import compare_arms
        control = read(args.control)
        result = compare_arms.compare(read(args.agent), control, cases, read(args.agent_errors), read(args.control_errors))
        output = args.output or args.control.with_name(f"comparison_{result['control_arm']}.json")
        output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        output.with_suffix('.md').write_text(compare_arms.markdown(result), encoding='utf-8')
        print(json.dumps({'wrote': str(output), 'paired_cases': result['paired_cases'], 'pass_rate': result['pass_rate']},
                         ensure_ascii=False))
        return 0
    settings = Settings.from_env()
    if args.command == 'errors':
        report = read(args.report)
        if not args.live or not settings.agent_configured:
            print(json.dumps({'status': 'not_invoked', 'live': args.live, 'runs': len(report['runs'])}))
            return 0
        from .errors import OpenAIErrorJudge, classify
        judge_model = resolve_judge_model(args.judge_model, settings)
        result = classify(report, cases, OpenAIErrorJudge(settings.openai_api_key, judge_model), judge_label=judge_model,
                          progress=lambda line: print(line, file=sys.stderr))
        output = args.output or args.report.with_name('errors.json')
        output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps({'wrote': str(output), 'classified': sum(row['status'] == 'ok' for row in result['runs']),
                          'runs': len(result['runs'])}))
        return 0
    if not 1 <= args.repeats <= 5:
        parser.error('--repeats must be between 1 and 5')
    selected = runner.select(cases, ids=args.cases.split(',') if args.cases else None, statuses=tuple(args.status.split(',')))
    from . import arms
    if not args.live or not settings.agent_configured:
        print(json.dumps({'status': 'not_invoked', 'configured': settings.agent_configured, 'live': args.live, 'arm': args.arm,
                          'comparable': [case['id'] for case in selected if arms.excluded(case) is None],
                          'excluded': {case['id']: arms.excluded(case) for case in selected if arms.excluded(case)}}))
        return 0
    judge, judge_model = None, None
    if not args.no_judge:
        from .judge import OpenAIJudge
        judge_model = resolve_judge_model(args.judge_model, settings)
        judge = OpenAIJudge(settings.openai_api_key, judge_model)
    run_id = secrets.token_hex(8)
    report = arms.run(selected, args.arm, settings, arms.HostedChat(settings), judge=judge, repeats=args.repeats,
                      model_label=settings.openai_model, judge_label=judge_model,
                      progress=lambda line: print(line, file=sys.stderr), cases_path=args.cases_file)
    report['run_id'] = run_id
    output = args.output or ROOT/'runs/benchmark/arms'/f'{args.arm}-{run_id}'/'report.json'
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'status': 'stopped' if report['stopped'] else 'completed', 'stopped': report['stopped'],
                      'report': str(output), 'overall': report['overall']}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
