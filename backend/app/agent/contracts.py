from typing import Annotated,Literal
from pydantic import Field, JsonValue, StrictBool, StrictInt, model_validator
from ..schemas import DTO, SessionView
from ..tasks.contracts import Task
from ..tools.contracts import ToolResult, ProposalView
from ..domain.requirements.understanding import UnderstandingItem
from ..domain.requirements.state import FieldKey,Kind,Scope,Money,Destination,Layout,MoveIn,OccupancyLimit,Priority,Concession,CustomCondition,CommuteTarget,CommuteModes,AreaName,RentSplit
from ..schemas import VersionRequest


class ApproveSamples(VersionRequest):
    place_ref: str = Field(min_length=1, max_length=500)
    confirmed: StrictBool


class ChooseAdvisorDestination(ApproveSamples):
    reply_text: str | None = Field(default=None,min_length=1,max_length=300)
    purpose: Literal['school', 'work', 'other'] | None = None


class PendingChange(DTO):
    field: FieldKey
    operation: Literal['set','withdraw','skip','uncertain','explore']
    # list[AreaName]: preferred_areas ("Harlem or Washington Heights"). The field's own type is
    # validated again when the change is applied, so overlapping list shapes are harmless here.
    value: str | bool | int | float | Money | Destination | Layout | MoveIn | OccupancyLimit | CustomCondition | CommuteTarget | list[Priority] | list[Concession] | CommuteModes | Annotated[list[AreaName], Field(min_length=1, max_length=8)] | RentSplit | None
    kind: Kind
    scope: Scope | None

    def proposal_data(self):
        data=self.model_dump(mode='json')
        data['scope']=data['scope'] or {}
        return data


class StatedRequirements(DTO):
    """Changes the user states in THIS message, saved by the host before a listing search runs in
    the same turn, so the search uses them. Same items and binding rules as pending_changes."""
    start_if_ready: StrictBool = False
    changes: list[PendingChange] = Field(min_length=1, max_length=32)
    understanding: list[UnderstandingItem] = Field(min_length=1, max_length=64)


class TurnRequest(DTO):
    text: str = Field(min_length=1,max_length=4000)
    state_version: StrictInt = Field(ge=0)
    request_id: str = Field(min_length=1,max_length=94,pattern=r'^[a-zA-Z0-9_.:-]+$')
    image_ids: list[Annotated[str,Field(pattern=r'^[a-f0-9]{32}$')]] = Field(default_factory=list,max_length=4)
    listing_ids: list[Annotated[str,Field(min_length=1,max_length=200)]] = Field(default_factory=list,max_length=10)


class StopTurn(DTO):
    action: Literal['stop']
    task_id: str = Field(pattern=r'^[0-9a-f]{32}$')


class ConfirmProposal(DTO):
    state_version: StrictInt = Field(ge=0)
    proposal_ref: str = Field(min_length=1,max_length=100)
    confirmed: StrictBool
    # The user approves only these fields of the draft (from the sidebar's "to confirm" list, where a
    # newer draft may already hold another value for the other fields). None approves the whole draft.
    fields: list[str] | None = Field(default=None, min_length=1, max_length=64)


class ApproveRecommendations(VersionRequest):
    confirmed: StrictBool


class ReplyOption(DTO):
    """One distinct answer to the final question. action=start_recommendation is a host
    control: clicking it calls the approval endpoint, it is never sent as model input."""
    label: str = Field(min_length=1,max_length=60)
    reply: str = Field(min_length=1,max_length=300)
    recommended: bool
    action: Literal['reply','start_recommendation']

    @model_validator(mode='before')
    @classmethod
    def legacy_positive(cls,data):
        # Saved history from before 2026-11-24 used positive=yes/no styling.
        if isinstance(data,dict) and 'positive' in data:
            data={**data};positive=data.pop('positive')
            data.setdefault('recommended',bool(positive));data.setdefault('action','reply')
        return data


