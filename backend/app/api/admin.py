"""Authenticated console endpoints for this loopback-only deployment."""
import json
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field, StrictBool

from .routes import metadata
from .travel import run as travel_workflow
from ..core.admin_access import ADMIN_COOKIE, SESSION_SECONDS, require_admin, require_local
from ..core.errors import ApiError
from ..domain.market.travel_contracts import NearbySearch, PlaceConfirmation, PlaceSearch, TravelSearch
from ..observability.telemetry import metrics, overview
from ..schemas import CompareRequest, DTO, ListingRequest, MarketRequest
from ..services import product
from ..tasks.contracts import Evaluation


router = APIRouter(prefix='/api/v1/admin', tags=['admin'])
console = APIRouter(dependencies=[Depends(require_admin)])


class Login(DTO):
    password: str = Field(min_length=1,max_length=256)


class StartEvaluation(DTO):
    suite: str = Field(min_length=1,max_length=60)
    mode: Literal['offline','live']
    confirmed: StrictBool = False
    repeats: int = Field(default=1,ge=1,le=5)
    statuses: list[Literal['approved','needs_review','draft']] = Field(default_factory=lambda:['approved'],max_length=3)


class ReviewImport(DTO):
    packet: dict
    responses: dict


@router.get('/session')
def status(request: Request, _=Depends(require_local)):
    access = request.app.state.admin_access
    return {'configured':bool(access.password),
            'authenticated':access.get(request.cookies.get(ADMIN_COOKIE)) is not None}


@router.post('/session')
def login(body: Login,request: Request,response: Response,_=Depends(require_local)):
    access = request.app.state.admin_access
    token = access.login(body.password)
    access.logout(request.cookies.get(ADMIN_COOKIE))
    response.set_cookie(ADMIN_COOKIE,token,httponly=True,samesite='strict',secure=request.url.scheme=='https',
                        max_age=SESSION_SECONDS,path='/api/v1')
    return {'configured':True,'authenticated':True}


@router.delete('/session')
def logout(request: Request,response: Response,_=Depends(require_local)):
    request.app.state.admin_access.logout(request.cookies.get(ADMIN_COOKIE))
    response.delete_cookie(ADMIN_COOKIE,path='/api/v1')
    return {'configured':bool(request.app.state.admin_access.password),'authenticated':False}


def owner_of(repository, field, value):
    table = {'project_id': 'projects', 'task_id': 'tasks'}[field]
    with repository.connect() as db:
        row = db.execute(f'SELECT owner_id FROM {table} WHERE id=?',(value,)).fetchone()
    if row is None:
        raise ApiError(404,'operation_not_found','Project or task not found.')
    return row['owner_id']


@console.get('/projects')
def projects(request: Request):
    repository = request.app.state.private
    with repository.connect() as db:
        return [dict(row) for row in db.execute(
            'SELECT id,status,updated_at FROM projects ORDER BY updated_at DESC LIMIT 100')]


@console.get('/overview')
def global_overview(request: Request, days: int = 14):
    return overview(request.app.state.private, days=days)


@console.get('/projects/{project_id}/monitor')
def monitor(project_id: str, request: Request):
    repository = request.app.state.private
    owner = owner_of(repository,'project_id',project_id)
    with repository.connect() as db:
        ids = [row[0] for row in db.execute('SELECT id FROM tasks WHERE owner_id=? AND project_id=? ORDER BY created_at DESC LIMIT 30',(owner,project_id))]
        events = db.execute('''SELECT task_id,event FROM spans WHERE owner_id=? AND project_id=?
            AND task_id IN (SELECT id FROM tasks WHERE project_id=? ORDER BY created_at DESC LIMIT 30)
            ORDER BY rowid''',(owner,project_id,project_id)).fetchall()
    spans = {}
    fields = ('kind','operation','status','elapsed_ms','error_code','input_tokens','output_tokens',
              'estimated_cost','cost_basis','run_id','data_mode','timestamp','model','cached_input_tokens',
              'first_output_ms','first_answer_ms')
    for event in events:
        span = json.loads(event['event'])
        spans.setdefault(event['task_id'],[]).append({key:span.get(key) for key in fields})
    tasks = []
    for key in ids:
        task = repository.task(owner,key)
        rating = task['evaluation']
        tasks.append({**{key:task[key] for key in ('id','kind','status','created_at','error_code')},
                      'steps':(task['result'] or {}).get('steps',[]),
                      'spans':spans.get(task['id'],[]),
                      'evaluation':{'passed':rating['passed'],'source':rating['source']} if rating else None})
    return {'metrics':metrics(repository,owner,project_id),'tasks':tasks}


@console.post('/tasks/{task_id}/evaluation')
def rate_task(task_id: str,body: Evaluation,request: Request):
    repository = request.app.state.private
    owner = owner_of(repository,'task_id',task_id)
    task = repository.evaluate_task(owner,task_id,body.passed,body.note,source='admin')
    return {'id':task_id,'passed':task['evaluation']['passed']}


