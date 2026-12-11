"""Offline place-search fixtures for benchmark cases (`setup.maps_fixture`).

Each mode replaces the TravelTime transport for one isolated run, so a case can test how the
agent behaves when place search returns several candidates, nothing, a provider limit or an
error. No network, no provider cost; results are synthetic and marked simulated by the provider.
"""
from copy import deepcopy
import json
from pathlib import Path

FIXTURE = json.loads((Path(__file__).resolve().parents[1]/'travel/fixtures.json').read_text(encoding='utf-8'))
# The shared fixture's points are in Midtown Manhattan but labelled "Example City". The product only
# searches New York, so a case naming another city tests a city question instead of place search:
# benchmark cases name Manhattan, and the labels here match (the shared travel fixture is unchanged).
GEOCODING = json.loads(json.dumps(FIXTURE['geocoding']).replace('Example City', 'Manhattan, NY'))
# local_limit: the runner pre-fills the local daily quota, so the host refuses before any request.
MODES = ('candidates', 'not_found', 'rate_limited', 'provider_error', 'auth_failed', 'local_limit')


class _Response:
    def __init__(self, data, code):
        self.data, self.status_code, self.headers = data, code, {}

    def json(self):
        return deepcopy(self.data)


class Transport:
    """Answers geocoding per mode; routes/time-maps are not part of these cases and always fail."""

    def __init__(self, mode):
        if mode not in MODES:
            raise ValueError(f'Unknown maps_fixture: {mode}')
        self.mode, self.calls = mode, []

    def get(self, url, **kwargs):
        self.calls.append(url)
        if self.mode == 'local_limit':
            raise AssertionError('local_limit must stop before any provider request')
        if self.mode == 'rate_limited':
            return _Response({}, 429)
        if self.mode == 'provider_error':
            return _Response({}, 500)
        if self.mode == 'auth_failed':
            return _Response({}, 401)
        features = GEOCODING if self.mode == 'candidates' else {'type': 'FeatureCollection', 'features': []}
        return _Response(features, 200)

    def post(self, url, **kwargs):
        self.calls.append(url)
        return _Response({}, 500)
