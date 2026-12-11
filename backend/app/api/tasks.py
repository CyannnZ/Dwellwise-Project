from fastapi import APIRouter, Depends, Request
from ..tasks.contracts import CreateTask, Task, Evaluation
from ..sessions.dependencies import owner_for, session_for
from ..core.errors import ApiError
from ..context.builder import build_context
from ..workflow.orchestrator import run_task
from ..observability.telemetry import metrics
from ..core.admin_access import require_admin
from ..agent.public import advisor_task

router = APIRouter(prefix='/api/v1')


def public(task):
    fields = {key:value for key,value in task.items() if key in Task.model_fields}
    fields.update(error_code=None,evaluation=None)
    if task['kind'] == 'advisor_turn':
        fields.update(arguments={}, result=advisor_task(task)['result'])
    elif task['kind'] == 'place_watch' and task.get('result'):
        fields['result'] = advisor_task(task)['result']
    return Task.model_validate(fields).model_dump(mode='json')


@router.post('/projects/{project_id}/tasks',response_model=Task)
def create_task(project_id: str, body: CreateTask, request: Request):
    owner = owner_for(request)
    project = request.app.state.private.project(owner,project_id,payload=True)
    if project['status']!='active' or project['payload']['document']['version'] != body.state_version:
        raise ApiError(409,'version_conflict','The project status or requirements version has changed.')
    return public(request.app.state.private.create_task(owner,project_id,body))


@router.get('/projects/{project_id}/tasks',response_model=list[Task])
def tasks(project_id: str, request: Request):
    return [public(row) for row in request.app.state.private.tasks(owner_for(request),project_id)]


@router.get('/tasks/{task_id}',response_model=Task)
def task(task_id: str, request: Request):
    return public(request.app.state.private.task(owner_for(request),task_id))


@router.post('/tasks/{task_id}/run',response_model=Task)
@router.post('/tasks/{task_id}/resume',response_model=Task)
def run(task_id: str, request: Request, session=Depends(session_for,scope='function')):
    owner = owner_for(request)
    task = request.app.state.private.task(owner,task_id)
    result = run_task(request.app.state.private,request.app.state.sessions,session,task,request.app.state.settings,
                      parent_span_id=getattr(request.state,'api_span_id',None))
    request.state.task_id = task_id
    if task['kind']=='advisor_turn':
        request.state.model_calls=(result.get('result') or {}).get('model_calls',0) if task['status']=='pending' else 0
        request.state.application_run_id=(result.get('result') or {}).get('run_id')
    return public(result)


@router.post('/tasks/{task_id}/cancel',response_model=Task)
def cancel(task_id: str, request: Request):
    repository, owner = request.app.state.private, owner_for(request)
    task = repository.task(owner,task_id)
    project=request.headers.get('x-dwellwise-project')
    if project and project!=task['project_id']:
        raise ApiError(409,'project_changed','Open the matching project.')
    if task['status']=='cancelled':
        return public(task)
    if task['status'] in ('running','completed','cancelled'):
        raise ApiError(409,'task_conflict','This task cannot be cancelled in its current state.')
    return public(repository.transition(owner,task_id,task['status'],'cancelled'))


@router.get('/tasks/{task_id}/context')
def context(task_id: str, request: Request, session=Depends(session_for,scope='function')):
    task = request.app.state.private.task(owner_for(request),task_id)
    require_admin(request)
    return build_context(request.app.state.private,session,task)


@router.post('/tasks/{task_id}/evaluation',response_model=Task)
def evaluate(task_id: str, body: Evaluation, request: Request):
    owner = owner_for(request)
    request.app.state.private.task(owner,task_id)
    require_admin(request)
    return public(request.app.state.private.evaluate_task(owner,task_id,body.passed,body.note,source='admin'))


@router.get('/projects/{project_id}/metrics')
def project_metrics(project_id: str, request: Request):
    owner = owner_for(request)
    request.app.state.private.project(owner,project_id)
    require_admin(request)
    return metrics(request.app.state.private,owner,project_id)
