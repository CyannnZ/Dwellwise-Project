"""Requirements contract. No I/O, service calls, or implicit customer choices."""
from datetime import datetime
from typing import Annotated, Generic, Literal, TypeVar

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictFloat, model_validator

Kind = Literal['hard', 'soft', 'exploration', 'unknown']
Source = Literal['card', 'user_quote', 'system_inference']
BuiltinFieldKey = Literal[
    'destination', 'has_car', 'commute_mode', 'parking', 'occupants',
    'living_arrangement', 'rental_scope', 'layout', 'private_bathroom', 'max_bedrooms', 'max_bathrooms', 'shared_occupancy_limit', 'ideal_budget', 'budget_cap',
    'ideal_commute', 'commute_cap', 'move_in', 'lease_months', 'laundry_in_unit', 'laundry_available',
    'cats_allowed', 'dogs_allowed', 'elevator', 'air_conditioning', 'accessible',
    'priorities', 'concessions', 'exploration_selection', 'pets', 'preferred_areas', 'rent_split',
    'commute_transit','commute_walk','commute_drive','commute_bicycle',
]
CustomFieldKey = Annotated[str,Field(pattern=r'^custom:[a-z][a-z0-9_]{0,47}$')]
FieldKey = BuiltinFieldKey | CustomFieldKey
Positive = Annotated[StrictInt | StrictFloat, Field(gt=0)]
Token = Annotated[str, Field(min_length=1, max_length=96, pattern=r'^[a-zA-Z0-9_.:/-]+$')]
AreaName = Annotated[str, Field(min_length=1, max_length=80)]


class Contract(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False, validate_assignment=True)


class Destination(Contract):
    address: str = Field(min_length=1, max_length=240)
    purpose: Literal['work', 'school', 'other'] | None = None


class CustomCondition(Contract):
    label: str = Field(min_length=1,max_length=80)
    description: str = Field(min_length=1,max_length=500)


TravelMode = Literal['transit', 'walk', 'bicycle', 'drive']


def _distinct_modes(value):
    if len(set(value)) != len(value):
        raise ValueError('Each travel mode can appear once')
    return value


# One mode, 'compare' (undecided), or 2-4 modes the user accepts equally ("transit or walk is fine").
CommuteModes = Annotated[list[TravelMode], Field(min_length=2, max_length=4), AfterValidator(_distinct_modes)]
CommuteModeValue = Literal['transit', 'walk', 'bicycle', 'drive', 'compare'] | CommuteModes


def accepted_modes(value):
    """Modes a commute_mode value accepts; empty when undecided."""
    if isinstance(value, list):
        return list(value)
    return [] if value in (None, 'compare') else [value]


class CommuteTarget(Contract):
    minutes: Annotated[StrictInt | StrictFloat,Field(gt=0,le=240)]
    comparison: Literal['lt','lte'] = 'lt'


class Money(Contract):
    amount: Positive
    currency: Literal['USD', 'CAD', 'EUR', 'GBP', 'CNY']
    basis: Literal['monthly_rent', 'monthly_total']


class OccupancyLimit(Contract):
    max_people: Annotated[StrictInt, Field(ge=1,le=30)]
    count_basis: Literal['total_occupants','other_housemates']


class Layout(Contract):
    accepted: list[Literal['studio', 'one_bedroom', 'two_bedroom', 'three_plus']] = Field(default_factory=list, max_length=4)
    excluded: list[Literal['studio', 'one_bedroom', 'two_bedroom', 'three_plus']] = Field(default_factory=list, max_length=4)

    @model_validator(mode='after')
    def consistent(self):
        if not (self.accepted or self.excluded) or set(self.accepted) & set(self.excluded):
            raise ValueError('Layout must specify non-conflicting choices')
        if len(set(self.accepted)) != len(self.accepted) or len(set(self.excluded)) != len(self.excluded):
            raise ValueError('Duplicate layout choices')
        return self


class MoveIn(Contract):
    # The move-in as the user put it ("around March", "early summer 2027"), kept in their words.
    # earliest/latest are the dates it clearly covers; both stay null when it is too vague to date,
    # and then nothing is filtered by date (user decision 2026-12-01: move-in is free text).
    text: str | None = Field(default=None, min_length=1, max_length=80)
    earliest: str | None = Field(default=None, pattern=r'^\d{4}-\d{2}-\d{2}$')
    latest: str | None = Field(default=None, pattern=r'^\d{4}-\d{2}-\d{2}$')

    @model_validator(mode='after')
    def dates(self):
        from datetime import date
        if (self.earliest is None) != (self.latest is None):
            raise ValueError('Give both move-in dates or neither')
        if self.earliest is None and not (self.text or '').strip():
            raise ValueError('Say when you want to move in')
        if self.earliest is not None and date.fromisoformat(self.earliest) > date.fromisoformat(self.latest):
            raise ValueError('Move-in range is reversed')
        return self

    def describe(self):
        if self.text:
            return self.text
        return self.earliest if self.earliest == self.latest else f'{self.earliest} to {self.latest}'


