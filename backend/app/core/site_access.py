"""HTTPS access gate for the single Railway service, including assets and streamed API calls."""
from base64 import b64encode
from hmac import compare_digest
import os

from starlette.datastructures import Headers
from starlette.responses import PlainTextResponse


def site_password():
    value = os.environ.get('DWELLWISE_SITE_PASSWORD', '')
    if not (20 <= len(value) <= 128 and all(33 <= ord(c) <= 126 for c in value)):
        raise RuntimeError('Set DWELLWISE_SITE_PASSWORD to 20-128 random printable ASCII characters without spaces')
    return value


class SiteAccess:
    def __init__(self, app, password):
        self.app = app
        self.expected = b'Basic ' + b64encode(('demo:' + password).encode('ascii'))

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        path = scope['path']
        if path == '/readyz' and scope['method'] == 'GET':
            return await PlainTextResponse('ok')(scope, receive, send)
        if path.startswith(('/admin', '/api/v1/admin', '/docs', '/redoc', '/openapi.json')):
            return await PlainTextResponse('Not found', 404)(scope, receive, send)
        headers = Headers(scope=scope)
        if not compare_digest(headers.get('authorization', '').encode('latin-1'), self.expected):
            response = PlainTextResponse('Sign in to Dwellwise', 401, headers={
                'WWW-Authenticate': 'Basic realm="Dwellwise"', 'Cache-Control': 'no-store'})
            return await response(scope, receive, send)
        # Railway terminates TLS. Do not trust client-supplied forwarded host/IP headers.
        if scope['method'] not in ('GET', 'HEAD', 'OPTIONS'):
            origin = headers.get('origin')
            if origin and origin != 'https://' + headers.get('host', ''):
                return await PlainTextResponse('Origin rejected', 403)(scope, receive, send)
        scope = dict(scope, scheme='https',
                     headers=[pair for pair in scope['headers'] if pair[0].lower() != b'authorization'])
        await self.app(scope, receive, send)
