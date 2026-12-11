from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app.core.config import Settings
from backend.app.main import create_app
from backend.app.memory import working
from backend.tests.model_fixture import ScriptedModel, call, feedback, final

QUESTION = {'question': 'local evidence'}


class WorkingMemoryUnitTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = root/'warehouse.sqlite3'
        self.db.write_bytes(b'fixture')
        self.settings = Settings(private_database=root/'p.sqlite3', trace_dir=root/'t', database=self.db)
        self.packet = {'execution_status': 'success', 'tool_name': 'get_market_evidence', 'payload': {'x': 1}}

    def test_only_public_market_tools_are_remembered(self):
        ledger = working.remember([], self.settings, tool_name='query_candidate_inventory', arguments={},
                                  result_ref='r1', packet=self.packet, task_id='t')
        self.assertEqual(ledger, [])
        ledger = working.remember([], self.settings, tool_name='get_market_evidence', arguments=QUESTION,
                                  result_ref='r2', packet=self.packet, task_id='t')
        self.assertEqual([e['result_ref'] for e in working.valid_entries(ledger, self.settings)], ['r2'])

    def test_same_query_keeps_newest_and_ledger_is_bounded(self):
        ledger = []
        for index in range(working.MAX_ENTRIES + 3):
            ledger = working.remember(ledger, self.settings, tool_name='get_market_evidence',
                                      arguments={'question': str(index % (working.MAX_ENTRIES + 1))},
                                      result_ref=f'r{index}', packet=self.packet, task_id='t')
        self.assertLessEqual(len(ledger), working.MAX_ENTRIES)
        self.assertEqual(len({entry['signature'] for entry in ledger}), len(ledger))

    def test_warehouse_change_and_age_invalidate(self):
        ledger = working.remember([], self.settings, tool_name='get_market_evidence', arguments=QUESTION,
                                  result_ref='r', packet=self.packet, task_id='t')
        later = datetime.now(timezone.utc) + working.MAX_AGE + timedelta(seconds=1)
        self.assertEqual(working.valid_entries(ledger, self.settings, now=later), [])
        self.db.write_bytes(b'rebuilt warehouse')
        self.assertEqual(working.valid_entries(ledger, self.settings), [])
