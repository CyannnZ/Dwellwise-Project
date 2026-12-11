"""Host checks for starting the rental advisor’s first listing search."""
from ..domain.market.page_bridge import destination_is_current


OPTIONAL_CARDS = ('living_arrangement', 'rental_scope', 'commute_mode', 'ideal_commute', 'has_car', 'parking')
SAMPLE_TOOLS = {'query_candidate_inventory', 'get_candidate_page', 'request_recommendations', 'compare_candidates'}
# The first start is remembered per project. Map-centred tools also require a current point.
LISTING_TOOLS = SAMPLE_TOOLS | {'search_listing_pages'}


def intake_step(session):
    doc = session.document
    if not has_confirmed_destination(session):
        return 'destination'
    for field in OPTIONAL_CARDS:
        slot = getattr(doc.requirements, field)
        if field == 'ideal_commute' and doc.requirements.commute_cap.confirmed:
            continue
        if slot.status == 'unset' or (slot.status == 'active' and not slot.confirmed):
            return field
    return 'clarify' if session.pending else 'review'


def has_confirmed_destination(session):
    slot = session.document.requirements.destination
    return bool(slot.status == 'active' and slot.confirmed and slot.value and slot.kind in ('soft', 'hard'))


def missing_search_basics(session):
    """Only a first, unsolicited search needs both a price and a housing type.
    A skipped question is a choice. Being unsure or withdrawing an answer isn't.
    A room seeker need not decide the layout or the entire household's rent.
    """
    req = session.document.requirements

    def answered(slot):
        return slot.status == 'skipped' or (slot.status == 'active' and slot.confirmed)

    room = req.rental_scope.confirmed and req.rental_scope.value == 'shared'
    personal = (req.__pydantic_extra__ or {}).get('custom:personal_monthly_cap')
    missing = []
    if not (answered(req.ideal_budget) or answered(req.budget_cap)
            or (room and personal is not None and answered(personal))):
        missing.append('budget')
    if not (room or answered(req.layout)):
        missing.append('layout')
    return missing


def recommendation_ready(session):
    """Explicit searches bypass this check. Other preferences remain optional."""
    if not has_confirmed_destination(session) or session.pending or missing_search_basics(session):
        return False
    requirements = session.document.requirements
    slots = [getattr(requirements, name) for name in type(requirements).model_fields]
    slots += list((requirements.__pydantic_extra__ or {}).values())
    return not any(getattr(slot, 'status', None) == 'active' and not getattr(slot, 'confirmed', True) for slot in slots)


def destination_needs_reconfirm(session):
    """The saved address lacks a current map point for coordinate-dependent operations."""
    slot = session.document.requirements.destination
    return slot.status == 'active' and not destination_is_current(session.destination, session.document)


def saved_destination_ref(session):
    slot = session.document.requirements.destination
    if slot.confirmed and slot.value and destination_needs_reconfirm(session):
        return f'saved_destination:{slot.version}'
    return None


def samples_approved(session):
    """The user started the search (button or explicit words). Readiness is not required: a
    click may override it; listing checks still use only confirmed conditions."""
    return session.listing_search_started
