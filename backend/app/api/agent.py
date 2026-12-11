"""Project-scoped dialogue and explicit proposal approval; no generic executor API."""
import hashlib
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse, RedirectResponse
from urllib.parse import urlencode
from ..agent.contracts import TurnRequest, StopTurn, ConfirmProposal, TurnView, AgentHistory
from ..agent.loop import execute_turn
from ..agent.public import advisor_task, market_cards
from ..core.errors import ApiError
from ..domain.requirements.updates import Change, UpdateRequest
from ..services import product
from ..schemas import UpdateView
from ..sessions.dependencies import session_for,session_identity,owner_for
from ..tasks.contracts import CreateTask
from ..tools.contracts import ProposalView
from ..agent.contracts import ApproveSamples, ApproveRecommendations, ChooseAdvisorDestination
from ..domain.market.page_bridge import destination_is_current
from ..schemas import CardEdit, ListingRequest, QueryView, SessionView
from ..tools.travel import live_place, bind_confirmed_destination
from ..workflow.orchestrator import observe_operation
from ..tools.context import ToolContext
from ..tools.runtime import ToolRuntime
from ..tools.contracts import MarketComparisonInput
from ..services.metadata import latest_period

router=APIRouter(prefix='/api/v1/agent')


@router.get('/rent-reference')
def rent_reference(request: Request, area: str | None = None, session=Depends(session_for,scope='function')):
    settings = request.app.state.settings
    period = latest_period(settings.database)
    if not period:
        raise ApiError(503, 'market_unavailable', 'No rent statistics are available in the main database yet.')
    scope = MarketComparisonInput(areas=[area] if area else ['Manhattan','Brooklyn'],
                                 layouts=['Studio','OneBd','TwoBd'], period=period[:7])
    runtime = ToolRuntime(ToolContext(session,settings))
    result = runtime.invoke({'tool_name':'query_market_comparison', 'expected_state_version':session.document.version,
                             'arguments':scope.model_dump()})
    return {'payload':market_cards(result.payload.model_dump(mode='json')) if result.payload else None}


@router.post('/destination', response_model=SessionView)
def choose_destination(body: ChooseAdvisorDestination, request: Request, session=Depends(session_for,scope='function')):
    product.check_version(session, body.state_version)
    place = live_place(session, body.place_ref)
    if not body.confirmed or not place or not place.precise or place.simulated:
        raise ApiError(409, 'specific_place_required', 'Choose a real building or address and confirm that it is your destination.')
    if not (40.47 <= place.point.latitude <= 40.93 and -74.27 <= place.point.longitude <= -73.68):
        raise ApiError(422, 'outside_market', 'The historical listing sample currently covers New York City only.')
    address = place._user_query if place.provider == 'Google Maps' else place.label
    if not address or len(address) > 240:
        raise ApiError(422, 'destination_name_required', 'Please confirm again with a shorter place name.')
    edit = CardEdit(request_id=f'advisor-place:{body.state_version}:{place.ref}', expected_version=body.state_version,
                    field='destination', value={'address':address,'purpose':body.purpose},
                    kind='soft', confirmed=True, explicit_change=True)
    update = product.edit_requirements(session, edit, request.app.state.settings)
    if update.status not in ('applied', 'noop', 'duplicate'):
        raise ApiError(409, 'destination_unconfirmed', 'Please review this place change first.')
    session.results.clear()
    bind_confirmed_destination(session, place)
    # A chosen destination ends any background place search still running for this project.
    request.app.state.place_watches.cancel_project(session.owner_id, session.project_id, reason='superseded')
    if body.reply_text and not any(message['request_id']==edit.request_id for message in session.messages):
        session.messages.append({'request_id':edit.request_id,'task_id':None,'role':'user',
                                 'text':body.reply_text,'created_at':datetime.now(timezone.utc).isoformat()})
    return product.session_view(session, request.app.state.settings)


@router.post('/recommendation-approval', response_model=SessionView)
def approve_recommendations(body: ApproveRecommendations, request: Request, session=Depends(session_for,scope='function')):
    """The user's own click; the model has no tool that reaches this. The click overrides the
    host's readiness (user decision 2026-11-26): the user may start searching even when the
    advisor thinks more information is needed. The search uses only confirmed conditions."""
    product.check_version(session, body.state_version)
    if not body.confirmed:
        raise ApiError(409, 'recommendation_not_confirmed', 'The listing search starts only after you click to confirm.')
    session.listing_search_started = True
    session.recommendation_turn = True
    return product.session_view(session, request.app.state.settings)


