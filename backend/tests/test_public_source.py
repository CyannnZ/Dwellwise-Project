from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from fastapi.testclient import TestClient
from backend.app.core.config import Settings
from backend.app.main import create_app
from data_pipeline.area_query import query_area_stats
from data_pipeline.demo import create_fixture
from data_pipeline.store import DataStore


class PublicSourceTests(unittest.TestCase):
    def test_demo_email_recovers_only_the_matching_projects(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = create_app(Settings(private_database=root/'state.sqlite3',
                                      database=create_fixture(root/'market.sqlite3'),
                                      trace_dir=root/'traces'))
            login = '/api/v1/identity'
            projects = '/api/v1/projects'
            email = {'email': 'Renter@example.invalid'}
            with TestClient(app) as a:
                profile = a.post(login, json=email).json()
                self.assertTrue(profile['cross_device_recovery'])
                self.assertFalse(profile['email_verified'])
                result = a.post(projects, json={'title': 'Demo', 'city_id': 'new_york'})
                self.assertEqual(result.status_code, 200, result.text)
                project_id = result.json()['project']['id']
                a.delete(login)
                self.assertEqual(a.get(projects).status_code, 401)
                self.assertEqual(a.post(login, json=email).status_code, 200)
                self.assertEqual(a.get(projects).json()[0]['id'], project_id)
            with TestClient(app) as b:
                b.post(login, json={'email': 'other@example.invalid'})
                self.assertEqual(b.get(projects).json(), [])
                self.assertEqual(b.get(projects + '/' + project_id).status_code, 404)
                b.post(login, json={'email': 'renter@example.invalid'})
                self.assertEqual(b.get(projects).json()[0]['id'], project_id)

    def test_synthetic_queens_market(self):
        with TemporaryDirectory() as tmp:
            db = DataStore(create_fixture(Path(tmp) / 'test.sqlite3'))
            for metric, value in [('median_asking_rent', 2600), ('rental_inventory', 50)]:
                result = query_area_stats('Queens', '2026-10', 'Studio', metric,
                                          store=db, as_of='2026-12-10')
                self.assertEqual(result['status'], 'ok')
                self.assertEqual(result['records'][0]['value'], value)
                self.assertFalse(result['records'][0]['is_current_unit_inventory'])
