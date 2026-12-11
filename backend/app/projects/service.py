"""Restore project facts, not expired runtime references or external provider calls."""
from ..schemas import ListingRequest, CompareRequest
from ..services import product
from ..core.errors import ApiError
from .contracts import Workspace


def activate(request, response, owner, project):
    from ..sessions.dependencies import COOKIE, set_session_cookie
    store = request.app.state.sessions
    store.delete(request.cookies.get(COOKIE))
    token, session = store.create()
    store.attach(session,owner,project)
    store.repository.set_active_project(owner,project['id'])
    set_session_cookie(request,response,token)
    request.state.session = session
    return restore(request,session,project)


def restore(request, session, project=None):
    store, settings = request.app.state.sessions, request.app.state.settings
    with store.project_lock(session.project_id),session.lock:
        project = store.refresh(session) or project
        query, comparison, notice = None,None,None
        selected = list(session.selected_ids)
        old = session.last_query
        if old:
            if old.get('mode')=='historical_demo' and old.get('center_kind')=='statistical':
                saved_comparison = session.comparison
                try:
                    query = product.query_inventory(session,ListingRequest.model_validate(old),settings)
                    allowed = set(query.recommendation.eligible_ids) if query.recommendation else set()
                    selected = [identifier for identifier in selected if identifier in allowed]
                    session.selected_ids = selected
                    if 2<=len(selected)<=5:
                        comparison = product.compare(session,CompareRequest(state_version=session.document.version,
                                                       reference=query.reference,listing_ids=selected))
                    notice = 'Historical samples were rechecked against the current requirements and given new references; a historical ad does not mean the unit is available now.'
                except (OSError, ValueError, ApiError):
                    query = comparison = None
                    session.last_query,session.selected_ids,session.comparison = old,selected,saved_comparison
                    notice = 'Requirements restored. The original candidates cannot be verified against current data right now; the saved records are kept. Regenerate candidates later.'
            else:
                notice = 'The original query settings were kept. The destination, licensed snapshot and dynamic facts need rechecking; no external service was called automatically.'
        store.persist(session)
        project = store.repository.project(session.owner_id,session.project_id)
        return Workspace(project=project,session=product.session_view(session,settings),query=query,
                         selected_ids=selected if query else [],comparison=comparison,restoration_notice=notice)