class RentSplit(Contract):
    """How co-renters divide the rent between themselves. Household context, never a listing fact."""
    method: Literal['equal', 'by_room_size', 'by_income', 'fixed_shares', 'other']
    note: str | None = Field(default=None, max_length=300)


class Priority(Contract):
    higher: FieldKey
    lower: FieldKey


class Concession(Contract):
    if_field: Literal['laundry_available', 'laundry_in_unit', 'parking', 'cats_allowed', 'dogs_allowed', 'elevator', 'air_conditioning', 'accessible']
    equals: StrictBool
    relax_field: Literal['ideal_budget', 'ideal_commute']
    extra: Positive
    currency: Literal['USD', 'CAD', 'EUR', 'GBP', 'CNY'] | None = None

    @model_validator(mode='after')
    def units(self):
        if (self.relax_field == 'ideal_budget') != (self.currency is not None):
            raise ValueError('Budget concessions need currency; commute concessions are minutes')
        return self


class Scope(Contract):
    """Opaque references to a scenario; no duplicated addresses or free-text history."""
    market_ref: Token | None = None
    destination_version: StrictInt | None = Field(default=None, ge=1)
    commute_mode: Literal['transit', 'walk', 'bicycle', 'drive', 'compare'] | None = None
    scenario_ref: Token | None = None


T = TypeVar('T')


class RequirementState(Contract, Generic[T]):
    value: T | None = None
    kind: Kind = 'unknown'
    source: Source | None = None
    confirmed: StrictBool = False
    status: Literal['unset', 'active', 'skipped', 'uncertain', 'withdrawn'] = 'unset'
    evidence_ref: Token | None = None
    scope: Scope = Field(default_factory=Scope)
    updated_at: datetime | None = None
    version: StrictInt = Field(default=0, ge=0)

    @model_validator(mode='after')
    def coherent(self):
        if self.status == 'active':
            if self.value is None or self.kind == 'unknown' or self.source is None:
                raise ValueError('Active requirements need value, kind and source')
        elif self.value is not None or self.kind != 'unknown' or self.confirmed:
            raise ValueError('Inactive requirements cannot carry a choice')
        if self.kind == 'hard' and (not self.confirmed or self.source == 'system_inference'):
            raise ValueError('Hard requirements require explicit user confirmation')
        if self.source == 'system_inference' and self.confirmed:
            raise ValueError('System inferences cannot be user-confirmed')
        if self.updated_at is not None and self.updated_at.utcoffset() is None:
            raise ValueError('Timestamp must include timezone')
        if self.version == 0 and (self.status != 'unset' or self.updated_at is not None or self.source is not None):
            raise ValueError('Unversioned requirements must be unset')
        if self.version > 0 and (self.updated_at is None or self.source is None):
            raise ValueError('Changes require time and source')
        return self


