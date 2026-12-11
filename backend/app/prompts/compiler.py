"""Build a versioned five-part prompt bundle; never invokes a model or reads evals."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
KINDS = frozenset({'market_overview','inventory_query','comparison','listing_search','advisor_turn'})


def requirement_value_schema():
    from ..domain.requirements.state import Requirements
    from ..domain.requirements.cards import condition_cards
    schema=Requirements.model_json_schema()
    properties={name:schema['$defs'][slot['$ref'].split('/')[-1]]['properties']['value']
                for name,slot in schema['properties'].items()}
    needed={}
    def visit(value):
        if isinstance(value,dict):
            if '$ref' in value:
                name=value['$ref'].split('/')[-1]
                if name not in needed:
                    needed[name]=schema['$defs'][name];visit(needed[name])
            for item in value.values():visit(item)
        elif isinstance(value,list):
            for item in value:visit(item)
    visit(properties)
    return {'properties':properties,'$defs':needed,
            'allowed_kinds':{card.field:card.allowed_kinds for card in condition_cards()}}


def requirement_field_map():
    schema=requirement_value_schema()
    def label(value):
        if '$ref' in value:return value['$ref'].split('/')[-1]
        if 'anyOf' in value:return ' | '.join(label(item) for item in value['anyOf'] if item.get('type')!='null')
        if 'enum' in value:return ' / '.join(str(item) for item in value['enum'])
        if value.get('type')=='array':return 'list['+label(value['items'])+']'
        return value.get('type','value')
    return {field:{'value':label(value),'kinds':schema['allowed_kinds'][field]}
            for field,value in schema['properties'].items()}


def compile_prompt(context, variant='conversational'):
    kind = context['kind']
    if kind not in KINDS:
        raise ValueError('Unsupported task kind')
    manifest = json.loads((ROOT/'manifest.json').read_text(encoding='utf-8'))
    spec = next(item for item in manifest['variants'] if item['variant_id']==variant)
    def read(name):
        path = (ROOT/name).resolve()
        if not path.is_relative_to(ROOT):
            raise ValueError('Prompt path outside library')
        return path.read_text(encoding='utf-8')
    examples = [json.loads(line) for line in read(spec['examples_file']).splitlines() if line.strip()]
    result = {'version':manifest['version'],'system':read(spec['system_file']),
              'task':read(f'steps/{kind}.md'),'constraints':read(spec['constraints_file']),
              'examples':[{key:item[key] for key in ('user_input','evidence','preferred_response')} for item in examples],
              'output_schema':json.loads(read('schemas/response.json')),'style':read(spec['style_file'])}
    if kind=='advisor_turn':
        from ..agent.contracts import ModelAnswer
        from ..agent.packing import strict_output_schema
        result['output_schema'] = strict_output_schema(ModelAnswer.model_json_schema())
        result['examples']=[json.loads(line) for line in read('agent_examples.jsonl').splitlines() if line.strip()]
        result['task'] += '\nRequirement value schema field map (value definitions are in output schema; not user defaults):\n' + json.dumps(requirement_field_map(),ensure_ascii=False,separators=(',',':'))
        result['task'] += '\nAdditional explicit conditions use field custom:<stable_lowercase_slug> and value {label,description}. Preserve hard/soft intent; never claim unsupported conditions were verified. pets is whether the user has a pet, not a ban on pet-friendly homes. Per-mode commute fields use {minutes,comparison:lt|lte}; preserve each mode independently. Never ask the user to confirm a condition they just stated: the host saves it from their own words. Never add a condition they did not state.'
    result['prompt_sha256'] = hashlib.sha256(json.dumps(result,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    # Context remains data, separate from stable instructions and example answers.
    result['context'] = context
    return result
