"""Data-only condition cards. A UI supplies an explicit operation, never defaults."""
from typing import Literal
from pydantic import Field
from backend.app.domain.requirements.labels import LABELS
from .state import Contract, FieldKey, Kind, RequirementDocument, Requirements
from .updates import Change, UpdateRequest, apply_updates


class ConditionCard(Contract):
    field: FieldKey
    label: str
    required_to_explore: Literal[False] = False
    allowed_kinds: list[Kind]
    operations: list[str] = Field(default_factory=lambda: ['set', 'withdraw', 'skip', 'uncertain'])
    value_schema_property: str


def condition_cards() -> list[ConditionCard]:
    labels = {**LABELS,'pets':'pets','commute_transit':'transit commute','commute_walk':'walking commute','commute_drive':'driving commute','commute_bicycle':'cycling commute', 'destination': 'work / school destination', 'has_car': 'has a car',
              'commute_mode': 'preferred travel mode', 'occupants': 'occupants', 'laundry_available': 'laundry (location not specified)',
              'living_arrangement': 'living arrangement', 'layout': 'layout',
              'ideal_budget': 'ideal budget', 'budget_cap': 'explicit budget cap',
              'ideal_commute': 'ideal commute minutes', 'commute_cap': 'explicit commute cap',
              'move_in': 'move-in date', 'elevator': 'elevator', 'air_conditioning': 'air conditioning',
              'accessible': 'accessibility features', 'priorities': 'explicit priorities',
              'concessions': 'conditional trade-offs', 'exploration_selection': 'option being explored',
              'private_bathroom':'private bathroom','max_bedrooms':'max bedrooms',
              'max_bathrooms':'max bathrooms','shared_occupancy_limit':'max people sharing','preferred_areas':'areas to look at','rent_split':'rent split'}
    cards = []
    for name in Requirements.model_fields:
        kinds = ['soft', 'hard', 'exploration']
        if name in ('ideal_budget', 'ideal_commute', 'priorities', 'concessions'):
            kinds = ['soft', 'exploration']
        elif name in ('budget_cap', 'commute_cap'):
            kinds = ['hard']
        elif name == 'exploration_selection':
            kinds = ['exploration']
        cards.append(ConditionCard(field=name, label=labels[name], allowed_kinds=kinds,
                                    operations=['explore', 'withdraw', 'skip', 'uncertain'] if name == 'exploration_selection' else ['set', 'withdraw', 'skip', 'uncertain'],
                                    value_schema_property=f'requirements.{name}.value'))
    return cards


def submit_card(state: RequirementDocument, *, request_id, expected_version, field,
                operation, value=None, kind='unknown', confirmed=False,
                explicit_change=False, scope=None):
    change = Change(field=field, operation=operation, value=value, kind=kind,
                    source='card', confirmed=confirmed, explicit_change=explicit_change,
                    scope=scope or {})
    return apply_updates(state, UpdateRequest(request_id=request_id, expected_version=expected_version, changes=[change]))
