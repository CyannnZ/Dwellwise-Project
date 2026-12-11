"""Offline listing-search fixtures for benchmark cases (`setup.web_search_fixture`).

The hosted web search is replaced for one isolated run, so a case can test what the agent does
after the user clicks "Start recommending": listings found, nothing found, or a provider error.
No network and no search cost. Every URL is on the reserved `.test` domain, so a fixture
listing can never reach a real site. Street names are invented.

The rows read like an ordinary rental site (no "synthetic"/"fixture" wording): in the
2026-11-28 full run the model correctly refused listings that announced themselves as
test data, which tested nothing about recommending.
"""
import json

from backend.app.llm.client import ModelError, ModelReply

MODES = ('listings', 'no_results', 'provider_error')
SITE = 'https://www.rentnest.test'
SUMMARIES = {'1a': 'Bright studio with a separate kitchen area, laundry in the building, near the N/W trains.',
             '2b': 'Renovated studio on a quiet block, hardwood floors, heat and hot water included.',
             '3c': 'Large studio with a dressing area and a shared roof deck, elevator building.'}


def listing(unit, rent, address, **extra):
    row = {'url': f'{SITE}/rental/{unit}', 'title': f'Studio #{unit.upper()}', 'page_type': 'single_listing',
           'source_type': 'listing_platform', 'page_status': 'available', 'availability_evidence': 'Available now',
           'photos': [], 'floor_area': None, 'listed_rent': rent, 'currency': 'USD', 'bedrooms': 0, 'bathrooms': 1,
           'unit_kind': 'whole_unit', 'neighborhood': 'Astoria', 'address_text': address,
           'availability_claim': 'Available now', 'fees_mentioned': None, 'summary': SUMMARIES.get(unit, 'Studio apartment.'),
           'risk_signals': [], 'risk_notes': []}
    row.update(extra)
    return row


# Made-up Astoria studios: two under a $3,000 cap, one within the +$200 band.
LISTINGS = [listing('1a', 2650, '23-14 Larkmont St'),
            listing('2b', 2890, '31-07 Halvern Ave'),
            listing('3c', 3150, '27-40 Quillby Pl')]


class Search:
    def __init__(self, mode):
        if mode not in MODES:
            raise ValueError(f'Unknown web_search_fixture: {mode}')
        self.mode, self.calls = mode, 0

    def web_search(self, **_request):
        self.calls += 1
        if self.mode == 'provider_error':
            raise ModelError('model_http_error')
        leads = LISTINGS if self.mode == 'listings' else []
        urls = [row['url'] for row in leads]
        output = [{'type': 'web_search_call', 'status': 'completed',
                   'action': {'type': 'search', 'query': 'Astoria studio for rent','sources': [{'type': 'url', 'url': url} for url in urls]}}]
        output += [{'type': 'web_search_call', 'status': 'completed', 'action': {'type': 'open_page', 'url': url}}
                   for url in urls]
        output.append({'type': 'message', 'content': [{'type': 'output_text', 'text': '', 'annotations': []}]})
        return ModelReply(output=output, text=json.dumps({'leads': leads, 'notes': ''}), status='completed',
                          input_tokens=None, output_tokens=None, cached_input_tokens=None, model='benchmark-search-fixture')


class Model:
    """The model under test, with the hosted search swapped for the fixture."""
    page_reader = None  # Offline: no host page reads.

    def __init__(self, inner, mode):
        self.inner, self.search = inner, Search(mode)
        self.web_search = self.search.web_search

    @staticmethod
    def link_checker(_url):
        return 'ok'

    def __getattr__(self, name):
        return getattr(self.inner, name)
