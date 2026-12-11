"""Host page reader for listing leads: lightest method first (skill listing_page_fetch v1).

Tier order, stopping at the first tier that finds this unit on the page:
  1. static   - one GET of the public page; reads visible text plus embedded structured data
                (JSON-LD and JSON data blocks), where many script-drawn price tables keep their data.
  2. rendered - headless Chromium runs the page's scripts (local Playwright install), then the
                same reading. Skipped when no local browser is available.
  (3. provider - the page the hosted search already opened; handled by the caller.)
When the claimed page is a building or manager landing page without this unit, the static tier
also follows up to two of that site's own unit-list links ("Availability", "Floor plans", ...);
the rendered tier then renders the best such link. Each page is fetched once per call, so units
on one availability page share a request.
A page "matches" only when the host itself sees this unit's price, unit label or street number
on it. Model claims never count as host evidence.

Safety: public https only; every redirect hop and its resolved addresses must be public; robots.txt
is honoured; responses are size- and time-limited; no cookies, user data or query context are sent.
Ordinary traces get tier counts only, never URLs or page text.
"""
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
import copy
from threading import Lock
from datetime import datetime, timezone
from html.parser import HTMLParser
import ipaddress
import json
from pathlib import Path
import re
import shutil
import socket
import subprocess
from urllib import robotparser
from urllib.parse import urljoin, urlsplit

from .link_check import DEAD_STATUSES, public_https, retired

USER_AGENT = 'DwellwiseListingReader/1.0 (+local single-user rental advisor)'
HEADERS = {'User-Agent': USER_AGENT, 'Accept': 'text/html,application/xhtml+xml'}
MAX_BYTES = 2_000_000
MAX_REDIRECTS = 4
STATIC_TIMEOUT = 8.0
RENDER_TIMEOUT = 25.0
MAX_RENDERS = 4
BLOCKED_STATUSES = frozenset({401, 403, 429, 503})
ROOT = Path(__file__).resolve().parents[3]
RENDER_SCRIPT = Path(__file__).with_name('render_page.cjs')
# Near one unit row on an availability page.
ADVERSE_NEAR_UNIT = re.compile(r'\b(?:no longer available|off[- ]market|rented|leased|in contract|unavailable|application pending)\b', re.I)
# Whole single-listing page: only strong statements (navigation words like "Rentals" or
# "Photos not available" must not drop a live listing).
ADVERSE_PAGE = re.compile(r'\b(?:this (?:listing|unit|apartment|home|room) (?:is|has been) (?:no longer available|rented|leased|off[- ]market|removed)'
                          r'|no longer available|listing (?:has been )?(?:removed|deactivated)|off[- ]market|in contract)\b', re.I)
AVAILABLE = re.compile(r'\b(?:available (?:now|immediately|today)|immediate(?:ly)?|move[- ]in ready|available\s*(?:on|from)?\s*:?\s*'
                       r'(?:\d{1,2}/\d{1,2}(?:/\d{2,4})?|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2}))', re.I)
MAX_LINKS = 400
MAX_FOLLOW = 2
# Only the alternate link is speculative. Bound that work across all searches.
_ALTERNATE_PAGES = ThreadPoolExecutor(max_workers=2, thread_name_prefix='unit-list')
# A building or manager site's own link to its unit list (skill listing_page_fetch v2).
FOLLOW = re.compile(r'\b(?:availabilit(?:y|ies)|available units|floor[- ]?plans?|floorplans|apartments|residences|units|rooms|'
                    r'pricing|rentals|view (?:units|apartments)|leasing)\b', re.I)
CAPTCHA = re.compile(r'(?:captcha|are you a robot|press & hold|access denied|verify you are human)', re.I)
# The page says its prices are net effective (a free-month concession spread over the lease).
NET_EFFECTIVE = re.compile(r'\bnet[\s-]+effective\b', re.I)
MONTHLY_TOTAL = re.compile(
    r'\b(?:total monthly (?:price|cost|payment|rent)|monthly total (?:price|cost|payment|rent)|'
    r'base rent (?:plus|\+) (?:all )?(?:required|mandatory) (?:monthly )?fees)\b', re.I)
_BASE_AMOUNT = r'\$\s*(\d{1,2},\d{3}|\d{3,5})(?:\.00)?(?!\d|[.,]\d)'
BASE_PRICE = re.compile(
    rf'\b(?:base|gross|contract) rent\s*(?:is|:|[-–])?\s*{_BASE_AMOUNT}'
    rf'|{_BASE_AMOUNT}[ \t]*(?:/mo(?:nth)?)?[ \t]*(?:base|gross|contract) rent\b(?!\s*(?:plus\b|\+|:|\$))', re.I)
