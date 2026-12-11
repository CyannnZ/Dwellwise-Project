from typing import Literal
from pydantic import Field, StrictBool, StrictInt, model_validator
from ..schemas import DTO, VersionRequest


class CreateTask(DTO):
    kind: Literal['market_overview','inventory_query','comparison','listing_search','advisor_turn','place_watch']
    goal: str = Field(default='',max_length=500)
    state_version: StrictInt = Field(ge=0)
    idempotency_key: str = Field(min_length=1,max_length=100,pattern=r'^[a-zA-Z0-9_.:-]+$')
    arguments: dict = Field(default_factory=dict,max_length=32)

    @model_validator(mode='after')
    def advisor_arguments(self):
        if self.kind=='advisor_turn':
            from ..agent.contracts import TurnRequest
            if not set(self.arguments)<={'text','image_ids','listing_ids'}:
                raise ValueError('Unsupported advisor argument')
            TurnRequest(**self.arguments,state_version=self.state_version,request_id='host-task')
        if self.kind=='place_watch' and not set(self.arguments)<={'search','language','query','purpose','address_checked','zh'}:
            raise ValueError('Unsupported place watch argument')
        return self


class Task(DTO):
    id: str
    project_id: str
    kind: str
    goal: str
    state_version: int
    status: Literal['pending','running','completed','failed','interrupted','unavailable','cancelled']
    arguments: dict
    result: dict | None
    error_code: str | None
    evaluation: dict | None
    created_at: str
    updated_at: str
    result_is_snapshot: Literal[True] = True


class Evaluation(DTO):
    passed: StrictBool
    note: str = Field(default='',max_length=1000)
