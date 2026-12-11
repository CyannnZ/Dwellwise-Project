"""Stdlib-only export, blinded HTML review and feedback import. Never invokes a model."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import secrets
import sys

ROOT = Path(__file__).resolve().parents[2]
PROMPTS = ROOT / 'backend/app/prompts'
RUNTIME = ROOT / 'runs/human_review'
FORBIDDEN_INPUT_KEYS = {'pass_criteria', 'forbidden_errors', 'global_forbidden_errors',
                        'grading_rule', 'required_actions', 'acceptable_end_states',
                        'reference_answer', 'expected_answer', 'evaluator_notes', 'ratings'}
DIMENSIONS = ('factuality', 'usefulness', 'naturalness', 'question_quality', 'evidence_clarity')
INPUT_KEYS = {'user_input', 'initial_state', 'evidence', 'response_language', 'data_mode'}


def digest(value):
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(encoded.encode('utf-8')).hexdigest()


def read_json(path):
    path = Path(path)
    if path.stat().st_size > 2_000_000:
        raise ValueError('Input exceeds the 2 MB local review limit')
    return json.loads(path.read_text(encoding='utf-8-sig'),
                      parse_constant=lambda value: (_ for _ in ()).throw(ValueError('Non-finite JSON value')))


def write_json(path, value):
    with Path(path).open('x', encoding='utf-8', newline='\n') as stream:
        stream.write(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n')


def exact_keys(value, keys, name):
    if not isinstance(value, dict) or set(value) != set(keys):
        raise ValueError(f'Invalid {name} fields')


def reject_grading(value):
    if isinstance(value, dict):
        if set(value) & FORBIDDEN_INPUT_KEYS:
            raise ValueError('Grading information cannot be included in model context')
        for child in value.values():
            reject_grading(child)
    elif isinstance(value, list):
        for child in value:
            reject_grading(child)


def load_case(path, case_id=None):
    path = Path(path)
    if path.suffix.lower() != '.jsonl':
        case = read_json(path)
        if not isinstance(case, dict):
            raise ValueError('Case must be a JSON object')
        if case_id is not None and case.get('case_id') != case_id:
            raise ValueError('Case ID does not match')
        return case
    if case_id is None:
        raise ValueError('Choose --case-id when reading JSONL cases')
    matches = [json.loads(line) for line in path.read_text(encoding='utf-8-sig').splitlines()
               if line.strip()]
    matches = [case for case in matches if case.get('case_id') == case_id]
    if len(matches) != 1:
        raise ValueError('Case ID must identify exactly one case')
    return matches[0]


def prompt_bundles(prompt_root=PROMPTS):
    prompt_root = Path(prompt_root).resolve()
    manifest = read_json(prompt_root / 'manifest.json')
    if manifest.get('schema_version') != 'dwellwise.prompt_manifest.v1':
        raise ValueError('Unsupported prompt manifest')
    bundles = []
    for variant in manifest['variants']:
        def content(key):
            path = (prompt_root / variant[key]).resolve()
            if not path.is_relative_to(prompt_root):
                raise ValueError('Prompt file must remain within prompt directory')
            return path.read_text(encoding='utf-8')
        examples = []
        for line in content('examples_file').splitlines():
            if line.strip():
                example = json.loads(line)
                examples.append({key: example[key] for key in ('user_input', 'evidence', 'preferred_response')})
        bundle = {'variant_id': variant['variant_id'], 'manifest_version': manifest['version'],
                  'system': content('system_file') + ('\n\n' + content('constraints_file') if 'constraints_file' in variant else ''), 'style': content('style_file'), 'examples': examples}
        bundle['sha256'] = digest(bundle)
        bundles.append(bundle)
    if len(bundles) != 2 or len({item['variant_id'] for item in bundles}) != 2:
        raise ValueError('Answer A/B review requires exactly two distinct prompt variants')
    return bundles


def build_packet(case, prompt_root=PROMPTS):
    if not isinstance(case, dict) or not isinstance(case.get('user_input'), str) or not case['user_input'].strip():
        raise ValueError('Case needs a nonempty user_input')
    context = {'user_input': case['user_input'], 'initial_state': case.get('initial_state', {}),
               'evidence': case.get('evidence', []), 'response_language': case.get('response_language', 'auto'),
               'data_mode': case.get('data_mode', 'synthetic_fixture')}
    reject_grading(context)
    packet = {'schema_version': 'dwellwise.human_review.packet.v1', 'case_id': case.get('case_id', 'custom'),
              'model_input': context, 'input_sha256': digest(context), 'prompt_bundles': prompt_bundles(prompt_root),
              'generation_status': 'not_invoked'}
    packet['packet_sha256'] = digest(packet)
    return packet


def validate_packet(packet):
    exact_keys(packet, {'schema_version', 'case_id', 'model_input', 'input_sha256', 'prompt_bundles',
                        'generation_status', 'packet_sha256'}, 'packet')
    if packet['schema_version'] != 'dwellwise.human_review.packet.v1' or packet['generation_status'] != 'not_invoked':
        raise ValueError('Unsupported packet or generation status')
    exact_keys(packet['model_input'], INPUT_KEYS, 'model input')
    reject_grading(packet['model_input'])
    if packet['input_sha256'] != digest(packet['model_input']):
        raise ValueError('Model input fingerprint mismatch')
    if packet['packet_sha256'] != digest({key: value for key, value in packet.items() if key != 'packet_sha256'}):
        raise ValueError('Packet fingerprint mismatch')
    bundles = packet['prompt_bundles']
    if not isinstance(bundles, list) or len(bundles) != 2:
        raise ValueError('Packet requires two prompt bundles')
    for bundle in bundles:
        exact_keys(bundle, {'variant_id', 'manifest_version', 'system', 'style', 'examples', 'sha256'}, 'prompt bundle')
        if bundle['sha256'] != digest({key: value for key, value in bundle.items() if key != 'sha256'}):
            raise ValueError('Prompt fingerprint mismatch')
    if len({bundle['variant_id'] for bundle in bundles}) != 2:
        raise ValueError('Duplicate prompt variant')


def response_template(packet):
    validate_packet(packet)
    return {'schema_version': 'dwellwise.human_review.responses.v1', 'input_sha256': packet['input_sha256'],
            'responses': [{'variant_id': bundle['variant_id'], 'prompt_sha256': bundle['sha256'],
                           'origin': 'manual', 'model': None, 'text': ''} for bundle in packet['prompt_bundles']]}


def export_case(case, output, prompt_root=PROMPTS):
    packet = build_packet(case, prompt_root)
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    write_json(output / 'generation_packet.json', packet)
    write_json(output / 'model_input.json', packet['model_input'])
    write_json(output / 'responses.template.json', response_template(packet))
    return packet


def validate_responses(packet, responses):
    exact_keys(responses, {'schema_version', 'input_sha256', 'responses'}, 'responses')
    if responses['schema_version'] != 'dwellwise.human_review.responses.v1' or responses['input_sha256'] != packet['input_sha256']:
        raise ValueError('Responses must use the exported common model input')
    bundles = {item['variant_id']: item for item in packet['prompt_bundles']}
    rows = responses['responses']
    if not isinstance(rows, list) or len(rows) != 2:
        raise ValueError('Import exactly two answers')
    seen = set()
    for row in rows:
        exact_keys(row, {'variant_id', 'prompt_sha256', 'origin', 'model', 'text'}, 'answer')
        variant = row['variant_id']
        if variant not in bundles or variant in seen or row['prompt_sha256'] != bundles[variant]['sha256']:
            raise ValueError('Answer variant or prompt fingerprint mismatch')
        seen.add(variant)
        if not isinstance(row['text'], str) or not row['text'].strip() or len(row['text']) > 64000:
            raise ValueError('Each answer needs 1..64000 characters')
        if row['origin'] not in ('manual', 'manual_example', 'external_model'):
            raise ValueError('Unknown answer origin')
        if row['origin'] == 'external_model':
            if not isinstance(row['model'], str) or not row['model'].strip():
                raise ValueError('Record the external model name')
        elif row['model'] is not None:
            raise ValueError('Manual answers cannot claim model generation')


def script_json(value):
    # Script data remains inert even when an answer contains closing tags or HTML.
    return json.dumps(value, ensure_ascii=False, allow_nan=False).replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026').replace('\u2028', '\\u2028').replace('\u2029', '\\u2029')


def prepare_review(packet, responses, output, shuffle=None):
    validate_packet(packet)
    validate_responses(packet, responses)
    ordered = list(responses['responses'])
    (shuffle or secrets.SystemRandom().shuffle)(ordered)
    review_id = secrets.token_hex(12)
    public = {'schema_version': 'dwellwise.human_review.view.v1', 'review_id': review_id,
              'model_input': packet['model_input'], 'input_sha256': packet['input_sha256'],
              'answers': {label: row['text'] for label, row in zip(('A', 'B'), ordered)},
              'answer_origin_notice': 'Imported answers; the framework did not call a model. Hand-written synthetic examples do not represent model performance.',
              'is_demo': all(row['origin'] == 'manual_example' for row in ordered)}
    public['review_fingerprint'] = digest(public)
    private = {'schema_version': 'dwellwise.human_review.assignment.v1', 'public_sha256': digest(public),
               'review_id': review_id, 'mapping': {label: row for label, row in zip(('A', 'B'), ordered)},
               'packet': packet, 'framework_model_calls': 0, 'framework_network_calls': 0}
    template = Path(__file__).with_name('review.html').read_text(encoding='utf-8')
    if template.count('__REVIEW_DATA__') != 1:
        raise ValueError('Invalid review template')
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    write_json(output / 'review.json', public)
    write_json(output / 'assignment.private.json', private)
    with (output / 'review.html').open('x', encoding='utf-8', newline='\n') as stream:
        stream.write(template.replace('__REVIEW_DATA__', script_json(public)))
    return public


FEEDBACK_V1 = 'dwellwise.human_review.feedback.v1'
# Simplified admin rating: which answer is better and why. No per-dimension scores.
FEEDBACK_V2 = 'dwellwise.human_review.feedback.v2'


def validate_feedback(public, feedback):
    if isinstance(feedback, dict) and feedback.get('schema_version') == FEEDBACK_V2:
        exact_keys(feedback, {'schema_version', 'review_id', 'review_fingerprint', 'choice', 'reason'}, 'feedback')
        if feedback['review_id'] != public['review_id'] or feedback['review_fingerprint'] != public['review_fingerprint']:
            raise ValueError('Feedback belongs to a different review')
        if feedback['choice'] not in ('A', 'B', 'tie', 'neither'):
            raise ValueError('Choose A, B, tie or neither')
        if not isinstance(feedback['reason'], str) or not feedback['reason'].strip() or len(feedback['reason']) > 8000:
            raise ValueError('Give a review reason of 1..8000 characters')
        return
    exact_keys(feedback, {'schema_version', 'review_id', 'review_fingerprint', 'choice', 'scores',
                          'critical_error', 'reason', 'suggested_response'}, 'feedback')
    if feedback['schema_version'] != FEEDBACK_V1:
        raise ValueError('Unsupported feedback version')
    if feedback['review_id'] != public['review_id'] or feedback['review_fingerprint'] != public['review_fingerprint']:
        raise ValueError('Feedback belongs to a different review')
    if feedback['choice'] not in ('A', 'B', 'tie', 'neither'):
        raise ValueError('Choose A, B, tie or neither')
    exact_keys(feedback['scores'], {'A', 'B'}, 'score labels')
    exact_keys(feedback['critical_error'], {'A', 'B'}, 'critical error labels')
    for label in ('A', 'B'):
        exact_keys(feedback['scores'][label], DIMENSIONS, 'score dimensions')
        for value in feedback['scores'][label].values():
            if value is not None and (type(value) is not int or not 1 <= value <= 5):
                raise ValueError('Scores must be integers 1..5 or null for not rated')
        if feedback['critical_error'][label] not in ('yes', 'no', 'uncertain'):
            raise ValueError('Review critical factual or constraint errors for each answer')
    if not isinstance(feedback['reason'], str) or not feedback['reason'].strip() or len(feedback['reason']) > 8000:
        raise ValueError('Give a review reason of 1..8000 characters')
    if not isinstance(feedback['suggested_response'], str) or len(feedback['suggested_response']) > 64000:
        raise ValueError('Suggested response must be text of at most 64000 characters')


def load_review(directory):
    directory = Path(directory)
    public = read_json(directory / 'review.json')
    private = read_json(directory / 'assignment.private.json')
    if digest(public) != private['public_sha256']:
        raise ValueError('Review files changed; reprepare the review')
    if public['review_fingerprint'] != digest({key: value for key, value in public.items() if key != 'review_fingerprint'}):
        raise ValueError('Review fingerprint mismatch')
    validate_packet(private['packet'])
    if private['review_id'] != public['review_id'] or private['packet']['input_sha256'] != public['input_sha256']:
        raise ValueError('Assignment belongs to a different review')
    validate_responses(private['packet'], {'schema_version': 'dwellwise.human_review.responses.v1',
                       'input_sha256': public['input_sha256'], 'responses': list(private['mapping'].values())})
    if set(private['mapping']) != {'A', 'B'} or any(private['mapping'][label]['text'] != public['answers'][label] for label in ('A', 'B')):
        raise ValueError('Blind assignment or answer content mismatch')
    return public, private


def record_feedback(directory, feedback):
    public, _ = load_review(directory)
    validate_feedback(public, feedback)
    record = {'recorded_at': datetime.now(timezone.utc).isoformat(), 'feedback': feedback}
    write_json(Path(directory) / 'rating.json', record)
    return review_summary(directory)


def review_summary(directory):
    public, private = load_review(directory)
    record = read_json(Path(directory) / 'rating.json')
    feedback = record['feedback']
    validate_feedback(public, feedback)
    choice = feedback['choice']
    selected = private['mapping'][choice] if choice in ('A', 'B') else None
    return {'review_id': public['review_id'], 'case_id': private['packet']['case_id'], 'choice': choice,
            'selected_variant': selected['variant_id'] if selected else None,
            'selected_origin': selected['origin'] if selected else None,
            # v2 does not ask about critical errors, so eligibility is not assessed (None), never assumed.
            'eligible_for_prompt_iteration': (None if 'critical_error' not in feedback else
                                              bool(selected and feedback['critical_error'][choice] == 'no' and not public['is_demo'])),
            'is_demo': public['is_demo'], 'reason': feedback['reason'],
            'note': 'Single human feedback; not a statistical win rate, and it does not change prompts, ordering or requirements automatically.',
            'framework_model_calls': 0, 'framework_network_calls': 0}


def runtime_path(value, command):
    path = Path(value).resolve() if value else RUNTIME / (command + '-' + secrets.token_hex(6))
    if not path.is_relative_to(RUNTIME.resolve()) or path == RUNTIME.resolve():
        raise ValueError('CLI output must be a fresh subdirectory of runs/human_review')
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    export = commands.add_parser('export', help='Export shared input and prompt snapshots; no model call')
    export.add_argument('--case', required=True)
    export.add_argument('--case-id')
    export.add_argument('--output')
    prepare = commands.add_parser('prepare', help='Import two answers and create a blind review page')
    prepare.add_argument('--packet', required=True)
    prepare.add_argument('--responses', required=True)
    prepare.add_argument('--output')
    demo = commands.add_parser('demo', help='Create a review from explicitly hand-authored synthetic examples')
    demo.add_argument('--output')
    record = commands.add_parser('record', help='Validate and save downloaded feedback')
    record.add_argument('--review', required=True)
    record.add_argument('--feedback', required=True)
    summary = commands.add_parser('summary', help='Reveal variant mapping only after feedback is saved')
    summary.add_argument('--review', required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == 'export':
            output = runtime_path(args.output, 'input')
            export_case(load_case(args.case, args.case_id), output)
            result = {'directory': str(output), 'generation_status': 'not_invoked'}
        elif args.command == 'prepare':
            output = runtime_path(args.output, 'review')
            prepare_review(read_json(args.packet), read_json(args.responses), output)
            result = {'review_page': str(output / 'review.html'), 'feedback_status': 'not_recorded'}
        elif args.command == 'demo':
            output = runtime_path(args.output, 'demo')
            packet = build_packet(read_json(Path(__file__).with_name('examples') / 'case.json'))
            responses = response_template(packet)
            texts = read_json(Path(__file__).with_name('examples') / 'answers.json')
            for row in responses['responses']:
                row.update(text=texts[row['variant_id']], origin='manual_example')
            prepare_review(packet, responses, output)
            result = {'review_page': str(output / 'review.html'), 'is_demo': True, 'feedback_status': 'not_recorded'}
        elif args.command == 'record':
            result = record_feedback(runtime_path(args.review, 'review'), read_json(args.feedback))
        else:
            result = review_summary(runtime_path(args.review, 'review'))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError, KeyError, TypeError) as error:
        # Avoid echoing private input or raw decoding errors into logs.
        print('The operation did not complete: check the file structure, fingerprints, fields and output directory; existing results are never overwritten.', file=sys.stderr)
        print(type(error).__name__, file=sys.stderr)
        return 2
