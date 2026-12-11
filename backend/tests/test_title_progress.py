"""Chapter title (city + regular place) and streamed progress language. No I/O."""
import unittest
from backend.app.agent.progress import GENERIC_TOOL, MESSAGES, TOOLS, is_chinese, progress, tool_progress
from backend.app.domain.requirements.updates import Change, UpdateRequest, apply_updates
from backend.app.domain.requirements import RequirementDocument
from backend.app.sessions.store import project_title


def with_destination(address):
    change = Change(field='destination', value={'address': address, 'purpose': 'school'}, kind='soft',
                    source='user_quote', confirmed=True, explicit_change=True, evidence_ref='user:1')
    outcome = apply_updates(RequirementDocument(), UpdateRequest(request_id='r1', expected_version=0, changes=[change]))
    return outcome.state


class TitleTests(unittest.TestCase):
    def test_city_and_first_part_of_the_place(self):
        doc = with_destination('New York University, West Broadway, Little Italy, Lower Manhattan, New York, 10012')
        self.assertEqual(project_title('New York', doc), 'New York · New York University')

    def test_no_place_keeps_current_title(self):
        self.assertIsNone(project_title('New York', RequirementDocument()))

    def test_long_place_is_bounded(self):
        self.assertLessEqual(len(project_title('New York', with_destination('A' * 200))), 100)


class ProgressTests(unittest.TestCase):
    def test_progress_is_interface_text_in_english(self):
        # User decision 2026-11-26: the interface is English even when the user writes Chinese.
        self.assertTrue(is_chinese('我想找房'))
        self.assertFalse(is_chinese('NYU architecture'))
        self.assertEqual(progress('preparing', True), 'Reviewing your project and requirements…')
        self.assertEqual(progress('preparing', False), 'Reviewing your project and requirements…')

    def test_every_message_has_both_languages(self):
        for key, (zh, en) in MESSAGES.items():
            self.assertTrue(is_chinese(zh), key)
            self.assertFalse(is_chinese(en), key)
        for name, texts in {**TOOLS, 'unknown': GENERIC_TOOL}.items():
            self.assertTrue(is_chinese(texts[0]) and is_chinese(texts[2]), name)
            self.assertFalse(is_chinese(texts[1]) or is_chinese(texts[3]), name)

    def test_tool_progress_says_what_is_being_done(self):
        self.assertEqual(tool_progress('travel_find_destination', False, True), 'Confirming the location…')
        self.assertEqual(tool_progress('travel_find_destination', False, False), 'Confirming the location…')
        self.assertEqual(tool_progress('search_listing_pages', True, False), 'Found some, checking links and prices…')
        self.assertEqual(tool_progress('new_tool', False, False), 'Looking things up…')

    def test_every_model_tool_has_its_own_progress_text(self):
        from backend.app.tools.registry import REGISTRY
        for name, spec in REGISTRY.items():
            if spec.audience == 'model' and spec.handler is not None and spec.implementation != 'planned':
                self.assertIn(name, TOOLS, name)
        self.assertIn('travel_find_destination', TOOLS)


if __name__ == '__main__':
    unittest.main()
