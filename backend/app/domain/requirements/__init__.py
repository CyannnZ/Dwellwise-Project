"""Requirements public API. Importing this package does not open files or services."""
from .state import RequirementDocument, Requirements
from .updates import Change, UpdateRequest, UpdateResult, apply_updates
from .cards import condition_cards, submit_card
from .parsing import parse_message, submit_message
from .actions import ACTION_ADAPTER, dispatch_action


def contract_schema():
    """Schema bundle; validate each schema separately, not the wrapper object."""
    return {
        'schema_version':'dwellwise.requirements.v1',
        'state':{'$schema':'https://json-schema.org/draft/2020-12/schema', **RequirementDocument.model_json_schema()},
        'updates':{'$schema':'https://json-schema.org/draft/2020-12/schema', **UpdateRequest.model_json_schema()},
        'agent_actions':{'$schema':'https://json-schema.org/draft/2020-12/schema', **ACTION_ADAPTER.json_schema()},
        'cards':[card.model_dump(mode='json') for card in condition_cards()],
    }
