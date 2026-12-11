import unittest

from backend.app.agent.loop import evidence_urls, sanitize_links


class AnswerLinkTests(unittest.TestCase):
    def test_only_evidence_urls_stay_clickable(self):
        packets = [{'payload': {'items': [{'evidence': {'sources': [{'url': 'https://streeteasy.com/data'}]}}]}}]
        allowed = evidence_urls(packets)
        text = ('Astoria studio [StreetEasy, 2026-10](https://streeteasy.com/data) and '
                '[click here](https://phishing.example/login).')
        cleaned = sanitize_links(text, allowed)
        self.assertIn('[StreetEasy, 2026-10](https://streeteasy.com/data)', cleaned)
        self.assertNotIn('phishing.example', cleaned)
        self.assertIn('click here', cleaned)

    def test_google_maps_place_search_links_stay_without_evidence(self):
        good = '[在地图上查看](https://www.google.com/maps/search/?api=1&query=Chinatown%2C+Manhattan%2C+New+York%2C+NY)'
        others = ('[a](https://www.google.com/maps/search/?api=1&query=x&foo=y) '
                  '[b](https://evil.example/maps/search/?api=1&query=x) '
                  '[c](https://www.google.com/maps/place/x)')
        cleaned = sanitize_links(good + ' ' + others, set())
        self.assertIn(good, cleaned)
        self.assertNotIn('foo=y', cleaned)
        self.assertNotIn('evil.example', cleaned)
        self.assertNotIn('maps/place', cleaned)


if __name__ == '__main__':
    unittest.main()
