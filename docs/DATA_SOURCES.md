# Data and configuration

| Input | Use | What is in this repository |
| --- | --- | --- |
| StreetEasy monthly market reports | Compare asking rents and inventory by geography, layout and month | [Source metadata and checksums](../data/sources.lock.json), [query code](../data_pipeline/area_query.py) and invented test values |
| Census ACS, Zillow, transit feeds and local housing records | Background data and geographic context where supported | Source metadata, import logic and [schema](main_database/schema.sql) |
| Hosted web search and publisher pages | Find leads and check unit-level details | Search and page-reading code, synthetic examples and aggregate audit outcomes |
| TravelTime and Google Maps Platform | Place lookup, travel estimates and route checks | Provider adapters and offline test doubles |
| Historical RentHop and UCI rental samples | Earlier evaluation and data-processing work | Import code only. Obtain separate authorization for any required inputs |

The metadata lists several research geographies. The advisor workflow in this study covers New York City. Each provider retains its own terms. The repository contains no redistribution grant for external data.

## Local boundary

Copy `.env.example` to `.env` only if you need optional configuration. Keep all credentials on the server. Values prefixed with `VITE_` are visible in the browser.

- The official read-only warehouse path is `data/warehouse/dwellwise.sqlite3`. Private state uses `data/private/app_state.sqlite3`. Never combine these files.
- The [original rebuild](../data_pipeline/build.py) relies on separately authorized seed data, audited historical files and manifests. Public downloads alone cannot reconstruct the production warehouse. Use [the synthetic test](../backend/tests/test_public_source.py) for a self-contained query.
- Hosted advice requires `OPENAI_API_KEY` and `OPENAI_MODEL`. Mixed routing is opt-in via `DWELLWISE_MIXED_MODELS`. The [study rates](../data/pricing/) are dated estimates. Verify access and prices before enabling paid calls.
- Live web search requires separate opt-in. TravelTime uses its own application ID and key. The Google adapter sends requests through a third-party relay. Only use a credential issued for that relay after reviewing its terms. Leave these fields blank for offline work.
- The browser uses Leaflet with OpenStreetMap. Google place results are presented separately from the OSM map.

Source metadata may reference files that exist only in an authorized build environment. The local tests never require the full historical dataset.

## Railway deployment

The Docker image builds the React client in Railway mode and serves the API and operations UI in one service. The service mounts its existing volume at `/persist`. Keep the volume, environment variables and current start command attached when switching the GitHub source. The image default requires a site password. The demonstration service supplies its own start command.

The [hosted startup](../scripts/railway_start.py) checks the pinned public inputs in `/persist/sources.zip` and uses the market pipeline without the optional research archives. Historical sample tables stay empty on a fresh hosted build. Market statistics and live listing searches remain separate. Private projects stay on the volume. Never commit the archive, private state or provider credentials.
