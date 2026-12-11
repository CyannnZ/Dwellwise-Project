"""Owner-scoped projects and explicit memories; no generic model execution endpoint."""
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from ..core.errors import ApiError
from ..sessions.dependencies import owner_for, ensure_owner, session_for, COOKIE, IDENTITY_COOKIE
from ..projects.contracts import Project, CreateProject, EditProject, Workspace, SaveSelection, EmailIdentity, IdentityView, UpdateProfile
from ..projects.service import activate, restore
from ..memory.contracts import Memory, CreateMemory, EditMemory
from ..services import product
from .tasks import public

router = APIRouter(prefix='/api/v1')


def identity_view(profile):
    registered=bool(profile['email'])
    return {'mode':'email_identifier' if registered else 'local_anonymous_device','login_configured':registered,
            'cross_device_recovery':registered,'email_verified':False,'profile':profile}


@router.get('/identity',response_model=IdentityView)
def identity(request: Request):
    return identity_view(request.app.state.private.profile(owner_for(request)))


@router.post('/identity',response_model=IdentityView)
def sign_in(body:EmailIdentity,request:Request,response:Response):
    repository=request.app.state.private
    previous=repository.identity(request.cookies.get(IDENTITY_COOKIE))
    credential,profile=repository.email_identity(body.email,body.display_name,previous)
    request.app.state.sessions.delete(request.cookies.get(COOKIE))
    repository.revoke_identity_session(request.cookies.get(IDENTITY_COOKIE))
    response.delete_cookie(COOKIE,path='/')
    response.set_cookie(IDENTITY_COOKIE,credential,httponly=True,samesite='strict',secure=request.url.scheme=='https',max_age=180*86400,path='/')
    return identity_view(profile)


@router.put('/identity/profile', response_model=IdentityView)
def update_profile(body: UpdateProfile, request: Request):
    profile = request.app.state.private.update_profile(owner_for(request), body)
    return identity_view(profile)


@router.delete('/identity')
def sign_out(request:Request,response:Response):
    request.app.state.private.revoke_identity_session(request.cookies.get(IDENTITY_COOKIE))
    request.app.state.sessions.delete(request.cookies.get(COOKIE))
    response.delete_cookie(COOKIE,path='/');response.delete_cookie(IDENTITY_COOKIE,path='/')
    return {'status':'signed_out'}


@router.get('/projects',response_model=list[Project])
def projects(request: Request):
    return request.app.state.private.projects(owner_for(request))


@router.post('/projects',response_model=Workspace)
def create_project(body: CreateProject, request: Request, response: Response):
    owner = ensure_owner(request,response)
    store = request.app.state.sessions
    # A fresh document; user-wide memory does not silently set new hard conditions.
    temporary_token, fresh = store.create()
    try:
        project = request.app.state.private.create_project(owner,body.title,store.payload(fresh))
    finally:
        store.delete(temporary_token)
    return activate(request,response,owner,project)


@router.get('/projects/{project_id}',response_model=Project)
def project(project_id: str, request: Request):
    return request.app.state.private.project(owner_for(request),project_id)


@router.patch('/projects/{project_id}',response_model=Project)
def edit_project(project_id: str, body: EditProject, request: Request):
    repository, owner = request.app.state.private, owner_for(request)
    with request.app.state.sessions.project_lock(project_id):
        project = repository.project(owner,project_id,payload=True)
        saved = repository.save_project(owner,project_id,body.expected_revision,project['payload'],title=body.title,status=body.status)
        saved.pop('payload',None)
        return saved


@router.delete('/projects/{project_id}')
def delete_project(project_id: str, request: Request):
    owner = owner_for(request)
    with request.app.state.sessions.project_lock(project_id):
        request.app.state.private.delete_project(owner,project_id)
    return {'status':'deleted'}


@router.post('/projects/{project_id}/activate',response_model=Workspace)
def open_project(project_id: str, request: Request, response: Response):
    owner = owner_for(request)
    with request.app.state.sessions.project_lock(project_id):
        return activate(request,response,owner,request.app.state.private.project(owner,project_id,payload=True))


@router.get('/projects/{project_id}/requirements')
def project_requirements(project_id: str, request: Request):
    project = request.app.state.private.project(owner_for(request),project_id,payload=True)
    return {'document':project['payload']['document'],'pending_issues':project['payload'].get('pending',[])}


@router.get('/projects/{project_id}/export')
def export_project(project_id: str, request: Request):
    owner, repository = owner_for(request),request.app.state.private
    with request.app.state.sessions.project_lock(project_id):
        project,memories,tasks = repository.export_project(owner,project_id)
        payload = project.pop('payload')
        payload.pop('destination_place_id', None)
        value = {'schema_version':'dwellwise.project_export.v1','project':project,'state':payload,
                 'memories':[memory_view(row) for row in memories],
                 'tasks':[public(row) for row in tasks],
                 'notice':'Candidates and task results are timestamped saved records; they do not prove a unit is still available at export time.'}
        return JSONResponse(value,headers={'Content-Disposition':f'attachment; filename="dwellwise-{project_id}.json"'})


@router.get('/projects/{project_id}/workspace',response_model=Workspace)
def workspace(project_id: str, request: Request, session=Depends(session_for,scope='function')):
    if session.project_id != project_id:
        raise ApiError(409,'project_changed','Open this project first.')
    return restore(request,session)


@router.put('/projects/{project_id}/selection')
def selection(project_id: str, body: SaveSelection, request: Request, session=Depends(session_for,scope='function')):
    if session.project_id != project_id:
        raise ApiError(409,'project_changed','The current project has changed.')
    result = product.get_result(session,body.reference,body.state_version)
    ranked = product.get_recommendation(session,result)
    if len(set(body.selected_ids)) != len(body.selected_ids) or any(item not in (ranked.eligible_ids if ranked else []) for item in body.selected_ids):
        raise ApiError(422,'selection_invalid','Only distinct, currently verified candidates can be saved.')
    session.selected_ids = list(body.selected_ids)
    session.comparison = None
    return {'selected_ids':session.selected_ids}


def memory_view(row):
    return {key:row[key] for key in Memory.model_fields}


@router.get('/memories',response_model=list[Memory])
def memories(request: Request, project_id: str | None = None):
    return [memory_view(row) for row in request.app.state.private.memories(owner_for(request),project_id)]


@router.post('/memories',response_model=Memory)
def create_memory(body: CreateMemory, request: Request):
    return memory_view(request.app.state.private.put_memory(owner_for(request),body))


@router.patch('/memories/{memory_id}',response_model=Memory)
def edit_memory(memory_id: str, body: EditMemory, request: Request):
    return memory_view(request.app.state.private.change_memory(owner_for(request),memory_id,body.expected_revision,body.content))


@router.delete('/memories/{memory_id}')
def delete_memory(memory_id: str, request: Request, expected_revision: int):
    request.app.state.private.change_memory(owner_for(request),memory_id,expected_revision,delete=True)
    return {'status':'deleted'}
