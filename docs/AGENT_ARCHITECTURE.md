# From a rental question to a comparison

![System workflow](workflow.png)

## One project, several conversations

The [React client](../frontend/src/app/LiveApp.tsx) sends a message or an explicit UI action to FastAPI. The [host](../backend/app/main.py) resolves the active project and session. A project can span sessions. A task records the work requested and a run records one execution. This separation lets a renter revisit a shortlist without automatically repeating paid searches.

The [requirements contract](../backend/app/domain/requirements/) keeps a renter’s stated limits separate from flexible preferences. A budget for one person and the total rent for a shared unit are distinct. A missing utility charge remains an open question. The renter can edit saved requirements directly.

## Model selection

The [advisor loop](../backend/app/agent/loop.py) assembles context, requests a decision, handles tool results and prepares the response. The host selects the model for each role when mixed routing is enabled.

| Role | Study configuration | Responsibility |
| --- | --- | --- |
| Advisor | GPT-6.2 Sol | Interpret trade-offs and propose tool calls |
| Search | GPT-6.1 Terra | Retrieve listing leads through a separate hosted search request |
| Location follow-up | GPT-6 Luna | Ask one question about missing search basics after a qualifying confirmation |
| Direct UI continuation | No inference | Ask a fixed question if the confirmation and missing fields match a known case |

The [routing conditions](../backend/app/agent/routing.py) restrict the follow-up to a short answer without tool actions. This keeps project changes and external requests under host control. A fixed tool catalog also makes repeated input prefixes eligible for caching.

## Evidence and execution

The [tool runtime](../backend/app/tools/) checks the requested operation and arguments against the current task. Market queries retrieve a month, geography, layout and source. [Search](../backend/app/tools/web_search.py) and [page reading](../backend/app/tools/page_reader.py) distinguish provider leads from facts supported by the publisher.

For a shift worker, a walking route at the end of a shift may matter more than a morning commute to work. The [home decision tool](../backend/app/tools/home_decision.py) combines cost margins with trip direction, timing and available local evidence. Missing observations stay visible in the comparison.

[Telemetry](../backend/app/observability/telemetry.py) records model usage, timing, cost and errors. The evaluation checks task outcomes separately. A successful request alone says little about whether the renter received the right comparison.
