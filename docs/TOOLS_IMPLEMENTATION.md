# Tool execution

The [advisor](../backend/app/agent/loop.py) proposes a call. The [registry](../backend/app/tools/registry.py) describes available operations and the [runtime](../backend/app/tools/runtime.py) checks the current task, validates input and dispatches an allowed operation. The host applies project updates through the requirements contract.

| Question | Implementation | Evidence boundary |
| --- | --- | --- |
| What can this budget buy in Queens? | [Area queries](../data_pipeline/area_query.py) | Match period, area, layout and metric. Report gaps. |
| Which apartments merit a visit? | [Search](../backend/app/tools/web_search.py) and [page checks](../backend/app/tools/page_reader.py) | Distinguish leads from observed page details. |
| Can the renter get home after a shift? | [Commute checks](../backend/app/domain/listings/lead_commute.py) | Preserve destination, travel mode, direction and time. |
| What changes if the renter shares? | [Decision tools](../backend/app/tools/home_decision.py) and [requirements](../backend/app/domain/requirements/) | Separate the whole-unit price, personal contribution and unknown charges. |

The [test suite](../backend/tests/) exercises selected boundaries without live requests. See the [architecture](AGENT_ARCHITECTURE.md) for role selection and project continuity.
