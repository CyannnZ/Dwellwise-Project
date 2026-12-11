"""Host page reader (skill listing_page_fetch): lightest tier first, offline fakes only."""
import io
import unittest
from unittest.mock import patch

from backend.app.tools.page_reader import PageReader, corpus_from_html, match_unit

PAGE = 'https://www.acme-residential.com/availability'


class Response:
    def __init__(self, status=200, body='', location=None):
        self.status_code, self.headers = status, ({'location': location} if location else {})
        self.raw, self.encoding, self.text = io.BytesIO(body.encode()), 'utf-8', body

    def iter_content(self, size):
        while chunk := self.raw.read(size):
            yield chunk

    def close(self):
        pass


class Session:
    def __init__(self, pages, robots='User-agent: *\nAllow: /'):
        self.pages, self.robots, self.requests = pages, robots, []

    def get(self, url, **kwargs):
        self.requests.append(url)
        if url.endswith('/robots.txt'):
            return Response(200, self.robots)
        page = self.pages.get(url, Response(404))
        # A fresh body per request, like a real server.
        return Response(page.status_code, page.text, page.headers.get('location'))

    def close(self):
        pass


STATIC_TABLE = """<html><head><script>var tracker=1;</script>
<script type="application/ld+json">{"@type":"Apartment","name":"Unit 4B","offers":{"price":2500}}</script></head>
<body><h1>Acme Residences</h1><table><tr><td>Unit 4B</td><td>$2,500</td><td>Available Now</td></tr>
<tr><td>Unit 2A</td><td>$2,300</td><td>Leased</td></tr></table></body></html>"""
SCRIPT_ONLY = '<html><body><div id="app">Loading availability…</div><script src="/app.js"></script></body></html>'


def claim(**extra):
    row = {'key': (PAGE, '4b'), 'url': PAGE, 'page_type': 'unit_on_availability_page', 'unit_label': 'Unit 4B',
           'listed_rent': 2500.0, 'address_text': '9 Ditmars Blvd'}
    row.update(extra)
    return row


class PageReaderTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('backend.app.tools.page_reader.resolves_public', return_value=True))
        self.enterContext(patch('requests.sessions.Session.request', side_effect=AssertionError('No real network')))

    def reader(self, pages, renderer=None, robots='User-agent: *\nAllow: /'):
        session = Session(pages, robots)
        return PageReader(session_factory=lambda: session, renderer=renderer), session

    def test_static_reads_visible_text_and_json_ld_but_not_other_scripts(self):
        corpus = corpus_from_html(STATIC_TABLE)
        self.assertIn('"price":2500', corpus.replace(' ', ''))
        self.assertNotIn('tracker', corpus)
        reader, _ = self.reader({PAGE: Response(200, STATIC_TABLE)}, renderer=lambda url: self.fail('render not needed'))
        result = reader.read_many([claim()])[(PAGE, '4b')]
        self.assertEqual((result['status'], result['tier']), ('matched', 'static'))
        self.assertTrue(result['rent_confirmed'] and result['unit_confirmed'])
        self.assertFalse(result['adverse'])
        self.assertEqual(result['available_label'].lower(), 'available now')

    def test_inventory_headers_bind_nested_cells_to_exact_unit_once(self):
        html = """<p>Up to 2 months free on select apartments</p>
        <table><thead><tr><th>Unit</th><th> Base rent </th><th>Availability</th><th></th></tr></thead>
        <tbody><tr><th> 4I </th>

        <td> <span>$3,088</span> </td>

        <td><span><i></i> Now </span></td><td><button>Apply</button></td></tr>
        <tr><th>14I</th><td>$3,775</td><td>Dec 30</td><td>View</td></tr>
        <tr><th>24I</th><td>$3,800</td><td>Leased</td><td>1 month free</td></tr></tbody></table>"""
        reader, session = self.reader({PAGE: Response(200, html)})
        rows = reader.read_many([claim(key=k, unit_label='#' + k, listed_rent=3088) for k in ('4I', '14I', '24I')])
        self.assertEqual(session.requests.count(PAGE), 1)
        self.assertTrue(rows['4I']['rent_confirmed'])
        self.assertTrue(rows['4I']['available_on']['immediate'])
        self.assertIsNone(rows['4I']['concession_text'])
        self.assertFalse(rows['14I']['rent_confirmed'])
        self.assertEqual(rows['14I']['row_prices'], [3775])
        self.assertTrue(rows['14I']['available_on']['date'].endswith('-12-30'))
        self.assertFalse(rows['14I']['adverse'])
        self.assertTrue(rows['24I']['adverse'])

    def test_table_does_not_promote_totals_ranges_or_ambiguous_prices(self):
        for header, price, extra, expected in [
            ('Total Price', '$3,695', '', []),
            ('Base rent', '$3,695+', '', []),
            ('Base rent', '$3,695 – $3,795', '', []),
            ('Base rent', '$3,695', '<tr><td>$3,795</td><th>4B</th></tr>', []),
            ('Base rent', '$3,695', '<tr><td>$3,795</td><th>14B</th></tr>', [3695]),
        ]:
            with self.subTest(header=header, price=price, extra=extra):
                html = f'<table><tr><th>{header}</th><th>Unit</th></tr><tr><td>{price}</td><th>4B</th></tr>{extra}</table>'
                reader, _ = self.reader({PAGE: Response(200, html)})
                row = reader.read_many([claim(key=1, listed_rent=3695)])[1]
                self.assertEqual(row['row_prices'], expected)
                self.assertEqual(row['rent_confirmed'], bool(expected))
                self.assertEqual(row['monthly_total_page'], header == 'Total Price')

    def test_rendered_table_separates_base_and_total_in_either_order(self):
        rendered = {'status': 'ok', 'final_url': PAGE, 'text': '4B $3,695 $3,500',
                    'tables': [[['Total Price', 'Unit', 'Gross Rent'], ['$3,695', '4B', '$3,500']]]}
        reader, _ = self.reader({PAGE: Response(200, SCRIPT_ONLY)}, renderer=lambda url: rendered)
        row = reader.read_many([claim(key=1, listed_rent=3695)])[1]
        self.assertEqual(row['tier'], 'rendered')
        self.assertFalse(row['rent_confirmed'])
        self.assertEqual(row['row_prices'], [3500])

    def test_single_listing_page_preview_image_becomes_the_unit_photo(self):
        listing = 'https://www.acme-residential.com/listing/4b'
        head = ('<meta property="og:image" content="https://cdn.acme.com/units/4b-living.jpg">'
                '<meta name="twitter:image" content="https://cdn.acme.com/brand/logo.png">')
        body = f'<html><head>{head}</head><body><h1>Unit 4B</h1><p>$2,500 / month</p><p>9 Ditmars Blvd</p></body></html>'
        reader, _ = self.reader({listing: Response(200, body)})
        single = reader.read_many([claim(key=(listing, '4b'), url=listing, page_type='single_listing')])[(listing, '4b')]
        self.assertEqual(single['status'], 'matched')
        self.assertEqual(single['page_photos'], ['https://cdn.acme.com/units/4b-living.jpg'])
        # An availability page's preview image shows the building, not the unit.
        page = STATIC_TABLE.replace('<head>', '<head>' + head)
        reader, _ = self.reader({PAGE: Response(200, page)})
        self.assertNotIn('page_photos', reader.read_many([claim()])[(PAGE, '4b')])

    def test_leased_neighbour_row_marks_only_that_unit(self):
        reader, _ = self.reader({PAGE: Response(200, STATIC_TABLE)})
        leased = reader.read_many([claim(key=(PAGE, '2a'), unit_label='2A', listed_rent=2300.0)])[(PAGE, '2a')]
        self.assertTrue(leased['adverse'])
        live = reader.read_many([claim()])[(PAGE, '4b')]
        self.assertFalse(live['adverse'])

    def test_script_drawn_table_falls_back_to_rendering(self):
        rendered = {'status': 'ok', 'final_url': PAGE, 'text': 'Unit 4B  $2,500 / mo  Available 12/1', 'json': []}
        calls = []
        reader, _ = self.reader({PAGE: Response(200, SCRIPT_ONLY)}, renderer=lambda url: calls.append(url) or rendered)
        result = reader.read_many([claim()])[(PAGE, '4b')]
        self.assertEqual((result['status'], result['tier']), ('matched', 'rendered'))
        self.assertEqual([attempt['tier'] for attempt in result['attempts']], ['static', 'rendered'])
        self.assertEqual(result['attempts'][0]['status'], 'no_match')
        self.assertEqual(calls, [PAGE])

    def test_unreadable_page_without_a_browser_stays_unread(self):
        reader, _ = self.reader({PAGE: Response(200, SCRIPT_ONLY)}, renderer=None)
        result = reader.read_many([claim()])[(PAGE, '4b')]
        self.assertEqual(result['status'], 'unread')

    def test_model_price_is_not_taken_on_trust(self):
        page = '<p>Unit 4B · 1 bed · $2,750 per month</p>'
        reader, _ = self.reader({PAGE: Response(200, page)})
        result = reader.read_many([claim()])[(PAGE, '4b')]
        self.assertEqual(result['status'], 'matched')
        self.assertFalse(result['rent_confirmed'])

    def test_blocked_dead_robots_and_private_redirects(self):
        cases = {
            'blocked': Response(403), 'dead': Response(404),
            'private': Response(302, location='https://127.0.0.1/admin'),
        }
        for name, response in cases.items():
            with self.subTest(name):
                reader, _ = self.reader({PAGE: response})
                result = reader.read_many([claim()])[(PAGE, '4b')]
                expected = {'blocked': ('unread', 'blocked'), 'dead': ('dead', 'dead'), 'private': ('unread', 'unsafe')}[name]
                self.assertEqual((result['status'], result['attempts'][0]['status']), expected)
        reader, session = self.reader({PAGE: Response(200, STATIC_TABLE)}, robots='User-agent: *\nDisallow: /',
                                      renderer=lambda url: self.fail('robots must stop every tier'))
        result = reader.read_many([claim()])[(PAGE, '4b')]
        self.assertEqual(result['attempts'], [{'tier': 'static', 'status': 'robots_disallowed'}])
        self.assertNotIn(PAGE, session.requests)

    def test_single_listing_matches_by_rent_or_street_number_and_strong_removal_text(self):
        corpus = 'Photos not available. Rentals near you. 12-34 31st St · $2,400'
        seen = match_unit(corpus, {'page_type': 'single_listing', 'listed_rent': 2400.0, 'unit_label': None, 'address_text': '12-34 31st St'})
        self.assertTrue(seen['matched'] and seen['rent_confirmed'] and seen['address_confirmed'])
        self.assertFalse(seen['adverse'])
        gone = match_unit('This listing is no longer available. $2,400', {'page_type': 'single_listing', 'listed_rent': 2400.0})
        self.assertTrue(gone['adverse'])
        # A dated price-history row is a past event, not the current status (seen live on StreetEasy).
        history = 'Available now · $2,600\nPrice history\n6/23/2025 | $2,600 | Listed\n6/11/2025 | $2,600 | In contract\n'
        relisted = match_unit(history, {'page_type': 'single_listing', 'listed_rent': 2600.0})
        self.assertFalse(relisted['adverse'])
        self.assertEqual(relisted['available_label'].lower(), 'available now')
        # Labels split across table cells come back on one line (seen live: "available\n12/1/2026").
        split = match_unit('#1 · $3,150\nAvailable\n12/1/2026', {'page_type': 'single_listing', 'listed_rent': 3150.0})
        self.assertEqual(split['available_label'].lower(), 'available 12/1/2026')

    def test_monthly_total_is_not_base_and_neighbour_cannot_supply_a_price(self):
        claim = {'page_type': 'unit_on_availability_page', 'unit_label': '24L', 'listed_rent': 3190}
        row = 'Apartment 24L 450 sqft $3,190/mo Available now'
        seen = match_unit('Total monthly price · Base rent plus required monthly fees\n' + row +
                          '\nApartment 25A Base rent $3,550', claim)
        self.assertTrue(seen['monthly_total_page'])
        self.assertFalse(seen['rent_confirmed'])
        self.assertEqual(seen['row_prices'], [])
        inclusive = match_unit('Apartment 24L $3,190/mo Base rent plus required monthly fees', claim)
        self.assertEqual(inclusive['row_prices'], [])
        split = match_unit('Total monthly price\n' + row + ' Base rent: $3,100', claim)
        self.assertEqual(split['row_prices'], [3100])
        self.assertFalse(split['rent_confirmed'])
        adjacent = match_unit('Apartment 24L $3,210\nApartment 25A $3,190 leased', claim)
        self.assertFalse(adjacent['rent_confirmed'] or adjacent['adverse'])
        self.assertEqual(adjacent['row_prices'], [3210])

    def test_explicit_base_rent_is_scoped_to_each_inventory_row(self):
        page = ('Total monthly price includes mandatory fees\n'
                'Apartment 24L $3,190/mo Base rent: $3,100. Available now\n'
                'Apartment 25A $3,400/mo ($3,300 base rent) Available now\n'
                'Apartment 25B $3,750/mo Available now')
        for unit, expected in [('24L', [3100]), ('25A', [3300]), ('25B', [])]:
            row = match_unit(page, {'page_type': 'unit_on_availability_page', 'unit_label':unit})
            self.assertEqual(row['row_prices'], expected, unit)

    def test_unit_row_price_net_effective_footnote_and_concession_are_read_from_the_page(self):
        corpus = ('Now Offering up to 1 Month Free! Schedule your Tour Today!\n\nTower Residence Bed/Bath Price*\n\n'
                  'SOUTH\nRESIDENCE \n2109\nStudio / 1 BATH\n$3,690*\nView Fees\n\n'
                  'NORTH\nRESIDENCE \n5328\n1 Bedroom / 1 BATH\n$4,022*\nView Fees\n\n'
                  '*Rents reflect net effective pricing. Prices and concessions are subject to change.')
        seen = match_unit(corpus, {'page_type': 'unit_on_availability_page', 'unit_label': 'RESIDENCE 2109', 'listed_rent': None})
        self.assertTrue(seen['matched'])
        self.assertEqual(seen['row_prices'], [3690.0])
        self.assertTrue(seen['net_effective_page'])
        self.assertIsNone(seen['concession_text'])  # banner above the whole building's inventory
        plain = match_unit('Unit 4B\n$2,950 / month\n\nUnit 5C\n$3,100', {'page_type': 'unit_on_availability_page', 'unit_label': '4B'})
        self.assertEqual((plain['row_prices'], plain['net_effective_page'], plain['concession_text']), ([2950.0], False, None))

    def test_offers_require_the_same_unit_and_omit_building_promotions(self):
        for text in ['2 months free!\nUnit 4B $2,500\nUnit 5C $2,600',
                     'Unit 4B $2,500\nUnit 5C $2,600 2 months free',
                     'Unit 4B $2,500\n2 months free on select apartments',
                     'Unit 4B $2,500\n5C $2,600 2 months free',
                     'Unit 5C $2,500 2 months free']:
            self.assertIsNone(match_unit(text,claim())['concession_text'],text)
        text='2 months free!\nUnit 4B $2,500 1/2 month free\nUnit 5C $2,600 2 months free'
        self.assertEqual(match_unit(text,claim())['concession_text'],'1/2 month free')
        self.assertEqual(match_unit(text,claim(page_type='single_listing'))['concession_text'],'1/2 month free')
        self.assertIsNone(match_unit('Unit 4B $2,500\nSimilar Listings\n2 months free',claim(page_type='single_listing'))['concession_text'])
        building = claim(page_type='single_listing', url='https://example.org/building/tower')
        self.assertIsNone(match_unit('2 months free!\nUnit 4B $2,500', building)['concession_text'])
        self.assertEqual(match_unit('2 months free!\nUnit 4B $2,500 1/2 month free', building)['concession_text'],
                         '1/2 month free')

    def test_fractional_free_rent_keeps_the_whole_publisher_amount(self):
        for amount in ('1/2', '1 / 2', '1⁄2', '½', '1½', '1 1/2', '1-1/2', '0.5', '.5', '2', 'Up to 1/2'):
            with self.subTest(amount=amount):
                offer = amount + ' Months Free'
                seen = match_unit('Unit 4B $2,500 1 Month OP and ' + offer + ' Later: 0.5 month free.', claim())
                self.assertEqual(seen['concession_text'], offer)
        for offer in ('1/2 month rent free', '1/2 month of free rent', 'Half a month free', '2 weeks free'):
            self.assertEqual(match_unit('Unit 4B $2,500 ' + offer, claim())['concession_text'], offer)
            self.assertIsNone(match_unit(offer, claim())['concession_text'])
        self.assertIsNone(match_unit('Unit 4B $2,500 1 Month OP', claim())['concession_text'])

    def test_parallel_unit_links_keep_source_priority_and_reuse_results(self):
        from threading import Barrier
        home = PAGE.rsplit('/', 1)[0]
        other = home + '/floorplans'
        landing = '<a href="/availability">Availability</a><a href="/floorplans">Floor Plans</a>'
        reader, session = self.reader({home: Response(200, landing), PAGE: Response(200, STATIC_TABLE),
                                       other: Response(200, STATIC_TABLE)})
        both = Barrier(2, timeout=3)
        get = session.get

        def concurrent(url, **kwargs):
            response = get(url, **kwargs)
            if url in (PAGE, other):
                both.wait()
            return response

        session.get = concurrent
        items = [claim(key=unit, url=home, unit_label=unit) for unit in ('4B', '2A')]
        results = reader.read_many(items)
        for result in results.values():
            self.assertEqual(result['page_url'], PAGE)
        for url in (home, PAGE, other, home + '/robots.txt'):
            self.assertEqual(session.requests.count(url), 1)

    def test_slow_alternate_does_not_block_first_match(self):
        from threading import Event
        from concurrent.futures import ThreadPoolExecutor
        home = PAGE.rsplit('/', 1)[0]
        other = home + '/floorplans'
        landing = '<a href="/availability">Availability</a><a href="/floorplans">Floor Plans</a>'
        reader, session = self.reader({home: Response(200, landing), PAGE: Response(200, STATIC_TABLE)})
        started, release, done = Event(), Event(), Event()
        get = session.get

        def slow(url, **kwargs):
            if url == other:
                started.set()
                release.wait(5)
                done.set()
            if url == PAGE:
                started.wait(2)
            return get(url, **kwargs)

        session.get = slow
        with ThreadPoolExecutor(max_workers=1) as pool:
            result = pool.submit(reader.read_many, [claim(key='4B', url=home)])
            try:
                self.assertTrue(started.wait(2))
                self.assertEqual(result.result(timeout=2)['4B']['page_url'], PAGE)
            finally:
                release.set()
                self.assertTrue(done.wait(2))

    def test_unit_row_availability_date_is_read_in_us_order(self):
        from datetime import date
        from backend.app.tools.page_reader import stated_availability
        today = date(2026, 11, 26)
        # Hallett's Point style rows: each unit has its own date (month.day.year).
        corpus = ('APT 1237\n1 Bedroom $3,450\nAvailability 1.7.2027 View + Apply\n\n'
                  'APT 0815\nStudio $2,900\nAvailability Immediate View + Apply\n\n'
                  'APT 2201\n1 Bedroom $3,600\nAvailability 11.27.2026 View + Apply')
        row = match_unit(corpus, {'page_type': 'unit_on_availability_page', 'unit_label': 'APT 1237', 'listed_rent': 3450.0})
        self.assertEqual(row['available_on']['date'][:4], '2027')
        self.assertEqual(stated_availability('Availability 1.7.2027', today)['date'], '2027-01-07')
        self.assertTrue(stated_availability('Availability Immediate', today)['immediate'])
        self.assertEqual(stated_availability('Available Jan 7', today)['date'], '2027-01-07')
        self.assertEqual(stated_availability('Move-in: 2027-02-01', today)['date'], '2027-02-01')
        self.assertIsNone(stated_availability('Amenities: gym, roof deck', today))
        # Table layout: an "Availability" column, the row shows only the bare date.
        table = ('Unit Address Layout Rent Availability\n\n'
                 'apt 1642\n10 halletts point\n1 bed / 1 bath\n$3,507*\n1.7.2027\n\nview + apply\n\n'
                 'apt 1237\n10 halletts point\nstudio / 1 bath\n$2,989\nimmediate\n\nview + apply')
        later = match_unit(table, {'page_type': 'unit_on_availability_page', 'unit_label': 'APT 1642', 'listed_rent': 3507.0})
        self.assertEqual(later['available_on']['date'], '2027-01-07')
        now = match_unit(table, {'page_type': 'unit_on_availability_page', 'unit_label': 'APT 1237', 'listed_rent': 2989.0})
        self.assertTrue(now['available_on']['immediate'])
        # A long-past history row is not the current offer.
        self.assertIsNone(stated_availability('Available 3/1/2023', today))

    def test_page_contact_prefers_mailto_and_tel_links(self):
        from backend.app.tools.page_reader import page_contact
        links = [('mailto:leasing@residential.test?subject=Hi', 'Email us'), ('tel:+1-718-555-0142', 'Call')]
        self.assertEqual(page_contact('', links), {'phone': '(718) 555-0142', 'email': 'leasing@residential.test'})
        self.assertEqual(page_contact('Call (212) 555-0199 today', []), {'phone': '(212) 555-0199', 'email': None})
        self.assertIsNone(page_contact('Unit 4B $2,500', [('mailto:noreply@residential.test', '')]))

    def test_landing_page_follows_its_own_unit_list_link_once_per_page(self):
        home = 'https://www.acme-residential.com/'
        landing = ('<html><body><h1>Acme Residences</h1><a href="/amenities">Amenities</a>'
                   '<a href="https://evil.example.net/availability">Availability elsewhere</a>'
                   '<a href="/availability">Availability</a></body></html>')
        reader, session = self.reader({home: Response(200, landing), PAGE: Response(200, STATIC_TABLE)},
                                      renderer=lambda url: self.fail('render not needed'))
        items = [claim(key=(home, '4b'), url=home), claim(key=(home, '2a'), url=home, unit_label='2A', listed_rent=2300.0)]
        results = reader.read_many(items)
        live = results[(home, '4b')]
        self.assertEqual((live['status'], live['tier'], live['page_url']), ('matched', 'static', PAGE))
        self.assertEqual([attempt.get('followed', False) for attempt in live['attempts']], [False, True])
        self.assertTrue(results[(home, '2a')]['adverse'])
        # Two units, one landing page and one availability page: each fetched once; other sites never.
        self.assertEqual(session.requests.count(home), 1)
        self.assertEqual(session.requests.count(PAGE), 1)
        self.assertFalse(any('evil.example.net' in url for url in session.requests))

    def test_script_drawn_unit_list_renders_the_followed_link(self):
        home = 'https://www.acme-residential.com/'
        landing = '<a href="/floor-plans">Floor Plans</a>'
        rendered = {'status': 'ok', 'final_url': PAGE, 'text': 'Unit 4B $2,500 Available now', 'json': []}
        calls = []
        reader, _ = self.reader({home: Response(200, landing), 'https://www.acme-residential.com/floor-plans': Response(200, SCRIPT_ONLY)},
                                renderer=lambda url: calls.append(url) or rendered)
        result = reader.read_many([claim(key=(home, '4b'), url=home)])[(home, '4b')]
        self.assertEqual(calls, ['https://www.acme-residential.com/floor-plans'])
        self.assertEqual((result['status'], result['tier'], result['page_url']), ('matched', 'rendered', PAGE))


if __name__ == '__main__':
    unittest.main()