# A current rent concession, copied verbatim (e.g. "Up to 1 Month Free", "2 months free rent").
# Match a fraction as a whole before trying an integer. A denominator alone can
# turn a half-month credit into two months. Keep the publisher's exact wording.
_OFFER_AMOUNT = (r'(?:\d+(?:\s+|-))?\d+\s*[/⁄]\s*[1-9]\d*|(?:\d+\s*)?[¼½¾⅓⅔]|'
                 r'\d+(?:\.\d+)?|\.\d+|one|two|three|four|six|eight|half a')
CONCESSION = re.compile(
    rf'(?<![\w$.,/⁄])(?:up to\s+)?(?:{_OFFER_AMOUNT})[\s-]+(?:months?|weeks?)\s+'
    r'(?:(?:of\s+)?free(?:\s+rent)?|(?:of\s+)?rent\s+free)\b|\bfree\s+(?:month|rent)\b', re.I)
PRICE = re.compile(r'\$\s?(\d{1,3}(?:,\d{3})+|\d{3,5})(?:\.\d{2})?(?![\d,])')
# A stated move-in / availability date next to an availability word: "Availability 1.7.2027",
# "Available 11/27/2026", "Available Jan 7, 2027", "Move-in: 2027-02-01", "Available now".
MONTHS = {name: i for i, name in enumerate(('jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'), 1)}
AVAILABLE_ON = re.compile(
    r'\b(?:availab(?:le|ility)|move[- ]in(?: date)?|lease start|date available)\b\s*(?:date)?\s*[:\-–]?\s*(?:on|from|as of|starting)?\s*'
    r'(?P<when>(?P<num>\d{1,2})[./](?P<day>\d{1,2})[./](?P<year>\d{2,4})'
    r'|(?P<iso>\d{4}-\d{2}-\d{2})'
    r'|(?P<mon>jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(?P<mday>\d{1,2})(?:st|nd|rd|th)?,?\s*(?P<myear>\d{4})?'
    r'|now|immediate(?:ly)?|today)', re.I)
AVAILABILITY_COLUMN = re.compile(r'\b(?:availability|available|move[- ]in date|date available)\b', re.I)
BARE_DATE_LINE = re.compile(r'^[ \t]*(\d{1,2}[./]\d{1,2}[./]\d{2,4}|\d{4}-\d{2}-\d{2}|immediate(?:ly)?|available now|now)[ \t]*$', re.I | re.M)
EMAIL = re.compile(r'\b[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,120}\.[A-Za-z]{2,10}\b')
PHONE = re.compile(r'(?<![\d.])(?:\+?1[\s.-]?)?\(?([2-9]\d{2})\)?[\s.-]?(\d{3})[\s.-](\d{4})(?![\d.])')
NOT_CONTACT = re.compile(r'example\.|noreply|no-reply|privacy|abuse|webmaster|\.(?:png|jpe?g|gif|webp|svg)$|sentry|wixpress', re.I)


def stated_availability(window, today=None):
    """The first availability date stated in this text: {'date': ISO or None, 'immediate': bool,
    'text': verbatim}. Numeric dates are US month.day.year. None when nothing is stated."""
    today = today or datetime.now(timezone.utc).date()
    for found in AVAILABLE_ON.finditer(window):
        verbatim = ' '.join(found.group(0).split())[:60]
        if not found.group('num') and not found.group('iso') and not found.group('mon'):
            return {'date': today.isoformat(), 'immediate': True, 'text': verbatim}
        try:
            if found.group('iso'):
                when = datetime.strptime(found.group('iso'), '%Y-%m-%d').date()
            elif found.group('num'):
                year = int(found.group('year'))
                when = datetime(year + 2000 if year < 100 else year, int(found.group('num')), int(found.group('day'))).date()
            else:
                month, day = MONTHS[found.group('mon').casefold()[:3]], int(found.group('mday'))
                year = int(found.group('myear')) if found.group('myear') else today.year
                when = datetime(year, month, day).date()
                if not found.group('myear') and (today - when).days > 60:
                    when = datetime(year + 1, month, day).date()  # "Available Jan 7" seen in late autumn
        except (ValueError, KeyError):
            continue
        if (today - when).days > 400 or (when - today).days > 730:
            continue  # a history row or a typo, not the current offer
        return {'date': max(when, today).isoformat(), 'immediate': when <= today, 'text': verbatim}
    return None


