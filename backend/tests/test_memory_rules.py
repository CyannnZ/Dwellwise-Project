"""Long-term memory rules: sensitive filter, classification, auto-save gate, context history. No I/O."""
import unittest
from types import SimpleNamespace
from backend.app.agent.contracts import MemoryNote
from backend.app.context.builder import build_context
from backend.app.memory.auto import save_notes
from backend.app.memory.rules import MAX_AUTO_PER_PROJECT, classify, sensitive
from backend.app.sessions.store import Session


class FakeRepository:
    def __init__(self, rows=None):
        self.rows = list(rows or [])

    def memories(self, owner, project_id=None):
        return list(self.rows)

    def put_memory(self, owner, body, *, source='explicit_user'):
        row = {'id': f'm{len(self.rows)}', 'project_id': body.project_id, 'scope': body.scope, 'category': body.category,
               'content': body.content, 'source': source, 'expires_at': body.expires_at.isoformat() if body.expires_at else None}
        self.rows.append(row)
        return row


SEGMENTS = [{'source_ref': 's1', 'text': 'I have a cat and please keep answers short'}]
SESSION = SimpleNamespace(project_id='p1', owner_id='o1')


def note(content, category='stable_preference', source_ref='s1'):
    return MemoryNote(category=category, content=content, source_ref=source_ref)


class RuleTests(unittest.TestCase):
    def test_sensitive_without_false_alarms_on_transit_dates_or_prices(self):
        for text in ('坐7号线去学校', '7路公交也可以', '2026-01-15入住', '预算2500-3000', 'a 5 story walkup is fine', 'I have a dog'):
            self.assertIsNone(sensitive(text), text)
        for text, kind in (('我住在中山路12号', 'street_address'), ('I live at 123 Main St', 'street_address'),
                           ('call 917-555-0141', 'phone'), ('手机13812345678', 'phone'), ('demo@example.org', 'email'),
                           ('年薪是80000', 'income'), ('护照号E1234', 'government_id'), ('4111 1111 1111 1111', 'payment_card')):
            self.assertEqual(sensitive(text), kind, text)

    def test_classify_by_wording_and_decisions_stay_in_project(self):
        self.assertEqual(classify('以后用英文回答', 'user'), 'language')
        self.assertEqual(classify('keep it brief', 'user'), 'communication_preference')
        self.assertEqual(classify('dropped LIC because of transfers', 'project'), 'decision')
        self.assertEqual(classify('dropped LIC because of transfers', 'user'), 'stable_preference')


class AutoSaveTests(unittest.TestCase):
    def test_saves_grounded_notes_to_project_only(self):
        repo = FakeRepository()
        saved = save_notes(repo, SESSION, [note('Has a cat'), note('Prefers short answers', 'communication_preference')], SEGMENTS)
        self.assertEqual([item['content'] for item in saved], ['Has a cat', 'Prefers short answers'])
        self.assertTrue(all(row['scope'] == 'project' and row['source'] == 'user_statement' and row['expires_at'] for row in repo.rows))

    def test_refuses_ungrounded_sensitive_and_duplicate_notes(self):
        repo = FakeRepository([{'id': 'old', 'project_id': 'p1', 'content': 'Has a cat', 'source': 'explicit_user'}])
        saved = save_notes(repo, SESSION, [note('Lives near campus', source_ref='other'), note('Lives at 12 Main St'),
                                           note('has a CAT')], SEGMENTS)
        self.assertEqual(saved, [])

    def test_per_turn_and_per_project_caps(self):
        repo = FakeRepository()
        saved = save_notes(repo, SESSION, [note(f'Fact {i}') for i in range(5)], SEGMENTS)
        self.assertEqual(len(saved), 3)
        full = FakeRepository([{'id': str(i), 'project_id': 'p1', 'content': f'note {i}', 'source': 'user_statement'}
                               for i in range(MAX_AUTO_PER_PROJECT)])
        self.assertEqual(save_notes(full, SESSION, [note('Works night shifts')], SEGMENTS), [])


class HistoryTests(unittest.TestCase):
    def test_last_ten_messages_with_long_replies_shortened_not_dropped(self):
        session = Session()
        session.project_id, session.owner_id = 'p1', 'o1'
        session.messages = [{'role': 'user', 'text': f'q{i}'} for i in range(12)] + [{'role': 'assistant', 'text': 'x' * 1500 + '?'}]
        task = {'project_id': 'p1', 'owner_id': 'o1', 'state_version': 0, 'id': 't1', 'goal': 'g', 'kind': 'advisor_turn'}
        messages = build_context(FakeRepository(), session, task, max_characters=16000)['recent_messages']
        self.assertEqual(len(messages), 10)
        self.assertEqual(messages[0]['text'], 'q3')
        self.assertEqual(len(messages[-1]['text']), 601)


if __name__ == '__main__':
    unittest.main()
