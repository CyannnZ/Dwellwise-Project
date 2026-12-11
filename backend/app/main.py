"""Run: python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --no-access-log."""
from datetime import datetime, timezone
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import secrets
import time
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.cors import CORSMiddleware
from .core.config import Settings
from .core.errors import ApiError
from .api.routes import router
from .sessions.store import SessionStore
from .repositories.private_store import PrivateStore
from .api.projects import router as projects_router
from .api.project_content import router as project_content_router
from .api.tasks import router as tasks_router
from .api.agent import router as agent_router
from .agent.jobs import AgentRuns
from .agent.place_watch import PlaceWatches
from .api.travel import router as travel_router
from .api.admin import router as admin_router
from .core.admin_access import AdminAccess, require_local
from .domain.market import CommuteTools
from .sessions.store import Session
from .core.site_access import SiteAccess, site_password


def create_app(settings=None, sessions=None, *, hosted=False):
    password = site_password() if hosted else None
    settings = settings or Settings.from_env()
    @asynccontextmanager
    async def lifespan(application):
        application.state.private.recover_interrupted()
        from .services.market_metadata import warm
        warm(application.state.settings.database)
        yield
        application.state.agent_runs.close()
        application.state.place_watches.close()
    app = FastAPI(title='Dwellwise API', version='1.1.0', description='Single advisor agent with controlled local tools; live search requires provider configuration.',lifespan=lifespan)
    app.state.settings = settings
    if settings.private_database.resolve() == settings.database.resolve():
        raise ValueError('Private application storage must not be the public warehouse')
    app.state.private = PrivateStore(settings.private_database)
    if settings.budget_enabled:
        from .observability.budget import Budget
        app.state.budget = Budget(settings)
        app.state.budget.initialize()
        if hosted:
            from .api.operations import install_operations
            install_operations(app, os.environ.get('DWELLWISE_OPS_PASSWORD'))
    app.state.sessions = sessions or SessionStore(settings,repository=app.state.private)
    app.state.sessions.repository = app.state.private
    app.state.admin_access = AdminAccess(settings.admin_password,
        lambda: Session(tools=CommuteTools(provider=app.state.sessions.provider_factory())))
    if not hosted:
        from .services.admin_evals import AdminEvaluations
        app.state.admin_evals = AdminEvaluations(settings.admin_eval_dir,settings)
    app.state.agent_runs=AgentRuns(app.state.private,app.state.sessions,settings)
    # Background place-search retries; the turn loop reaches them through the session store.
    app.state.place_watches=PlaceWatches(app.state.private,app.state.sessions,settings)
    app.state.sessions.place_watches=app.state.place_watches
    app.add_middleware(CORSMiddleware, allow_origins=list(settings.allowed_origins),
                       allow_credentials=True, allow_methods=['GET', 'POST', 'DELETE','PUT','PATCH'], allow_headers=['Content-Type','X-Dwellwise-Project'],expose_headers=['X-Dwellwise-Task','X-Request-ID'])

    @app.exception_handler(ApiError)
    async def api_error(_request, exc):
        return JSONResponse(status_code=exc.status, content={'code':exc.code, 'message':exc.message})

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request, exc):
        # Never echo the submitted body or validation input in a response/log.
        return JSONResponse(status_code=422, content={'code':'invalid_input', 'message':'Invalid input format. Check the fields and ranges.',
                            'fields':[list(item['loc']) for item in exc.errors()]})

    @app.exception_handler(ValueError)
    async def invalid_value(_request, _exc):
        return JSONResponse(status_code=422, content={'code':'invalid_operation', 'message':'This operation cannot run with the current input or state. Check and try again.'})

    @app.exception_handler(OSError)
    async def data_error(_request, _exc):
        return JSONResponse(status_code=503, content={'code':'data_unavailable', 'message':'Local data or the record service is unavailable. Check the restore status.'})

    @app.middleware('http')
    async def boundary(request: Request, call_next):
        start, run_id = time.perf_counter(), secrets.token_hex(16)
        request.state.api_span_id = run_id
        if request.url.path.startswith('/api/'):
            if request.method in ('POST', 'DELETE','PUT','PATCH'):
                origin = request.headers.get('origin')
                if origin and origin not in settings.allowed_origins and origin != str(request.base_url).rstrip('/'):
                    return JSONResponse(status_code=403, content={'code':'origin_rejected', 'message':'Request origin not allowed.'})
                if request.method in ('POST','PUT','PATCH') and not request.headers.get('content-type', '').startswith('application/json'):
                    return JSONResponse(status_code=415, content={'code':'json_required', 'message':'Please send a JSON request.'})
                try:
                    size = int(request.headers.get('content-length', '0'))
                except ValueError:
                    size = 65537
                limit = 7_100_000 if request.url.path.startswith('/api/v1/projects/') and request.url.path.endswith('/images') else 524288 if request.url.path == '/api/v1/admin/evals/reviews' else 65536
                if request.url.path == '/api/v1/identity/profile':
                    limit = 320_000
                if size > limit:
                    return JSONResponse(status_code=413, content={'code':'request_too_large', 'message':'The input exceeds the size limit.'})
        try:
            response = await call_next(request)
        except Exception:
            response = JSONResponse(status_code=503, content={'code':'service_unavailable', 'message':'The service is temporarily unavailable. Retry or reload the session.'})
        if request.url.path.startswith('/api/') and not request.url.path.startswith('/api/v1/media/'):
            session = getattr(request.state, 'session', None)
            event = {'schema_version':'dwellwise.api_trace.v1', 'run_id':run_id,
                     'span_id':run_id,'application_run_id':getattr(request.state,'application_run_id',None),
                     'timestamp':datetime.now(timezone.utc).isoformat(), 'method':request.method,
                     'operation':getattr(request.scope.get('route'), 'path', 'unmatched'),
                     'status_code':response.status_code, 'elapsed_ms':round((time.perf_counter()-start)*1000, 3),
                     'state_version':session.document.version if session else None,
                     'project_id':session.project_id if session else None,
                     'task_id':getattr(request.state,'task_id',None),
                     'model_calls':getattr(request.state,'model_calls',0), 'live_search_calls':0}
            try:
                settings.trace_dir.mkdir(parents=True, exist_ok=True)
                with (settings.trace_dir / (run_id + '.jsonl')).open('x', encoding='utf-8') as stream:
                    stream.write(json.dumps(event, ensure_ascii=False) + '\n')
            except OSError:
                return JSONResponse(status_code=503, content={'code':'trace_unavailable', 'message':'The run record is unavailable. Reload the session and try again.'})
            response.headers['Cache-Control'] = 'no-store'
            response.headers['X-Request-ID'] = run_id
        return response

    app.include_router(router)
    app.include_router(projects_router)
    app.include_router(project_content_router)
    app.include_router(tasks_router)
    app.include_router(agent_router)
    app.include_router(travel_router)
    if hosted:
        app.add_middleware(SiteAccess, password=password)
    else:
        app.include_router(admin_router)
    if (settings.frontend_dist / 'assets').is_dir():
        app.mount('/assets', StaticFiles(directory=settings.frontend_dist / 'assets'), name='frontend-assets')

    @app.get('/admin', include_in_schema=False)
    @app.get('/admin/', include_in_schema=False)
    def admin_page(request: Request):
        require_local(request)
        if request.url.path == '/admin':
            return RedirectResponse('/admin/')
        entry = settings.frontend_dist/'admin/index.html'
        if entry.is_file():
            return FileResponse(entry,headers={'Cache-Control':'no-store'})
        return JSONResponse(status_code=503,content={'code':'frontend_not_built','message':'Build the admin console first.'})

    @app.get('/', include_in_schema=False)
    @app.get('/{page:path}', include_in_schema=False)
    def frontend(page: str = ''):
        if page.startswith('api/'):
            return JSONResponse(status_code=404, content={'code':'not_found', 'message':'Endpoint not found.'})
        if (settings.frontend_dist / 'index.html').is_file():
            return FileResponse(settings.frontend_dist / 'index.html', headers={'Cache-Control':'no-cache'})
        return JSONResponse(status_code=503, content={'code':'frontend_not_built', 'message':'Build the frontend first, or use the Vite dev server.'})

    return app


app = create_app(hosted=os.environ.get('DWELLWISE_HOSTED') == '1' or bool(os.environ.get('RAILWAY_ENVIRONMENT_ID')))