def page_contact(corpus, links):
    """The publisher's phone and email as the page shows them (mailto:/tel: links first)."""
    phone = email = None
    for href, _ in links:
        href = (href or '').strip()
        if not email and href.lower().startswith('mailto:'):
            candidate = href[7:].split('?')[0]
            if EMAIL.fullmatch(candidate) and not NOT_CONTACT.search(candidate):
                email = candidate
        if not phone and href.lower().startswith('tel:'):
            found = PHONE.search(href[4:])
            phone = f'({found.group(1)}) {found.group(2)}-{found.group(3)}' if found else None
    if not email:
        email = next((m.group(0) for m in EMAIL.finditer(corpus) if not NOT_CONTACT.search(m.group(0))), None)
    if not phone:
        found = PHONE.search(corpus)
        phone = f'({found.group(1)}) {found.group(2)}-{found.group(3)}' if found else None
    return {'phone': phone, 'email': email} if phone or email else None


def resolves_public(host):
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except OSError:
        return False
    addresses = {info[4][0] for info in infos}
    return bool(addresses) and all(ipaddress.ip_address(address.split('%')[0]).is_global for address in addresses)


def safe(url):
    return public_https(url) and resolves_public(urlsplit(url).hostname)


_ROW_UNIT = re.compile(r'(?:(?:unit|apt\.?|apartment|residence)\s*)?#?\s*([a-z]*\d+[a-z]*)', re.I)
_ROW_BASE = re.compile(r'(?:monthly )?(?:base|gross|contract) rent')
_ROW_NET = re.compile(r'net[ -]effective(?: monthly)?(?: rent| price)?')
_ROW_TOTAL = re.compile(r'(?:total (?:monthly )?(?:leasing )?(?:price|rent|cost|payment)|monthly total(?: price)?)')
_ROW_PRICE = re.compile(_BASE_AMOUNT + r'(?:\s*/\s*mo(?:nth)?)?', re.I)


def column_price(names, cells, pattern):
    values = [value for name, value in zip(names, cells) if pattern.fullmatch(name)]
    price = _ROW_PRICE.fullmatch(values[0]) if len(values) == 1 else None
    amount = float(price[1].replace(',', '')) if price else None
    return amount if amount and 300 <= amount <= 50000 else None


def index_table(rows, inventory):
    """Keep explicit unit/price columns together, even when markup splits every cell."""
    headers = None
    for cells in rows:
        labels = [cell.casefold().strip(' :#*') for cell in cells]
        units = [i for i, name in enumerate(labels) if name in ('unit', 'apt', 'apartment', 'residence', 'unit number')]
        if units:
            headers = (units[0], labels) if len(units) == 1 else None
            continue
        if not headers or len(cells) != len(headers[1]):
            continue
        column, names = headers
        match = _ROW_UNIT.fullmatch(cells[column])
        if not match or not any(re.search(r'\b(?:rent|price|cost|payment|total|effective)\b', name) for name in names):
            continue
        dates = [value for name, value in zip(names, cells) if AVAILABILITY_COLUMN.fullmatch(name)]
        when = dates[0] if len(dates) == 1 else ''
        inventory.setdefault(match[1].casefold(), []).append({
            'base': column_price(names, cells, _ROW_BASE), 'net': column_price(names, cells, _ROW_NET),
            'total': any(_ROW_TOTAL.fullmatch(name) for name in names),
            'when': when, 'text': ' '.join(cells)})