@console.get('/evals/catalog')
def catalog(request: Request):
    return request.app.state.admin_evals.catalog()


class ApproveCase(DTO):
    revision: str = Field(min_length=1,max_length=32)
    note: str | None = Field(default=None,max_length=2000)


class EditCase(DTO):
    revision: str = Field(min_length=1,max_length=32)
    title: str | None = Field(default=None,max_length=200)
    checks_summary: str | None = Field(default=None,max_length=4000)
    turns: list[str] | None = Field(default=None,max_length=8)
    judge_context: str | None = Field(default=None,max_length=8000)
    checks: list[dict] | None = Field(default=None,max_length=40)
    review_notes: str | None = Field(default=None,max_length=4000)


class RateSearchSample(DTO):
    scenario: str = Field(min_length=1,max_length=80)
    rating: Literal['good','ok','poor']
    reason: str = Field(min_length=1,max_length=4000)


@console.get('/evals/search-samples')
def search_samples(request: Request):
    return request.app.state.admin_evals.search_samples()


@console.post('/evals/search-samples/{sample_id}/rating')
def rate_search_sample(sample_id: str, body: RateSearchSample, request: Request):
    if not body.reason.strip():
        raise ApiError(422,'reason_required','Please give a one-line reason.')
    return request.app.state.admin_evals.rate_search_sample(sample_id,body.scenario,body.rating,body.reason)


@console.get('/evals/skills')
def skills():
    from ..skills import list_skills
    return list_skills()


@console.get('/evals/browser-suites')
def browser_suites(request: Request):
    return request.app.state.admin_evals.browser_suites()


@console.post('/evals/cases/{case_id}/approve')
def approve_case(case_id: str, body: ApproveCase, request: Request):
    return request.app.state.admin_evals.review_case(case_id,'approve',body.revision,note=body.note)


@console.put('/evals/cases/{case_id}')
def edit_case(case_id: str, body: EditCase, request: Request):
    changes = body.model_dump(exclude={'revision'},exclude_unset=True)
    return request.app.state.admin_evals.review_case(case_id,'edit',body.revision,changes=changes)


@console.get('/evals/runs')
def eval_runs(request: Request):
    return request.app.state.admin_evals.runs()


@console.post('/evals/runs',status_code=202)
def start_run(body: StartEvaluation,request: Request):
    return request.app.state.admin_evals.start(body.suite,body.mode,body.confirmed,body.repeats,tuple(body.statuses))


@console.get('/evals/runs/{key}/report')
def eval_report(key: str, request: Request):
    return request.app.state.admin_evals.benchmark_report(key)


@console.post('/evals/import')
def import_run(body: dict,request: Request):
    return request.app.state.admin_evals.import_report(body)


@console.get('/evals/reviews')
def reviews(request: Request):
    return request.app.state.admin_evals.reviews()


@console.post('/evals/reviews/demo')
def demo_review(request: Request):
    return request.app.state.admin_evals.create_review()


@console.post('/evals/reviews')
def import_review(body: ReviewImport,request: Request):
    return request.app.state.admin_evals.create_review(body.packet,body.responses)


@console.get('/evals/reviews/{key}')
def get_review(key: str,request: Request):
    return request.app.state.admin_evals.view_review(key)


@console.post('/evals/reviews/{key}/rating')
def rate_review(key: str,body: dict,request: Request):
    return request.app.state.admin_evals.rate_review(key,body)


@console.get('/debug/metadata')
def debug_metadata(request: Request):
    return metadata(request)


@console.post('/debug/market/evidence')
def debug_market(body: MarketRequest,request: Request):
    return product.market_evidence(body,request.app.state.settings)


@console.post('/debug/listings/query')
def debug_listings(body: ListingRequest,request: Request,admin=Depends(require_admin)):
    with admin.debug.lock:
        return product.query_inventory(admin.debug,body,request.app.state.settings)


@console.post('/debug/comparisons')
def debug_compare(body: CompareRequest,admin=Depends(require_admin)):
    with admin.debug.lock:
        return product.compare(admin.debug,body)


@console.post('/debug/travel/places')
def debug_places(body: PlaceSearch,request: Request,admin=Depends(require_admin)):
    return travel_workflow('travel_search_places',body,request,admin.debug)


@console.post('/debug/travel/nearby')
def debug_nearby(body: NearbySearch,request: Request,admin=Depends(require_admin)):
    return travel_workflow('travel_nearby',body,request,admin.debug)


@console.post('/debug/travel/confirm')
def debug_confirm(body: PlaceConfirmation,request: Request,admin=Depends(require_admin)):
    return travel_workflow('travel_confirm_place',body,request,admin.debug)


@console.post('/debug/travel/{operation}')
def debug_calculate(operation: Literal['isochrone','matrix','route'],body: TravelSearch,request: Request,admin=Depends(require_admin)):
    return travel_workflow('travel_'+operation,body,request,admin.debug)


router.include_router(console)
