# Skill: listing_page_fetch v3 (host reads listing pages, lightest method first)

Type: fixed host procedure. Run by code; never sent to the model as a prompt.
Implementation: [page_reader.py](../../tools/page_reader.py), [render_page.cjs](../../tools/render_page.cjs); entry point `web_search.read_candidates`.

## Purpose
For every candidate unit returned by the web search, the host opens the original page itself to verify it. Methods are tried from cheapest to most expensive, stopping as soon as one reads the page:

| Level | Method | Cost | Typical reason it fails |
| --- | --- | --- | --- |
| 1 static | Request the page source directly and read the visible text and embedded structured data (JSON-LD, `__NEXT_DATA__` and similar JSON blocks) | One HTTP request, free | Prices are loaded by script from an API; the site blocks automated access |
| 2 rendered | Run the page scripts in a local headless Chromium, then read (at most 4 pages per search) | A few seconds to over twenty seconds, free | The site blocks headless browsers; login or interaction required |
| 3 provider | Use what the hosted search read when it opened the page this turn | Already paid, no extra cost | The search budget did not reach this page |
| — | All three fail | — | Dropped; not shown to the user |

## Following on-site unit-list links (v2)
The link the model reports is often the home page of a building or property manager, which does not show the unit. The hosted search is not asked to open pages again one by one; instead:
- When level 1 reads a home page but cannot match the unit, the host looks on that page for unit-list links on the same site (link text or path containing Availability, Floor plans, Apartments, Residences, Units, Rooms, Pricing, Rentals, Leasing and so on). It follows at most 2, preferring link-text matches first and page order second, and reads them with level 1 as well.
- If that still fails, level 2 renders the top-ranked unit-list link rather than the home page.
- When the unit is matched on a followed page, the lead's link becomes that page and `verification.followed_unit_list_link` is set to true.
- Within one search each page is requested only once (cached per level); several units on the same list page share that request.
- Followed pages have the same requirements: public https, public addresses, robots.txt honoured; only links on the same site (same registered domain) are followed.

## What counts as "read"
The host must see the unit on the page itself: on an availability list page it must see the unit number; on a single-listing page it must see the monthly rent, unit number or street number. What the model says does not count as host evidence.

- Once read, a monthly rent that cannot be found on the page becomes unknown; the model's figure is not kept.
- On an availability list page, if the model gave no price and the unit's row has exactly one price, the host takes that price (`verification.price_read_by_host`). If the row has several prices, none is taken and the rent stays unknown. (v3)
- When the page says the price is net effective (free months spread over the whole lease), the price is recorded as `net_effective_rent`, not as the lease rent. The lease rent stays unknown; the listing is only known to be over budget when the net effective price already exceeds the hard budget plus tolerance. (v3)
- The host copies the page's current concession verbatim, e.g. "Up to 1 Month Free", and records when it was seen. The user is told it is the current offer and not guaranteed for their start date; when the move-in date is more than 30 days away, the user is also reminded that it may have changed by then. (v3)
- Dropped when the page says the unit is rented, leased or off the market (in the unit's row, or an explicit statement on a single-listing page).
- Dropped on 404/410 or a redirect back to the home page or a search page.
- A page the host read itself may be kept even if it is not in the search source list (e.g. unit links on an availability list page); invented links are excluded because they fail to open or do not match the unit.

## Boundaries and safety
- Only public https pages are requested; every redirect hop and resolved IP must be a public address; robots.txt is honoured; at most 2 MB per page, with 8-second static and 25-second render timeouts.
- No cookies, user information or query context is sent; the User-Agent is a generic local advisor identifier.
- The render level only blocks obvious private-network requests; DNS resolution of sub-resources is done by the browser, which is a known residual risk. Rendering is only used for pages that passed the public-address check.
- The normal Trace only records how many pages each level read, how many were read through unit-list links, and counts of failure reasons; it does not record links or page content.
- No automatic retries and no switch to paid data sources; a fourth level (a separate hosted request just to open the page) is not enabled.
