"""Only explicitly authored user memories; skills and inferred behavior are forbidden."""
from datetime import datetime, timezone
from typing import Literal
from pydantic import AwareDatetime, Field, StrictBool, StrictInt, model_validator
from ..schemas import DTO


Category = Literal['language','communication_preference','stable_preference','decision','discussion_summary']


class CreateMemory(DTO):
    scope: Literal['project','user']
    project_id: str | None = None
    category: Category
    content: str = Field(min_length=1,max_length=2000)
    confirmed: StrictBool
    expires_at: AwareDatetime | None = None

    @model_validator(mode='after')
    def explicit_scope(self):
        if not self.confirmed or (self.scope=='project') != bool(self.project_id):
            raise ValueError('Explicit confirmation and correct project scope required')
        if self.scope=='user' and self.category in ('decision','discussion_summary'):
            raise ValueError('Decisions and conversation summaries stay within their project')
        if self.expires_at:
            self.expires_at = self.expires_at.astimezone(timezone.utc)
            if self.expires_at <= datetime.now(timezone.utc):
                raise ValueError('Memory expiration must be in the future')
        return self


class EditMemory(DTO):
    expected_revision: StrictInt = Field(ge=0)
    content: str = Field(min_length=1,max_length=2000)
    confirmed: StrictBool

    @model_validator(mode='after')
    def confirmation(self):
        if not self.confirmed:
            raise ValueError('Confirmation required')
        return self


class Memory(DTO):
    id: str
    project_id: str | None
    scope: Literal['project','user']
    category: Category
    content: str
    # explicit_user: typed/saved by the user; user_statement: auto-saved from the user's own words (see rules.py).
    source: Literal['explicit_user','user_statement']
    revision: int
    expires_at: str | None
    created_at: str
    updated_at: str
