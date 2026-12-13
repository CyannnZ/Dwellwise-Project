<div align="center">

# Dwellwise

</div>

When you move to New York City, it can be hard to tell what your budget will buy or how much of your day you will spend getting to work. A studio may look affordable until you add utilities. A room farther away may save money each month but leave you with a long walk home after a late shift.

Dwellwise is a rental advisor that helps you work through those decisions. You can start with a question about the market, work out what matters to you, choose neighborhoods to explore and compare individual homes. As your plans change, you can return to the same search and see which options still make sense.

---

## Highlights

- **Start with what you know.** Ask what studios typically cost near work, or compare a room with a whole apartment. You can leave your budget, preferred layout or travel mode open while you explore.
- **Keep control of your requirements.** Dwellwise checks the conditions you state against your message and saves them in an editable panel. A preference stays a preference. When several people rent together, you can specify a personal limit, a total budget and how to split the rent.
- **Compare the trip you actually make.** A walk home after a night shift can be very different from a trip to work in the morning. Compare homes for the direction and time that matter to you, alongside rent and nearby grocery stops.
- **See what the evidence supports.** Area statistics carry a month, location and source. Listing cards distinguish details found on a publisher’s page from search leads that still need checking. An undisclosed fee stays unknown.
- **Pick up where you left off.** Each chapter keeps its own conversation, requirements, wishlist and dated findings. Reopening it preserves what the pages said at the time. A new search can check what has changed.

> **A budget example**
>
> “I have $2,250 a month including bills. If I allow $175 for utilities, how does a $2,050 studio compare with a $1,650 room that includes utilities?”
>
> The studio would cost $2,225 a month before any other charges, leaving $25 of the budget. The room would leave $600. The renter can now decide whether the extra privacy is worth $575 a month and ask which other charges apply to each home.

---

## Architecture

![Dwellwise workflow from the renter’s question through FastAPI, the advisor, tools and evidence sources](docs/workflow.png)

The **React, TypeScript and Vite** client sends a message or a panel action to **FastAPI**. The backend identifies the active project, checks its version and assembles the context for the turn. A single [advisor](backend/app/agent/loop.py) can request tools. The [tool runtime](backend/app/tools/) validates the request, executes the allowed operation and returns evidence for the next decision.

| Step | What the backend does |
| --- | --- |
| Understand the market | Query [dated rent and inventory statistics](data_pipeline/area_query.py) for a specific geography and layout. A monthly listing count cannot establish whether an individual unit is available today. |
| Narrow the search | Keep hard limits, soft preferences and unanswered questions separate. Start a search on request or when the [readiness checks](backend/app/workflow/advisor_intake.py) pass. |
| Check individual homes | Use [hosted web search](backend/app/tools/web_search.py) to find leads. The [page reader](backend/app/tools/page_reader.py) checks accessible unit pages, prices and availability. The comparison flags missing facts and separates advertised concessions from base rent. |
| Compare daily life | Look up places through the Google Maps relay and calculate journeys with TravelTime. The [comparison tool](backend/app/tools/home_decision.py) can show rent differences over a year and walking time for comparable trips. |

By default the advisor uses one configured hosted model. With [mixed routing](docs/AGENT_ARCHITECTURE.md) enabled, Sol handles advice and tool selection, Terra searches for listings and Luna can ask a short follow-up after location confirmation. The host can answer some confirmation events directly. All routes use the same project requirements and tool permissions.

---

## Quick start

Use **Python 3.11** and **Node.js 24**. Run the commands from the repository root.

### 1. Check the published results

This command needs only the Python standard library. It recomputes the evaluation figures from the included tables without calling a model or a listing provider.

```sh
python evals/results/2026-12-10/verify.py
```

### 2. Install and test

Create a virtual environment with `python -m venv .venv`. Activate it with `.\.venv\Scripts\Activate.ps1` in PowerShell or `source .venv/bin/activate` on macOS or Linux.

```sh
python -m pip install -r requirements-dev.txt
npm --prefix frontend ci
python -m unittest backend.tests.test_public_source -v
```

The [public source tests](backend/tests/test_public_source.py) query a synthetic Queens dataset and check project recovery across sessions. They use temporary databases and require no provider credentials.

### 3. Run the interface and API

