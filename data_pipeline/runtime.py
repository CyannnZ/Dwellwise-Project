"""Stdlib-only developer entry point. Does not start another Agent stack."""
import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import tempfile
from .demo import create_fixture
from .store import DataStore
from .tracing import TraceSession


def demo(trace_path=None):
    with tempfile.TemporaryDirectory(prefix='dwellwise-demo-') as temp:
        store = DataStore(create_fixture(Path(temp) / 'demo.sqlite3'))
        session = TraceSession(trace_path)
        results = []
        for period in ('2026-10', '2026-13'):
            results.append(session.call_evidence({'borough': 'Queens', 'layout': 'Studio', 'period': period},
                           store=store, data_mode='synthetic_fixture', backend_as_of='2026-11-18'))
        assert [r['status'] for r in results] == ['success', 'error']
        return {'data_mode': 'synthetic_fixture', 'is_current_inventory': False,
                'run_id': session.run_id, 'trace_path': str(session.path),
                'steps': [{k: v for k, v in r.items() if k != 'evidence'} for r in results]}


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != '/health':
            self.send_error(404)
            return
        body = json.dumps({'status': 'ok', 'service': 'dwellwise-offline-tool',
                           'model': 'not_invoked', 'purpose': 'developer_health_only'}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass  # Do not persist URLs, query strings or client addresses.


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    d = sub.add_parser('demo'); d.add_argument('--trace')
    q = sub.add_parser('query')
    scope = q.add_mutually_exclusive_group(required=True)
    scope.add_argument('--borough'); scope.add_argument('--area')
    q.add_argument('--metric',default='median_asking_rent'); q.add_argument('--layout', default='All')
    q.add_argument('--period'); q.add_argument('--question', default=''); q.add_argument('--locale', default='zh-CN')
    q.add_argument('--trace')
    s = sub.add_parser('serve'); s.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    if args.command == 'demo':
        result = demo(args.trace)
    elif args.command == 'query':
        params = {'layout': args.layout, 'question': args.question, 'locale': args.locale}
        if args.area: params.update(area_id=args.area,period_metric=args.metric)
        else: params['borough']=args.borough
        if args.period is not None: params['period'] = args.period
        result = TraceSession(args.trace).call_evidence(params)
    else:
        server = HTTPServer(('127.0.0.1', args.port), HealthHandler)
        print(json.dumps({'host': '127.0.0.1', 'port': server.server_port}), flush=True)
        try: server.serve_forever()
        finally: server.server_close()
        return 0
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if args.command == 'demo' or result['status'] == 'success' else 2


if __name__ == '__main__':
    raise SystemExit(main())