class _Text(HTMLParser):
    """Visible text plus the contents of JSON data scripts; other scripts and styles are skipped.
    Also keeps (href, anchor text) of links, for following a site's own unit-list link."""
    def __init__(self, inventory=None):
        super().__init__(convert_charrefs=True)
        self.parts, self.skip, self.json = [], 0, False
        self.links, self.anchor = [], None
        self.images = []
        self.primary_photos = []
        self.inventory = inventory
        self.depth = 0
        self.rows = self.row = self.cell = None

    def handle_starttag(self, tag, attrs):
        if self.inventory is not None and not self.skip:
            if tag == 'table':
                self.depth += 1
                self.rows = [] if self.depth == 1 else None
            elif self.rows is not None:
                if tag == 'tr':
                    self.row = [] if len(self.rows) < 1000 else None
                elif tag in ('td', 'th') and self.row is not None:
                    if len(self.row) >= 40 or any(k in ('colspan', 'rowspan') and v != '1' for k, v in attrs):
                        self.row = None
                    else:
                        self.cell = []
        if tag == 'meta' and len(self.images) < 4:
            values = dict(attrs)
            if (values.get('property') or values.get('name') or '').lower() in ('og:image', 'og:image:secure_url', 'og:image:url', 'twitter:image', 'twitter:image:src'):
                self.images.append(values.get('content') or '')
        if tag == 'img' and not self.skip and len(self.primary_photos) < 2:
            values = dict(attrs)
            if (values.get('alt') or '').strip().lower().startswith('primary photo - '):
                self.primary_photos.append(values.get('data-src') or values.get('src') or '')
        if tag == 'a' and len(self.links) < MAX_LINKS:
            href = dict(attrs).get('href')
            self.anchor = [href, []] if href else None
        if tag in ('script', 'style', 'noscript', 'template'):
            kind = (dict(attrs).get('type') or '').lower()
            self.json = tag == 'script' and ('json' in kind or dict(attrs).get('id') == '__NEXT_DATA__')
            self.skip += 0 if self.json else 1
        elif tag in ('br', 'p', 'div', 'li', 'tr', 'td', 'th', 'h1', 'h2', 'h3', 'h4', 'section', 'article'):
            self.parts.append('\n')

    def handle_endtag(self, tag):
        if not self.skip and self.depth:
            if tag == 'table':
                if self.rows:
                    index_table(self.rows, self.inventory)
                self.depth -= 1
                self.rows = self.row = self.cell = None
            elif tag in ('td', 'th') and self.cell is not None:
                if self.row is not None:
                    self.row.append(' '.join(''.join(self.cell).split())[:500])
                self.cell = None
            elif tag == 'tr':
                if self.rows is not None and self.row:
                    self.rows.append(self.row)
                self.row = self.cell = None
        if tag == 'a' and self.anchor:
            self.links.append((self.anchor[0], ' '.join(''.join(self.anchor[1]).split())[:80]))
            self.anchor = None
        if tag in ('script', 'style', 'noscript', 'template'):
            if self.json:
                self.json = False
            elif self.skip:
                self.skip -= 1

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)
            if self.cell is not None and not self.json:
                self.cell.append(data)
            if self.anchor:
                self.anchor[1].append(data)


def parse_html(html, *, inventory=None):
    parser = _Text(inventory)
    try:
        parser.feed(html)
    except Exception:
        pass
    text = ''.join(parser.parts)
    if len(parser.primary_photos) == 1:
        parser.images.extend(parser.primary_photos)
    return re.sub(r'[ \t\r\f\v]+', ' ', text)[:600_000], parser.links, page_images(parser.images)


LOGO = re.compile(r'logo|favicon|icon|sprite|placeholder|default[-_]?share|social[-_]?share', re.I)


def page_images(values):
    """Only publisher-declared covers, with a short list of alternatives for broken URLs."""
    kept = []
    for value in values[:6]:
        if not isinstance(value, str):
            continue
        value = value.strip()
        if not value.startswith('https://') or len(value) > 2000 or value in kept or LOGO.search(value):
            continue
        try:
            if safe(value) and not urlsplit(value).username and not urlsplit(value).password:
                kept.append(value)
        except (ValueError, UnicodeError):
            continue
    return kept[:3]


def corpus_from_html(html):
    return parse_html(html)[0]



def site_of(host):
    """Rough registrable domain (last two labels): enough to keep link following on one site."""
    return '.'.join((host or '').lower().split('.')[-2:])


def unit_list_links(links, page_url, limit=2):
    """The site's own links to its unit list ("Availability", "Floor plans", ...), best first.
    Same site, public https only; the page itself and fragments are skipped."""
    page = urlsplit(page_url)
    scored = []
    for order, (href, text) in enumerate(links):
        url = urljoin(page_url, href).split('#', 1)[0]
        parts = urlsplit(url)
        if not public_https(url) or site_of(parts.hostname) != site_of(page.hostname):
            continue
        if parts.path.rstrip('/') == page.path.rstrip('/') and parts.query == page.query:
            continue
        if FOLLOW.search(f'{text} {parts.path}'):
            # Words in the visible anchor text beat words only in the path.
            scored.append((0 if FOLLOW.search(text) else 1, order, url))
    seen, picked = set(), []
    for _, _, url in sorted(scored):
        if url not in seen:
            seen.add(url)
            picked.append(url)
    return picked[:limit]


def rent_pattern(rent):
    whole = int(round(rent))
    digits = f'{whole:,}'.replace(',', ',?')
    return re.compile(rf'(?<![\d.,]){digits}(?:\.0{{1,2}})?(?![\d])')


def unit_token(label):
    """Core unit token: 'APT 1237' -> '1237', '#5M' -> '5m', 'Unit 4B' -> '4b'."""
    if not label:
        return None
    tokens = re.findall(r'[a-z]*\d+[a-z]*', label.casefold())
    return tokens[-1] if tokens else None


def house_number(address):
    match = re.match(r'\s*(\d+(?:-\d+)?)\s+\S', address or '')
    return match.group(1) if match else None