class Requirements(Contract):
    model_config=ConfigDict(extra='allow',allow_inf_nan=False,validate_assignment=True)
    __pydantic_extra__: dict[str,RequirementState[CustomCondition]] = Field(init=False)
    pets: RequirementState[StrictBool] = Field(default_factory=RequirementState[StrictBool])
    commute_transit: RequirementState[CommuteTarget] = Field(default_factory=RequirementState[CommuteTarget])
    commute_walk: RequirementState[CommuteTarget] = Field(default_factory=RequirementState[CommuteTarget])
    commute_drive: RequirementState[CommuteTarget] = Field(default_factory=RequirementState[CommuteTarget])
    commute_bicycle: RequirementState[CommuteTarget] = Field(default_factory=RequirementState[CommuteTarget])
    destination: RequirementState[Destination] = Field(default_factory=RequirementState[Destination])
    has_car: RequirementState[Literal['yes', 'no']] = Field(default_factory=RequirementState[Literal['yes', 'no']])
    commute_mode: RequirementState[CommuteModeValue] = Field(default_factory=RequirementState[CommuteModeValue])
    parking: RequirementState[StrictBool] = Field(default_factory=RequirementState[StrictBool])
    occupants: RequirementState[Annotated[StrictInt, Field(ge=1, le=30)]] = Field(default_factory=RequirementState)
    living_arrangement: RequirementState[Literal['alone', 'partner', 'family', 'roommates']] = Field(default_factory=RequirementState)
    rental_scope: RequirementState[Literal['whole_unit', 'shared', 'either']] = Field(default_factory=RequirementState)
    layout: RequirementState[Layout] = Field(default_factory=RequirementState[Layout])
    private_bathroom: RequirementState[StrictBool] = Field(default_factory=RequirementState[StrictBool])
    max_bedrooms: RequirementState[Annotated[StrictInt,Field(ge=0,le=30)]] = Field(default_factory=RequirementState)
    max_bathrooms: RequirementState[Annotated[Positive,Field(le=30)]] = Field(default_factory=RequirementState)
    shared_occupancy_limit: RequirementState[OccupancyLimit] = Field(default_factory=RequirementState[OccupancyLimit])
    ideal_budget: RequirementState[Money] = Field(default_factory=RequirementState[Money])
    budget_cap: RequirementState[Money] = Field(default_factory=RequirementState[Money])
    ideal_commute: RequirementState[Positive] = Field(default_factory=RequirementState)
    commute_cap: RequirementState[Positive] = Field(default_factory=RequirementState)
    move_in: RequirementState[MoveIn] = Field(default_factory=RequirementState[MoveIn])
    lease_months: RequirementState[Annotated[StrictInt, Field(ge=1, le=120)]] = Field(default_factory=RequirementState)
    laundry_in_unit: RequirementState[StrictBool] = Field(default_factory=RequirementState[StrictBool])
    laundry_available: RequirementState[StrictBool] = Field(default_factory=RequirementState[StrictBool])
    cats_allowed: RequirementState[StrictBool] = Field(default_factory=RequirementState[StrictBool])
    dogs_allowed: RequirementState[StrictBool] = Field(default_factory=RequirementState[StrictBool])
    elevator: RequirementState[StrictBool] = Field(default_factory=RequirementState[StrictBool])
    air_conditioning: RequirementState[StrictBool] = Field(default_factory=RequirementState[StrictBool])
    accessible: RequirementState[StrictBool] = Field(default_factory=RequirementState[StrictBool])
    priorities: RequirementState[Annotated[list[Priority], Field(min_length=1, max_length=32)]] = Field(default_factory=RequirementState)
    concessions: RequirementState[Annotated[list[Concession], Field(min_length=1, max_length=32)]] = Field(default_factory=RequirementState)
    exploration_selection: RequirementState[Token] = Field(default_factory=RequirementState)
    # Areas the user wants to look in, in their order ("LIC first", "Harlem or Washington Heights").
    # Steers where the listing search looks; not a per-listing check (2026-11-27).
    preferred_areas: RequirementState[Annotated[list[AreaName], Field(min_length=1, max_length=8)]] = Field(default_factory=RequirementState)
    # Co-renters' split rule (AGENTS.md: split rules are handled apart from budgets). Context only:
    # no listing can meet or fail it (2026-11-27: a "must" split rule made every lead "needs checking").
    rent_split: RequirementState[RentSplit] = Field(default_factory=RequirementState[RentSplit])

    @model_validator(mode='after')
    def cross_field(self):
        import re
        extra=self.__pydantic_extra__ or {}
        if len(extra)>32 or any(not re.fullmatch(r'custom:[a-z][a-z0-9_]{0,47}',key) for key in extra):
            raise ValueError('Additional conditions require a custom: identifier; at most 32')
        for name in ('ideal_budget', 'ideal_commute', 'priorities', 'concessions'):
            if getattr(self, name).kind == 'hard':
                raise ValueError(f'{name} is a preference, not a hard limit')
        for name in ('budget_cap', 'commute_cap'):
            slot = getattr(self, name)
            if slot.status == 'active' and slot.kind != 'hard':
                raise ValueError(f'{name} must be an explicit confirmed hard limit')
        if self.exploration_selection.status == 'active' and self.exploration_selection.kind != 'exploration':
            raise ValueError('Selecting an exploration does not accept its conditions')
        a, b = self.ideal_budget, self.budget_cap
        if a.status == b.status == 'active' and a.scope == b.scope:
            if (a.value.currency, a.value.basis) != (b.value.currency, b.value.basis):
                raise ValueError('Clarify budget currency/basis before comparing target and cap')
            if a.value.amount > b.value.amount:
                raise ValueError('Ideal budget exceeds the confirmed budget cap')
        a, b = self.ideal_commute, self.commute_cap
        if a.status == b.status == 'active' and a.scope == b.scope and a.value > b.value:
            raise ValueError('Ideal commute exceeds the confirmed commute cap')
        edges = {}
        for item in self.priorities.value or []:
            if item.higher in ('priorities', 'concessions', 'exploration_selection') or item.lower in ('priorities', 'concessions', 'exploration_selection'):
                raise ValueError('Priority endpoints must be ordinary requirements')
            edges.setdefault(item.higher, set()).add(item.lower)
        def visit(node, path):
            if node in path:
                raise ValueError('Priority relations contain a cycle')
            for child in edges.get(node, ()):
                visit(child, path | {node})
        for node in edges:
            visit(node, set())
        return self


class ChangeEvent(Contract):
    version: StrictInt
    request_id: Token
    updated_at: datetime
    fields: list[FieldKey]
    operations: list[Literal['set', 'withdraw', 'skip', 'uncertain', 'explore']]
    # Do not duplicate old addresses, raw messages, names, emails or phone numbers.


class RequirementDocument(Contract):
    schema_version: Literal['dwellwise.requirements.v1'] = 'dwellwise.requirements.v1'
    version: StrictInt = Field(default=0, ge=0)
    requirements: Requirements = Field(default_factory=Requirements)
    history: list[ChangeEvent] = Field(default_factory=list)
    receipts: dict[Token, str] = Field(default_factory=dict)
