"""Persist fixed local operations; delegate advisor turns to the controlled agent."""
import secrets
import time
from pydantic import ValidationError
from ..context.builder import build_context
from ..core.errors import ApiError
from ..observability.telemetry import Span, record
from .execution import current_execution
from .steps.local import execute


def data_mode(kind, arguments):
    if kind=='inventory_query':
        return 'authorized_snapshot' if arguments.get('mode')=='current_sample' else 'historical_demo'
    if kind=='comparison':
        return 'historical_demo'
    return 'local_warehouse'


def observe_operation(request, session, kind, body, callback):
    """Instrument existing trusted UI operations without changing their error semantics."""
    from ..tasks.contracts import CreateTask
    repository, store, settings = request.app.state.private,request.app.state.sessions,request.app.state.settings
    if not session.project_id:
        return callback()
    task = repository.create_task(session.owner_id,session.project_id,CreateTask(kind=kind,
        goal={'market_overview':'Review market evidence','inventory_query':'Explore candidate samples','comparison':'Compare selected candidates'}[kind],
        state_version=session.document.version,idempotency_key=secrets.token_hex(16),arguments=body.model_dump(mode='json')))
    request.state.task_id = task['id']
    repository.transition(session.owner_id,task['id'],'pending','running')
    run_id,start = secrets.token_hex(16),time.perf_counter()
    request.state.application_run_id = run_id
    token = current_execution.set({'task_id':task['id'],'run_id':run_id})
    try:
        result = callback()
        store.persist(session)
    except Exception as exc:
        code = exc.code if isinstance(exc,ApiError) else 'invalid_arguments' if isinstance(exc,(ValueError,ValidationError)) else 'execution_error'
        record(repository,settings.trace_dir,session.owner_id,Span(run_id=run_id,task_id=task['id'],project_id=session.project_id,
            parent_span_id=getattr(request.state,'api_span_id',None),data_mode=data_mode(kind,task['arguments']),
            kind='task',operation=kind,status='error',error_code=code,elapsed_ms=(time.perf_counter()-start)*1000))
        repository.transition(session.owner_id,task['id'],'running','failed',error_code=code)
        raise
    else:
        record(repository,settings.trace_dir,session.owner_id,Span(run_id=run_id,task_id=task['id'],project_id=session.project_id,
            parent_span_id=getattr(request.state,'api_span_id',None),data_mode=data_mode(kind,task['arguments']),
            kind='task',operation=kind,status='success',elapsed_ms=(time.perf_counter()-start)*1000))
        repository.transition(session.owner_id,task['id'],'running','completed',result=result.model_dump(mode='json'))
        return result
    finally:
        current_execution.reset(token)


def run_task(repository, session_store, session, task, settings, *, parent_span_id=None):
    if task['kind']=='advisor_turn':
        from ..agent.loop import execute_turn
        return execute_turn(repository,session_store,session,task,settings,parent_span_id=parent_span_id)
    owner = session.owner_id
    if task['project_id'] != session.project_id:
        raise ApiError(409,'project_changed','Open the project this task belongs to first.')
    if task['status']=='completed':
        return task
    if task['status'] not in ('pending','interrupted','failed','unavailable'):
        raise ApiError(409,'task_conflict','The task cannot run in its current state.')
    product = repository.project(owner,session.project_id)
    if product['status']!='active':
        raise ApiError(409,'project_archived','Archived projects cannot run tasks.')
    build_context(repository,session,task)
    expected = task['status']
    task = repository.transition(owner,task['id'],expected,'running')
    start, run_id = time.perf_counter(),secrets.token_hex(16)
    previous = session.task_id
    session.task_id = task['id']
    token = current_execution.set({'task_id':task['id'],'run_id':run_id})
    status,error,result = 'success',None,None
    try:
        result = execute(task,session,settings).model_dump(mode='json')
        session_store.persist(session)
    except ApiError as exc:
        error = exc.code
        status = 'unavailable' if exc.status==503 else 'error'
    except ValidationError:
        error,status = 'invalid_arguments','error'
    except Exception:
        error,status = 'execution_error','error'
    finally:
        current_execution.reset(token)
        session.task_id = previous
    try:
        record(repository,settings.trace_dir,owner,Span(run_id=run_id,task_id=task['id'],project_id=session.project_id,
            parent_span_id=parent_span_id,data_mode=data_mode(task['kind'],task['arguments']),
            kind='task',operation=task['kind'],status=status,error_code=error,
            elapsed_ms=(time.perf_counter()-start)*1000))
    except Exception:
        repository.transition(owner,task['id'],'running','failed',error_code='trace_unavailable')
        raise ApiError(503,'trace_unavailable','Saving the task record failed. Reload the project state and try again.')
    return repository.transition(owner,task['id'],'running',
        'completed' if status=='success' else 'unavailable' if status=='unavailable' else 'failed',result=result,error_code=error)