_UNIT_MARK = re.compile(r'(?<!\w)(?:#|(?:unit|apt\.?|apartment|residence)\s*#?)\s*([a-z]*\d+[a-z]*)(?!\w)', re.I)
_GENERAL_OFFER = re.compile(r'\b(?:select(?:ed)? (?:units|apartments|homes|residences|leases)|building[- ]wide|other units|on select|up to .{0,30} on select)\b', re.I)


def unit_offer(corpus, claim, token, matched):
    """An inventory banner and another apartment's promotion cannot establish this unit's terms."""
    if not matched or not CONCESSION.search(corpus):
        return None
    corpus = re.split(r'\b(?:similar listings|other apartments|apartments in this building|listing history|rental history)\b',
                      corpus, 1, flags=re.I)[0]
    labels = {m.group(1).casefold() for m in _UNIT_MARK.finditer(corpus)}
    # A building URL may be described as a single listing by the search model.
    # Its masthead still cannot establish which apartment receives a promotion.
    path = urlsplit(claim.get('url') or '').path
    inventory = (claim.get('page_type') == 'unit_on_availability_page' or claim.get('followed_inventory')
                 or re.fullmatch(r'/buildings?/[^/]+/?', path, re.I)
                 or re.search(r'/(?:availability|floor-?plans)/?$', path, re.I))
    if inventory or len(labels) > 1 or (token and labels and token not in labels):
        if not token:
            return None
        # Start at the unit token, never at the preceding banner. Tables may have no blank lines.
        pattern = re.compile(rf'(?<![\w$.,]){re.escape(token)}(?!\w)', re.I)
        blocks = []
        for match in pattern.finditer(corpus):
            tail = corpus[match.end():match.end()+200]
            tail = re.split(r'\n\s*\n|\n[ \t]*[a-z]*\d+[a-z]*[ \t]+(?:\$|studio\b|\d+\s*bed)', tail, 1, flags=re.I)[0]
            blocks.append(_UNIT_MARK.split(tail, 1)[0])
    else:
        if token and not re.search(rf'(?<!\w){re.escape(token)}(?!\w)', corpus, re.I):
            return None
        blocks = [corpus]
    for block in blocks:
        offer = CONCESSION.search(block)
        if offer and not _GENERAL_OFFER.search(block[max(0, offer.start()-60):offer.end()+65]):
            return ' '.join(offer.group().split())[:80]
    return None