class AgentReply(DTO):
    options: list[ReplyOption] = Field(default_factory=list,max_length=4)
    # True when the user may pick several options before sending (e.g. acceptable travel modes).
    multi_select: bool = False
    disposition: Literal['answer','ask_user','partial']
    answer: str = Field(min_length=1,max_length=1500)
    evidence_refs: list[str] = Field(max_length=20)
    candidate_ids: list[str] = Field(max_length=5)
    questions: list[str] = Field(max_length=2)
    understanding: list[UnderstandingItem] = Field(default_factory=list,max_length=64)
    remaining_work: list[str] = Field(default_factory=list,max_length=8)

    @model_validator(mode='after')
    def waiting_question(self):
        if self.disposition=='ask_user' and not self.questions:
            self.questions=list(dict.fromkeys(item.question for item in self.understanding if item.status=='unresolved' and item.question))[:2]
            if not self.questions:raise ValueError('A clarification must contain a question')
        return self


class MemoryNote(DTO):
    """A stable fact the user stated in THIS message, proposed for auto-save. The host checks
    source_ref, category, sensitive data, duplicates and limits (memory/rules.py)."""
    category: Literal['language','communication_preference','stable_preference','decision']
    content: str = Field(min_length=1,max_length=300)
    source_ref: str = Field(min_length=1,max_length=200)


class SavedMemory(DTO):
    id: str
    category: str
    content: str


class ModelAnswer(AgentReply):
    # Strict provider output requires every key. The persisted HTTP view keeps a
    # default so historical tasks remain readable without replaying them.
    understanding: list[UnderstandingItem] = Field(max_length=64)
    remaining_work: list[str] = Field(max_length=8)
    pending_changes: list[PendingChange] = Field(max_length=32)
    memory_notes: list[MemoryNote] = Field(default_factory=list,max_length=3)


class AgentStep(DTO):
    tool_name: str
    status: str
    business_status: str
    result_ref: str | None
    error_code: str | None


class AgentTurnResult(DTO):
    schema_version: Literal['dwellwise.agent_turn.v1']
    reply: AgentReply
    steps: list[AgentStep]
    evidence: list[ToolResult[dict[str,JsonValue]]]
    proposals: list[ProposalView]
    saved_memories: list[SavedMemory] = Field(default_factory=list)
    warnings: list[str]
    model_calls: StrictInt
    run_id: str
    user_event_ref: str


class AdvisorEvidence(DTO):
    tool_name: str
    result_ref: str | None
    data_mode: str
    payload: dict[str,JsonValue] | None


class AdvisorReply(DTO):
    options: list[ReplyOption] = Field(default_factory=list,max_length=4)
    multi_select: bool = False
    answer: str
    questions: list[str]
    understanding: list[UnderstandingItem] = Field(default_factory=list)
    remaining_work: list[str] = Field(default_factory=list)


class AdvisorResult(DTO):
    reply: AdvisorReply
    evidence: list[AdvisorEvidence]
    proposals: list[ProposalView]
    saved_memories: list[SavedMemory] = Field(default_factory=list)
    # proposal_ref of each draft the host saved straight into the requirements at the end of the turn.
    saved_proposals: list[str] = Field(default_factory=list)


class AgentTask(DTO):
    id: str
    # advisor_turn = a reply to the user; place_watch = a background place-search retry that
    # posts its outcome to the chat. Only advisor turns block sending a new message.
    kind: Literal['advisor_turn','place_watch'] = 'advisor_turn'
    status: str
    result: AdvisorResult | None


class TurnView(DTO):
    task: AgentTask
    session: SessionView


class ImageAttachment(DTO):
    id: str
    url: str
    mime_type: str
    filename: str


class ChatMessage(DTO):
    request_id: str
    task_id: str | None = None
    role: Literal['user','assistant']
    text: str
    created_at: str
    images: list[ImageAttachment] = Field(default_factory=list)
    listing_ids: list[str] = Field(default_factory=list)


class AgentHistory(DTO):
    has_earlier: bool = False
    messages: list[ChatMessage]
    tasks: list[AgentTask]
