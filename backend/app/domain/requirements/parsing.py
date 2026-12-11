"""Conservative local grammar, not an LLM. Unsupported text changes no state.

Raw utterances are processed in memory only; provenance stores an opaque event ref.
Natural-language parser output is the same Change/UpdateRequest used by cards.
The Chinese patterns below are intentional: they recognise short requirement
statements typed in Chinese (e.g. "预算最多 $3000" = "budget at most $3000").
"""
import re
from pydantic import Field, ValidationError
from .state import Contract, FieldKey, RequirementDocument
from .updates import Change, Issue, UpdateRequest, UpdateResult, apply_updates


class ParseResult(Contract):
    request: UpdateRequest | None = None
    issues: list[Issue] = Field(default_factory=list)


def parse_message(state: RequirementDocument, text: str, *, request_id: str,
                  evidence_ref: str, focus_field: FieldKey | None = None) -> ParseResult:
    """A focus field must come from a visible card/question, never guessed."""
    if not text.strip() or len(text) > 2000:
        return ParseResult(issues=[Issue(code='unsupported_message', message='Provide a short requirement statement.')])
    text = re.sub(r'(?<=\d),(?=\d{3}(?:\D|$))', '', text)
    clauses = [c.strip() for c in re.split(r'[，,。；;\n]|但是|但', text) if c.strip()]
    changes = []
    issues = []
    context = focus_field
    names = {'预算': 'ideal_budget', '理想预算': 'ideal_budget', '预算上限': 'budget_cap',
             '通勤': 'ideal_commute', '通勤上限': 'commute_cap', '停车': 'parking',
             '洗衣机': 'laundry_available', '室内洗衣机': 'laundry_in_unit',
             '入住时间': 'move_in', '租期': 'lease_months', '户型': 'layout',
             '居住人数': 'occupants', '合租': 'rental_scope', '是否有车': 'has_car'}
    for clause in clauses:
        change = None
        common = dict(source='user_quote', evidence_ref=evidence_ref)
        def set_value(field, value, kind='soft', explicit=False):
            return Change(field=field, value=value, kind=kind, confirmed=True,
                          explicit_change=explicit, **common)
        m = re.fullmatch(r'(?:撤回|取消)(.+?)(?:要求)?', clause)
        if m and m[1] in names:
            change = Change(field=names[m[1]], operation='withdraw', explicit_change=True, **common)
        else:
            m = re.fullmatch(r'(.+?)(?:未知|不确定|稍后再说|稍后补充|暂不回答)', clause)
            if m and m[1] in names:
                change = Change(field=names[m[1]], operation='uncertain', **common)
        if change is None:
            if re.fullmatch(r'(?:我)?有车', clause):
                change = set_value('has_car', 'yes')
            elif re.fullmatch(r'(?:我)?(?:没有车|无车)', clause):
                change = set_value('has_car', 'no')
            elif re.fullmatch(r'(?:我)?一个人住', clause):
                change = set_value('occupants', 1)  # No implied layout or sharing choice.
            else:
                m = re.fullmatch(r'(?:我)?(?:选择|希望|偏好|坐|乘坐)?(公共交通|公交|步行|自行车|骑车|驾车|开车)(?:通勤)?', clause)
                if m:
                    change = set_value('commute_mode', {'公共交通':'transit','公交':'transit','步行':'walk','自行车':'bicycle','骑车':'bicycle','驾车':'drive','开车':'drive'}[m[1]])
        if change is None:
            m = re.fullmatch(r'(?:我)?(?:希望|想要|最好|必须|只接受)?(?:有)?(studio|Studio|一卧室|一间卧室|一居室|一居|两卧室|两居室)', clause)
            if m:
                layout = 'studio' if m[1].lower() == 'studio' else 'two_bedroom' if m[1].startswith('两') else 'one_bedroom'
                change = set_value('layout', {'accepted':[layout]}, 'hard' if re.search('必须|只接受', clause) else 'soft')
            elif re.fullmatch(r'不接受\s*[Ss]tudio', clause):
                change = set_value('layout', {'excluded':['studio']}, 'hard')
            elif clause in ('接受合租', '只接受整租', '不接受合租'):
                change = set_value('rental_scope', 'shared' if clause == '接受合租' else 'whole_unit', 'soft' if clause == '接受合租' else 'hard')
        if change is None:
            m = re.fullmatch(r'(?:改为)?(最好|希望|必须)(?:有)?(室内洗衣机|洗衣机|停车位|车位|电梯|空调)', clause)
            if m:
                field = {'室内洗衣机':'laundry_in_unit','洗衣机':'laundry_available','停车位':'parking','车位':'parking','电梯':'elevator','空调':'air_conditioning'}[m[2]]
                change = set_value(field, True, 'hard' if m[1] == '必须' else 'soft', explicit=clause.startswith('改为'))
            elif clause in ('必须有', '改为必须有') and context in ('laundry_available','laundry_in_unit','parking','elevator','air_conditioning','accessible'):
                change = set_value(context, True, 'hard', explicit=True)
        if change is None:
            m = re.fullmatch(r'(?:预算|租金)(最好|最多|上限|上限改为|最多改为)(?:为)?\s*(\$|USD\s*)(\d+(?:\.\d+)?)(?:美元)?', clause)
            if m:
                field = 'ideal_budget' if m[1] == '最好' else 'budget_cap'
                change = set_value(field, {'amount':float(m[3]),'currency':'USD','basis':'monthly_rent'}, 'soft' if field == 'ideal_budget' else 'hard', explicit='改为' in m[1])
            else:
                m = re.fullmatch(r'通勤(最好|最多|上限改为)(\d+(?:\.\d+)?)分钟', clause)
                if m:
                    field = 'ideal_commute' if m[1] == '最好' else 'commute_cap'
                    change = set_value(field, float(m[2]), 'soft' if field == 'ideal_commute' else 'hard', explicit='改为' in m[1])
        if change is None:
            issues.append(Issue(code='clarify_expression', field=context, message='This expression needs clarification; no requirements were changed.'))
        else:
            changes.append(change)
            context = change.field
    if issues:
        return ParseResult(issues=issues)
    try:
        request = UpdateRequest(request_id=request_id, expected_version=state.version, changes=changes)
    except ValidationError:
        return ParseResult(issues=[Issue(code='conflicting_expression', message='Multiple changes to one field need clarification.')])
    return ParseResult(request=request)


def submit_message(state, text, *, request_id, evidence_ref, focus_field=None):
    parsed = parse_message(state, text, request_id=request_id, evidence_ref=evidence_ref, focus_field=focus_field)
    if parsed.issues:
        return UpdateResult(status='clarification_required', state=state.model_copy(deep=True), issues=parsed.issues)
    return apply_updates(state, parsed.request)