def match_unit(corpus, claim, inventory=None):
    """What the host itself sees about this unit on the page."""
    text = corpus.casefold()
    rent = claim.get('listed_rent')
    net = claim.get('net_effective_rent')
    token = unit_token(claim.get('unit_label'))
    number = house_number(claim.get('address_text'))
    address_seen = bool(number and re.search(rf'(?<![\d-]){re.escape(number)}(?![\d-])', text))
    if inventory and token and _ROW_UNIT.fullmatch((claim.get('unit_label') or '').strip()) and token in inventory:
        rows = inventory[token]
        bases = {row['base'] for row in rows}
        prices = sorted(bases) if len(bases) == 1 and None not in bases else []
        nets = {row['net'] for row in rows}
        net_price = nets.pop() if len(nets) == 1 else None
        dates = {row['when'] for row in rows}
        label = dates.pop() if len(dates) == 1 else ''
        when = stated_availability('availability ' + label)
        if when:
            when['text'] = label[:60]
        offers = {unit_offer(row['text'], {**claim, 'followed_inventory': True}, token, True) for row in rows}
        adverse = any(ADVERSE_NEAR_UNIT.search(row['text']) or re.search(r'\bnot available\b', row['when'], re.I)
                      for row in rows)
        return {'matched': True, 'unit_confirmed': True, 'address_confirmed': address_seen if number else None,
                'adverse': adverse or (claim.get('page_type') == 'single_listing' and page_says_gone(text)),
                'row_prices': prices, 'rent_confirmed': rent in prices, 'net_rent_confirmed': bool(net and net == net_price),
                'table_prices': {'base': prices[0] if prices else None, 'net': net_price},
                'monthly_total_page': any(row['total'] for row in rows),
                'net_effective_page': bool(net_price and not prices),
                'available_on': when, 'available_label': label[:60] if when else None,
                'concession_text': offers.pop() if len(offers) == 1 else None}
    rent_seen = bool(rent and rent_pattern(rent).search(corpus))
    net_seen = bool(net and rent_pattern(net).search(corpus))
    unit_seen = bool(token and re.search(rf'(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])', text))
    row_prices = []
    if claim.get('page_type') == 'unit_on_availability_page':
        matched = unit_seen
        window = window_around(text, token) if unit_seen else ''
        # The prices in this unit's own row, as the host reads them (the model may have left rent empty).
        row_prices = sorted({float(found.group(1).replace(',', '')) for found in PRICE.finditer(window)
                             if 300 <= float(found.group(1).replace(',', '')) <= 50000})
        # Another unit in the same inventory cannot substantiate this unit's rent.
        rent_seen = rent in row_prices
        net_seen = net in row_prices
    else:
        matched = rent_seen or net_seen or unit_seen or address_seen
        window = text
    total_page = bool(MONTHLY_TOTAL.search(' '.join(text.split())))
    if total_page:
        # A single unlabeled row price may be inclusive of fees. Only an explicit
        # base amount can be used for a base-rent budget; never subtract unknown fees.
        bases = {float((m[1] or m[2]).replace(',', '')) for m in BASE_PRICE.finditer(window)}
        bases = {value for value in bases if 300 <= value <= 50000}
        row_prices = sorted(bases) if len(bases) == 1 else []
        rent_seen = rent in row_prices
        net_seen = False
    adverse = bool(ADVERSE_NEAR_UNIT.search(window)) if claim.get('page_type') == 'unit_on_availability_page' else page_says_gone(text)
    label = AVAILABLE.search(window)
    # Only this unit's row on an availability page; a whole single-listing page otherwise.
    available_on = stated_availability(window) if matched else None
    if matched and available_on is None and claim.get('page_type') == 'unit_on_availability_page' and AVAILABILITY_COLUMN.search(corpus):
        # A table with an "Availability" column: the row shows only "1.7.2027" or "Immediate".
        bare = BARE_DATE_LINE.search(window)
        available_on = stated_availability('availability ' + bare.group(1)) if bare else None
    return {'matched': matched, 'rent_confirmed': rent_seen, 'net_rent_confirmed': net_seen,
            'unit_confirmed': unit_seen if token else None,
            'address_confirmed': address_seen if number else None, 'adverse': adverse,
            'available_label': ' '.join(label.group(0).split())[:60] if label else None,
            'row_prices': row_prices, 'net_effective_page': not total_page and bool(NET_EFFECTIVE.search(corpus)),
            'monthly_total_page': total_page,
            'concession_text': unit_offer(corpus, claim, token, matched),
            'available_on': available_on}


HISTORY_DATE = re.compile(r'\b\d{1,2}/\d{1,2}/\d{2,4}\b|\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.? \d{1,2},? \d{4}\b')


def page_says_gone(text):
    """A current removal statement. Rows of a dated price/listing history ("6/11/2025 · In contract")
    describe past events and are ignored."""
    for found in ADVERSE_PAGE.finditer(text):
        context = text[max(0, found.start() - 60):found.end() + 60]
        if not HISTORY_DATE.search(context):
            return True
    return False


def window_around(text, token, before=40, after=160, limit=6):
    """Roughly the unit's own row(s): a little before each mention of the label, then up to the
    next blank line. Every mention counts (the label may appear in structured data and in a table)."""
    windows = []
    for found in list(re.finditer(rf'(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])', text))[:limit]:
        tail = re.split(r'\n\s*\n', text[found.end():found.end() + after], maxsplit=1)[0]
        tail = _UNIT_MARK.split(tail, 1)[0]
        tail = re.split(r'\n[ \t]*[a-z]*\d+[a-z]*[ \t]+(?:\$|studio\b|\d+\s*bed)', tail, 1, flags=re.I)[0]
        head = text[max(0, found.start() - before):found.start()].rsplit('\n', 1)[-1]
        if _UNIT_MARK.search(head):
            head = ''
        windows.append(head + text[found.start():found.end()] + tail)
    return '\n\n'.join(windows)


