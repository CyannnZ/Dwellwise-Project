"""Pure, atomic reducer shared by cards, parsers and controlled Agent actions."""
import hashlib
import json
from datetime import datetime, timezone
from typing import Literal

from pydantic import Field, JsonValue, StrictBool, StrictInt, ValidationError, model_validator

from .state import Contract, FieldKey, Kind, RequirementDocument, Requirements, Scope, Source, Token, ChangeEvent,RequirementState,CustomCondition


class Change(Contract):
    field: FieldKey
    operation: Literal['set', 'withdraw', 'skip', 'uncertain', 'explore'] = 'set'
    value: JsonValue = None
    kind: Kind = 'unknown'
    source: Source
    confirmed: StrictBool = False
    explicit_change: StrictBool = False
    evidence_ref: Token | None = None
    scope: Scope = Field(default_factory=Scope)

    @model_validator(mode='after')
    def shape(self):
        if self.source == 'user_quote' and self.evidence_ref is None:
            raise ValueError('User quotations require an opaque evidence reference')
        if self.operation in ('set', 'explore'):
            if self.value is None or self.kind == 'unknown':
                raise ValueError('A set needs a value and explicit kind')
        elif self.value is not None or self.kind != 'unknown' or self.confirmed:
            raise ValueError('Clear/skip operations have no value, kind or confirmation')
        if self.source == 'system_inference' and (self.confirmed or self.kind == 'hard'):
            raise ValueError('An inference cannot become confirmed or hard')
        if self.kind == 'hard' and not self.confirmed:
            raise ValueError('Hard requirements need user confirmation')
        if self.operation == 'explore' and (self.field != 'exploration_selection' or self.kind != 'exploration'):
            raise ValueError('Exploration selection changes only its reference')
        return self


class UpdateRequest(Contract):
    request_id: Token
    expected_version: StrictInt = Field(ge=0)
    changes: list[Change] = Field(min_length=1, max_length=32)

    @model_validator(mode='after')
    def one_change_per_field(self):
        if len({c.field for c in self.changes}) != len(self.changes):
            raise ValueError('Conflicting/duplicate field operations need clarification')
        return self


class Issue(Contract):
    code: str
    field: FieldKey | None = None
    message: str


class UpdateResult(Contract):
    status: Literal['applied', 'noop', 'duplicate', 'clarification_required', 'version_conflict']
    state: RequirementDocument
    issues: list[Issue] = Field(default_factory=list)


def apply_updates(state: RequirementDocument, request: UpdateRequest, *, now=None) -> UpdateResult:
    """Never mutates input. Rejected batches change neither fields nor history."""
    state = RequirementDocument.model_validate(state.model_dump())
    request = UpdateRequest.model_validate(request.model_dump())
    digest = hashlib.sha256(json.dumps(request.model_dump(mode='json', exclude={'expected_version'}), sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    if request.request_id in state.receipts:
        if state.receipts[request.request_id] == digest:
            return UpdateResult(status='duplicate', state=state)
        return UpdateResult(status='clarification_required', state=state, issues=[Issue(code='request_id_reused', message='Use a fresh request ID for a different payload.')])
    if request.expected_version != state.version:
        return UpdateResult(status='version_conflict', state=state, issues=[Issue(code='stale_version', message='Reload the latest state before applying this change.')])
    stamp = now or datetime.now(timezone.utc)
    if stamp.utcoffset() is None:
        raise ValueError('now must include a timezone')
    if state.history and stamp < state.history[-1].updated_at:
        return UpdateResult(status='clarification_required', state=state, issues=[Issue(code='older_timestamp', message='Update time cannot precede the latest committed update.')])
    values = state.requirements.model_dump(mode='json')
    changed = []
    issues = []
    for change in request.changes:
        old = getattr(state.requirements, change.field,RequirementState[CustomCondition]())
        if change.operation == 'skip' and old.status != 'unset':
            continue  # Skipping a question never erases a previous answer.
        active = change.operation in ('set', 'explore')
        candidate = dict(value=change.value, kind=change.kind, source=change.source,
                         confirmed=change.confirmed, evidence_ref=change.evidence_ref,
                         scope=change.scope.model_dump(mode='json'), updated_at=stamp,
                         version=old.version + 1,
                         status='active' if active else {'withdraw': 'withdrawn', 'skip': 'skipped', 'uncertain': 'uncertain'}[change.operation])
        try:
            annotation=Requirements.model_fields[change.field].annotation if change.field in Requirements.model_fields else RequirementState[CustomCondition]
            slot = annotation.model_validate(candidate)
        except ValidationError:
            issues.append(Issue(code='invalid_value', field=change.field, message='Value/type/metadata does not match the field schema.'))
            continue
        semantic = ('value', 'kind', 'confirmed', 'status', 'scope')
        differs = any(getattr(old, k) != getattr(slot, k) for k in semantic)
        if not differs and old.source == slot.source:
            continue
        if old.status == 'active' and old.confirmed and change.source == 'system_inference':
            issues.append(Issue(code='inference_overwrite', field=change.field, message='An inference cannot replace a confirmed user answer.'))
            continue
        if old.kind == 'hard' and differs and not (change.source != 'system_inference' and change.explicit_change and (not active or change.confirmed)):
            issues.append(Issue(code='protected_hard_requirement', field=change.field, message='Explicit user modification or withdrawal is required; retain the hard condition.'))
            continue
        if old.updated_at and stamp < old.updated_at:
            issues.append(Issue(code='older_timestamp', field=change.field, message='Update time cannot precede the previous change.'))
            continue
        values[change.field] = slot.model_dump(mode='json')
        changed.append(change)
    if not issues:
        try:
            validated = Requirements.model_validate(values)
        except ValidationError as error:
            reason = '; '.join(str(item.get('msg', '')).removeprefix('Value error, ') for item in error.errors()[:3])
            issues.append(Issue(code='conflicting_requirements', message=f'Requirements conflict: {reason}'[:300]))
    if issues:
        return UpdateResult(status='clarification_required', state=state, issues=issues)
    result = state.model_copy(deep=True)
    result.receipts[request.request_id] = digest
    if not changed:
        return UpdateResult(status='noop', state=result)
    result.requirements = validated
    result.version += 1
    result.history.append(ChangeEvent(version=result.version, request_id=request.request_id,
                                      updated_at=stamp, fields=[c.field for c in changed],
                                      operations=[c.operation for c in changed]))
    return UpdateResult(status='applied', state=result)
