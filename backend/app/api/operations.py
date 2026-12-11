"""Hosted cost controls. No local debug, user profiles, traces or provider credentials."""
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, SecretStr

from ..core.admin_access import AdminAccess, SESSION_SECONDS
from ..core.errors import ApiError
from ..observability.budget import Limits

COOKIE = '__Host-dwellwise-ops'


class Login(BaseModel):
    password: SecretStr = Field(min_length=1, max_length=128)


def install_operations(app, password):
    if not password or len(password) < 24 or not password.isascii():
        raise RuntimeError('Configure a separate random DWELLWISE_OPS_PASSWORD')
    access = AdminAccess(password, lambda: None)
    budget = app.state.budget

    def secure(request: Request):
        origin = request.headers.get('origin')
        if request.url.scheme != 'https' or (request.method != 'GET' and origin != 'https://' + request.headers.get('host', '')):
            raise ApiError(403, 'origin_rejected', 'Use the HTTPS management page.')

    def authenticated(request: Request):
        if not access.get(request.cookies.get(COOKIE)):
            raise ApiError(401, 'ops_required', 'Administrator sign-in required.')

    api = APIRouter(prefix='/api/v1/ops', dependencies=[Depends(secure)], include_in_schema=False)

    @api.post('/session')
    def login(body: Login, request: Request, response: Response):
        token = access.login(body.password.get_secret_value())
        access.logout(request.cookies.get(COOKIE))
        response.set_cookie(COOKIE, token, secure=True, httponly=True, samesite='strict',
                            max_age=SESSION_SECONDS, path='/')
        return {'authenticated': True}

    @api.delete('/session')
    def logout(request: Request, response: Response):
        access.logout(request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE, path='/', secure=True, httponly=True, samesite='strict')
        return {'authenticated': False}

    @api.get('/usage', dependencies=[Depends(authenticated)])
    def usage():
        return budget.snapshot()

    @api.put('/limits', dependencies=[Depends(authenticated)])
    def update(body: Limits):
        if body.model_fields_set != set(Limits.model_fields):
            raise ApiError(422, 'incomplete_limits', 'Send the complete settings and revision.')
        return budget.update(body)

    app.include_router(api)

    @app.get('/ops', include_in_schema=False)
    @app.get('/ops/', include_in_schema=False)
    def page():
        return FileResponse(app.state.settings.frontend_dist / 'ops.html', headers={
            'Cache-Control': 'no-store', 'X-Frame-Options': 'DENY', 'Referrer-Policy': 'no-referrer',
            'Content-Security-Policy': "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'self'",
        })