class PageReader:
    """read_many(items) -> {key: result}. Each item: key, url, page_type, unit_label, listed_rent, address_text."""
    def __init__(self, *, session_factory=None, renderer='auto', workers=6):
        self.session_factory = session_factory
        self.renderer = self._local_renderer() if renderer == 'auto' else renderer
        self.workers = workers
        self.robots = {}
        self.robots_lock = Lock()

    @staticmethod
    def _local_renderer():
        node = shutil.which('node')
        modules = ROOT / 'frontend' / 'node_modules' / '@playwright' / 'test'
        if not node or not modules.is_dir() or not RENDER_SCRIPT.is_file():
            return None
        def render(url):
            proc = subprocess.run([node, str(RENDER_SCRIPT), url], cwd=ROOT / 'frontend', capture_output=True,
                                  timeout=RENDER_TIMEOUT, encoding='utf-8', errors='replace')
            if proc.returncode != 0:
                return {'status': 'error'}
            return json.loads(proc.stdout.strip().splitlines()[-1])
        return render

    def _session(self):
        import requests
        return self.session_factory() if self.session_factory else requests.Session()

    def allowed(self, session, url):
        parts = urlsplit(url)
        origin = f'{parts.scheme}://{parts.hostname}'
        # All workers hitting the same publisher share one in-flight rules fetch.
        # Never hold the lock during I/O or block other publishers.
        with self.robots_lock:
            pending = self.robots.get(origin)
            owner = pending is None
            if owner:
                pending = self.robots[origin] = Future()
        if owner:
            rules = robotparser.RobotFileParser()
            try:
                response = session.get(origin + '/robots.txt', timeout=5, headers=HEADERS, allow_redirects=False)
                rules.parse(response.text.splitlines() if response.status_code == 200 else [])
            except Exception:
                rules.parse([])
            pending.set_result(rules)
        return pending.result().can_fetch(USER_AGENT, url)

    def static(self, url):
        import requests
        session = self._session()
        try:
            if not safe(url):
                return {'status': 'unsafe'}
            if not self.allowed(session, url):
                return {'status': 'robots_disallowed'}
            current = url
            for _ in range(MAX_REDIRECTS + 1):
                if not safe(current):
                    return {'status': 'unsafe'}
                response = session.get(current, timeout=STATIC_TIMEOUT, headers=HEADERS, allow_redirects=False, stream=True)
                if 300 <= response.status_code < 400 and response.headers.get('location'):
                    current = urljoin(current, response.headers['location'])
                    response.close()
                    continue
                break
            else:
                return {'status': 'error'}
            if response.status_code in DEAD_STATUSES:
                return {'status': 'dead'}
            if response.status_code in BLOCKED_STATUSES:
                return {'status': 'blocked'}
            if not 200 <= response.status_code < 300:
                return {'status': 'error'}
            if current != url and retired(url, current):
                return {'status': 'moved_away'}
            chunks, size = [], 0
            for chunk in response.iter_content(65536):
                chunks.append(chunk)
                size += len(chunk)
                if size > MAX_BYTES:
                    break
            body = b''.join(chunks)
            response.close()
            html = body[:MAX_BYTES].decode(response.encoding or 'utf-8', errors='replace')
            if CAPTCHA.search(html[:20000]) and len(html) < 60000:
                return {'status': 'blocked'}
            inventory = {}
            corpus, links, images = parse_html(html, inventory=inventory)
            return {'status': 'ok', 'corpus': corpus, 'inventory': inventory, 'links': unit_list_links(links, current), 'final_url': current,
                    'images': images, 'contact': page_contact(corpus, links)}
        except requests.RequestException:
            return {'status': 'error'}
        finally:
            session.close()

    def rendered(self, url):
        if self.renderer is None:
            return {'status': 'not_available'}
        if not safe(url):
            return {'status': 'unsafe'}
        try:
            page = self.renderer(url)
        except (subprocess.TimeoutExpired, OSError, ValueError):
            return {'status': 'error'}
        if page.get('status') != 'ok':
            return {'status': page.get('status') or 'error'}
        if CAPTCHA.search(page.get('text', '')[:3000]) and len(page.get('text', '')) < 4000:
            return {'status': 'blocked'}
        corpus = (page.get('text') or '') + '\n' + '\n'.join(page.get('json') or [])
        inventory = {}
        for rows in page.get('tables', []):
            index_table(rows, inventory)
        return {'status': 'ok', 'corpus': corpus[:600_000], 'inventory': inventory, 'final_url': page.get('final_url'),
                'images': page_images(page.get('images') or []),
                'contact': page_contact(corpus[:600_000], [])}

    def fetch(self, tier, url):
        """One fetch per (tier, url) per read_many call: units on one availability page share it."""
        key = (tier, url)
        with self.lock:
            pending = self.cache.get(key)
            if pending is None:
                pending = self.cache[key] = Future()
                owner = True
            else:
                owner = False
        if owner:
            try:
                pending.set_result(self.static(url) if tier == 'static' else self.rendered(url))
            except Exception:
                pending.set_result({'status': 'error'})
        return pending.result()

    @staticmethod
    def matched(tier, attempts, seen, page_url=None, page=None):
        # The publisher's phone/email as the matched page shows them (for "contact the building").
        return {'status': 'matched', 'tier': tier, 'attempts': attempts, **seen, 'contact': (page or {}).get('contact'),
                'page_url': page_url, 'fetched_at': datetime.now(timezone.utc).isoformat()}

    def read_static(self, item):
        """Tier 1: the claimed page, then up to MAX_FOLLOW of the site's own unit-list links on it."""
        page = self.fetch('static', item['url'])
        attempts = [{'tier': 'static', 'status': page['status']}]
        if page['status'] in ('dead', 'moved_away'):
            return {'status': page['status'], 'tier': 'static', 'attempts': attempts}
        if page['status'] != 'ok':
            return {'status': 'unread', 'tier': None, 'attempts': attempts, 'render_url': item['url']}
        seen = match_unit(page['corpus'], item, page.get('inventory'))
        if seen['matched']:
            # A single-unit page's own preview image is that unit's photo. An availability page's
            # image shows the building, not the unit, so it is not used.
            if item.get('page_type') != 'unit_on_availability_page' and 'table_prices' not in seen:
                seen = {**seen, 'page_photos': page.get('images') or []}
            return self.matched('static', attempts, seen, page=page)
        attempts[-1]['status'] = 'no_match'
        links = (page.get('links') or [])[:MAX_FOLLOW]
        # Prefer the first source even if the alternate arrives sooner. Fetch
        # the first on this worker so a slow alternate cannot delay a match.
        alternate = _ALTERNATE_PAGES.submit(self.fetch, 'static', links[1]) if len(links) == 2 else None
        for index, link in enumerate(links):
            # If the alternate is still queued, take it over on this worker.
            if index == 1 and alternate is not None and not alternate.cancel():
                followed = alternate.result()
            else:
                followed = self.fetch('static', link)
            attempts.append({'tier': 'static', 'status': followed['status'], 'followed': True})
            if followed['status'] == 'ok':
                seen = match_unit(followed['corpus'], {**item, 'followed_inventory': True}, followed.get('inventory'))
                if seen['matched']:
                    if index == 0 and alternate is not None:
                        alternate.cancel()
                    return self.matched('static', attempts, seen, followed.get('final_url') or link,
                                        page={'contact': followed.get('contact') or page.get('contact')})
                attempts[-1]['status'] = 'no_match'
        # A unit list drawn by scripts: render the site's unit-list page rather than its landing page.
        return {'status': 'unread', 'tier': None, 'attempts': attempts, 'render_url': links[0] if links else item['url']}

    def read_rendered(self, item, previous):
        url = previous.get('render_url') or item['url']
        page = self.fetch('rendered', url)
        attempts = previous['attempts'] + [{'tier': 'rendered', 'status': page['status'], **({'followed': True} if url != item['url'] else {})}]
        if page['status'] == 'ok':
            seen = match_unit(page['corpus'], item, page.get('inventory'))
            if seen['matched']:
                if (item.get('page_type') == 'single_listing' and url == item['url']
                        and 'table_prices' not in seen and not retired(url, page.get('final_url') or url)):
                    seen = {**seen, 'page_photos': page.get('images') or []}
                return self.matched('rendered', attempts, seen, (page.get('final_url') or url) if url != item['url'] else None, page=page)
            attempts[-1]['status'] = 'no_match'
        return {'status': 'unread', 'tier': None, 'attempts': attempts}

    def read_many(self, items, *, on_match=None):
        if not items:
            return {}
        # The default reader is shared across turns: each call gets its own page cache.
        run = copy.copy(self)
        run.cache, run.lock = {}, Lock()
        return run._read_many(items, on_match)

    def _read_many(self, items, on_match):
        # Report completed matches on the calling thread. Completion order must
        # never decide which pages get the limited render slots or final order.
        first = {}
        def collect(pool, read, batch):
            pending = {pool.submit(read, item): item['key'] for item in batch}
            for future in as_completed(pending):
                result = first[pending[future]] = future.result()
                if on_match and result['status'] == 'matched':
                    on_match(first.copy())

        with ThreadPoolExecutor(max_workers=min(self.workers, len(items))) as pool:
            collect(pool, self.read_static, items)
        # Rendering is heavier: only for pages the static read could not use, at most MAX_RENDERS pages.
        retry, pages = [], set()
        for item in items:
            result = first[item['key']]
            if result['status'] != 'unread' or result['attempts'][0]['status'] in ('unsafe', 'robots_disallowed'):
                continue
            url = result.get('render_url') or item['url']
            if url not in pages and len(pages) >= MAX_RENDERS:
                continue
            pages.add(url)
            retry.append(item)
        if retry and self.renderer is not None:
            with ThreadPoolExecutor(max_workers=2) as pool:
                collect(pool, lambda item: self.read_rendered(item, first[item['key']]), retry)
        for result in first.values():
            result.pop('render_url', None)
        return {item['key']: first[item['key']] for item in items}
