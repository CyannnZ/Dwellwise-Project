from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app.core.config import Settings
from backend.app.main import create_app
from backend.tests.model_fixture import ScriptedModel, call, feedback, final


class LivingOptionsTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        from data_pipeline.demo import create_fixture
        market = create_fixture(root/'fixture.sqlite3')
        self.app = create_app(Settings(database=market, private_database=root/'p.sqlite3', trace_dir=root/'t'))
        self.client = self.enterContext(TestClient(self.app))
        self.client.post('/api/v1/session', json={})
        self.enterContext(patch('requests.sessions.Session.request', side_effect=AssertionError('No network')))

    def test_solo_and_co_lease_scenarios_come_from_one_month(self):
        seen = {}
        def cite(request):
            packet = feedback(request)[-1]
            seen['packet'] = packet
            return final('对比如下。', evidence_refs=[packet['result_ref']])
        self.app.state.agent_client = ScriptedModel(call('compare_living_options', {'area_id': 'Queens'}), cite)
        task = self.client.post('/api/v1/agent/turn', json={'text': '合租还是自己住', 'state_version': 0, 'request_id': 'x'}).json()['task']
        self.assertEqual(task['status'], 'completed', seen.get('packet'))
        payload = seen['packet']['payload']
        options = {(o['arrangement'], o['layout']): o for o in payload['options']}
        two = options[('co_lease_whole_unit', 'TwoBd')]
        self.assertEqual(two['split_basis'], 'equal_split_assumption')
        if two['whole_unit_median'] is not None:
            self.assertEqual(two['per_person_equal_split'], round(two['whole_unit_median'] / 2))
        self.assertEqual({o['period'] for o in payload['options'] if o['period']}, {payload['period']})
        room = options[('room_in_shared_unit', None)]
        self.assertEqual(room['status'], 'not_available')
        self.assertIsNone(room['per_person_equal_split'])
        self.assertIsNone(options[('solo_whole_unit', 'Studio')]['per_person_equal_split'])


if __name__ == '__main__':
    unittest.main()