@router.post('/historical-samples', response_model=QueryView)
def approve_samples(body: ApproveSamples, request: Request, session=Depends(session_for,scope='function')):
    """Retired: users get recommendations from current web listings only (recommendation-approval).
    Historical samples remain available to the local admin debug console."""
    raise ApiError(410, 'historical_samples_retired', 'Historical samples are no longer used for recommendations. Click "Recommend" to search current listings online.')


@router.post('/stream')
def stream(body:TurnRequest|StopTurn,request:Request):
    store,session=session_identity(request)
    repository=request.app.state.private
    if isinstance(body,StopTurn):
        task=repository.task(session.owner_id,body.task_id)
        if task['project_id']!=session.project_id or task['kind'] not in ('advisor_turn','place_watch'):
            raise ApiError(404,'task_not_found','This reply is not part of the current conversation.')
        if task['status'] in ('pending','running'):
            if task['kind']=='place_watch':
                request.app.state.place_watches.cancel(session.owner_id,body.task_id)
            else:
                request.app.state.agent_runs.cancel(session.owner_id,body.task_id)
        return {'status':repository.task(session.owner_id,body.task_id)['status']}
    from .project_content import attachment_views,validate_listing_attachments
    attachment_views(repository,session.owner_id,session.project_id,body.image_ids)
    validate_listing_attachments(repository,session.owner_id,session.project_id,body.listing_ids)
    project=repository.project(session.owner_id,session.project_id)
    if project['status']!='active':raise ApiError(409,'project_archived','This project is archived. Reopen it first.')
    if request.app.state.settings.budget_enabled:
        request.app.state.budget.admit(session, body.request_id)
    task=repository.create_task(session.owner_id,session.project_id,CreateTask(kind='advisor_turn',
        goal='Rental advisor conversation',state_version=body.state_version,idempotency_key='agent:'+body.request_id,
        arguments={'text':body.text,**({'image_ids':body.image_ids} if body.image_ids else {}),**({'listing_ids':body.listing_ids} if body.listing_ids else {})}))
    request.state.session=session;request.state.task_id=task['id']
    job=request.app.state.agent_runs.start(session.owner_id,session,task,
        client=getattr(request.app.state,'agent_client',None),parent_span_id=getattr(request.state,'api_span_id',None),settings=request.app.state.settings)
    return StreamingResponse(job.frames(),media_type='text/event-stream',
        headers={'Cache-Control':'no-store','X-Accel-Buffering':'no','X-Dwellwise-Task':task['id']})


@router.post('/turn',response_model=TurnView)
def turn(body: TurnRequest,request: Request,session=Depends(session_for,scope='function')):
    repository=request.app.state.private
    from .project_content import attachment_views,validate_listing_attachments
    attachment_views(repository,session.owner_id,session.project_id,body.image_ids)
    validate_listing_attachments(repository,session.owner_id,session.project_id,body.listing_ids)
    if request.app.state.settings.budget_enabled:
        request.app.state.budget.admit(session, body.request_id)
    task=repository.create_task(session.owner_id,session.project_id,CreateTask(kind='advisor_turn',
        goal='Rental advisor conversation',state_version=body.state_version,idempotency_key='agent:'+body.request_id,
        arguments={'text':body.text,**({'image_ids':body.image_ids} if body.image_ids else {}),**({'listing_ids':body.listing_ids} if body.listing_ids else {})}))
    request.state.task_id=task['id']
    newly_executed=task['status']=='pending'
    task=execute_turn(repository,request.app.state.sessions,session,task,request.app.state.settings,
        client=getattr(request.app.state,'agent_client',None),parent_span_id=getattr(request.state,'api_span_id',None))
    request.state.model_calls=(task.get('result') or {}).get('model_calls',0) if newly_executed else 0
    request.state.application_run_id=(task.get('result') or {}).get('run_id')
    return {'task':advisor_task(task,session),'session':product.session_view(session,request.app.state.settings)}


@router.get('/tasks/{task_id}/matches/{number}', include_in_schema=False)
def open_saved_match(task_id: str, number: int, project: str, request: Request):
    # Only an explicit click opens the exact historical match. Never geocode on restore.
    task = request.app.state.private.task(owner_for(request), task_id)
    if task['project_id'] == project and task['kind'] in ('advisor_turn', 'place_watch') and number > 0:
        for packet in (task.get('result') or {}).get('evidence', []):
            if packet['tool_name'] != 'travel_find_destination':
                continue
            payload = packet.get('payload') or {}
            ids = payload.get('matched_ids', [])
            if number <= len(ids) and ids[number-1] and payload.get('matched_query'):
                params = urlencode({'api':1, 'query':payload['matched_query'], 'query_place_id':ids[number-1]})
                return RedirectResponse('https://www.google.com/maps/search/?' + params, status_code=302,
                                        headers={'Cache-Control':'private, no-store','Referrer-Policy':'no-referrer'})
    raise ApiError(404, 'match_not_found', 'This location record is unavailable.')


