# Dwellwise

**A rental advisor for New York City** · [Open the Railway demo](https://dwellwise-production.up.railway.app/) · [Review the evaluation](evals/results/2026-12-10/) · [Explore the architecture](docs/AGENT_ARCHITECTURE.md)

A renter can start with a monthly limit, a destination and a few preferences. Dwellwise helps them decide where to search, which listings merit a closer look and what to ask before a viewing. Use fictional information in the demo.

> Try this question
> “I have $2,250 a month including bills. If I set aside $175 for utilities, how much base rent can I afford? Compare a studio with a room that includes utilities.”

The studio ceiling is $2,075. A $2,050 studio leaves $25 for other monthly charges. A $1,650 room with utilities included would save $575 a month under those assumptions. Dwellwise keeps the two rental arrangements separate so the renter can weigh privacy against cost.

## How the advisor works

![Dwellwise workflow linking the renter, FastAPI, advisor, models, evidence and tools](docs/workflow.png)

1. **Clarify the search.** The renter can edit requirements in React. The host keeps hard limits separate from preferences and distinguishes a personal budget from the price of an entire apartment.
2. **Compare areas.** Read-only queries retrieve dated rent and inventory statistics. The advisor can use these to suggest where to look. Availability and fees require evidence for the particular unit.
3. **Check listings.** The host reviews search leads, reads accessible pages and checks travel estimates against the renter’s priorities. An undisclosed fee stays unknown.
4. **Revisit the decision.** A project retains the requirements and dated findings. The renter can change a condition and compare options again.

One advisor coordinates the conversation. With mixed routing enabled, Sol handles advice and tool selection, Terra handles listing search, and Luna can ask a narrowly defined follow-up after location confirmation. The host can answer some confirmation events directly. This keeps routine questions inexpensive while reserving the main model for decisions involving several constraints.

## What the tests showed

| December 10, 2026 | Result | Interpretation |
| --- | --- | --- |
| 48 development cases, each repeated three times | 138/144 passed (95.8%) | 45 cases passed on all three attempts |
| 10 additional synthetic decisions, each repeated three times | 30/30 passed | The advisor handled changes in budget, priorities and evidence in these scenarios |
| Three simulated renters on Railway | 3/3 projects reopened | Of six leads, one had both the unit and base rent confirmed, one had rent alone confirmed, and four had search-provider evidence only |

The advisor was most useful for comparing costs and identifying the next question. Listing verification depended on the information available from publishers. The controlled tests used development cases and simulated listing retrieval. They do not estimate real-world listing accuracy.

The fixed reliability batch used Sol alone and cost an estimated **$1.77** for the advisor. In three separate local searches, mixed routing averaged **$0.114** per session. Pricing the same usage at Sol rates gives **$0.166**, a 31.6% difference. [See the calculations and limitations](evals/results/2026-12-10/).

## Check the results locally

With Python 3.11, the first command needs only the standard library. The second exercises the market query against a temporary synthetic Queens dataset. Neither command uses API keys or contacts a provider.

```sh
python evals/results/2026-12-10/verify.py
python -m unittest backend.tests.test_public_source -v
```

## Run the source

Use Python 3.11 and Node.js 24. From the repository root, create a virtual environment with `python -m venv .venv`. Activate it with `.venv\Scripts\Activate.ps1` in PowerShell or `source .venv/bin/activate` on macOS or Linux.

```sh
python -m pip install -r requirements-dev.txt
python -m unittest discover -s backend/tests
cd frontend
npm ci
npm test
npm run build
cd ..
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

Open [the local site](http://127.0.0.1:8000/). This starts the interface and local API. Full market queries require an authorized warehouse. Chat, live searches and routing require separate provider access. See [data and configuration](docs/DATA_SOURCES.md) before enabling them. The offline tests exercise these boundaries using fixtures.

## Source scope

This public snapshot is based on the December 10 study version `83eb43e`. It includes the React/TypeScript client, FastAPI service, [advisor loop](backend/app/agent/loop.py), [tool runtime](backend/app/tools/), [data pipeline](data_pipeline/) and [development evaluation](evals/benchmark/). The demo uses an unverified email identifier. Anyone who enters the same identifier can reopen its projects, even after sign-out or on another device. Use a unique fictional address and synthetic housing details.

The study used a separately configured deployment. This repository omits production state, historical listing archives, design photographs, deployment secrets and raw evaluation traces. [Privacy and publication notes](docs/PRIVACY.md) explain the boundaries.
