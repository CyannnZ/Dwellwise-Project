"""Local role selection. A location follow-up has no model-controlled actions."""
from pydantic import Field
from ..schemas import DTO
from ..workflow.advisor_intake import has_confirmed_destination, missing_search_basics, destination_needs_reconfirm
from .contracts import ModelAnswer
from .packing import strict_output_schema


def location_followup(session, arguments):
    if (session.listing_search_started or session.recommendation_turn or session.pending
            or arguments.get('image_ids') or arguments.get('listing_ids')
            or not has_confirmed_destination(session) or destination_needs_reconfirm(session)):
        return False
    return bool(missing_search_basics(session)) and arguments['text'].strip() in (
        'The location is confirmed. Please continue.', '地点已确认，请继续下一步。')


class Followup(DTO):
    answer: str = Field(min_length=1, max_length=320)


def followup_prompt(session, zh):
    instructions = ('Write one short, friendly question to ask the renter only for the missing search basics. '
                    'Budget means monthly rent and layout means preferred apartment size. Do not supply numbers, '
                    'links, estimates, facts about listings, or claims of saving or searching. '
                    + ('Write in simplified Chinese.' if zh else 'Write in English.'))
    return instructions, {'missing': missing_search_basics(session)}, strict_output_schema(Followup.model_json_schema())


def followup_answer(text):
    # No copying of model-generated actions, notes, references or changes into the agent result.
    question = Followup.model_validate_json(text).answer
    return ModelAnswer(disposition='answer', answer=question, evidence_refs=[], candidate_ids=[],
                       questions=[], understanding=[], remaining_work=[], pending_changes=[])


def confirmation_question(session, zh):
    """Only the immediate continuation of an actual UI confirmation can skip the model."""
    if not session.messages or not session.destination:
        return None
    previous = session.messages[-1]
    ref = session.destination.candidate.candidate_id
    request = previous.get('request_id', '')
    if (previous.get('role') != 'user' or not request.startswith('advisor-place:')
            or request.rsplit(':', 1)[-1] != ref):
        return None
    questions = {
        ('budget', 'layout'): ('What monthly rent and apartment size would work for you?', '你希望每月租金在什么范围？想住什么户型？'),
        ('budget',): ('What monthly rent would work for you?', '你希望每月租金在什么范围？'),
        ('layout',): ('What apartment size would you prefer?', '你希望住什么户型？'),
    }
    pair = questions.get(tuple(missing_search_basics(session)))
    if not pair:
        return None
    question = pair[int(zh)]
    return ModelAnswer(disposition='ask_user', answer=question, evidence_refs=[], candidate_ids=[],
                       questions=[question], understanding=[], remaining_work=[], pending_changes=[])
