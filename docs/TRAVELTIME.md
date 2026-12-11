# Places and travel times

The [Google adapter](../backend/app/domain/market/google_places.py) handles place identification, nearby searches and supported route comparisons through the configured relay. The [TravelTime adapter](../backend/app/domain/market/traveltime.py) supports reachability ranges, matrices and routes. The browser uses Leaflet and OpenStreetMap. Google results are kept separate from the OSM base map.

A renter confirms a destination before a commute check. The [listing adapter](../backend/app/domain/listings/lead_commute.py) evaluates whether the address and destination are precise enough to route. A missing estimate stays unknown. A route from home to work can differ from a trip home at the end of a shift.

Requests count against local provider limits. A temporary failure during place lookup can trigger bounded retries and an in-process watch. Authentication errors and exhausted daily limits stop the request. The service does not silently switch to a paid plan.

The [commute tests](../backend/tests/test_lead_commute.py) use a simulated provider. See [data and configuration](DATA_SOURCES.md) before enabling live calls.
