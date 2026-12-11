"""Offline checks for the Railway entry point and locked public inputs."""
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from fastapi.testclient import TestClient

from backend.app.core.config import Settings
from backend.app.main import create_app
from data_pipeline.demo import create_fixture
from scripts.railway_sources import inputs, pack, unpack
from scripts.railway_start import prepare_market


class RailwayTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.settings = Settings(database=self.root/'market.db', private_database=self.root/'private.db',
                                 trace_dir=self.root/'traces', frontend_dist=self.root/'ui')
        self.password = 'synthetic-test-only-password'

    def test_closed_without_a_strong_password(self):
        for password in ('', 'short', ' ' * 25):
            with patch.dict(os.environ, DWELLWISE_SITE_PASSWORD=password):
                with self.assertRaises(RuntimeError):
                    create_app(self.settings, hosted=True)

    def test_gate_covers_assets_and_api_but_not_readiness(self):
        create_fixture(self.settings.database)
        ui = self.settings.frontend_dist
        (ui/'assets').mkdir(parents=True)
        (ui/'assets/test.js').write_text('hello')
        (ui/'index.html').write_text('Dwellwise')
        with patch.dict(os.environ, DWELLWISE_SITE_PASSWORD=self.password):
            app = create_app(self.settings, hosted=True)
        with TestClient(app, base_url='https://demo.example.org') as client:
            self.assertEqual(client.get('/readyz').text, 'ok')
            for path in ('/', '/assets/test.js', '/api/v1/health', '/api/v1/agent/stream'):
                self.assertEqual(client.get(path).status_code, 401)
            self.assertEqual(client.get('/', auth=('demo', 'wrong')).status_code, 401)
            client.auth = ('demo', self.password)
            self.assertEqual(client.get('/').text, 'Dwellwise')
            self.assertEqual(client.get('/assets/test.js').text, 'hello')
            for path in ('/admin/', '/api/v1/admin/login', '/docs', '/openapi.json', '/redoc'):
                self.assertEqual(client.get(path).status_code, 404)
            self.assertEqual(client.post('/api/v1/session', json={},
                             headers={'Origin':'https://other.example.org'}).status_code, 403)
            result = client.post('/api/v1/session', json={}, headers={'Origin':'https://demo.example.org'})
            self.assertEqual(result.status_code, 200)
            self.assertTrue(result.cookies)
            self.assertTrue(all(cookie.secure for cookie in result.cookies.jar))
            self.assertEqual(client.get('/api/v1/session').status_code, 200)

    def test_archive_contains_only_locked_inputs_and_rejects_tampering(self):
        digest = sha256(b'public').hexdigest()
        item = {'path': f'data/external/raw/{digest}.bin', 'sha256': digest}
        lock = self.root/'data/sources.lock.json'
        lock.parent.mkdir()
        lock.write_text(json.dumps({'sources':[{'files':[item]}]}))
        raw = self.root/item['path']
        raw.parent.mkdir(parents=True)
        raw.write_bytes(b'public')
        (raw.parent/'extra.bin').write_bytes(b'exclude')
        bundle = self.root/'inputs.zip'
        pack(self.root, bundle)
        with ZipFile(bundle) as archive:
            self.assertEqual(archive.namelist(), [digest])
        raw.unlink()
        unpack(self.root, bundle)
        self.assertEqual(raw.read_bytes(), b'public')
        with ZipFile(bundle, 'w') as archive:
            archive.writestr(digest, b'altered')
        with self.assertRaises(ValueError):
            unpack(self.root, bundle)
        self.assertEqual(raw.read_bytes(), b'public')
        with self.assertRaises(RuntimeError):
            prepare_market(self.root, self.root/'missing.zip')
        item['path'] = 'data/private/app_state.sqlite3'
        lock.write_text(json.dumps({'sources':[{'files':[item]}]}))
        with self.assertRaises(ValueError):
            inputs(self.root)