```sh
npm --prefix frontend run build
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

Open [Dwellwise](http://127.0.0.1:8000/) or the [API documentation](http://127.0.0.1:8000/docs). Choose **New Chapter**, enter a unique fictional email address, select **New York** and click **Start**. Use **History** to reopen a chapter.

**Use fictional information.** The demo treats an email address as an identifier and does not verify ownership. Anyone who enters the same address on the same server can reopen the associated projects, including after sign-out or from another device.

### 4. Enable optional services

The local interface and offline tests work without provider keys. Full market queries need an authorized warehouse. For provider-backed features, copy [`.env.example`](.env.example) to `.env` at the repository root if the file does not already exist. Configure only the services you use and restart the backend.

| Feature | Configuration |
| --- | --- |
| Advisor conversation | `OPENAI_API_KEY` and `OPENAI_MODEL` |
| Optional model routing | `DWELLWISE_MIXED_MODELS=true` with access to the configured models |
| Live listing search | Advisor credentials and `DWELLWISE_WEB_SEARCH_ENABLED=true`. Review the call limits before enabling paid requests. |
| Place lookup and nearby search | `GOOGLE_MAPS_PROXY_KEY` for the configured relay |
| Commute ranges, matrices and routes | `TRAVELTIME_APP_ID` and `TRAVELTIME_API_KEY` |

Keep credentials on the server. Every `VITE_*` variable is visible to the browser. See [Data and configuration](docs/DATA_SOURCES.md) for source access and setup details.

---

## Projects, memory and data boundaries

A **project** represents one home search and can span many sessions. A **task** tracks a request and a **run** records its execution. Memories stay within a project unless the renter explicitly asks to carry them across projects. Restoring a project does not automatically repeat paid searches.

| Location | Purpose |
| --- | --- |
| `data/warehouse/dwellwise.sqlite3` | Read-only market evidence for the application. The public repository includes source metadata and query code. The full warehouse requires separately authorized inputs. |
| `data/private/app_state.sqlite3` | Private profiles, projects, saved homes, memories, tasks and usage records. The backend initializes this store separately. |
| `runs/` | Local traces and test output. The published evaluation contains aggregate results and synthetic case identifiers. |

The public source is based on the December 10, 2026 study version. It excludes production state, credentials, historical listing archives and raw conversations. Historical records and synthetic fixtures never serve as current recommendations. Confirm availability and missing terms with the publisher. Dwellwise does not contact publishers, schedule viewings or submit applications.

---

## Repository layout

```text
frontend/src/       React workspace, listing cards, comparison views and API client
backend/app/
  api/              FastAPI routes and project actions
  agent/            Advisor loop, routing, progress and recovery
  context/          Context for the current task
  domain/           Requirements, market evidence and recommendation rules
  tools/            Validated search, page reading, travel and comparison tools
  workflow/         Search readiness and orchestration
  projects/         Project lifecycle and restoration
  memory/           Explicit memory and scope rules
  observability/    Timing, usage, cost and error records
backend/tests/      Offline service and tool tests
data/               Source lock and dated pricing references
data_pipeline/      Import, validation and read-only queries
evals/              Development cases, benchmark code and published results
docs/               Architecture, data sources and privacy notes
```

---

## Tests and evaluation

```sh
python -m unittest discover -s backend/tests
npm --prefix frontend test
```

The [December 10 evaluation](evals/results/2026-12-10/) measured how consistently the advisor handled development scenarios. A separate online check examined the evidence available for individual listings.

| Check | Result |
| --- | --- |
| 48 development cases, three attempts each | 138 of 144 attempts passed (95.8%). 45 cases passed all three times. |
| 10 additional synthetic decisions, three attempts each | All 30 attempts passed. |
| Three simulated renters using the hosted service | All three reopened their projects. Of six leads, the page checks confirmed the unit and base rent for one, rent alone for one and neither for the other four. |

The controlled cases used simulated retrieval. Their pass rate does not measure live listing accuracy. All six online leads had missing information.

The fixed reliability batch cost an estimated **$1.77** for advisor inference. In three separate local searches, mixed routing averaged **$0.114 per session**. Applying Sol rates to the same usage gives **$0.166**. The 31.6% difference is a pricing comparison at fixed usage. [Calculations and limitations](evals/results/2026-12-10/README.md) explain what the comparison can establish.

## Further reading

- [Advisor architecture and model routing](docs/AGENT_ARCHITECTURE.md)
- [Data sources and configuration](docs/DATA_SOURCES.md)
- [Default ordering rules](docs/DEFAULT_ORDERING.md)
- [Privacy and publication notes](docs/PRIVACY.md)
- [Evaluation tables and verification script](evals/results/2026-12-10/)