@router.get('/history',response_model=AgentHistory)
def history(request:Request,session=Depends(session_for,scope='function'),before:str|None=None):
    end = len(session.messages)
    if before is not None:
        end = next((i for i,m in enumerate(session.messages) if m['request_id'] == before), None)
        if end is None:
            raise ApiError(404,'message_not_found','This message is not in the current project.')
    start = max(0, end-200)
    messages = session.messages[start:end]
    tasks = request.app.state.private.chat_tasks(session.owner_id,session.project_id,messages,latest=before is None)
    return {'messages':messages, 'tasks':[advisor_task(item,session) for item in tasks], 'has_earlier':start>0}


def stale_fields(document, proposal, task):
    """A reply may carry two confirmations (a place choice and a requirement draft). Confirming
    one moves the requirements version on; the other stays valid as long as none of the fields
    it changes was edited after the reply was made (2026-11-27: a move-in date was lost this way)."""
    made=datetime.fromisoformat(str(task.get('updated_at') or task['created_at']).replace('Z','+00:00'))
    if made.tzinfo is None:
        made=made.replace(tzinfo=timezone.utc)
    requirements=document.requirements
    for change in proposal.changes:
        slot=getattr(requirements,change.field,None)
        if slot is None:
            slot=(requirements.__pydantic_extra__ or {}).get(change.field)
        if slot is not None and slot.updated_at is not None and slot.updated_at>made:
            raise ApiError(409,'version_conflict','The requirements changed. Reload the requirements and candidates.')


@router.post('/tasks/{task_id}/confirm',response_model=UpdateView)
def confirm(task_id:str,body:ConfirmProposal,request:Request,session=Depends(session_for,scope='function')):
    task=request.app.state.private.task(session.owner_id,task_id)
    if task['project_id'] != session.project_id or task['kind']!='advisor_turn' or not task['result']:
        raise ApiError(409,'proposal_expired','Open the project this proposal belongs to and reload it.')
    if not body.confirmed:
        raise ApiError(422,'approval_required','The user must confirm this proposal.')
    raw=next((item for item in task['result']['proposals'] if item['proposal_ref']==body.proposal_ref),None)
    if raw is None:
        raise ApiError(404,'proposal_not_found','Proposal not found.')
    proposal=ProposalView.model_validate(raw)
    selected=None
    if body.fields is not None:
        selected=set(body.fields)
        if not selected<= {change.field for change in proposal.changes}:
            raise ApiError(422,'proposal_field_unknown','Only fields from this draft can be confirmed.')
        if selected!={change.field for change in proposal.changes}:
            # A narrower approval of the same draft: its own receipt, and only these changes.
            proposal=proposal.model_copy(update={'changes':[change for change in proposal.changes if change.field in selected]})
        else:
            selected=None
    scope='' if selected is None else ':'+','.join(sorted(selected))
    receipt='agent-confirm:'+hashlib.sha256((task_id+':'+proposal.proposal_ref+scope).encode()).hexdigest()
    if receipt not in session.document.receipts:
        if not proposal.understanding:
            raise ApiError(409,'proposal_needs_refresh','This is an outdated draft. Send a new message to review the requirements again.')
        product.check_version(session,body.state_version)
        if proposal.state_version!=session.document.version:
            stale_fields(session.document,proposal,task)
    changes=[Change(**item.model_dump(mode='json'),source='user_quote',
        confirmed=item.operation in ('set','explore'),explicit_change=True,evidence_ref=proposal.user_event_ref)
        for item in proposal.changes]
    # Rebased onto the current version only after stale_fields found none of its fields edited since.
    expected=proposal.state_version if receipt in session.document.receipts else session.document.version
    approved=UpdateRequest(request_id=receipt,expected_version=expected,changes=changes)
    result=product.apply_approved_requirements(session,approved,request.app.state.settings)
    # A sidebar confirmation of some fields is not a chat reply; the sidebar itself shows the result.
    if selected is None and result.status in ('applied','noop','duplicate') and not any(message['request_id']==receipt for message in session.messages):
        from ..repositories.private_store import now
        from ..agent.progress import is_chinese
        # Same language as the user's message in the turn that proposed these changes.
        zh=is_chinese((task.get('arguments') or {}).get('text',''))
        session.messages.extend([
            {'request_id':receipt,'task_id':None,'role':'user','text':'是的，按这些条件记下来。' if zh else 'Yes, note these down.','created_at':now()},
            {'request_id':receipt+':reply','task_id':None,'role':'assistant','text':'好的，已更新需求。' if zh else 'Done, your requirements are updated.','created_at':now()}])
    return result
