# Agent Tools: single entry point

This directory wraps existing business code in a controlled tool boundary. It does not run a model, does not loop over actions, and does not perform live searches itself. The existing React/FastAPI routes keep using the same business services; no HTTP endpoint that can execute arbitrary tools has been added.

## Public entry point

```python
from backend.app.core.config import Settings
from backend.app.sessions.store import SessionStore
from backend.app.tools import ToolContext, ToolRuntime

settings = Settings()  # official main database by default; never reads a database path sent by the user or model
store = SessionStore(settings)
token, session = store.create()
runtime = ToolRuntime(ToolContext(session, settings))

# The host/developer sees every capability, including workflow steps and planned items.
full_catalog = runtime.catalog()

# Provider-neutral schemas handed to the model; maps and unimplemented tools are excluded by default.
model_definitions = runtime.model_tools()

# One controlled call, not an autonomous agent loop.
result = runtime.invoke({
    "tool_name": "get_requirements",
    "expected_state_version": 0,
    "arguments": {}
})
payload = result.model_dump(mode="json")
```

Every request envelope is fixed to `tool_name / expected_state_version / arguments`, with no extra fields; `arguments` is then validated against the tool's own Pydantic schema from the registry. JSON cannot set `audience=workflow`, API keys, database paths, the clock, the inventory mode, confirmations or approval objects to change permissions.

When the model provider returns only a function name and arguments, the host builds `expected_state_version` from the requirements snapshot version the model actually saw this turn. It must not silently fill in the latest server version to bypass the staleness check.

One host task reuses one runtime. It is bound to the existing session and its locks and allows at most 32 tool/step executions by default; failed attempts count too. The host may configure stricter limits, and the model cannot rebuild the runtime to escape them. The call budget and the existing map session quota are counted separately. The runtime is discarded when the session ends; the host remains responsible for SessionStore expiry checks.

## Registry and availability

`registry.py:REGISTRY` is an immutable registry recording each tool's name, audience, implementation status, source, input/output types, handler, limits and required capabilities.

- `audience=model` may be requested through `invoke()`.
- `audience=workflow` may only be run by the trusted Python host through `run_workflow_step()`; that method must never be exposed as a model tool.
- `implemented/partial/planned` describe how complete the code is; `available` separately says whether the current host context can call the tool, and does not guarantee a business result for a given input.
- Partially implemented items keep explicit limitations, e.g. `build_area_options` only explores samples.
- Unimplemented items have no handler and no fabricated argument schema; calling one returns `not_implemented`, and they never appear in `model_tools()`.

Maps are only exposed with an explicit authorization from the trusted host. The full classification is in the [implementation list](../../../docs/TOOLS_IMPLEMENTATION.md).

Export the static full catalog and schemas for development:

```powershell
.\.venv\Scripts\python.exe -B -m backend.app.tools --output runs/tools/catalog.json
```

The static catalog has no session, keys or real `available` state; do not treat it as the set of tools the model may call. Use `runtime.model_tools()` after binding a context when actually exposing tools. The output contract is generic JSON Schema and does not imply any provider API has been adapted or connected.

## The boundary for changing requirements

1. The host registers opaque references from real user events in `ToolContext.user_event_refs`. These can never be references invented by the model.
2. The model calls `propose_requirement_update`, submitting only the event reference and field/operation/value/kind/scope. It returns `intent_only` with `executed=false` and does not change the requirements.
3. The host independently checks the user's original words, or asks the user to clarify, and builds a trusted `UpdateRequest`. Copying the proposal and setting `confirmed=true` does not count as a semantic check.
4. The trusted host calls the workflow step `apply_requirement_update`, passing the checked typed object through the Python argument `approved_request=`. Each `user_quote` must have an `evidence_ref` equal to that event, and the changes and scope must match the proposal exactly.
5. The business layer still goes through the existing `dispatch_action`, `apply_updates`, atomic updates, idempotency, hard-condition protection and `session.invalidate`. If the explicit change is insufficient it still returns a clarification; a model proposal cannot overwrite an earlier answer.

Example:

```python
result = runtime.run_workflow_step({
    "tool_name": "apply_requirement_update",
    "expected_state_version": session.document.version,
    "arguments": {"proposal_ref": proposal_ref}
}, approved_request=trusted_update_request)
```

`trusted_update_request` comes from the host's check, not from model output; this example does not provide an automatic approver. The original HTTP paths for cards and the limited local grammar are unaffected.

