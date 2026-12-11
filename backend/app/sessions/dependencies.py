"""Local anonymous credentials; replace identity resolution when hosted auth is added."""
from fastapi import Request
from copy import deepcopy
from ..core.errors import ApiError

COOKIE = 'dwellwise_session'
IDENTITY_COOKIE = 'dwellwise_identity'


def owner_for(request: Request):
    owner = request.app.state.private.identity(request.cookies.get(IDENTITY_COOKIE))
    if not owner:
        raise ApiError(401,'identity_required','Create a local identity to continue.')
    return owner


def ensure_owner(request, response):
    owner = request.app.state.private.identity(request.cookies.get(IDENTITY_COOKIE))
    if not owner:
        credential, owner = request.app.state.private.create_identity()
        response.set_cookie(IDENTITY_COOKIE,credential,httponly=True,samesite='strict',
                            secure=request.url.scheme=='https',max_age=180*86400,path='/')
    return owner


def set_session_cookie(request, response, token):
    response.set_cookie(COOKIE,token,httponly=True,samesite='strict',secure=request.url.scheme=='https',
                        max_age=request.app.state.settings.session_ttl_seconds,path='/')


def session_identity(request: Request):
    store = request.app.state.sessions
    session = store.get(request.cookies.get(COOKIE))
    if session.owner_id and session.owner_id != owner_for(request):
        raise ApiError(401,'session_identity_mismatch','This session does not belong to the local identity.')
    expected_project = request.headers.get('x-dwellwise-project')
    if expected_project and session.project_id != expected_project:
        raise ApiError(409,'project_changed','Another tab switched projects. Reopen the current project to continue.')
    return store,session


def session_for(request: Request):
    store,session=session_identity(request)
    with store.request_lock(session.project_id or session.task_id):
        project = store.refresh(session)
        if project and project['status']=='archived' and request.method not in ('GET','HEAD'):
            raise ApiError(409,'project_archived','This project is archived. Reopen it first.')
        request.state.session = session
        before = deepcopy(store.payload(session))
        try:
            yield session
            store.persist(session)
        except Exception:
            if session.project_id and store.repository and store.payload(session) != before:
                store.hydrate(session,store.repository.project(session.owner_id,session.project_id,payload=True))
            raise
