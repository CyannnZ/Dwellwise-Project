"""Allowlisted Agent intents. Dispatch validates/returns intents; never calls services."""
from typing import Annotated, Literal
from pydantic import Field, StrictInt, TypeAdapter, model_validator
from .state import Contract, FieldKey, RequirementDocument, Token
from .updates import UpdateRequest, apply_updates


class UpdateAction(Contract):
    action: Literal['update_requirements']
    request: UpdateRequest


class ClarifyAction(Contract):
    action: Literal['ask_clarification']
    fields: list[FieldKey] = Field(min_length=1, max_length=8)
    question: str = Field(min_length=1, max_length=240)


class OverviewAction(Contract):
    action: Literal['request_market_overview']
    state_version: StrictInt = Field(ge=0)
    market_ref: Token | None = None
    purpose: Literal['exploration'] = 'exploration'


class RecommendAction(Contract):
    action: Literal['request_recommendations']
    state_version: StrictInt = Field(ge=0)
    inventory: Literal['verified_current'] = 'verified_current'
    allow_relaxation: Literal[False] = False


class CompareAction(Contract):
    action: Literal['request_comparison']
    state_version: StrictInt = Field(ge=0)
    listing_ids: list[Token] = Field(min_length=2, max_length=5)

    @model_validator(mode='after')
    def unique(self):
        if len(set(self.listing_ids)) != len(self.listing_ids):
            raise ValueError('Comparison IDs must be unique')
        return self


AgentAction = Annotated[UpdateAction | ClarifyAction | OverviewAction | RecommendAction | CompareAction, Field(discriminator='action')]
ACTION_ADAPTER = TypeAdapter(AgentAction)


def dispatch_action(state: RequirementDocument, payload: dict, *, approved_request: UpdateRequest | None = None):
    action = ACTION_ADAPTER.validate_python(payload)
    if isinstance(action, UpdateAction):
        # The Agent cannot certify its own claims about user consent/provenance.
        user_changes = any(c.source != 'system_inference' for c in action.request.changes)
        if user_changes and (approved_request is None or action.request != approved_request):
            raise ValueError('User updates require the exact request approved by the trusted card/parser host')
        return apply_updates(state, action.request)
    if hasattr(action, 'state_version') and action.state_version != state.version:
        raise ValueError('Action refers to a stale requirement state')
    return {'status':'intent_only', 'action':action.model_dump(mode='json'), 'executed':False}
