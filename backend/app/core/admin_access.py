"""Separate local administrator credentials and short-lived console sessions."""
from dataclasses import dataclass
from hmac import compare_digest
from ipaddress import ip_address
from secrets import token_urlsafe
from threading import Lock
from time import monotonic

from fastapi import Request

from .errors import ApiError


ADMIN_COOKIE = 'dwellwise_admin'
SESSION_SECONDS = 3600


@dataclass
class ConsoleSession:
    expires_at: float
    debug: object


class AdminAccess:
    def __init__(self, password, debug_factory):
        self.password = password
        self.debug_factory = debug_factory
        self.sessions = {}
        self.failures = []
        self.lock = Lock()

    def login(self, password):
        if not self.password:
            raise ApiError(503, 'admin_not_configured', 'Configure the local admin password first.')
        with self.lock:
            now = monotonic()
            self.failures = [stamp for stamp in self.failures if now-stamp < 60]
            if len(self.failures) >= 5:
                raise ApiError(429, 'admin_login_limited', 'Too many attempts. Try again later.')
            if not compare_digest(password.encode('utf-8'), self.password.encode('utf-8')):
                self.failures.append(now)
                raise ApiError(401, 'admin_invalid_password', 'Incorrect admin password.')
            self.failures.clear()
            self.sessions = {key: value for key, value in self.sessions.items() if value.expires_at > now}
            if len(self.sessions) >= 16:
                self.sessions.pop(next(iter(self.sessions)))
            token = token_urlsafe(32)
            self.sessions[token] = ConsoleSession(now+SESSION_SECONDS,self.debug_factory())
            return token

    def get(self, token):
        with self.lock:
            session = self.sessions.get(token)
            if session and session.expires_at <= monotonic():
                self.sessions.pop(token, None)
                return None
            return session

    def logout(self, token):
        with self.lock:
            self.sessions.pop(token, None)


def require_local(request: Request):
    host = request.url.hostname
    try:
        loopback = request.client is not None and ip_address(request.client.host).is_loopback
    except ValueError:
        loopback = False
    if not loopback or host not in ('127.0.0.1', 'localhost', '::1'):
        raise ApiError(403,'admin_local_only','The admin console only accepts local connections.')


def require_admin(request: Request):
    require_local(request)
    session = request.app.state.admin_access.get(request.cookies.get(ADMIN_COOKIE))
    if session is None:
        raise ApiError(401,'admin_required','Sign in to the admin console first.')
    return session
