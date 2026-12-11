"""Persistent project API contracts. Owner and authorization never come from JSON."""
from typing import Literal
from pydantic import Field, StrictInt, field_validator
from ..schemas import DTO, SessionView, QueryView, ComparisonView


class Project(DTO):
    id: str
    title: str
    status: Literal['active','archived']
    revision: int
    created_at: str
    updated_at: str
    city_id: Literal['new_york'] = 'new_york'
    city: str = 'New York'
    state: str = 'New York'
    map_point: dict[str,float] = Field(default_factory=lambda:{'x':799.43,'y':205.64})
    location_precision: Literal['city'] = 'city'


class CreateProject(DTO):
    title: str = Field(default='New home search',min_length=1,max_length=100,pattern=r'\S')
    city_id: Literal['new_york'] = 'new_york'


class EditProject(DTO):
    expected_revision: StrictInt = Field(ge=0)
    title: str | None = Field(default=None,min_length=1,max_length=100,pattern=r'\S')
    status: Literal['active','archived'] | None = None


class Workspace(DTO):
    project: Project
    session: SessionView
    query: QueryView | None = None
    selected_ids: list[str] = Field(default_factory=list)
    comparison: ComparisonView | None = None
    restoration_notice: str | None = None


class SaveSelection(DTO):
    state_version: StrictInt = Field(ge=0)
    reference: str
    selected_ids: list[str] = Field(max_length=10)


class EmailIdentity(DTO):
    email: str = Field(min_length=3,max_length=254)
    display_name: str | None = Field(default=None,max_length=80)

    @field_validator('email')
    @classmethod
    def normalize(cls,value):
        import re
        value=value.strip().casefold()
        if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',value):raise ValueError('Invalid email identifier')
        return value

    @field_validator('display_name')
    @classmethod
    def clean_name(cls,value):return value.strip() if value else None


class ProfileFields(DTO):
    full_name: str = Field(default='', max_length=100)
    gender: str = Field(default='', max_length=80)
    current_location: str = Field(default='', max_length=160)
    avatar: str | None = Field(default=None, max_length=300_000)


class UpdateProfile(ProfileFields):
    email: str = Field(min_length=3, max_length=254)

    @field_validator('email')
    @classmethod
    def normalize_email(cls, value):
        return EmailIdentity.normalize(value)

    @field_validator('avatar')
    @classmethod
    def validate_avatar(cls, value):
        if value is None:
            return None
        import base64
        from io import BytesIO
        from PIL import Image
        prefix = 'data:image/jpeg;base64,'
        if not value.startswith(prefix):
            raise ValueError('Expected a JPEG avatar')
        try:
            content = base64.b64decode(value[len(prefix):], validate=True)
            with Image.open(BytesIO(content)) as image:
                if image.format != 'JPEG' or max(image.size) > 512:
                    raise ValueError('Invalid avatar')
                image.load()
        except (OSError, Image.DecompressionBombError) as exc:
            raise ValueError('Invalid avatar') from exc
        return value


class IdentityProfile(ProfileFields):
    id: str
    email: str | None
    display_name: str
    avatar_initial: str


class IdentityView(DTO):
    mode: Literal['email_identifier','local_anonymous_device']
    login_configured: bool
    cross_device_recovery: bool
    email_verified: Literal[False] = False
    profile: IdentityProfile
