"""Host check that a listing page still exists before it is shown.

Only public https pages that the search provider already reported are requested; no
user data, cookies or query context is sent. Redirects are followed by hand so a page
cannot bounce the request to a private address.

Results: 'ok'; 'dead' (404/410); 'moved_away' (redirected to the site's home, search or
an ancestor page, which is how most sites retire a listing); 'unverified' (blocked,
rate-limited, timeout, other status). Only dead and moved_away pages are dropped:
a site refusing automated requests says nothing about whether the listing exists.
"""
import ipaddress
from urllib.parse import urljoin, urlsplit

DEAD_STATUSES = frozenset({404, 410})
RETRY_WITH_GET = frozenset({403, 405, 501})
MAX_REDIRECTS = 4
HEADERS = {'User-Agent': 'Mozilla/5.0 (compatible; DwellwiseLinkCheck/1.0)', 'Accept': 'text/html'}


def public_https(url):
    parts = urlsplit(url)
    host = (parts.hostname or '').lower()
    if parts.scheme != 'https' or not host or host == 'localhost' or host.endswith(('.local', '.internal')):
        return False
    try:
        ipaddress.ip_address(host)
        return False  # literal IPs are never listing pages
    except ValueError:
        return True


def retired(original, final):
    """True when a redirect lands on the home page, a search page or an ancestor path."""
    before, after = urlsplit(original), urlsplit(final)
    old = [part for part in before.path.split('/') if part]
    new = [part for part in after.path.split('/') if part]
    if not new:
        return True
    if len(new) < len(old) and old[:len(new)] == new:
        return True
    return 'search' in after.path.lower() and 'search' not in before.path.lower()


def fetch(session, url, timeout):
    """Status and final url after manual redirects; raises on network errors."""
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        if not public_https(current):
            return None, current
        response = session.head(current, allow_redirects=False, timeout=timeout, headers=HEADERS)
        if response.status_code in RETRY_WITH_GET:
            response = session.get(current, allow_redirects=False, timeout=timeout, headers=HEADERS, stream=True)
            response.close()
        if 300 <= response.status_code < 400 and response.headers.get('location'):
            current = urljoin(current, response.headers['location'])
            continue
        return response.status_code, current
    return None, current


def check_link(url, timeout=5.0, session=None):
    import requests
    if not public_https(url):
        return 'unverified'
    own = session is None
    session = session or requests.Session()
    try:
        status, final = fetch(session, url, timeout)
    except requests.RequestException:
        return 'unverified'
    finally:
        if own:
            session.close()
    if status in DEAD_STATUSES:
        return 'dead'
    if status is not None and 200 <= status < 300:
        return 'moved_away' if final != url and retired(url, final) else 'ok'
    return 'unverified'
