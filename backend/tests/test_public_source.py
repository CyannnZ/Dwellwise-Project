from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backend.app.core.errors import ApiError
from backend.app.repositories.private_store import PrivateStore
from data_pipeline.area_query import query_area_stats
from data_pipeline.demo import create_fixture
from data_pipeline.store import DataStore


class PublicSourceTests(unittest.TestCase):
    def test_email_alone_cannot_reopen_a_project(self):
        with TemporaryDirectory() as tmp:
            store = PrivateStore(Path(tmp) / 'state.sqlite3')
            token, profile = store.email_identity('renter@example.invalid', 'Demo')
            owner = store.identity(token)
            self.assertEqual(owner, profile['id'])
            _, other = store.create_identity()
            for previous in (None, other):
                with self.assertRaises(ApiError) as error:
                    store.email_identity('renter@example.invalid', 'Other', previous)
                self.assertEqual(error.exception.status, 403)
            _, same = store.email_identity('renter@example.invalid', None, owner)
            self.assertEqual(same['id'], owner)
            self.assertEqual(same['display_name'], 'Demo')

    def test_synthetic_queens_market(self):
        with TemporaryDirectory() as tmp:
            db = DataStore(create_fixture(Path(tmp) / 'test.sqlite3'))
            for metric, value in [('median_asking_rent', 2600), ('rental_inventory', 50)]:
                result = query_area_stats('Queens', '2026-10', 'Studio', metric,
                                          store=db, as_of='2026-12-10')
                self.assertEqual(result['status'], 'ok')
                self.assertEqual(result['records'][0]['value'], value)
                self.assertFalse(result['records'][0]['is_current_unit_inventory'])