## Map and inventory boundaries

`MapPermission` is set only by the host and grants nothing by default. Geocoding authorization is bound to the destination field version; route authorization is bound to the query reference, time slot and the modes the user allowed. Tool arguments cannot carry `user_consent`, pick a different time slot or widen the mode list; even if the requirements already select another mode, the call cannot go beyond the endpoints the host authorized for this request.

`confirm_destination` is a workflow step that reuses the original confirmation service and is not exposed to the model. Tests only inject offline providers and never send real addresses or make real route requests.

The inventory mode is decided by `ToolContext.inventory_mode` and defaults to `historical_demo`. The current-snapshot mode can only be set by the host, and its source path still comes from server-side Settings. With no snapshot it explicitly returns unavailable and does not fall back to historical mode. The model's layout/radius exploration parameters are never written back as user requirements and are not a full hard-condition check.

`request_recommendations` is a model request that internally reuses the workflow handler `assess_and_recommend` and the original recommendation function. It does not accept weights, arbitrary candidate facts, relaxations or availability-verification fields. `build_area_options`, cost calculation, de-duplication, hard-condition checks and result registration all stay inside the workflow and are not split into low-level operations the model could combine freely.

## Results and Trace

Every entry point returns a typed `ToolResult`: execution status, business status, current requirements version, data mode, typed payload, result reference, limitations, error code and run/task/step. `execution_status=success` only means the tool finished; the business status may still be `evidence_gap`, `pending_verification`, `clarification_required` and so on.

Evidence tools keep the source reference format `snapshot_id:E1`. The wrapper's `result_ref` belongs to this runtime's result records; candidate operations take `payload.reference`, which belongs to the existing `session.results`. The two must not be mixed. A requirements change invalidates old candidates and clears the wrapper's results. The existence of a record does not mean an answer passed fact checking.

The run/task/step of `TraceSession` is reused: evidence calls first record the original `dwellwise.trace.v1`, and `dwellwise.tool_trace.v1` is recorded after the outer call completes. The new record contains only the registered name, audience, status, version, duration, boundary source hash and zero model/search calls; it does not record arguments, user events, addresses, answers or raw exception text.

A failed Trace write does not discard a successful result. State changes and logs are not one database transaction, so after a failure the host must not assume the operation did not happen; it should reload the session and reuse the idempotent request rather than blindly retrying with a new one.

## Tests

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s backend/tests -p test_tools.py -v
.\.venv\Scripts\python.exe -B -m unittest discover -s backend/tests -q
```

Tool tests use a local temporary synthetic database, historical samples and offline providers; they do not call a model, maps or live search.

## Places and commute workflow

In the advisor conversation the model can use `travel_find_destination` to look up New York place candidates. The query is bound to the user's original text from this turn, and it can be called only once per turn. When the Google relay is configured the original text is queried directly and results are shown in an attributed text view. `travel_nearby` only accepts user actions and a confirmed center reference. The commute map explicitly uses TravelTime. When searching with TravelTime only, the model may give a common English name or spelling of the same place in `alternate_query`; if the original name returns no confirmable candidate, the backend queries again with that name within the same tool call. The alternate name cannot add a street number, branch or ID that the original text lacks, otherwise `alternate_name_adds_details` is returned; a neighborhood hint in a different script from the alternate name is dropped and not translated by the host.

When the map provider is busy or errors (`provider_rate_limit`, `provider_paused`, `local_rate_limit`, HTTP/response errors, timeouts), the host retries the same query within the turn following `place_retry_waits` (total waiting stays within `place_retry_turn_budget_seconds`; if the provider asks for a longer pause the host does not wait within the turn). If it still fails, or the user stops the reply while waiting, the query is handed to a background watch (`backend/app/agent/place_watch.py`, task kind `place_watch`): a bounded number of retries at intervals, with the result posted back to the conversation as a message and the candidates using the usual confirmation controls. Every attempt counts against the local quota; `local_limit_reached` (local daily limit) and `provider_auth` are never retried. A new place search, a confirmed destination, the user pressing Stop or archiving the project ends the watch. It only runs in-process; after a restart the task is marked interrupted and not replayed. The model sees `error_code`, `retry_attempts` and `background_retry` in the result. Place confirmation and route calculation go through fixed user actions under `/api/v1/travel`. Provider adaptation, endpoint direction, cross-project quotas and log fields are described in the [TravelTime notes](../../../docs/TRAVELTIME.md).
